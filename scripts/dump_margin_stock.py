#!/usr/bin/env python3
"""
研究用：把 margin-backfill 的每日個股融資原始資料（Actions cache ~/.cache/jss-margin，2021-11 起）整理成一個檔
→ data/research/margin_stock.json.gz {"days": [日期...], "codes": {代號: [[餘額, 買進, 賣出, 現償], ...]}}（張；沒資料記 null）
只留 4 碼普通股；給新策略研究（連跌開低、恐慌開盤）算個股融資減少、融資斷頭的代理變數
用法：python scripts/dump_margin_stock.py [--cache 目錄]（margin-backfill.yml 手動執行、dump=true 時跑）
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=str(Path.home() / ".cache" / "jss-margin"))
    a = ap.parse_args()
    files = sorted(Path(a.cache).glob("20*.json"))
    days, rows = [], []
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        if not doc.get("t"):
            continue
        days.append(f.stem)
        rows.append({**doc.get("t", {}), **doc.get("o", {})})
    codes = sorted({c for r in rows for c in r if len(c) == 4 and c.isdigit() and c[0] != "0"})
    out = {"days": days, "codes": {c: [r.get(c) for r in rows] for c in codes}}
    p = DATA / "research" / "margin_stock.json.gz"
    p.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode()))
    print(f"{len(days)} 天（{days[0] if days else '-'}～{days[-1] if days else '-'}），{len(codes)} 檔，{p.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
