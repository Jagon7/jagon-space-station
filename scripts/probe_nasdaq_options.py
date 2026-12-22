"""一次性探測（2026-12-22）：美股選擇權異常（api.nasdaq.com option-chain）12-18 起抓不到的原因"""
import time
import requests

H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
for sym in ("NVDA", "MU"):
    t = time.time()
    try:
        r = requests.get(f"https://api.nasdaq.com/api/quote/{sym}/option-chain", headers=H, timeout=(10, 20), params={"assetclass": "stocks", "limit": 10})
        print(sym, r.status_code, r.headers.get("server"), len(r.content), f"{time.time() - t:.1f}s", r.text[:200].replace("\n", " "))
    except Exception as e:
        print(sym, "ERR", f"{time.time() - t:.1f}s", e)
