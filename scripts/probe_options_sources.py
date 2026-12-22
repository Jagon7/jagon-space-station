"""一次性探測（2026-12-22）：美股選擇權鏈替代來源（nasdaq 12-18 起對 Actions 不回應）。只 GET、印欄位與筆數，不繞過阻擋。"""
import json
import time
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}


def t(label, fn):
    t0 = time.time()
    try:
        print(f"== {label}: {fn()}  ({time.time() - t0:.1f}s)")
    except Exception as e:
        print(f"== {label}: ERR {type(e).__name__} {str(e)[:150]}  ({time.time() - t0:.1f}s)")


def cboe(sym):
    r = requests.get(f"https://cdn.cboe.com/api/global/delayed_quotes/options/{sym}.json", headers=UA, timeout=(10, 30))
    if r.status_code != 200:
        return f"{r.status_code} {r.text[:120]}"
    j = r.json()
    d = j.get("data", {})
    ops = d.get("options", [])
    o = ops[0] if ops else {}
    vol = sum(x.get("volume") or 0 for x in ops)
    oi = sum(x.get("open_interest") or 0 for x in ops)
    return f"200 timestamp={j.get('timestamp')} last_trade_time={d.get('last_trade_time')} 合約 {len(ops)} 檔、總量 {vol:,.0f}、OI {oi:,.0f}；欄位 {sorted(o)[:30]}"


def yahoo(sym):
    r = requests.get(f"https://query2.finance.yahoo.com/v7/finance/options/{sym}", headers=UA, timeout=(10, 30))
    if r.status_code != 200:
        return f"{r.status_code} {r.text[:120]}"
    res = r.json()["optionChain"]["result"][0]
    o = res["options"][0] if res.get("options") else {}
    c = (o.get("calls") or [{}])
    return f"200 到期日 {len(res.get('expirationDates', []))} 個（一次只回一個到期）calls {len(o.get('calls', []))} puts {len(o.get('puts', []))}；欄位 {sorted(c[0])}"


def nasdaq(sym):
    r = requests.get(f"https://api.nasdaq.com/api/quote/{sym}/option-chain", headers={**UA, "Accept": "application/json"},
                     params={"assetclass": "stocks", "limit": "10"}, timeout=(10, 20))
    return f"{r.status_code} {r.text[:100]}"


for sym in ("NVDA", "MU", "TSM"):
    t(f"CBOE {sym}", lambda: cboe(sym))
for sym in ("NVDA",):
    t(f"Yahoo {sym}", lambda: yahoo(sym))
    t(f"nasdaq {sym}", lambda: nasdaq(sym))
