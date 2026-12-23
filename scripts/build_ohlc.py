#!/usr/bin/env python3
"""分點分價頁（/broker-price）用的個股日 K：data/daily/<日>.json 的 q → public/data/ohlc/<代號>.json
格式 [[日期, 開, 高, 低, 收, 量(張)], ...] 最近 DAYS 個交易日；只給網站顯示。"""
from __future__ import annotations

import json
from pathlib import Path

DAYS = 130


def build(data_dir: Path, out: Path, days: int = DAYS):
    files = sorted(p for p in (data_dir / "daily").glob("20*.json"))[-days:]
    rows: dict[str, list] = {}
    for f in files:
        try:
            q = (json.loads(f.read_text(encoding="utf-8")) or {}).get("q") or {}
        except Exception:  # noqa: BLE001
            continue
        d = f.stem
        for code, v in q.items():
            try:
                o, h, lo, c, vol = v[2], v[3], v[4], v[5], v[7]
            except (IndexError, TypeError):
                continue
            if not all(isinstance(x, (int, float)) and x > 0 for x in (o, h, lo, c)):
                continue
            rows.setdefault(code, []).append([d, o, h, lo, c, vol])
    od = out / "ohlc"
    od.mkdir(parents=True, exist_ok=True)
    for code, r in rows.items():
        (od / f"{code}.json").write_text(json.dumps(r, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"個股日 K：{len(rows)} 檔、{len(files)} 天 → public/data/ohlc/")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    build(root / "data", root / "public" / "data")
