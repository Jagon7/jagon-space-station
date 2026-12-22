#!/usr/bin/env python3
"""
美股異常大額選擇權（台股相關美股）：每個合約當日累計成交
來源（2026-12-22 使用者同意）：主要 Yahoo 選擇權鏈（query2 v7/finance/options，cookie＋crumb）；備援 Nasdaq 選擇權報價
  （api.nasdaq.com 12-18 起對 Actions 不回應）。每天 08:00 後那次順便抓 Nasdaq 幾檔跟 Yahoo 比對 → data/intel/options_compare.json

每天美股收盤後（台灣清晨）抓一次，每個合約算：
  成交金額（權利金）≈ 成交量 × 最後成交價 × 100；成交量 ÷ 未平倉（未平倉是前一天的，> 1 代表多半是新建倉）
  主動方向（粗估）：最後價靠近賣價＝偏買方追價、靠近買價＝偏賣方；到期天數、價內外
異常（任一；一週內到期的不算，0DTE 多半是短線投機）：
  新建倉大單：成交金額 ≥ 1,000 萬美元且成交量 ≥ 2 倍未平倉
  超大額：成交金額 ≥ 3,000 萬美元且成交量 ≥ 未平倉（以新建倉為主，不是換倉）
  長天期（≥ 1 年）：成交金額 ≥ 500 萬美元且成交量 ≥ 未平倉
  個股整體：買權（或賣權）總成交金額 ≥ 近 20 天平均 2 倍且 ≥ 5,000 萬美元
限制：免費資料只有每個合約的當日合計，沒有逐筆成交時間、掃單／大宗、買賣方（付費的 OPRA 逐筆資料才有）
輸出 data/intel/options_flow.json（最新一天，每檔標 src）、data/intel/options_hist.json（各股每天買權／賣權總成交金額，給基準用）
用法：python scripts/fetch_options_flow.py [代號 ...]
"""
from __future__ import annotations

import json
import os
import re
import statistics as st
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "intel" / "options_flow.json"
HIST = DATA / "intel" / "options_hist.json"
CMP = DATA / "intel" / "options_compare.json"
CMP_SYMS = ["NVDA", "MU", "TSM"]   # 每天比對的檔數（少量，nasdaq 不回應時最多多花約 1 分鐘）
ET = None
try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # noqa: BLE001
    ET = timezone(timedelta(hours=-5))
TPE = timezone(timedelta(hours=8))
TICKERS = ["NVDA", "TSM", "AMD", "AVGO", "MU", "AAPL", "TSLA", "SMCI", "DELL", "ASML", "MSFT", "GOOGL", "META", "AMZN", "INTC", "QCOM", "ARM", "MRVL"]
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36",
     "Accept": "application/json"}
