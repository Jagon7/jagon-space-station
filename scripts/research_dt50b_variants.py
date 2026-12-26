#!/usr/bin/env python3
"""人氣王收紅（BA24）加條件比較：原版／週轉率 ≥ 10%／市值 < 1,000 億／兩個都加（2026-12-26 使用者問有沒有加入）
日線口徑（開盤空）分樣本內 2014-07～2019、2020 起；09:05 口徑（1 分 K）2020-06 起。兩個條件都是看過 2020 年後資料才想到的，2020 年後的數字不是樣本外證據
門檻附近的值一起列，看是不是剛好挑到。要先跑 research_dt50b_deep.py m1。本機可跑 → second/variants.json"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50b_deep as W  # noqa: E402

COST, TOP = W.COST * 100, W.TOP
tdays = [r[0] for r in json.loads((W.P.ROOT / "data" / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]]


def stat(L, f, a, z):
    """L 每筆 dict、f＝報酬欄 → 摘要（每檔 1/10 本金，沒訊號的日子算 0）"""
    ds = [d for d in tdays if a <= d < z]
    p = dict.fromkeys(ds, 0.0)
    L = [x for x in L if x[f] is not None and x["d"] in p]
    if len(L) < 20:
        return {"n": len(L)}
    for x in L:
        p[x["d"]] += x[f] / TOP
    v, r = np.array(list(p.values())), np.array([x[f] for x in L])
    c = np.cumsum(v)
    by = {}
    for x in L:
        if x["ex"] is not None:
            by.setdefault(x["d"], []).append(x["ex"])
    e = np.array([np.mean(q) for q in by.values()])
    act = {}
    for x in L:
        act.setdefault(x["d"], []).append(x[f])
    m = np.array([np.mean(q) for q in act.values()])
    t = lambda q: float(q.mean() / q.std(ddof=1) * len(q) ** .5)  # noqa: E731
    return {"n": len(L), "perYear": len(L) / len(ds) * 245, "avg": float(r.mean()), "win": float((r > 0).mean() * 100), "t": t(m), "sharpe": float(v.mean() / v.std(ddof=1) * 245 ** .5),
            "mdd": float((c - np.maximum.accumulate(np.maximum(c, 0))).min()), "ann": float(v.mean() * 245), "ex": float(e.mean()), "t_ex": t(e),
            "yearly": {y: round(sum(p[d] for d in ds if d[:4] == y), 1) for y in sorted({d[:4] for d in ds})}}


def main():
    R = W.P.D().rows["BA24"]
    tn, cp = (lambda x: x["週轉率"] if x["週轉率"] is not None else -1), (lambda x: x["市值億"] if x["市值億"] is not None else 9e9)
    F = {"原版": lambda x: True, "週轉率 ≥ 10%": lambda x: tn(x) >= .1, "市值 < 1,000 億": lambda x: cp(x) < 1000, "兩個都加": lambda x: tn(x) >= .1 and cp(x) < 1000,
         "週轉率 ≥ 5%": lambda x: tn(x) >= .05, "週轉率 ≥ 7.5%": lambda x: tn(x) >= .075, "週轉率 ≥ 15%": lambda x: tn(x) >= .15, "市值 < 500 億": lambda x: cp(x) < 500, "市值 < 2,000 億": lambda x: cp(x) < 2000,
         "週轉率 ≥ 10%、市值 ≥ 1,000 億": lambda x: tn(x) >= .1 and cp(x) >= 1000, "週轉率 < 10%、市值 < 1,000 億": lambda x: tn(x) < .1 and cp(x) < 1000}
    out = {}
    for k, f in F.items():
        L = [x for x in R if f(x)]
        out[k] = {"日線 2014-07～2019": stat(L, "o", "2014-07", "2020"), "日線 2020 起": stat(L, "o", "2020", "2026-12-19"), "09:05 2020-06 起": stat(L, "r", "2020-06", "2026-12-19"),
                  "09:05 2023 前": stat(L, "r", "2020-06", "2024"), "09:05 2024 起": stat(L, "r", "2024", "2026-12-19")}
        r2 = [{**x, "r": None if x["r"] is None else x["r"] - .1} for x in L]
        out[k]["09:05 滑價 0.2%"] = stat(r2, "r", "2020-06", "2026-12-19")
        print(k)
        for a, s in out[k].items():
            print("   ", a, {q: (round(v, 2) if isinstance(v, float) else v) for q, v in s.items()})
    (W.OUTD / "variants.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
