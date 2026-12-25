#!/usr/bin/env python3
"""
上線策略「族群最弱勢（gWeak）」「族群點火（theme）」用清理過的族群重測（2026-12-14 使用者同意重測）
（歷史比較：2026-12-25 起上線改用 main_groups，本程式替換 tg.groups 已不影響 sig_gweak／theme_trades）
族群：theme_groups.groups(filter_only=True)＝族群與名稱照舊，只排除 MoneyDJ 主要產業與官方產業別都不符的成員
（例：景碩不再算「隱形眼鏡」族群；249 個族群共排除 197 個成員）
規則、參數、成本、樣本內切點全部照 research_live_sop.py 的現行設定；報告存成 live_gweak_clean／live_theme_clean，
和現行報告 live_gweak／live_theme 比較 → data/research/round7/groups_clean.json
用法：python scripts/research_groups_clean.py [gWeak theme]
"""
from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import theme_groups as tg  # noqa: E402

_orig = tg.groups


def _filtered(data_dir=None, clean=False, filter_only=False):
    return _orig(data_dir, filter_only=True)


tg.groups = _filtered          # sig_gweak／theme_trades 都在函式裡才取 tg.groups → 這樣替換有效

import research_live_sop as L  # noqa: E402
from bt import report, run_pipeline  # noqa: E402

KEYS = ("sharpe", "cagr", "perYearPct", "mdd", "mddDays")


def _short(steps: dict) -> dict:
    f = steps.get("full") or {}
    t = f.get("trades") or {}
    return {**{k: f.get(k) for k in KEYS}, "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
            "isSharpe": (steps.get("is") or {}).get("sharpe"), "oosSharpe": (steps.get("oos") or {}).get("sharpe")}


def main():
    want = [a for a in sys.argv[1:] if a in ("gWeak", "theme")] or ["gWeak", "theme"]
    rd = report.DATA / "research" / "reports"
    res = {}
    for name in want:
        spec, run, _ = L.JOBS[name]
        spec = dataclasses.replace(spec, id=spec.id + "_clean", name=spec.name + "（族群排除本業不符成員）",
                                   live="已停用（族群清理版對照，2026-12-26）", script="scripts/research_groups_clean.py")
        spec.idea, spec.economics = L.IDEA[name]
        print(f"===== {name}", flush=True)
        out = run_pipeline(spec, run, n_random=5, walk_forward=bool(spec.grid), train_years=3 if spec.start >= "2014" else 5)
        g = out["gate"]
        bad = [c["name"] for c in g["checks"] if c["ok"] is False]
        old = {}
        try:
            old = json.loads((rd / f"{spec.id[:-6]}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        res[name] = {"clean": _short(out["steps"]), "cleanVerdict": g["verdict"],
                     "current": _short(old.get("steps") or {}) if old else None,
                     "currentVerdict": (old.get("gate") or {}).get("verdict") if old else None}
        md = report.build(
            out,
            conclusion=f"制式流程判定「{g['verdict']}」" + (f"，沒過：{'、'.join(bad)}" if bad else "，門檻全部通過")
            + "。和現行版（live_" + spec.id[5:-6] + "）只差族群成員：排除 MoneyDJ 主要產業與官方產業別都不符的股票（theme_groups filter_only）。",
            optimizations=[(f"參數 {k}", "見第 5 節參數表") for k in spec.grid],
            application="還沒上線；要不要換成清理後的族群由使用者決定（換的話：營運改 build_group_weak／build_theme_ignite 用 filter_only=True）。",
            cases=None, data_check=L.data_check(name), survivorship=L.BIAS.get(name, L.SV))
        print(report.save(out, md), g["verdict"], flush=True)
        print(json.dumps(res[name], ensure_ascii=False, default=float), flush=True)
    p = report.DATA / "research" / "round7" / "groups_clean.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    prev = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    prev.update(res)
    p.write_text(json.dumps(prev, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("→", p)


if __name__ == "__main__":
    main()
