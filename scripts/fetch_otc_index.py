#!/usr/bin/env python3
"""
研究用：櫃買指數日線（櫃買中心官網月查詢，2011 起）→ data/research/otc_index.json：[[日期, 開, 高, 低, 收], ...]
已有的月份不重抓（最近 2 個月每次都重抓）；用法：python scripts/fetch_otc_index.py
"""
from __future__ import annotations

import json
import os
import time
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "otc_index.json"
URL = "https://www.tpex.org.tw/www/zh-tw/indexInfo/inx"


def month(y: int, m: int) -> list:
    for i in range(3):
        try:
            r = requests.get(URL, params={"date": f"{y}/{m:02d}/01", "id": "", "response": "json"}, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            tb = (r.json().get("tables") or [{}])[0]
            out = []
            for row in tb.get("data") or []:
                d = row[0].replace("/", "-")
                o, h, lo, c = (float(str(x).replace(",", "")) for x in row[1:5])
                out.append([d, o, h, lo, c])
            return out
        except (requests.RequestException, ValueError, KeyError, IndexError):
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{y}/{m} 抓取失敗")


def main():
    have = {}
    if OUT.exists():
        for r in json.loads(OUT.read_text(encoding="utf-8")):
            have[r[0]] = r
    today = date.today()
    months = [(y, m) for y in range(2011, today.year + 1) for m in range(1, 13) if (y, m) <= (today.year, today.month)]
    got_months = {r[0][:7] for r in have.values()}
    for y, m in months:
        key = f"{y}-{m:02d}"
        if key in got_months and (y, m) < months[-2]:
            continue
        for r in month(y, m):
            have[r[0]] = r
        time.sleep(0.4)
    rows = [have[d] for d in sorted(have)]
    OUT.write_text(json.dumps(rows, separators=(",", ":")), encoding="utf-8")
    print(f"櫃買指數 {len(rows)} 天：{rows[0][0]}～{rows[-1][0]}")


if __name__ == "__main__":
    main()
