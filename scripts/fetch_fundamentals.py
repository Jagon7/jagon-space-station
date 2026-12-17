#!/usr/bin/env python3
"""
基礎情報：月營收、季報（綜合損益）、自結損益、庫藏股、近期事件（除權息、股東會、法說會）。

資料來源：公開資訊觀測站（mopsov 舊版查詢頁，可查指定期間）、證交所／櫃買中心 OpenAPI。
每個項目都有快取：過去的月份／季度抓過就不重抓，只重抓最近一兩期（可能還有公司在補申報）。

輸出 JSS_DATA_DIR/fund/：
  revenue/<YYYY-MM>.json   {代號: [名稱, 產業, 市場, 當月營收, 去年當月, 當月累計, 去年累計, 備註]}  單位：千元
  revenue_pub.json         {"YYYY-MM": {代號: 第一次看到公布的日子}}（2026-12 起每天記，見 revenue_pub）
  income/<YYYY>Q<n>.json   {代號: [名稱, 市場, 營收, 毛利, 營業利益, 稅前, 母公司淨利, EPS]}  年初至該季累計，千元
  selfreport/<YYYY-MM>.json、selfreport/<YYYY>Q<n>.json
                           {代號: [名稱, 市場, 當期營業損益, 累計營業損益, 當期稅前, 累計稅前, 說明]}  千元
  buyback.json             [[代號, 名稱, 市場, 董事會日, 目的, 預定股數, 價格下限, 上限, 起, 迄, 完畢, 已買回股數, 平均價, 佔股本%]]
  events.json              {"updatedAt", "exdiv": [...], "agm": [...], "conf": [...]}
用法：python scripts/fetch_fundamentals.py [--minutes 20] [revenue_pub revenue income selfreport buyback events]
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

DATA_DIR = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA_DIR / "fund"
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
OV = "https://mopsov.twse.com.tw/"
MARKETS = (("sii", "上市"), ("otc", "上櫃"))
REV_MONTHS = 37
INCOME_QUARTERS = 13
SELF_MONTHS = 25
SELF_QUARTERS = 9

S = requests.Session()
S.headers.update({"User-Agent": UA})
DEADLINE = [0.0]


def log(msg):
    print(f"[{datetime.now(TPE):%H:%M:%S}] {msg}", flush=True)


def late() -> bool:
    return time.time() > DEADLINE[0]


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def num(v):
    v = str(v).replace(",", "").strip()
    try:
        return float(v)
    except ValueError:
        return None


def clean(c: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", c)).replace("\xa0", " ")).strip()


def cells(tr: str, tag="td") -> list[str]:
    return [clean(c) for c in re.findall(rf"<{tag}[^>]*>(.*?)</{tag}>", tr, re.S)]


def fetch(method, url, **kw) -> str:
    for i in range(4):
        try:
            r = S.request(method, url, timeout=90, **kw)
            if r.status_code == 200:
                for enc in ("utf-8", "big5hkscs", "cp950"):
                    try:
                        text = r.content.decode(enc)
                        break
                    except UnicodeDecodeError:
                        continue
                else:
                    text = r.content.decode("utf-8", "replace")
                if "FOR SECURITY REASONS" not in text and "查詢過於頻繁" not in text:
                    return text
        except requests.RequestException:
            pass
        time.sleep(6 * (i + 1))
    raise RuntimeError(f"抓取失敗 {url}")


def ajax(api: str, data: dict) -> str:
    base = {"encodeURIComponent": "1", "step": "1", "firstin": "1", "off": "1", "isQuery": "Y"}
    time.sleep(2)
    return fetch("POST", OV + "mops/web/" + api, data={**base, **data}, headers={"Referer": OV + "mops/web/index"})


def months_back(n: int, lag_days: int = 10) -> list[tuple[int, int]]:
    """最近 n 個「應該已公布」的月份（新到舊）。"""
    d = (datetime.now(TPE) - timedelta(days=lag_days)).date().replace(day=1) - timedelta(days=1)
    out = []
    for _ in range(n):
        out.append((d.year, d.month))
        d = d.replace(day=1) - timedelta(days=1)
    return out


def quarters_back(n: int) -> list[tuple[int, int]]:
    d = datetime.now(TPE).date()
    y, q = d.year, (d.month - 1) // 3  # 本季還沒結束，從上一季開始
    if q == 0:
        y, q = y - 1, 4
    out = []
    for _ in range(n):
        out.append((y, q))
        y, q = (y, q - 1) if q > 1 else (y - 1, 4)
    return out


# ---------- 月營收 ----------

def _revenue_page(mk: str, label: str, y: int, m: int, kind: int) -> dict | None:
    """kind 0：國內公司；1：國外（KY）公司。抓不到回 None。"""
    try:
        page = fetch("GET", f"{OV}nas/t21/{mk}/t21sc03_{y - 1911}_{m}_{kind}.html")
    except RuntimeError as e:
        log(f"✗ 月營收 {y}-{m:02d} {mk}{'（國外）' if kind else ''}：{e}")
        return None
    doc = {}
    # 每個產業一張表，表前有「產業別：xxx」
    for ind, body in re.findall(r"產業別：([^<]+)<.*?<table[^>]*>(.*?)</table>\s*</td>", page, re.S):
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
            c = cells(tr)
            # 代號 名稱 當月 上月 去年當月 …（中間的百分比欄有時少一格）… 當月累計 去年累計 累計增減% 備註
            if len(c) >= 9 and re.fullmatch(r"\d{4}[A-Z]?", c[0]):
                note = c[-1] if num(c[-1]) is None and c[-1] != "-" else ""
                tail = c[:-1] if num(c[-1]) is None else c
                doc[c[0]] = [c[1], ind.strip(), label, num(c[2]), num(c[4]), num(tail[-3]), num(tail[-2]), note]
    time.sleep(1)
    return doc


def revenue():
    # 國外（KY）公司在另一頁（t21sc03_…_1.html）；舊檔只有國內公司的，補抓一次國外頁併進去，補過的月份記在 revenue_ky_done.json
    ky_path = OUT / "revenue_ky_done.json"   # 不放在 revenue/ 裡（build_fund 會讀 revenue/*.json）
    ky_done = set(read_json(ky_path, []))
    for i, (y, m) in enumerate(months_back(REV_MONTHS)):
        path = OUT / "revenue" / f"{y}-{m:02d}.json"
        key = f"{y}-{m:02d}"
        if late():
            break
        if path.exists() and i >= 2:
            if key in ky_done:
                continue
            doc = read_json(path, {})
            ok = True
            for mk, label in MARKETS:
                part = _revenue_page(mk, label, y, m, 1)
                if part is None:
                    ok = False
                    continue
                doc.update(part)
            if ok:
                write_json(path, doc)
                ky_done.add(key)
                write_json(ky_path, sorted(ky_done))
                log(f"  月營收 {key}：補國外（KY）公司，共 {len(doc)} 家")
            continue
        doc = {}
        ky_ok = True
        for mk, label in MARKETS:
            for kind in (0, 1):
                part = _revenue_page(mk, label, y, m, kind)
                if part is None:
                    ky_ok = ky_ok and kind == 0
                    continue
                doc.update(part)
        if len(doc) > 500:
            write_json(path, doc)
            if ky_ok:
                ky_done.add(key)
                write_json(ky_path, sorted(ky_done))
            log(f"  月營收 {key}：{len(doc)} 家")
        else:
            log(f"  月營收 {key}：只有 {len(doc)} 家，可能還沒公布")


def revenue_pub():
    """月營收公布日期（研究要測「公布當天」的反應；觀測站彙總頁沒有日期，只能每天抓、記第一次看到的日子）。
    每次跑都抓「上個月」的彙總頁（不等 revenue() 的 10 日延遲），新出現的代號記今天（台灣時間）。
    → fund/revenue_pub.json {"YYYY-MM": {代號: "YYYY-MM-DD"}, "_first_run": {"YYYY-MM": 開始記的日子}}
    fetch.yml 平日 15:47／18:17／21:37／23:43 各跑一次，所以日期＝「最晚這天公布」，盤後才公布的可能晚記一天。
    _first_run 那天記到的代號是開始記之前就公布的，日期不準（只知道不晚於那天），研究要排除。"""
    today = datetime.now(TPE).date()
    d = today.replace(day=1) - timedelta(days=1)
    key = f"{d.year}-{d.month:02d}"
    path = OUT / "revenue_pub.json"
    doc = read_json(path, {})
    seen = doc.setdefault(key, {})
    got = {}
    for mk, label in MARKETS:
        for kind in (0, 1):
            part = _revenue_page(mk, label, d.year, d.month, kind)
            if part:
                got.update(part)
    new = [c for c in got if c not in seen]
    if not new:
        log(f"  月營收公布日 {key}：沒有新公布（已記 {len(seen)} 家）")
        return
    if not seen and today.day > 1:
        doc.setdefault("_first_run", {})[key] = today.isoformat()
    for c in new:
        seen[c] = today.isoformat()
    months = sorted(k for k in doc if not k.startswith("_"))
    for k in months[:-36]:
        doc.pop(k, None)
    write_json(path, doc)
    log(f"  月營收公布日 {key}：新記 {len(new)} 家（共 {len(seen)} 家）")


# ---------- 綜合損益（季報） ----------

def _col(head, *keys, exclude=()):
    for k in keys:
        for i, h in enumerate(head):
            if k in h and not any(x in h for x in exclude):
                return i
    return None


def income():
    for i, (y, q) in enumerate(quarters_back(INCOME_QUARTERS)):
        path = OUT / "income" / f"{y}Q{q}.json"
        if path.exists() and i >= 2 or late():
            continue
        doc = {}
        for mk, label in MARKETS:
            try:
                page = ajax("ajax_t163sb04", {"TYPEK": mk, "year": str(y - 1911), "season": f"{q:02d}"})
            except RuntimeError as e:
                log(f"✗ 季報 {y}Q{q} {mk}：{e}")
                continue
            for t in re.findall(r"<table[^>]*hasBorder.*?</table>", page, re.S):
                rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
                if not rows:
                    continue
                head = [h.replace(" ", "") for h in cells(rows[0], "th")]
                ic = _col(head, "公司代號")
                if ic is None:
                    continue
                irev = _col(head, "營業收入", "淨收益", "收益", "收入", exclude=("利息", "以外", "其他", "營業外"))
                igp = _col(head, "營業毛利（毛損）淨額", "營業毛利（毛損）")
                iop = _col(head, "營業利益")
                ipre = _col(head, "稅前")
                inet = _col(head, "歸屬於母公司業主", exclude=("綜合",))
                if inet is None:
                    inet = _col(head, "本期淨利", "本期稅後淨利")
                ieps = _col(head, "基本每股盈餘")
                for tr in rows[1:]:
                    c = cells(tr)
                    if len(c) < len(head) or not re.fullmatch(r"\d{4}[A-Z]?", c[ic]):
                        continue
                    g = lambda j: num(c[j]) if j is not None else None  # noqa: E731
                    doc[c[ic]] = [c[ic + 1], label, g(irev), g(igp), g(iop), g(ipre), g(inet), g(ieps)]
        if len(doc) > 300:
            write_json(path, doc)
            log(f"  季報 {y}Q{q}：{len(doc)} 家")
        else:
            log(f"  季報 {y}Q{q}：只有 {len(doc)} 家，可能還沒公布")


# ---------- 自結損益 ----------

def _selfreport_page(page: str, label: str, doc: dict):
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        c = cells(tr)
        if len(c) >= 6 and re.fullmatch(r"\d{4}[A-Z]?", c[0]):
            doc[c[0]] = [c[1], label, num(c[2]), num(c[3]), num(c[4]), num(c[5]), c[6] if len(c) > 6 else ""]


def selfreport():
    url = "ajax_t138sb01"
    jobs = [(f"{y}-{m:02d}", {"CK2": "1", "YM1": f"{y - 1911}{m:02d}"}) for y, m in months_back(SELF_MONTHS, lag_days=0)]
    jobs += [(f"{y}Q{q}", {"CK2": "3", "YM3": f"{y - 1911}{q:02d}"}) for y, q in quarters_back(SELF_QUARTERS)]
    recent = {jobs[0][0], jobs[1][0], f"{quarters_back(1)[0][0]}Q{quarters_back(1)[0][1]}"}
    for key, params in jobs:
        path = OUT / "selfreport" / f"{key}.json"
        if path.exists() and key not in recent or late():
            continue
        doc = {}
        for ck1, label in (("1", "上市"), ("2", "上櫃")):
            try:
                page = fetch("POST", OV + "mops/web/" + url, headers={"Referer": OV + "mops/web/t138sb01"},
                             data={"encodeURIComponent": "1", "firstin": "1", "step": "1", "first": "1", "CK1": ck1, **params})
            except RuntimeError as e:
                log(f"✗ 自結 {key} {label}：{e}")
                continue
            _selfreport_page(page, label, doc)
            time.sleep(2)
        write_json(path, doc)
        log(f"  自結損益 {key}：{len(doc)} 家")


# ---------- 庫藏股 ----------

def buyback():
    path = OUT / "buyback.json"
    old = {(r[0], r[3]): r for r in read_json(path, [])}
    today = datetime.now(TPE).date()
    # 過去兩年，每 3 個月一段；已有資料時只重抓最近 9 個月（看執行進度）
    spans, end = [], today
    for _ in range(8 if not old else 3):
        start = end - timedelta(days=90)
        spans.append((start, end))
        end = start - timedelta(days=1)
    roc = lambda d: f"{d.year - 1911}{d.month:02d}{d.day:02d}"  # noqa: E731
    for a, b in spans:
        if late():
            break
        for mk, label in MARKETS:
            try:
                page = ajax("ajax_t35sc09", {"TYPEK": mk, "d1": roc(a), "d2": roc(b), "RD": "1"})
            except RuntimeError as e:
                log(f"✗ 庫藏股 {a}~{b} {mk}：{e}")
                continue
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
                c = cells(tr)
                if len(c) >= 19 and re.fullmatch(r"\d+", c[0]) and re.fullmatch(r"\d{4}[A-Z]?", c[1]):
                    old[(c[1], c[3])] = [c[1], c[2], label, c[3], c[4], num(c[6]), num(c[7]), num(c[8]), c[9], c[10],
                                         c[11], num(c[13]), num(c[17]), num(c[18])]
    rows = sorted(old.values(), key=lambda r: r[3], reverse=True)
    write_json(path, rows)
    log(f"  庫藏股：{len(rows)} 筆")


# ---------- 近期事件 ----------

def roc_date(s: str) -> str | None:
    m = re.match(r"(\d{2,3})[/年](\d{1,2})[/月](\d{1,2})", s.strip())
    if m:
        return f"{int(m.group(1)) + 1911}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = re.match(r"(\d{3})(\d{2})(\d{2})$", s.strip())
    return f"{int(m.group(1)) + 1911}-{m.group(2)}-{m.group(3)}" if m else None


def events():
    path = OUT / "events.json"
    old = read_json(path, {})
    today = datetime.now(TPE).date().isoformat()
    keep_from = (datetime.now(TPE).date() - timedelta(days=45)).isoformat()
    out = {"exdiv": {}, "agm": {}, "conf": {}}
    for k in out:  # 保留近 45 天已過的事件
        for r in old.get(k, []):
            if r[0] >= keep_from:
                out[k][(r[0], r[1])] = r

    # 除權息預告：[日期, 代號, 名稱, 市場, 權/息, 現金股利, 配股率]
    try:
        d = json.loads(fetch("GET", "https://www.twse.com.tw/rwd/zh/exRight/TWT48U?response=json"))
        for r in d.get("data", []):
            dt = roc_date(r[0])
            if dt and re.fullmatch(r"\d{4}[A-Z]?", r[1]):
                out["exdiv"][(dt, r[1])] = [dt, r[1], r[2], "上市", r[3], num(clean(r[7])), num(r[4])]
    except (RuntimeError, ValueError) as e:
        log(f"✗ 上市除權息：{e}")
    try:
        d = json.loads(fetch("GET", "https://www.tpex.org.tw/openapi/v1/tpex_exright_prepost"))
        for r in d:
            dt = roc_date(str(r.get("ExRrightsExDividendDate") or r.get("ExDividendDate") or ""))
            code = str(r.get("SecuritiesCompanyCode", "")).strip()
            if dt and re.fullmatch(r"\d{4}[A-Z]?", code):
                cash = num(r.get("CashDividend") or r.get("CashDividendPerShare") or "")
                stock = num(r.get("StockDividendRatio") or r.get("EarningsDistributionRatio") or "")
                kind = str(r.get("ExRightsExDividend") or r.get("Type") or ("息" if cash else "權"))
                out["exdiv"][(dt, code)] = [dt, code, str(r.get("CompanyName", "")).strip(), "上櫃", kind, cash, stock]
    except (RuntimeError, ValueError) as e:
        log(f"✗ 上櫃除權息：{e}")

    # 股東會：[日期, 代號, 名稱, 市場, 常會/臨時會, 地點]
    for url, label in (("https://openapi.twse.com.tw/v1/opendata/t187ap41_L", "上市"),
                       ("https://www.tpex.org.tw/openapi/v1/t187ap41_O", "上櫃")):
        try:
            for r in json.loads(fetch("GET", url)):
                vals = {k: str(v) for k, v in r.items()}
                dkey = next((k for k in vals if "股東會日期" in k or "開會日期" in k), None)
                code = (vals.get("公司代號") or vals.get("SecuritiesCompanyCode") or "").strip()
                dt = roc_date(vals.get(dkey, "")) if dkey else None
                if dt and dt >= today and re.fullmatch(r"\d{4}[A-Z]?", code):
                    kind = next((v for k, v in vals.items() if "常會" in k or "股東會類別" in k or "臨時" in k), "")
                    place = next((v for k, v in vals.items() if "地點" in k), "")
                    out["agm"][(dt, code)] = [dt, code, (vals.get("公司名稱") or vals.get("CompanyName") or "").strip(), label, kind, place]
        except (RuntimeError, ValueError) as e:
            log(f"✗ 股東會 {label}：{e}")

    # 法說會：上個月、本月與下個月 [日期, 代號, 名稱, 市場, 時間, 地點, 摘要, 中文簡報, 英文簡報]
    now = datetime.now(TPE).date()
    conf_fail: list[str] = []
    prev_m = now.replace(day=1) - timedelta(days=1)
    next_m = now.replace(day=28) + timedelta(days=5)
    for y, m in ((prev_m.year, prev_m.month), (now.year, now.month), (next_m.year, next_m.month)):
        for mk, label in MARKETS:
            page = None
            for attempt in range(4):   # 觀測站常偶發失敗：漏一次就少整個月的法說會（例：聯茂 12/3），所以重試
                try:
                    page = ajax("ajax_t100sb02_1", {"TYPEK": mk, "year": str(y - 1911), "month": f"{m:02d}"})
                    break
                except RuntimeError as e:
                    log(f"✗ 法說會 {y}-{m} {mk}（第 {attempt + 1} 次）：{e}")
                    time.sleep(10 * (attempt + 1))
            if page is None:
                conf_fail.append(f"{y}-{m:02d} {label}")
                continue
            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
                c = cells(tr)
                if len(c) >= 6 and re.fullmatch(r"\d{4}[A-Z]?", c[0]):
                    dt = roc_date(c[2])
                    if dt:
                        # 簡報檔：fm_fileDownload 表單的檔名（M＝中文、E＝英文），實際檔案在 /nas/STR/；另存公司 IR／影音網址
                        files = re.findall(r'fileName\.value="([^"]+)"', tr)
                        zh = next((f for f in files if re.search(r"\d{8}M\d+\.", f)), None)
                        en = next((f for f in files if re.search(r"\d{8}E\d+\.", f)), None)
                        ir = next((u for u in re.findall(r"href=['\"](https?://[^'\"]+)", tr) if "twse.com.tw" not in u), None)
                        out["conf"][(dt, c[0])] = [dt, c[0], c[1], label, c[3], c[4][:60], c[5][:300],
                                                   OV + "nas/STR/" + zh if zh else None, OV + "nas/STR/" + en if en else None, ir]
    # 第二來源：理財寶 money-link 國內法說會時間表（約 1,200 筆、到下個月；資料大多同觀測站，補觀測站漏掉或那個月抓失敗的）
    mkt = {}
    for f in sorted((OUT / "revenue").glob("20??-??.json"))[-2:]:
        for c, v in (json.loads(f.read_text(encoding="utf-8")) or {}).items():
            mkt[c] = v[2]
    added = 0
    for c, dt, name, tm, place, msg in money_link_conf():
        if (dt, c) in out["conf"]:
            continue
        out["conf"][(dt, c)] = [dt, c, name, mkt.get(c, ""), tm, place[:60], msg[:300], None, None, None]
        added += 1
    log(f"  money-link 法說會補 {added} 筆")
    doc = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "confFail": conf_fail}
    for k, v in out.items():
        doc[k] = sorted(v.values())
    write_json(path, doc)
    log(f"  事件：除權息 {len(doc['exdiv'])}、股東會 {len(doc['agm'])}、法說會 {len(doc['conf'])}")


ML_URL = "https://www.money-link.com.tw/stxba/imwcontent0.asp?page=INVC1&ID=INVC1"


def money_link_conf() -> list[tuple]:
    """[(代號, 日期, 名稱, 時間, 地點, 相關訊息)]；失敗回空清單（只是補充來源）"""
    try:
        r = requests.get(ML_URL, headers={"User-Agent": UA}, timeout=30)
        r.raise_for_status()
        t = r.content.decode("cp950", errors="replace")
    except Exception as e:  # noqa: BLE001
        log(f"✗ money-link 法說會：{e!r}")
        return []
    out = []
    for seg in t.split("</tr>"):
        m = re.search(r"<span class='bc'>(\d{4})</span>/(\d\d)/(\d\d)", seg)
        c = re.search(r'class="listcode"[^>]*>\s*([0-9A-Z]{4,6})\s*<', seg)
        if not (m and c):
            continue
        tds = [re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", x))).strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", seg, re.S)]
        if len(tds) < 6:
            continue
        out.append((c.group(1), f"{m.group(1)}-{m.group(2)}-{m.group(3)}", tds[2].replace(" ", ""), tds[3], tds[4], tds[5]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("parts", nargs="*", default=["revenue_pub", "revenue", "income", "selfreport", "buyback", "events"])
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()
    DEADLINE[0] = time.time() + a.minutes * 60
    for p in a.parts:
        log(f"── {p}")
        try:
            globals()[p]()
        except Exception as e:  # noqa: BLE001  單一項目失敗不影響其他
            log(f"✗ {p} 失敗：{e!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
