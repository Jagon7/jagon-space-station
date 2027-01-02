#!/usr/bin/env python3
"""
恐慌開盤加昨收 −9% 停損後，每個因子分數的平均每筆 → 更新 data/research/strat_score_levels.json 的 panic（推播、網頁的「預期每筆」用）
分數規則同 strat_score.py（前一晚 VIX、昨收、昨天收盤位置）；交易用推播版（前 200 大、一天 5 檔、含 09:15 規則）
之後要再跑 research_strat_ev.py。用法：python scripts/research_panic_stop_ev.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_panic_stop as S  # noqa: E402
import strat_score as SS  # noqa: E402

LV = S.N.P.DATA / "research" / "strat_score_levels.json"


def main():
    S.load_bars()
    S.SLIP = .003
    vix = {r[0]: r[4] for r in json.loads((S.N.P.DATA / "research" / "yahoo" / "_VIX.json").read_text(encoding="utf-8"))["d"] if r[4]}
    vd = sorted(vix)
    rules = {r[0]: r[1:3] for r in SS.STRATS["panic"]["rules"]}
    hit = lambda v, c: c is not None and (v >= c[1] if c[0] == "ge" else v <= c[1])  # noqa: E731

    def score(x):
        t, j = S.DI[x["d"]], S.CODES.index(x["c"])
        i = int(np.searchsorted(vd, x["d"])) - 1          # 台股當天日期以前最後一個美股收盤
        h, lo, c = S.H[t - 1, j], S.L[t - 1, j], S.C[t - 1, j]
        f = {"vix": vix[vd[i]], "px": c, "clpos": (c - lo) / (h - lo) if h > lo else .5}
        return sum(1 if hit(v, rules[k][0]) else -1 if hit(v, rules[k][1]) else 0 for k, v in f.items())

    def pack(xs):
        v = np.array([x["ret"] for x in xs]) * 100
        a, b = [x["ret"] * 100 for x in xs if x["d"] <= S.IS_END], [x["ret"] * 100 for x in xs if x["d"] > S.IS_END]
        r = lambda q: round(float(np.mean(q)), 3) if len(q) else None  # noqa: E731
        return {"n": len(xs), "avg": r(v), "win": round(float((v > 0).mean() * 100), 1), "is_avg": r(a), "oos_avg": r(b), "n_is": len(a), "n_oos": len(b)}
    doc = json.loads(LV.read_text(encoding="utf-8"))
    for lab, kw in (("不停損", {}), ("昨收 −9% 停損", {"stop": ("ref", .09)})):
        xs = S.run("推播版", use09=True, **kw)
        by: dict = {}
        for x in xs:
            by.setdefault(score(x), []).append(x)
        new = {"all": pack(xs), "top": pack([x for k, v in by.items() if k >= 1 for x in v]), "levels": {str(k): pack(by[k]) for k in sorted(by)}}
        print(lab, json.dumps(new, ensure_ascii=False))
    doc["panic"] = {**doc["panic"], **new}
    LV.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
