#!/usr/bin/env python3
"""
每日全市場個股資料（給 氣氛評估／隔日追蹤／券差偵察 用）：開高低收、成交量值、融資融券、借券賣出。

資料來源（都可以查指定日期，所以能回補）：
  上市：證交所 MI_INDEX（每日收盤行情）、MI_MARGN（融資融券餘額）、TWT93U（信用額度總量管制餘額＝借券賣出）
  上櫃：櫃買中心 dailyQuotes、margin/balance、margin/sbl

每次執行補齊最近 DAYS 個平日中還沒抓過的交易日（休市日記在 skip 清單，不重抓）。
輸出 JSS_DATA_DIR/daily/<YYYY-MM-DD>.json：
  {"date",
   "q": {代號: [名稱, 市場(0 上市/1 上櫃), 開, 高, 低, 收, 漲跌, 成交張數, 成交金額(元)]},
   "m": {代號: [融資餘額, 融資增減, 融券餘額, 融券增減, 資券相抵, 融資買進, 融資賣出, 現金償還, 融資限額]}  單位：張
         （後四個欄位 2026/10/23 起才有，之前的檔案只有前五個）
   "s": {代號: [借券賣出前日餘額, 當日賣出, 當日還券, 當日餘額]},           單位：張
   "ix": [加權指數, 漲跌%], "ad": {"上漲": [家數, 漲停], "下跌": [...], "持平": [...], ...}}（上市股票）
   "off": {"twse": {...}, "tpex": {...}}  交易所公布的官方大盤統計：成交金額、漲跌家數／漲跌停、融資融券餘額（張、金額）
     上市：MI_INDEX（type=MS 大盤統計資訊、漲跌證券數）、MI_MARGN（selectType=MS 信用交易統計）
     上櫃：afterTrading/highlight（上櫃股票當日彙總）、margin/balance 合計列
用法：python scripts/fetch_market_daily.py [--days 130]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

DATA_DIR = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA_DIR / "daily"
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
STOCK_RE = re.compile(r"\d{4}|00\d{2,4}[A-Z]?")  # 股票與 ETF
DAYS = 130
KEEP = 140

S = requests.Session()
S.headers.update({"User-Agent": UA})


def log(msg):
    print(f"[{datetime.now(TPE):%H:%M:%S}] {msg}", flush=True)


def num(v):
    try:
        return float(str(v).replace(",", "").replace("+", "").replace("X", "").strip())
    except (TypeError, ValueError):
        return None


def lots(v):
    x = num(v)
    return int(x) if x is not None else 0


def get_json(url, params):
    for i in range(4):
        try:
            r = S.get(url, params=params, timeout=60)
            if r.status_code == 200 and r.text.strip()[:1] == "{":
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(4 * (i + 1))
    raise RuntimeError(f"抓取失敗 {url} {params}")


def tables(doc) -> list[dict]:
    if doc.get("tables"):
        return doc["tables"]
    if doc.get("fields"):
        return [{"title": doc.get("title"), "fields": doc["fields"], "data": doc.get("data") or []}]
    return []


def pick(doc, *must) -> tuple[list[str], list[list]]:
    """找出欄位包含 must 的表格"""
    for t in tables(doc):
        f = [re.sub(r"\s+", "", str(x)) for x in (t.get("fields") or [])]
        if all(any(m in x for x in f) for m in must):
            return f, t.get("data") or []
    return [], []


def col(fields, *names, start=0):
    for i in range(start, len(fields)):
        if any(fields[i] == n or fields[i].startswith(n) for n in names):
            return i
    return None


# ---------- 上市 ----------

TWSE_EXTRA: dict = {}


def twse_quotes(d: date):
    doc = get_json("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX",
                   {"date": d.strftime("%Y%m%d"), "type": "ALLBUT0999", "response": "json"})
    if doc.get("stat") != "OK":
        return None  # 休市或還沒公布
    TWSE_EXTRA.clear()
    fi, irows = pick(doc, "指數", "收盤指數")
    for r in irows:
        if str(r[0]).strip() == "發行量加權股價指數":
            TWSE_EXTRA["ix"] = [num(r[1]), num(r[4]) if "-" not in str(r[2]) else -abs(num(r[4]) or 0)]
    fa, arows = pick(doc, "類型", "股票")
    ad = {}
    for r in arows:  # 上漲(漲停) "425(14)"
        m = re.match(r"([\d,]+)(?:\(([\d,]+)\))?", str(r[2]).strip())
        if m:
            ad[str(r[0]).strip()[:2]] = [lots(m.group(1)), lots(m.group(2) or 0)]
    if ad:
        TWSE_EXTRA["ad"] = ad
    f, rows = pick(doc, "證券代號", "收盤價")
    ic, iname, io_, ih, il, icl = (col(f, x) for x in ("證券代號", "證券名稱", "開盤價", "最高價", "最低價", "收盤價"))
    isign, ichg, ivol, ival = col(f, "漲跌(+/-)"), col(f, "漲跌價差"), col(f, "成交股數"), col(f, "成交金額")
    out = {}
    for r in rows:
        code = str(r[ic]).strip()
        close = num(r[icl])
        if not STOCK_RE.fullmatch(code) or not close:
            continue
        chg = num(r[ichg]) or 0.0
        if isign is not None and "-" in re.sub(r"<[^>]+>", "", str(r[isign])):
            chg = -abs(chg)
        out[code] = [str(r[iname]).strip(), 0, num(r[io_]), num(r[ih]), num(r[il]), close, round(chg, 2),
                     round((num(r[ivol]) or 0) / 1000), num(r[ival]) or 0]
    return out


def twse_margin(d: date):
    doc = get_json("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN",
                   {"date": d.strftime("%Y%m%d"), "selectType": "ALL", "response": "json"})
    f, rows = pick(doc, "代號", "今日餘額")
    if not rows:
        return {}
    ic = col(f, "代號")
    # 欄位：融資 買進 賣出 現金償還 前日餘額 今日餘額 限額 / 融券 買進 賣出 現券償還 前日餘額 今日餘額 限額 / 資券互抵
    prev = [i for i, x in enumerate(f) if x.startswith("前日餘額")]
    today = [i for i, x in enumerate(f) if x.startswith("今日餘額")]
    ioff = col(f, "資券互抵")
    # 融資的買進／賣出／現金償還／限額是各自第一次出現的欄位（後面融券區塊有同名欄位）
    ib, isell, irep = (col(f, x) for x in ("買進", "賣出", "現金償還"))
    ilim = col(f, "限額", "次一營業日限額")
    out = {}
    for r in rows:
        code = str(r[ic]).strip()
        if not STOCK_RE.fullmatch(code) or len(prev) < 2 or len(today) < 2:
            continue
        mb, mp, sb, sp = lots(r[today[0]]), lots(r[prev[0]]), lots(r[today[1]]), lots(r[prev[1]])
        out[code] = [mb, mb - mp, sb, sb - sp, lots(r[ioff]) if ioff is not None else 0,
                     *(lots(r[i]) if i is not None else None for i in (ib, isell, irep, ilim))]
    return out


def twse_sbl(d: date):
    doc = get_json("https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U",
                   {"date": d.strftime("%Y%m%d"), "response": "json"})
    f, rows = pick(doc, "代號", "當日餘額")
    return parse_sbl(f, rows)


def parse_sbl(f, rows):
    """信用額度總量管制餘額表：前半段是融券、後半段是借券賣出（單位：股）"""
    if not rows:
        return {}
    ic = col(f, "股票代號", "代號")
    prev = [i for i, x in enumerate(f) if x.startswith("前日餘額")]
    if len(prev) < 2:
        return {}
    b = prev[1]  # 借券賣出：前日餘額、當日賣出、當日還券、當日調整、當日餘額
    out = {}
    for r in rows:
        code = str(r[ic]).strip()
        if not STOCK_RE.fullmatch(code):
            continue
        p, sell, ret, bal = (lots(r[b + k]) // 1000 for k in (0, 1, 2, 4))
        if p or sell or ret or bal:
            out[code] = [p, sell, ret, bal]
    return out


# ---------- 上櫃 ----------

def tpex_date(d: date) -> str:
    return d.strftime("%Y/%m/%d")


def tpex_quotes(d: date):
    doc = get_json("https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes", {"date": tpex_date(d), "response": "json"})
    f, rows = pick(doc, "代號", "收盤")
    if not rows or str(doc.get("date", "")) != d.strftime("%Y%m%d"):
        return None
    ic, iname, icl, ichg, io_, ih, il = (col(f, x) for x in ("代號", "名稱", "收盤", "漲跌", "開盤", "最高", "最低"))
    ivol, ival = col(f, "成交股數"), col(f, "成交金額")
    out = {}
    for r in rows:
        code = str(r[ic]).strip()
        close = num(r[icl])
        if not STOCK_RE.fullmatch(code) or not close:
            continue
        out[code] = [str(r[iname]).strip(), 1, num(r[io_]), num(r[ih]), num(r[il]), close, num(r[ichg]) or 0.0,
                     round((num(r[ivol]) or 0) / 1000), num(r[ival]) or 0]
    return out


def tpex_margin(d: date):
    doc = get_json("https://www.tpex.org.tw/www/zh-tw/margin/balance", {"date": tpex_date(d), "response": "json"})
    f, rows = pick(doc, "代號", "資餘額")
    if not rows:
        return {}
    ic, imp, imb, isp, isb, ioff = (col(f, x) for x in ("代號", "前資餘額", "資餘額", "前券餘額", "券餘額", "資券相抵"))
    ib, isell, irep, ilim = (col(f, x) for x in ("資買", "資賣", "現償", "資限額"))
    out = {}
    for r in rows:
        code = str(r[ic]).strip()
        if not STOCK_RE.fullmatch(code):
            continue
        mb, sb = lots(r[imb]), lots(r[isb])
        out[code] = [mb, mb - lots(r[imp]), sb, sb - lots(r[isp]), lots(r[ioff]) if ioff is not None else 0,
                     *(lots(r[i]) if i is not None else None for i in (ib, isell, irep, ilim))]
    return out


def tpex_sbl(d: date):
    doc = get_json("https://www.tpex.org.tw/www/zh-tw/margin/sbl", {"date": tpex_date(d), "response": "json"})
    f, rows = pick(doc, "代號", "當日餘額")
    return parse_sbl(f, rows)


def margin_amt(d: date) -> list:
    """當天融資金額（元）[上市, 上櫃]；抓不到的那一邊是 None"""
    out = [None, None]
    doc = get_json("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN", {"date": d.strftime("%Y%m%d"), "selectType": "MS", "response": "json"})
    for t in tables(doc) if doc.get("stat") == "OK" else []:
        for r in t.get("data") or []:
            if str(r[0]).strip().startswith("融資金額"):
                out[0] = lots(r[5]) * 1000
    time.sleep(1.5)
    doc = get_json("https://www.tpex.org.tw/www/zh-tw/margin/balance", {"date": tpex_date(d), "response": "json"})
    if str(doc.get("date", "")) == d.strftime("%Y%m%d"):
        for r in (doc.get("tables") or [{}])[0].get("summary") or []:
            if str(r[1]).strip().startswith("融資金"):
                out[1] = lots(r[6]) * 1000
    return out


def _cnt(v) -> tuple[int, int]:
    m = re.match(r"([\d,]+)(?:\(([\d,]+)\))?", str(v).strip())
    return (lots(m.group(1)), lots(m.group(2) or 0)) if m else (0, 0)


def official(d: date) -> dict:
    """官方大盤統計；金額單位：元，餘額單位：張。抓不到的那一邊就不放"""
    out = {}
    tw = {}
    doc = get_json("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX", {"date": d.strftime("%Y%m%d"), "type": "MS", "response": "json"})
    if doc.get("stat") == "OK":
        for t in tables(doc):
            title, rows = str(t.get("title") or ""), t.get("data") or []
            if "大盤統計資訊" in title:
                for r in rows:
                    k = str(r[0]).strip()
                    if k.startswith("總計"):
                        tw["value"] = num(r[1])
                    elif k.startswith("證券合計"):
                        tw["stockValue"] = num(r[1])
            elif (t.get("fields") or [None])[0] == "類型":
                for r in rows:
                    k, (n, lim) = str(r[0]).strip()[:2], _cnt(r[2])
                    if k == "上漲":
                        tw["adv"], tw["lu"] = n, lim
                    elif k == "下跌":
                        tw["dec"], tw["ld"] = n, lim
                    elif k == "持平":
                        tw["unch"] = n
    time.sleep(1.5)
    doc = get_json("https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN", {"date": d.strftime("%Y%m%d"), "selectType": "MS", "response": "json"})
    for t in tables(doc) if doc.get("stat") == "OK" else []:
        for r in t.get("data") or []:
            k = str(r[0]).strip()
            if k.startswith("融資(交易單位)"):
                tw["mPrev"], tw["mBal"] = lots(r[4]), lots(r[5])
            elif k.startswith("融券(交易單位)"):
                tw["sPrev"], tw["sBal"] = lots(r[4]), lots(r[5])
            elif k.startswith("融資金額"):
                tw["mAmtPrev"], tw["mAmt"] = lots(r[4]) * 1000, lots(r[5]) * 1000
    if tw.get("value"):
        out["twse"] = tw
    time.sleep(1.5)
    tp = {}
    doc = get_json("https://www.tpex.org.tw/www/zh-tw/afterTrading/highlight", {"date": tpex_date(d), "response": "json"})
    t = (doc.get("tables") or [{}])[0]
    if str(doc.get("date", "")) == d.strftime("%Y%m%d") and t.get("data"):
        f, r = t["fields"], t["data"][0]
        g = lambda name: num(r[f.index(name)]) if name in f else None  # noqa: E731
        tp.update({"value": (g("本日總成交值(佰萬元)") or 0) * 1e6, "adv": int(g("上漲家數") or 0), "lu": int(g("漲停家數") or 0),
                   "dec": int(g("下跌家數") or 0), "ld": int(g("跌停家數") or 0), "unch": int(g("平盤家數") or 0),
                   "ix": g("收市指數"), "ixChg": g("指數漲跌")})
    time.sleep(1.5)
    doc = get_json("https://www.tpex.org.tw/www/zh-tw/margin/balance", {"date": tpex_date(d), "response": "json"})
    t = (doc.get("tables") or [{}])[0]
    if str(doc.get("date", "")) == d.strftime("%Y%m%d"):
        for r in t.get("summary") or []:
            k = str(r[1]).strip()
            if k.startswith("合計"):
                tp["mPrev"], tp["mBal"], tp["sPrev"], tp["sBal"] = lots(r[2]), lots(r[6]), lots(r[10]), lots(r[14])
            elif k.startswith("融資金"):
                tp["mAmtPrev"], tp["mAmt"] = lots(r[2]) * 1000, lots(r[6]) * 1000
    if tp.get("value"):
        out["tpex"] = tp
    return out


def fetch_day(d: date):
    tw = twse_quotes(d)
    time.sleep(1.5)
    tp = tpex_quotes(d)
    if tw is None and tp is None:
        return None
    q = {**(tw or {}), **(tp or {})}
    m, s = {}, {}
    missing = []
    for fn, dst, has in ((twse_margin, m, tw), (tpex_margin, m, tp), (twse_sbl, s, tw), (tpex_sbl, s, tp)):
        time.sleep(1.5)
        try:
            got = fn(d)
            dst.update(got)
            if has and not got:
                missing.append(fn.__name__)
        except RuntimeError as e:
            log(f"  ✗ {d} {fn.__name__}：{e}")
            if has:
                missing.append(fn.__name__)
    time.sleep(1.5)
    try:
        off = official(d)
    except RuntimeError as e:
        log(f"  ✗ {d} 官方統計：{e}")
        off = {}
    return {"date": d.isoformat(), "q": q, "m": m, "s": s, "off": off, **(TWSE_EXTRA if tw else {}),
            "partial": [k for k, v in (("twse", tw), ("tpex", tp)) if v is None] or None,
            # 融資融券／借券某一邊抓不到（2026/12/3 上市融資空白、因為 m 有上櫃就被當成已齊、一直沒補）→ 記下來，下次只補這幾塊
            "missing": missing or None}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=DAYS)
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()
    deadline = time.time() + a.minutes * 60
    OUT.mkdir(parents=True, exist_ok=True)
    skip_path = OUT / "_skip.json"
    skip = set(json.loads(skip_path.read_text()) if skip_path.exists() else [])
    now = datetime.now(TPE)
    d = now.date() if now.hour >= 16 else now.date() - timedelta(days=1)
    days = []
    while len(days) < a.days:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    n = 0
    for d in days:  # 新到舊
        path = OUT / f"{d.isoformat()}.json"
        if d.isoformat() in skip:
            continue
        if path.exists():
            old = json.loads(path.read_text(encoding="utf-8"))
            if not old.get("partial") and old.get("m") and old.get("missing") and time.time() < deadline:
                fns = {"twse_margin": (twse_margin, "m"), "tpex_margin": (tpex_margin, "m"), "twse_sbl": (twse_sbl, "s"), "tpex_sbl": (tpex_sbl, "s")}
                still = []
                for name in old["missing"]:
                    fn, key = fns[name]
                    time.sleep(1.5)
                    try:
                        got = fn(d)
                    except RuntimeError as e:
                        log(f"  ✗ {d} 補 {name}：{e}")
                        got = {}
                    if got:
                        old.setdefault(key, {}).update(got)
                    else:
                        still.append(name)
                old["missing"] = still or None
                path.write_text(json.dumps(old, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                log(f"  {d}：補融資融券／借券，" + (f"還缺 {still}" if still else "已補齊"))
                continue
            if not old.get("partial") and old.get("m"):
                # 個股資料已齊；官方大盤統計沒抓過或不完整（缺一邊或缺融資）就補
                off = old.get("off") or {}
                if (len(off) < 2 or any("mBal" not in v for v in off.values())) and time.time() < deadline:
                    try:
                        new_off = official(d)
                    except RuntimeError as e:
                        log(f"  ✗ {d} 官方統計：{e}")
                        continue
                    if new_off:
                        old["off"] = new_off
                        path.write_text(json.dumps(old, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
                        log(f"  {d}：補官方統計（{'、'.join(new_off)}）")
                continue
        if time.time() > deadline:
            break
        try:
            doc = fetch_day(d)
        except RuntimeError as e:
            log(f"✗ {d}：{e}")
            continue
        if doc is None:
            if (now.date() - d).days > 3:  # 確定是休市日才記下來
                skip.add(d.isoformat())
            log(f"  {d}：沒有行情（休市或尚未公布）")
            continue
        path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        n += 1
        log(f"  {d}：{len(doc['q'])} 檔、融資券 {len(doc['m'])}、借券 {len(doc['s'])}{'（缺 ' + ','.join(doc['partial']) + '）' if doc['partial'] else ''}")
    skip_path.write_text(json.dumps(sorted(skip)), encoding="utf-8")
    files = sorted(p for p in OUT.glob("20*.json"))
    for old in files[:-KEEP]:
        old.unlink()
    log(f"本次新增 {n} 天，共 {len(files[-KEEP:])} 天")
    return 0


if __name__ == "__main__":
    sys.exit(main())
