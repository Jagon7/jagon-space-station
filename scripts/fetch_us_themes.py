#!/usr/bin/env python3
"""
美股族群熱度的個股日線（Yahoo chart API，開高低收量）→ data/intel/us_themes.json {代號: [[日期, 開, 高, 低, 收, 量], ...]}
主題設定：config/us_themes.json；第一次抓 2 年（回測用），之後每次抓近 1 個月合併；盤中未收盤的最後一根不收
用法：python scripts/fetch_us_themes.py [--range 2y]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "intel" / "us_themes.json"
UA = {"User-Agent": "Mozilla/5.0"}


def fetch(sym: str, rng: str):
    for k in range(3):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym)}",
                             params={"range": rng, "interval": "1d"}, headers=UA, timeout=20)
            if r.status_code == 200:
                res = r.json()["chart"]["result"][0]
                q = res["indicators"]["quote"][0]
                tz = res["meta"].get("gmtoffset", -14400)
                per = (res["meta"].get("currentTradingPeriod") or {}).get("regular") or {}
                rows = []
                for t, o, h, lo, c, v in zip(res["timestamp"], q["open"], q["high"], q["low"], q["close"], q["volume"]):
                    if c and o and h and lo:
                        rows.append([datetime.fromtimestamp(t + tz, timezone.utc).date().isoformat(), round(o, 4), round(h, 4), round(lo, 4), round(c, 4), int(v or 0)])
                if rows and per and per.get("start", 0) <= time.time() < per.get("end", 0):
                    rows = rows[:-1]
                return rows
            if r.status_code == 404:
                return None
        except (requests.RequestException, KeyError, IndexError, TypeError, ValueError):
            pass
        time.sleep(2 * (k + 1))
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--range", default=None)
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config" / "us_themes.json").read_text(encoding="utf-8"))
    syms = sorted({t for th in cfg["themes"] for t in th["tickers"]})
    try:
        doc = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {}
    ok = miss = 0
    for s in syms:
        rng = a.range or ("1mo" if len(doc.get(s) or []) > 300 else "2y")
        rows = fetch(s, rng)
        if rows:
            old = {r[0]: r for r in doc.get(s) or []}
            old.update({r[0]: r for r in rows})
            doc[s] = [old[d] for d in sorted(old)][-520:]
            ok += 1
        else:
            miss += 1
            print(f"  ✗ {s}", file=sys.stderr)
        time.sleep(0.35)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    print(f"美股族群個股：{ok} 檔更新、{miss} 檔失敗（共 {len(syms)}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
