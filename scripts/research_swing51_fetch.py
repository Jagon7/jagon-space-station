#!/usr/bin/env python3
"""
波段第二輪（swing51）用的公開歷史資料（只在 GitHub Actions 跑；只讀公開網頁、不用任何密鑰）
  probe             先看每個來源的欄位、最早有哪一年
  sbl <起年> <迄年>  每日借券賣出＋融券（上市 TWT93U 2008 起、上櫃 margin/sbl 2013 起）→ sbl_<年>.json.gz {日期: {代號: [融券賣出, 融券餘額, 借券賣出, 借券賣出餘額]}}（張；2022 起沿用 lu_short/）
  term              停券預告歷史（上市 BFI84U2、上櫃 margin/term，2008 起）→ term.json.gz [[市場, 代號, 最後回補日, 停券迄日, 原因]]
  pb                每月最後交易日的本益比、殖利率、股價淨值比（2008 起）→ pb.json.gz {日期: {代號: [PE, 殖利率, PB]}}
  bs                每季資產負債、現金流量彙總（MOPS t163sb05／t163sb20，2013Q1 起、千元；現金流量是年初累計）→ bs.json.gz {季: {代號: {欄: 值}}}
  bsnew             只更新最新一季（紙上追蹤每晚用）：截止日隔天起 25 天內每次重抓、合併晚交的公司，之後不再抓；失敗保留舊資料
  block <起年> <迄年> 上市單一證券鉅額交易 → block_<年>.json.gz {日期: [[代號, 交易別, 價, 股數]]}（上櫃沒找到歷史）
  rev0              2007～2010 年月營收（只給 2008～2011 保留期用）→ rev0.json.gz {月: {代號: [當月, 去年同月]}}
  yh                海外同業、商品、匯率、債券、ETF 日線（Yahoo）→ yh.json.gz {代號: [[日期, 開, 收, 還原收]]}
每次間隔 2.5～3 秒；抓過的跳過；抓不到記 null、不猜。期交所大額交易人下載被 Cloudflare 擋（403），不繞過
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_fundamentals as FF  # noqa: E402
import fetch_strategy as FS  # noqa: E402
import research_swing50_fetch as F0  # noqa: E402

OUT = FS.DATA_DIR / "research" / "swing51"
TW, TP = F0.TW, F0.TP
UA = {"User-Agent": "Mozilla/5.0"}


def show(tag, j, k=2):
    ts = F0.tables(j)
    print(f"## {tag}：", "沒資料" if not ts else "", flush=True)
    for t in ts[:3]:
        d = t.get("data") or []
        print("  ", len(d), "列", t.get("title"), t.get("fields"), d[:k], flush=True)
    time.sleep(2.5)


def probe():
    for d in ("20050104", "20080702", "20110104", "20130103", "20160104"):
        for p in ("rwd/zh/marginTrading/TWT93U", "rwd/zh/afterTrading/BWIBBU_d", "rwd/zh/block/BFIAUU", "rwd/zh/fund/T86", "rwd/zh/marginTrading/MI_MARGN"):
            show(f"{p} {d}", FS.get_json(TW + p, {"date": d, "selectType": "ALL", "response": "json"}), 1)
    for p, a in (("rwd/zh/marginTrading/BFI84U", {"startDate": "20160301", "endDate": "20160331"}), ("rwd/zh/marginTrading/BFI84U2", {"startDate": "20160301", "endDate": "20160331"}),
                 ("rwd/zh/marginTrading/TWT92U", {"date": "20160401"})):
        show(p, FS.get_json(TW + p, {**a, "response": "json"}))
    for d in ("2008/07/02", "2011/01/04", "2013/01/03", "2016/01/04"):
        for p in ("margin/sbl", "afterTrading/peQryDate", "blockTrade/day", "margin/balance"):
            show(f"{p} {d}", FS.get_json(TP + p, {"date": d, "response": "json"}), 1)
    for p in ("margin/term", "bulletin/term", "margin/stop"):
        show(p, FS.get_json(TP + p, {"startDate": "2016/03/01", "endDate": "2016/03/31", "date": "2016/03/15", "response": "json"}))
    for a in ("ajax_t163sb05", "ajax_t163sb20"):
        for y, q in (("102", "01"), ("108", "03")):
            try:
                page = FF.ajax(a, {"TYPEK": "sii", "year": y, "season": q})
                for t in re.findall(r"<table[^>]*hasBorder.*?</table>", page, re.S)[:6]:
                    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
                    print(a, y, q, len(rows), FF.cells(rows[0], "th"), FF.cells(rows[1]), flush=True)
            except Exception as e:  # noqa: BLE001
                print(a, y, q, repr(e)[:200], flush=True)
            time.sleep(6)
    for q in ({"queryStartDate": "2012/07/02", "queryEndDate": "2012/07/31"}, {"queryStartDate": "2016/01/04", "queryEndDate": "2016/01/29"}):
        r = requests.post("https://www.taifex.com.tw/cht/3/largeTraderFutDown", data=q, headers=UA, timeout=120)
        t = r.content.decode("ms950", "replace").splitlines()
        print("largeTraderFut", r.status_code, len(t), t[:3], [x for x in t if ",CD" in x or "台積電" in x][:3], flush=True)
        time.sleep(3)
    for s in ("SOXX", "MU", "HG=F", "CL=F", "TWD=X", "TLT", "GLD", "00679B.TWO", "00631L.TW", "2330.TW", "6488.TWO", "^VIX"):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{s}", headers=UA, timeout=60, params={"period1": 946684800, "period2": int(time.time()), "interval": "1d"})
            x = r.json()["chart"]["result"][0]["timestamp"]
            print("yahoo", s, len(x), time.strftime("%Y-%m-%d", time.gmtime(x[0])), flush=True)
        except Exception as e:  # noqa: BLE001
            print("yahoo", s, repr(e)[:150], flush=True)


T0 = time.time()


def late(m=280):
    return time.time() - T0 > m * 60


def tdays(a, z):
    d = json.loads((FS.DATA_DIR / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"]
    return [r[0] for r in d if r[4] and a <= r[0] <= z]


def dump(name, x):
    OUT.mkdir(parents=True, exist_ok=True)
    F0.dump(OUT / name, x)


def p93(t):
    f, out = [str(x) for x in t.get("fields") or []], {}
    prev = [i for i, x in enumerate(f) if x.startswith("前日餘額")]
    if len(prev) < 2:
        return out
    a, b = prev
    bal = next(i for i in range(b + 1, len(f)) if f[i].endswith("日餘額"))            # 2008～2012 欄位較少，用欄名找
    for r in t.get("data") or []:
        c = str(r[0]).strip()
        if F0.STOCK.match(c):
            v = [round(F0.num(r[i]) / 1000) for i in (a + 1, a + 4, b + 1, bal)]
            if any(v):
                out[c] = v
    return out


def sbl(y0, y1):
    for y in range(int(y0), int(y1) + 1):
        have = F0.load(OUT / f"sbl_{y}.json.gz", {})
        for d in tdays(f"{y}-01-01", f"{y}-12-31"):
            if have.get(d) or late():
                continue
            x, ok = {}, 1
            j = FS.get_json(TW + "rwd/zh/marginTrading/TWT93U", {"date": d.replace("-", ""), "response": "json"})
            ok &= bool(j)
            for t in F0.tables(j)[:1]:
                x.update(p93(t))
            time.sleep(2.5)
            if y >= 2013:
                j = FS.get_json(TP + "margin/sbl", {"date": d.replace("-", "/"), "response": "json"})
                ok &= bool(j)
                for t in F0.tables(j)[:1]:
                    x.update(p93(t))
                time.sleep(.8)
            have[d] = x if ok and x else None
        dump(f"sbl_{y}.json.gz", dict(sorted(have.items())))
        print(y, len(have), "缺", [d for d, v in have.items() if not v][:20], "例", {d: v.get("2317") for d, v in list(have.items())[:2] if v}, flush=True)


def months(y0):
    from datetime import date
    return [(y, m) for y in range(y0, date.today().year + 1) for m in range(1, 13) if date(y, m, 1) <= date.today()]


def roc(s):
    m = re.match(r"(\d{2,3})\D(\d{1,2})\D(\d{1,2})", str(s).strip())
    return f"{int(m[1]) + 1911}-{int(m[2]):02d}-{int(m[3]):02d}" if m else None


def term():
    import calendar
    rows, miss = set(), []
    for y, m in months(2008):
        e = calendar.monthrange(y, m)[1]
        for mk, j in (("tw", FS.get_json(TW + "rwd/zh/marginTrading/BFI84U2", {"startDate": f"{y}{m:02d}01", "endDate": f"{y}{m:02d}{e}", "response": "json"})),
                      ("tp", FS.get_json(TP + "margin/term", {"startDate": f"{y}/{m:02d}/01", "endDate": f"{y}/{m:02d}/{e}", "response": "json"}))):
            if not j:
                miss.append((mk, y, m))
            for t in F0.tables(j)[:1]:
                for r in t.get("data") or []:
                    if F0.STOCK.match(str(r[0]).strip()) and roc(r[2]):
                        rows.add((mk, str(r[0]).strip(), roc(r[2]), roc(r[3]) or "", str(r[4]).strip()))
        time.sleep(2.5)
        if m == 12:
            print(y, len(rows), flush=True)
    dump("term.json.gz", sorted(rows, key=lambda r: (r[2], r[1])))
    print("缺", miss)


def pb():
    ds = tdays("2008-01-01", "2099")
    have = F0.load(OUT / "pb.json.gz", {})
    for d in [a for a, n in zip(ds, ds[1:]) if a[:7] != n[:7]]:
        if have.get(d):
            continue
        x = {}
        for t in F0.tables(FS.get_json(TW + "rwd/zh/afterTrading/BWIBBU_d", {"date": d.replace("-", ""), "selectType": "ALL", "response": "json"}))[:1]:
            f = [str(q) for q in t.get("fields") or []]
            k = [F0._col(f, q) for q in ("本益比", "殖利率", "股價淨值比")]
            for r in t.get("data") or []:
                if F0.STOCK.match(str(r[0]).strip()):
                    x[str(r[0]).strip()] = [F0.num(r[i]) for i in k]
        time.sleep(2.5)
        for t in F0.tables(FS.get_json(TP + "afterTrading/peQryDate", {"date": d.replace("-", "/"), "response": "json"}))[:1]:
            f = [str(q) for q in t.get("fields") or []]
            k = [F0._col(f, q) for q in ("本益比", "殖利率", "股價淨值比")]
            for r in t.get("data") or []:
                if F0.STOCK.match(str(r[0]).strip()):
                    x[str(r[0]).strip()] = [F0.num(r[i]) for i in k]
        time.sleep(1.5)
        have[d] = x
    dump("pb.json.gz", dict(sorted(have.items())))
    print({d[:7]: len(v) for d, v in have.items() if d[5:7] == "06"}, flush=True)


BS = {"ca": ("流動資產",), "ta": ("資產總計", "資產總額", "資產合計"), "cl": ("流動負債",), "tl": ("負債總計", "負債總額", "負債合計"), "cap": ("股本",), "eq": ("歸屬於母公司業主",), "te": ("權益總計", "權益總額", "權益合計"), "bv": ("每股參考淨值",)}
CF = {"ocf": ("營業活動",), "icf": ("投資活動",), "fcf": ("籌資活動",)}


def bs_quarter(y, q):
    """MOPS 一季的資產負債＋現金流量彙總 {代號: {欄: 值}}；抓不到的部分留白"""
    doc = {}
    for api, want in (("ajax_t163sb05", BS), ("ajax_t163sb20", CF)):
        for mk in ("sii", "otc"):
            try:
                page = FF.ajax(api, {"TYPEK": mk, "year": str(y - 1911), "season": f"{q:02d}"})
            except RuntimeError as e:
                print("✗", y, q, mk, api, e, flush=True)
                continue
            for t in re.findall(r"<table[^>]*hasBorder.*?</table>", page, re.S):
                rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
                h = [x.replace(" ", "") for x in FF.cells(rows[0], "th")] if rows else []
                ic = FF._col(h, "公司代號")
                if ic is None:
                    continue
                idx = {k: next((i for i, x in enumerate(h) if any(x.startswith(w) for w in ws)), None) for k, ws in want.items()}
                for tr in rows[1:]:
                    c = FF.cells(tr)
                    if len(c) >= len(h) and F0.STOCK.match(c[ic]):
                        doc.setdefault(c[ic], {}).update({k: FF.num(c[i]) for k, i in idx.items() if i is not None})
            time.sleep(2)
    return doc


def bs():
    from datetime import date
    have = F0.load(OUT / "bs.json.gz", {})
    for y in range(2013, date.today().year + 1):
        for q in range(1, 5):
            if have.get(f"{y}Q{q}") or date(y + (q == 4), {1: 5, 2: 8, 3: 11, 4: 4}[q], 16) > date.today():
                continue
            doc = bs_quarter(y, q)
            have[f"{y}Q{q}"] = doc or None
            print(y, q, len(doc), doc.get("2317"), flush=True)
    dump("bs.json.gz", have)


def bsnew(today=None):
    from datetime import date, timedelta
    now = date.fromisoformat(today) if today else date.today()
    have = F0.load(OUT / "bs.json.gz", {})
    due = [(date(y + (q == 4), *{1: (5, 15), 2: (8, 14), 3: (11, 14), 4: (3, 31)}[q]), y, q) for y in range(now.year - 1, now.year + 1) for q in range(1, 5)]
    dl, y, q = max(x for x in due if x[0] < now)
    k = f"{y}Q{q}"
    old = have.get(k) or {}
    if len(old) > 1500 and now - dl > timedelta(days=25):
        print(k, "已經有", len(old), "檔，不用抓")
        return
    doc = bs_quarter(y, q)
    new = {c: {**old.get(c, {}), **{a: b for a, b in doc.get(c, {}).items() if b is not None}} for c in {*old, *doc}}
    print(k, "原有", len(old), "檔，這次抓到", len(doc), "檔，合併後", len(new), "檔", flush=True)
    if doc and new != old:
        have[k] = new
        dump("bs.json.gz", have)


def block(y0, y1):
    for y in range(int(y0), int(y1) + 1):
        have = F0.load(OUT / f"block_{y}.json.gz", {})
        for d in tdays(f"{y}-01-01", f"{y}-12-31"):
            if have.get(d) is not None or late():
                continue
            j = FS.get_json(TW + "rwd/zh/block/BFIAUU", {"date": d.replace("-", ""), "selectType": "ALL", "response": "json"})
            if not j:
                have[d] = None
            else:
                x = []
                for t in F0.tables(j)[:1]:
                    f = [str(q) for q in t.get("fields") or []]
                    a, b, c = F0._col(f, "交易別"), F0._col(f, "成交價"), F0._col(f, "成交股數")
                    x += [[str(r[0]).strip(), str(r[a]).strip(), F0.num(r[b]), F0.num(r[c])] for r in t.get("data") or [] if F0.STOCK.match(str(r[0]).strip())]
                have[d] = x
            time.sleep(2.2)
        dump(f"block_{y}.json.gz", dict(sorted(have.items())))
        print(y, len(have), sum(len(v or []) for v in have.values()), "缺", sum(v is None for v in have.values()), flush=True)


def rev0():
    import fetch_revenue_hist as RH
    out = {}
    for y in range(2007, 2011):
        for m in range(1, 13):
            r = RH.month(y, m)[0]
            out[f"{y}-{m:02d}"] = r
            print(y, m, len(r or {}), flush=True)
    dump("rev0.json.gz", out)


YH = ["SOXX", "SMH", "MU", "AAPL", "NVDA", "TSLA", "AMD", "INTC", "QCOM", "AMAT", "TXN", "GLW", "WDC", "MSFT", "AMZN", "DELL", "CSCO", "NKE", "TM", "XLE", "XLI", "XLB", "SLX", "XME", "XBI", "ITB", "IYR", "XLU", "XLP", "XLF", "XRT",
      "HG=F", "CL=F", "NG=F", "GC=F", "BDRY", "AMKBY", "DAC", "MATX", "TWD=X", "JPY=X", "KRW=X", "DX-Y.NYB", "TLT", "IEF", "SHY", "HYG", "LQD", "GLD", "EEM", "SPY", "QQQ", "FXI", "^VIX", "^TNX", "^SOX", "^KS11", "^N225", "000660.KS", "005930.KS",
      "0050.TW", "0056.TW", "00631L.TW", "00632R.TW", "00679B.TWO", "00687B.TWO", "00635U.TW", "00713.TW", "00878.TW", "006208.TW", "0052.TW", "0055.TW", "^TWII"]


def yh():
    out = {}
    for s in YH:
        for k in range(3):
            try:
                r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{s}", headers=UA, timeout=60, params={"period1": 1104537600, "period2": int(time.time()), "interval": "1d", "events": "div,split"})
                x = r.json()["chart"]["result"][0]
                q, off = x["indicators"]["quote"][0], (x.get("meta") or {}).get("gmtoffset") or 0
                adj = (x["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
                out[s] = [[time.strftime("%Y-%m-%d", time.gmtime(t + off)), round(o or c, 4), round(c, 4), round(a, 4)] for t, o, c, a in zip(x["timestamp"], q["open"], q["close"], adj) if c and a]
                print(s, len(out[s]), out[s][0][0], out[s][-1], flush=True)
                break
            except Exception as e:  # noqa: BLE001
                print("✗", s, repr(e)[:120], flush=True)
                time.sleep(5)
        time.sleep(.5)
    dump("yh.json.gz", out)


if __name__ == "__main__":
    {"probe": probe, "sbl": sbl, "term": term, "pb": pb, "bs": bs, "bsnew": bsnew, "block": block, "rev0": rev0, "yh": yh}[sys.argv[1]](*sys.argv[2:])
