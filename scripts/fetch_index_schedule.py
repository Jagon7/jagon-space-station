#!/usr/bin/env python3
"""
ETF 追蹤指數的定期審核日程：哪個指數哪天公告成分股調整、哪天生效，以及追蹤它的 ETF。

來源（皆為公開資料）：
  1. 臺灣指數公司「指數定期審核日程表」每月 PDF（taiwanindex.com.tw，類別：指數定審期程表）
  2. MSCI 未來八次指數審核日期 ir_dates.csv（MSCI 台灣系列指數）
  3. 證交所 ETF 基本資料 openapi t187ap47_L 的「標的指數/追蹤指數名稱」（上市 ETF；上櫃 ETF 對不到）

輸出 JSS_DATA_DIR/etf/index_schedule.json：
    {"updatedAt", "rows": [{"index", "provider", "announce", "effective", "etfs": [code]}]}
需要 pdfplumber。
"""
from __future__ import annotations

import io
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

DATA_DIR = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA_DIR / "etf" / "index_schedule.json"
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
TIP_LIST = "https://taiwanindex.com.tw/downloads/technical_notice"
KEEP_PAST_DAYS = 430


def get(url, **kw):
    for i in range(3):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=60, **kw)
            if r.status_code == 200:
                return r
        except requests.RequestException:
            pass
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"抓取失敗 {url}")


# ETF 基本資料的指數名稱和臺灣指數公司日程寫法差太多、norm() 對不上的：ETF 代號 → 日程的指數名稱（2026-12-27 使用者反映 00918 沒列）
ALIAS = {"00918": "臺灣指數公司特選臺灣上市上櫃優選股利高填息 30 指數"}   # 基本資料寫「特選台灣優利高填息30指數」；證交所全名「大華銀優選股利高填息30ETF」


def norm(name: str) -> str:
    """指數名稱比對用：ETF 基本資料常省略「臺灣指數公司特選」「上市上櫃」「報酬」等字。"""
    s = re.sub(r"\s+", "", name or "").upper()
    for a, b in (("臺", "台"), ("報酬", ""), ("股價", ""), ("(", ""), (")", ""), ("（", ""), ("）", "")):
        s = s.replace(a, b)
    for prefix in ("台灣指數公司", "特選", "台灣上市上櫃", "台灣全市場", "上市上櫃", "台灣"):
        if s.startswith(prefix) and len(s) > len(prefix) + 3:
            s = s[len(prefix):]
    return s


# ── 臺灣指數公司 ─────────────────────────────────────────────
def tip_rows(cache: dict) -> list[dict]:
    """日程表 PDF 依 id 快取解析結果；TIP 會原檔更新，最新 REFRESH 份每次重抓。cache: {id: rows}"""
    import pdfplumber

    files = []
    for page_no in (1, 2):  # 每頁約 10 份（一個月一份），兩頁涵蓋一年多
        page = get(TIP_LIST, params={"category_id": 3, "page": page_no}).text
        for block in re.findall(r'<table class="d-lg-none[^>]*>(.*?)</table>', page, re.S):
            cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", block, re.S)]
            link = re.search(r'href="([^"]*TechnicalNotices/(\d+)/tw)"', block)
            if link and cells and "日程表" in "".join(cells):
                files.append((link.group(2), link.group(1)))
    rows = []
    for i, (fid, url) in enumerate(files[:16]):
        if fid not in cache or i < 3:
            got = []
            pdf = pdfplumber.open(io.BytesIO(get(url).content))
            for pg in pdf.pages:
                for table in pg.extract_tables():
                    for r in table:
                        cells = [c for c in r if c]
                        dates = [c for c in cells if re.fullmatch(r"\d{4}/\d{1,2}/\d{1,2}", c.strip())]
                        if len(dates) >= 2 and "指數" in cells[0]:
                            got.append({"index": re.sub(r"\s+", " ", cells[0].replace("\n", "")).strip(),
                                        "provider": "臺灣指數公司",
                                        "announce": _iso_slash(dates[0]), "effective": _iso_slash(dates[-1])})
            cache[fid] = got
            time.sleep(1)
        rows += [dict(r) for r in cache[fid]]
    return rows


def _iso_slash(s: str) -> str:
    y, m, d = (int(x) for x in s.strip().split("/"))
    return date(y, m, d).isoformat()


# ── 臺灣指數公司定審結果（納入／刪除名單）─────────────────────
def parse_section(text: str, label: str) -> list[list[str]]:
    """「成分股納入（N）:」之後的名單。兩種排法：
    每行「名稱 代號」，或「代號 名稱、代號 名稱…」連續換行（換行可能切在代號或名稱中間）。"""
    m = re.search(label + r"\s*[（(](\d+)[)）]\s*[:：]?(.*?)(?=成分股(?:納入|刪除)|\*\s*註|如欲取得|$)", text, re.S)
    if not m or m.group(1) == "0":
        return []
    body, n = m.group(2).strip(), int(m.group(1))
    out = []
    items = body.replace("\n", "").split("、") if "、" in body else body.splitlines()
    for item in items:
        item = item.strip()
        mm = re.match(r"(\d{4,6}[A-Z]?)\s*(.+)", item) or re.match(r"(.+?)\s*(\d{4,6}[A-Z]?)$", item)
        if mm:
            code, name = (mm.group(1), mm.group(2)) if mm.group(1)[0].isdigit() else (mm.group(2), mm.group(1))
            out.append([code, name.strip()])
    if len(out) != n:
        print(f"  ⚠ {label} 應有 {n} 檔，解析出 {len(out)} 檔：{body[:80]!r}")
    return out



