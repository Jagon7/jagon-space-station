#!/usr/bin/env python3
"""
雙動能（Antonacci《雙動能投資》）研究用：資產類別日線（Yahoo，含還原權息收盤）→ data/research/dm_assets.json
  {代號: [[日期, 收盤, 還原收盤], ...]}；^IRX 是 13 週美國國庫券殖利率（%），當無風險利率；TWD=X 是美元兌台幣
用法：python scripts/fetch_dm_assets.py
      python scripts/fetch_dm_assets.py --live   每日更新用：只抓 0050／00646／00679B／^IRX 最近 3 年 → data/research/dm_live.json
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data")) / "research" / "dm_assets.json"
SYMS = ["^SP500TR", "^GSPC", "SPY", "EFA", "ACWX", "VEU", "AGG", "TLT", "IEF", "BIL", "^IRX", "TWD=X",
        "^TWII", "0050.TW", "006208.TW", "00646.TW", "00662.TW", "00679B.TWO", "00687B.TW", "00719B.TW",
        # 附錄 B（絕對動能、平價投組）：信用債、REIT、黃金、高收益債、商品；台灣掛牌對應：黃金 00635U、REIT 00712、投資級公司債 00720B
        "LQD", "VNQ", "GLD", "HYG", "GSG", "VUSTX", "VGSIX", "00635U.TW", "00712.TW", "00720B.TWO"]
LIVE_SYMS = ["0050.TW", "00646.TW", "00679B.TWO", "^IRX"]
UA = {"User-Agent": "Mozilla/5.0"}


def one(sym: str, period1: int = 0):
    for host in ("query1", "query2"):
        try:
            r = requests.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{sym}", headers=UA, timeout=30,
                             params={"period1": period1, "period2": int(time.time()), "interval": "1d", "events": "div,split"})
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]["close"]
            adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q
            return [[datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d") if not sym.endswith((".TW", ".TWO")) and sym != "^TWII"
                     else datetime.fromtimestamp(t + 8 * 3600, timezone.utc).strftime("%Y-%m-%d"), round(c, 4), round(a, 4)]
                    for t, c, a in zip(res["timestamp"], q, adj) if c is not None and a is not None]
        except Exception as e:  # noqa: BLE001
            print(f"✗ {sym} {host}: {e!r}")
            time.sleep(2)
    return None


def main():
    live = "--live" in sys.argv
    out, p1 = {}, int(time.time()) - 3 * 366 * 86400 if live else 0
    for s in LIVE_SYMS if live else SYMS:
        d = one(s, p1)
        if d:
            out[s] = d
            print(f"{s}: {d[0][0]} ~ {d[-1][0]}（{len(d)} 天）")
        time.sleep(0.5)
    dst = OUT.with_name("dm_live.json") if live else OUT
    if live and len(out) < len(LIVE_SYMS):
        print("有代號抓不到，保留舊檔")
        sys.exit(1 if not dst.exists() else 0)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