NEW_MIN, BIG_MIN, LEAP_MIN, TOTAL_MIN = 10e6, 30e6, 5e6, 50e6
MONTHS = {m: i for i, m in enumerate(["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}


def num(x) -> float:
    try:
        return float(str(x).replace(",", "").replace("$", ""))
    except ValueError:
        return 0.0


YS = requests.Session()
YS.headers.update({"User-Agent": H["User-Agent"]})
_CRUMB = {"v": None}


def _crumb() -> str | None:
    if _CRUMB["v"] is None:
        try:
            YS.get("https://fc.yahoo.com", timeout=20)
            c = YS.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=20).text.strip()
            _CRUMB["v"] = c if c and "<" not in c and len(c) < 40 else ""
        except requests.RequestException:
            _CRUMB["v"] = ""
    return _CRUMB["v"] or None


def yahoo_chain(sym: str) -> dict | None:
    """Yahoo 選擇權鏈 → 轉成跟 Nasdaq 一樣的格式（lastTrade 字串＋table.rows，到期日分組），parse() 共用"""
    crumb = _crumb()
    if not crumb:
        return None
    url = f"https://query2.finance.yahoo.com/v7/finance/options/{sym}"

    def get(params):
        for i in range(2):
            try:
                r = YS.get(url, params={"crumb": crumb, **params}, timeout=(10, 30))
                if r.status_code == 200:
                    return r.json()["optionChain"]["result"][0]
            except (requests.RequestException, ValueError, KeyError, IndexError):
                pass
            time.sleep(2 * (i + 1))
        return None

    res = get({})
    if not res:
        return None
    q = res.get("quote") or {}
    spot, ts = q.get("regularMarketPrice"), q.get("regularMarketTime")
    if not spot or not ts:
        return None
    t = datetime.fromtimestamp(ts, ET)
    last_trade = f"LAST TRADE: ${spot} (AS OF {t.strftime('%b').upper()} {t.day}, {t.year} {t.strftime('%I:%M %p').lstrip('0')} ET)"
    rows = []
    for i, e in enumerate(res.get("expirationDates") or []):
        r = res if i == 0 else get({"date": e})
        if not r or not r.get("options"):
            continue
        o = r["options"][0]
        by_k: dict[float, dict] = {}
        for cp, pre in (("calls", "c_"), ("puts", "p_")):
            for x in o.get(cp) or []:
                row = by_k.setdefault(x["strike"], {"strike": str(x["strike"])})
                row.update({pre + "Volume": str(x.get("volume") or 0), pre + "Openinterest": str(x.get("openInterest") or 0),
                            pre + "Last": str(x.get("lastPrice") or 0), pre + "Bid": str(x.get("bid") or 0), pre + "Ask": str(x.get("ask") or 0)})
        rows.append({"expirygroup": datetime.fromtimestamp(e, timezone.utc).strftime("%B %d, %Y")})
        rows += [by_k[k] for k in sorted(by_k)]
        time.sleep(0.3)
    return {"lastTrade": last_trade, "table": {"rows": rows}} if rows else None


def chain(sym: str, tries: int = 3) -> dict | None:
    for i in range(tries):
        try:
            r = requests.get(f"https://api.nasdaq.com/api/quote/{sym}/option-chain", headers=H, timeout=(10, 20),
                             params={"assetclass": "stocks", "limit": "6000", "fromdate": "all", "todate": "undefined", "excode": "oprac",
                                     "callput": "callput", "money": "all", "type": "all"})
            j = r.json()
            if j.get("data") and j["data"].get("table"):
                return j["data"]
        except (requests.RequestException, ValueError):
            pass
        time.sleep(5 * (i + 1))
    return None


def parse(sym: str, d: dict) -> dict:
    lt = d.get("lastTrade") or ""
    m = re.search(r"\$([\d.,]+).*AS OF ([A-Z]{3}) (\d+), (\d{4}) (\d+):(\d+) ([AP]M)", lt)
    spot = num(m.group(1)) if m else None
    asof, final = None, False
    if m:
        hh = int(m.group(5)) % 12 + (12 if m.group(7) == "PM" else 0)
        asof = date(int(m.group(4)), MONTHS[m.group(2)], int(m.group(3))).isoformat()
        final = hh * 60 + int(m.group(6)) >= 16 * 60  # 美東 16:00 收盤後的資料才是全天
    exp, rows = None, []
    for x in d["table"]["rows"]:
        if x.get("expirygroup"):
            try:
                exp = datetime.strptime(x["expirygroup"], "%B %d, %Y").date().isoformat()
            except ValueError:
                exp = None
            continue
        if not exp:
            continue
        k = num(x.get("strike"))
        for cp, pre in (("C", "c_"), ("P", "p_")):
            v, oi, last = num(x.get(pre + "Volume")), num(x.get(pre + "Openinterest")), num(x.get(pre + "Last"))
            if not v or not last:
                continue
            bid, ask = num(x.get(pre + "Bid")), num(x.get(pre + "Ask"))
            side = None
            if ask > bid > 0:
                pos = (last - bid) / (ask - bid)
                side = "買方" if pos >= 0.75 else "賣方" if pos <= 0.25 else "中間"
            prem = v * last * 100
            dte = (date.fromisoformat(exp) - date.fromisoformat(asof)).days if asof else None
            rows.append({"cp": cp, "exp": exp, "k": k, "vol": int(v), "oi": int(oi), "last": last, "bid": bid, "ask": ask, "prem": round(prem),
                         "voi": round(v / oi, 2) if oi else None, "side": side, "dte": dte,
                         "otm": round((k / spot - 1) * 100 * (1 if cp == "C" else -1), 1) if spot else None})
    callp = sum(r["prem"] for r in rows if r["cp"] == "C")
    putp = sum(r["prem"] for r in rows if r["cp"] == "P")
    flags = []
    for r in rows:
        if (r["dte"] or 0) < 7:
            continue  # 一週內到期（含當天到期的 0DTE）多半是短線投機，不算
        why = []
        if r["prem"] >= NEW_MIN and r["vol"] >= 2 * max(1, r["oi"]):
            why.append("新建倉大單")
        if r["prem"] >= BIG_MIN and r["vol"] >= max(1, r["oi"]):
            why.append("超大額")
        if (r["dte"] or 0) >= 365 and r["prem"] >= LEAP_MIN and r["vol"] >= max(1, r["oi"]):
            why.append("長天期")
        if why:
            flags.append({**r, "why": why})
    top = sorted(rows, key=lambda r: -r["prem"])[:25]
    return {"sym": sym, "spot": spot, "asof": asof, "final": final, "lastTrade": lt, "callPrem": round(callp), "putPrem": round(putp),
            "callVol": sum(r["vol"] for r in rows if r["cp"] == "C"), "putVol": sum(r["vol"] for r in rows if r["cp"] == "P"),
            "top": top, "flags": sorted(flags, key=lambda r: -r["prem"])}


def main():
    syms = [a.upper() for a in sys.argv[1:]] or TICKERS
    try:
        hist = json.loads(HIST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        hist = {}
    out = {}
    nasdaq_down = False
    for s in syms:
        d, src = yahoo_chain(s), "yahoo"
        if not d and not nasdaq_down:   # 備援：Nasdaq（12-18 起對 Actions 不回應：一檔抓不到就整批不再試，不拖慢）
            d, src = chain(s, tries=1), "nasdaq"
            nasdaq_down = not d
        if not d:
            print(f"{s}：Yahoo、Nasdaq 都抓不到")
            continue
        o = parse(s, d)
        o["src"] = src
        # 個股整體異常：買權／賣權總成交金額對近 20 天
        h = [x for x in hist.get(s, []) if x[0] < (o["asof"] or "")][-20:]
        for key, idx, lab in (("callPrem", 1, "買權"), ("putPrem", 2, "賣權")):
            base = st.mean(x[idx] for x in h) if len(h) >= 5 else None
            o[key + "Base"] = round(base) if base else None
            o[key + "X"] = round(o[key] / base, 2) if base else None
            if base and o[key] >= 2 * base and o[key] >= TOTAL_MIN:
                o.setdefault("totalFlags", []).append(f"{lab}總成交 {o[key] / 1e6:,.0f}M 美元，是近 20 天平均的 {o[key] / base:.1f} 倍")
        if o["final"] and o["asof"]:
            hist[s] = [x for x in hist.get(s, []) if x[0] != o["asof"]] + [[o["asof"], o["callPrem"], o["putPrem"]]]
            hist[s] = sorted(hist[s])[-90:]
        out[s] = o
        print(f"{s} {o['asof']}{'' if o['final'] else '（盤中）'}：買權 {o['callPrem'] / 1e6:,.0f}M／賣權 {o['putPrem'] / 1e6:,.0f}M 美元，異常合約 {len(o['flags'])} 筆"
              + (f"；{'；'.join(o['totalFlags'])}" if o.get("totalFlags") else ""))
        time.sleep(1.5)
    if not out:
        return 1
    compare(out)
    asof = max((o["asof"] or "") for o in out.values())
    doc = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": asof, "final": all(o["final"] for o in out.values() if o["asof"] == asof),
           "rules": {"newMin": NEW_MIN, "bigMin": BIG_MIN, "leapMin": LEAP_MIN, "totalMin": TOTAL_MIN}, "tickers": out}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    HIST.write_text(json.dumps(hist, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


def compare(out: dict) -> None:
    """每天一次（台灣 08:00 後那次，不擋 07:30 前的更新）：抓 Nasdaq 幾檔跟 Yahoo 比對買權／賣權成交量與金額，
    結果累積在 options_compare.json；Nasdaq 抓不到也記一筆「無法比對」"""
    now = datetime.now(TPE)
    try:
        log = json.loads(CMP.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        log = []
    today = now.date().isoformat()
    if now.hour < 8 or any(x.get("checked") == today for x in log):
        return
    ent = {"checked": today, "at": now.isoformat(timespec="minutes"), "items": []}
    for s in CMP_SYMS:
        y = out.get(s)
        if not y or y.get("src") != "yahoo":
            continue
        d = chain(s, tries=1)
        if not d:
            ent["status"] = "nasdaq 抓不到，無法比對"
            break
        n = parse(s, d)
        it = {"sym": s, "asofY": y["asof"], "asofN": n["asof"]}
        for k in ("callVol", "putVol", "callPrem", "putPrem"):
            it[k] = [y[k], n[k], round((y[k] / n[k] - 1) * 100, 1) if n[k] else None]
        ent["items"].append(it)
        time.sleep(1.5)
    ent.setdefault("status", "已比對" if ent["items"] else "沒有可比對的檔")
    print(f"Nasdaq 比對：{ent['status']}" + "".join(f"；{i['sym']} 買權量差 {i['callVol'][2]}%、賣權量差 {i['putVol'][2]}%" for i in ent["items"]))
    CMP.write_text(json.dumps((log + [ent])[-120:], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
