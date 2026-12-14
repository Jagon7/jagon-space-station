"""
台指期夜盤美股段突破（txNight）：每天平均點數（扣成本）、勝率，分 2020-22／2023-24／2025+ 三段，區間 30 與 20 分鐘兩版
→ data/research/tx_night_pts.json（網站 build_tx_daytrade.py 讀；2026-12-15 營運轉交需求）

逐筆來源：research_live_sop.py 的 txNight（同一套八步驗證用的 run），pts＝每天淨點數（已扣 TX 來回成本）
用法：python scripts/research_tx_night_pts.py
"""
from __future__ import annotations

import json
import statistics as st
from datetime import date
from pathlib import Path

import research_live_sop as L

OUT = Path(__file__).resolve().parent.parent / "data" / "research" / "tx_night_pts.json"
SEGS = (("2020-22", "2020", "2022"), ("2023-24", "2023", "2024"), ("2025+", "2025", "9999"), ("全期", "0000", "9999"))


def main():
    spec, run, _ = L.JOBS["txNight"]
    out = {"asOf": date.today().isoformat(), "note": "每天淨點數（已扣成本），一天一筆；orb＝美股開盤後幾分鐘的高低點當區間", "current": spec.params.get("orb"), "orb": {}}
    for orb in (30, 20):
        T = run({**spec.params, "orb": orb}).trades
        seg = {}
        for name, a, b in SEGS:
            x = [t["pts"] for t in T if a <= t["in"][:4] <= b]
            if x:
                seg[name] = {"days": len(x), "avgPts": round(st.mean(x), 1), "medPts": round(st.median(x), 1),
                             "win": round(sum(v > 0 for v in x) / len(x) * 100, 1), "from": min(t["in"] for t in T if a <= t["in"][:4] <= b),
                             "to": max(t["in"] for t in T if a <= t["in"][:4] <= b)}
        out["orb"][str(orb)] = seg
        print(orb, {k: (v["avgPts"], v["win"]) for k, v in seg.items()}, flush=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("→", OUT)


if __name__ == "__main__":
    main()
