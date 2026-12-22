"""一次性探測（2026-12-22）：期貨（CL=F 等）、美元指數在台灣早上為什麼最後一筆停在前一個交易日"""
import time
from datetime import datetime, timezone
import requests

H = {"User-Agent": "Mozilla/5.0"}
for sym in ("CL=F", "GC=F", "DX-Y.NYB", "^VIX"):
    d = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym)}",
                     params={"range": "10d", "interval": "1d"}, headers=H, timeout=30).json()
    r = d["chart"]["result"][0]
    m = r["meta"]
    tz = m.get("gmtoffset")
    print(sym, "now", int(time.time()), "tz", tz, "period", m.get("currentTradingPeriod", {}).get("regular"), "rmt", m.get("regularMarketTime"))
    for t, c in list(zip(r["timestamp"], r["indicators"]["quote"][0]["close"]))[-4:]:
        print("   ", t, datetime.fromtimestamp(t + tz, timezone.utc).isoformat(), c)
