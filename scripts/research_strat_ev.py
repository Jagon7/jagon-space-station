#!/usr/bin/env python3
"""
策略 × 因子分數 → 預期每筆報酬（給推播、網頁做「跨策略」排序用；2026-12-17 使用者要求依潛在可能性排序）

來源：data/research/strat_score_levels.json（第三輪研究，每個策略每個分數的逐筆回測：筆數、扣成本每筆平均、勝率、樣本內外）
做法：
  預期每筆＝分數那組平均 × w ＋ 策略整體平均 × (1 − w)，w＝筆數 ÷（筆數＋200）（筆數少的往整體平均拉，避免少數極端值決定排名）
  每天報酬＝預期每筆 ÷ 持有天數（當沖 1 天；除息 4 天、新高法 11 天）→ 當沖類和波段類各自排序，跨類比較用每天報酬
  沒有的分數（超出回測範圍）用最近的分數組
輸出：data/research/strat_ev.json
  {"asOf", "note", "strategies": {代號: {"name", "kind", "side", "hold", "th", "all": {...}, "ev": {分數: {"n","avg","win","ev","evDay","is","oos"}}}},
   "order": {"daytrade": [依整體預期每筆排序的代號], "swing": [...]}}
用法（推播／網頁）：ev = strat_ev["strategies"][代號]["ev"][str(分數)]["ev"]；同一則推播裡所有候選依 ev 由高到低排
用法：python scripts/research_strat_ev.py
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
SRC = DATA / "research" / "strat_score_levels.json"
OUT = DATA / "research" / "strat_ev.json"
SHRINK = 200

META = {   # 代號: (名稱, 類別, 方向, 持有交易日)
    "g85": ("85g 開高走低", "daytrade", "空", 1),
    "gWeak": ("空族群弱勢", "daytrade", "空", 1),
    "exhaust": ("散戶擁擠＋力竭反轉", "daytrade", "空", 1),
    "luLock": ("漲停隔日黑K", "daytrade", "空", 1),
    "dtFade": ("高當沖比開高走低", "daytrade", "空", 1),
    "panic": ("恐慌開盤搶反彈", "daytrade", "多", 1),
    "mcpre": ("連跌開低搶反彈（掛單版）", "daytrade", "多", 1),
    "bigfade": ("熱門股強勢隔日回吐（研究）", "daytrade", "空", 1),
    "euphoria": ("狂歡開盤放空（研究）", "daytrade", "空", 1),
    "exdiv": ("除權息黑K（空 4 天）", "swing", "空", 4),
    "newHigh": ("新高法（11 天）", "swing", "多", 11),
}


def main():
    src = json.loads(SRC.read_text(encoding="utf-8"))
    out = {"asOf": date.today().isoformat(), "source": "data/research/strat_score_levels.json", "shrink": SHRINK,
           "note": "預期每筆＝分數組平均 × n/(n+200) ＋ 策略平均 × 200/(n+200)；扣成本、% 每筆；evDay＝÷ 持有天數。"
                   "分數因子是用全期資料挑的（不是乾淨的樣本外），實盤要追蹤高低分組的實際差距。",
           "strategies": {}}
    for k, v in src.items():
        name, kind, side, hold = META.get(k, (k, "daytrade", "", 1))
        base = v["all"]["avg"]
        ev = {}
        for s, x in v["levels"].items():
            w = x["n"] / (x["n"] + SHRINK)
            e = x["avg"] * w + base * (1 - w)
            ev[s] = {"n": x["n"], "avg": x["avg"], "win": x["win"], "is": x.get("is_avg"), "oos": x.get("oos_avg"),
                     "ev": round(e, 3), "evDay": round(e / hold, 3)}
        out["strategies"][k] = {"name": name, "kind": kind, "side": side, "hold": hold, "th": v.get("th"),
                                "all": v["all"], "ev": ev, "lo": min(int(s) for s in ev), "hi": max(int(s) for s in ev)}
    for kind in ("daytrade", "swing"):
        out.setdefault("order", {})[kind] = sorted((k for k, s in out["strategies"].items() if s["kind"] == kind),
                                                   key=lambda k: -out["strategies"][k]["all"]["avg"])
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for kind, ks in out["order"].items():
        print(kind)
        for k in ks:
            s = out["strategies"][k]
            print(f"  {s['name']:<16} 整體 {s['all']['avg']:+.2f}%／勝 {s['all']['win']}%  門檻 {s['th']}  " +
                  " ".join(f"{sc}:{x['ev']:+.2f}" for sc, x in sorted(s["ev"].items(), key=lambda z: int(z[0]))))
    print("→", OUT)


def lookup(ev: dict, strat: str, score: int) -> float | None:
    """推播／網頁用：策略在這個分數的預期每筆（超出範圍用最近的分數）"""
    s = (ev.get("strategies") or {}).get(strat)
    if not s:
        return None
    sc = str(max(s["lo"], min(s["hi"], int(score))))
    return (s["ev"].get(sc) or {}).get("ev")


if __name__ == "__main__":
    main()
