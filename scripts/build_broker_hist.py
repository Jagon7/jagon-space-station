#!/usr/bin/env python3
"""分點分價頁（/broker-price）用：重點分點的歷史每日買賣（只給網站顯示）。
來源 data/broker/<日>.json（fetch_broker.py：富邦 MoneyDJ 分點明細，11 個重點分點、每天買超／賣超各前 50 檔）。
輸出 public/data/broker_hist/<代號前 2 碼>.json：
  {"days": [交易日...], "stocks": {代號: {顯示名稱: [[日期, 買張, 賣張, 估], ...]}}}
  只有金額排行、沒有張數時，用當天收盤價把金額（仟元）換成張數，估＝1；沒出現在當天前 50 名的日子不列（不知道）。"""
from __future__ import annotations

import json
from pathlib import Path


def build(data_dir: Path, out: Path):
    files = sorted((data_dir / "broker").glob("20*.json"))
    days, by = [], {}
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        day = d.get("date") or f.stem
        days.append(day)
        q = {}
        try:
            q = (json.loads((data_dir / "daily" / f"{day}.json").read_text(encoding="utf-8")) or {}).get("q") or {}
        except Exception:  # noqa: BLE001
            pass
        for br, rows in (d.get("branches") or {}).items():
            for r in rows:
                code, ba, sa, bl, sl = r[0], r[2], r[3], r[4], r[5]
                est = 0
                if bl is None or sl is None:
                    c = (q.get(code) or [None] * 6)[5]
                    if not c:
                        continue
                    bl = bl if bl is not None else (ba or 0) / c
                    sl = sl if sl is not None else (sa or 0) / c
                    est = 1
                by.setdefault(code, {}).setdefault(br, []).append([day, round(bl, 1), round(sl, 1), est])
    # Cloudflare Pages 一次部署最多 20,000 個檔案：依代號前 2 碼合併成一個檔
    od = out / "broker_hist"
    if od.exists():
        for f in od.glob("*.json"):
            f.unlink()
    od.mkdir(parents=True, exist_ok=True)
    groups: dict[str, dict] = {}
    for code, m in by.items():
        groups.setdefault(code[:2], {})[code] = m
    for g, m in groups.items():
        (od / f"{g}.json").write_text(json.dumps({"days": days, "stocks": m}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    names = sorted({b for m in by.values() for b in m})
    (od / "_index.json").write_text(json.dumps({"days": len(days), "from": days[0] if days else None, "to": days[-1] if days else None, "branches": names},
                                               ensure_ascii=False), encoding="utf-8")
    print(f"重點分點歷史：{len(days)} 天（{days[0] if days else '—'}～{days[-1] if days else '—'}）、{len(by)} 檔 → public/data/broker_hist/")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    build(root / "data", root / "public" / "data")