def tip_results(cache: dict) -> dict:
    """{source_id: {"index", "date", "add": [[code, name]], "del": [...]}}；解析過的 PDF 不重抓。"""
    import pdfplumber

    for page_no in range(1, 16):
        page = get(TIP_LIST, params={"category_id": 1, "page": page_no}).text
        for block in re.findall(r'<table class="d-lg-none[^>]*>(.*?)</table>', page, re.S):
            link = re.search(r'href="([^"]*TechnicalNotices/(\d+)/tw)"', block)
            if not link or link.group(2) in cache:
                continue
            pdf = pdfplumber.open(io.BytesIO(get(link.group(1)).content))
            text = "\n".join(pg.extract_text() or "" for pg in pdf.pages)
            title = re.search(r"「(.+?)」", text.replace("\n", ""))
            day = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", text)
            if not title or not day:
                continue

            eff = re.search(r"亦即\s*自\s*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text.replace("\n", ""))
            cache[link.group(2)] = {
                "v": 4, "index": title.group(1), "date": f"{day.group(1)}-{int(day.group(2)):02d}-{int(day.group(3)):02d}",
                "effective": f"{eff.group(1)}-{int(eff.group(2)):02d}-{int(eff.group(3)):02d}" if eff else None,
                "add": parse_section(text, "成分股納入"), "del": parse_section(text, "成分股刪除"),
            }
            time.sleep(0.5)
    return cache


# ── MSCI ────────────────────────────────────────────────────
def msci_rows() -> list[dict]:
    text = get("https://app2.msci.com/eqb/pressreleases/archive/ir_dates.csv").text
    out = []
    for m in re.finditer(r"\|(\d{2})-(\d{2})-(\d{4})\|(\d{2})-(\d{2})-(\d{4})", text):
        out.append({"index": "MSCI 季度指數審核", "provider": "MSCI",
                    "announce": f"{m.group(3)}-{m.group(1)}-{m.group(2)}", "effective": f"{m.group(6)}-{m.group(4)}-{m.group(5)}"})
    return out


def etf_indexes() -> dict[str, str]:
    r = get("https://openapi.twse.com.tw/v1/opendata/t187ap47_L")
    out = {}
    for x in r.json():
        idx = str(x.get("標的指數/追蹤指數名稱", "")).strip()
        if idx and idx != "不適用":
            out[str(x.get("基金代號", "")).strip()] = idx
    return out


def main():
    prev = {}
    try:
        prev = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    rows = []
    sched_cache = prev.get("scheduleFiles", {})
    try:
        rows += tip_rows(sched_cache)
    except Exception as e:  # noqa: BLE001
        print(f"臺灣指數公司日程表失敗：{e}")
        rows += [r for r in prev.get("rows", []) if r["provider"] == "臺灣指數公司"]
    try:
        new = msci_rows()
        # MSCI 的 ir_dates.csv 只列「未來八次」：公告後那一季就消失，但生效（換股）還沒到 → 沿用上次的
        have = {r["effective"] for r in new}
        new += [r for r in prev.get("rows", []) if r["provider"] == "MSCI" and r["effective"] not in have
                and r["effective"] >= (datetime.now(TPE).date() - timedelta(days=KEEP_PAST_DAYS)).isoformat()]
        rows += new
    except Exception as e:  # noqa: BLE001
        print(f"MSCI 審核日期失敗：{e}")
        rows += [r for r in prev.get("rows", []) if r["provider"] == "MSCI"]
    try:
        etfs = etf_indexes()
    except Exception as e:  # noqa: BLE001
        print(f"ETF 標的指數失敗：{e}")
        etfs = prev.get("etfIndex", {})

    results = {k: v for k, v in prev.get("results", {}).items() if v.get("v") == 4}
    try:
        results = tip_results(results)
    except Exception as e:  # noqa: BLE001
        print(f"臺灣指數公司定審結果失敗：{e}")
    cutoff_res = (datetime.now(TPE).date() - timedelta(days=KEEP_PAST_DAYS + 30)).isoformat()
    results = {k: v for k, v in results.items() if v["date"] >= cutoff_res}
    res_by = {(norm(v["index"]), v["date"]): v for v in results.values()}
    # 日程表沒列到、但有公布結果的指數（例如臨時異動）也列進來
    known = {(norm(r["index"]), r["announce"]) for r in rows}
    for (key, d), v in res_by.items():
        if (key, d) not in known:
            rows.append({"index": v["index"], "provider": "臺灣指數公司", "announce": d, "effective": v.get("effective") or d})

    by_index: dict[str, list[str]] = {}
    for code, idx in etfs.items():
        by_index.setdefault(norm(ALIAS.get(code) or idx), []).append(code)
    msci_etfs = sorted(c for c, idx in etfs.items() if "MSCI" in idx.upper() and ("台灣" in idx or "臺灣" in idx))
    cutoff = (datetime.now(TPE).date() - timedelta(days=KEEP_PAST_DAYS)).isoformat()
    uniq = {}
    for r in rows:
        if r["effective"] < cutoff:
            continue
        r["etfs"] = msci_etfs if r["provider"] == "MSCI" else sorted(by_index.get(norm(r["index"]), []))
        res = res_by.get((norm(r["index"]), r["announce"]))
        if res:
            r["add"], r["del"] = res["add"], res["del"]
        uniq[(r["index"], r["announce"])] = r
    out_rows = sorted(uniq.values(), key=lambda r: (r["announce"], -len(r["etfs"]), r["index"]))
    if not out_rows:
        print("指數審核日程：沒有資料，保留上次結果")
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "rows": out_rows,
                               "etfIndex": etfs, "results": results,
                               "scheduleFiles": sched_cache}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"指數審核日程：{len(out_rows)} 筆，其中 {sum(1 for r in out_rows if r['etfs'])} 筆有 ETF 追蹤")
    return 0


if __name__ == "__main__":
    sys.exit(main())
