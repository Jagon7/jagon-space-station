#!/usr/bin/env python3
"""
族群弱勢優化點 21：龍頭隔天開低（族群轉弱）時加碼（2026-12-26；只測，不改上線規則）
  龍頭＝選這檔時用的那個漲停龍頭（多族群取相關係數最高的）；隔天開盤 ÷ 漲停日收盤，09:00 就知道，09:20 進場前可用、沒有偷看
  先看龍頭開盤分組的每筆損益，再比「龍頭開低就放 2 倍」和現行（每筆 1 單位）；本金都是每天單位數的 p90
  隨機對照：把「2 倍」隨機分給同樣筆數的交易 500 次，看夏普贏過幾成
輸出 data/research/round7/gweak_leader.json。用法（Actions study）：python scripts/research_gweak_leader.py
"""
from __future__ import annotations

import json
import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as S  # noqa: E402
import strat_metrics as M  # noqa: E402

OUT = S.DATA / "research" / "round7" / "gweak_leader.json"
SPLIT = "2020"   # 同 live_gweak 報告：≤ 2019 樣本內
BINS = (("開低 ≥ 1%", -99, -1), ("開低 0～1%", -1, 0), ("平盤～開高 3%", 0, 3), ("開高 3～7%", 3, 7), ("開高 ≥ 7%", 7, 99))
RULES = {"現行（都 1 倍）": lambda g: 1, "龍頭開低放 2 倍": lambda g: 2 if g < 0 else 1,
         "龍頭開低 ≥ 1% 放 2 倍": lambda g: 2 if g <= -1 else 1, "只做龍頭開低": lambda g: 1 if g < 0 else 0,
         "龍頭開低不做": lambda g: 0 if g < 0 else 1}


def stats(rows, w, days):
    """rows：[(日, 代號, 淨報酬 %, 龍頭開盤 %)]；w：每筆單位數"""
    byd, unit, tr = defaultdict(float), defaultdict(float), []
    for (d, c, r, _), k in zip(rows, w):
        if k:
            byd[d] += r * k
            unit[d] += k
            tr.append({"in": d, "out": d, "ret": r / 100, "hold": 0, "code": c})
    cap = sorted(unit.values())[int(len(unit) * 0.9)]
    m = M.from_daily_pnl({d: byd.get(d, 0.0) for d in days}, 100.0 * cap, tr)
    tot = sum(w)
    return {"n": len(tr), "cap": cap, "sharpe": m["sharpe"], "mdd": m["mdd"], "perYearPct": m["perYearPct"],
            "avgPerUnit": sum(r[2] * k for r, k in zip(rows, w)) / tot, "win": m["trades"]["win"]}


def group(xs):
    if len(xs) < 2:
        return {"n": len(xs)}
    byd = defaultdict(list)
    for d, _, r, _ in xs:
        byd[d].append(r)
    dm = [st.mean(v) for v in byd.values()]   # 同一天的交易會一起動 → 標準誤以天為單位
    return {"n": len(xs), "days": len(dm), "avg": st.mean(r[2] for r in xs), "win": sum(r[2] > 0 for r in xs) / len(xs) * 100,
            "dayAvg": st.mean(dm), "daySe": st.stdev(dm) / len(dm) ** 0.5 if len(dm) > 1 else None}


def study(rows):
    rows = sorted(rows)
    days = [d for d in S.all_days() if d >= rows[0][0]]
    seg = {"全期": lambda d: True, "樣本內": lambda d: d < SPLIT, "樣本外": lambda d: d >= SPLIT}
    out = {"groups": {s: {b: group([r for r in rows if f(r[0]) and lo < r[3] <= hi] if hi <= -1 else
                                   [r for r in rows if f(r[0]) and (lo < r[3] < hi if hi == 0 else lo <= r[3] < hi)])
                          for b, lo, hi in BINS} for s, f in seg.items()}}
    out["rules"] = {s: {k: stats([r for r in rows if f(r[0])], [fn(r[3]) for r in rows if f(r[0])], [d for d in days if f(d)])
                        for k, fn in RULES.items()} for s, f in seg.items()}
    rng, w = random.Random(7), [RULES["龍頭開低放 2 倍"](r[3]) for r in rows]
    rnd = []
    for _ in range(500):
        rng.shuffle(w)
        rnd.append(stats(rows, w, days)["sharpe"])
    real = out["rules"]["全期"]["龍頭開低放 2 倍"]["sharpe"]
    out["random2x"] = {"mean": st.mean(rnd), "p95": sorted(rnd)[474], "beat": sum(real > x for x in rnd) / 5}
    return out


def main():
    lead: dict = {}
    sigs = S.sig_gweak(S.params(), lead)
    gap, miss = {}, 0
    for t, c, i, *_ in sigs:
        lc, li = lead[(t, c)]
        L, d1 = S.px()[lc], S.px()[c][i + 1][0]
        g = (L[li + 1][1] / L[li][4] - 1) * 100 if li + 1 < len(L) and L[li + 1][0] == d1 else None
        if g is None or abs(g) > 11:   # 龍頭隔天停牌或壞資料
            miss += 1
            continue
        gap[(d1, c)] = g
    cap: dict = {}
    keep = S._dt_rep
    S._dt_rep = lambda tr, byd, name, days=None: cap.setdefault(name, tr) and {}   # 只要逐筆，數值自己算
    S.daytrade_report(sigs, "open")
    S.daytrade_report_delay(sigs, "0920", S.DELAY["gWeak"])
    S._dt_rep = keep
    res = {"noLeaderGap": miss, "signals": len(sigs)}
    for k, tr in cap.items():
        res[k] = study([(x["in"], x["code"], x["ret"] * 100, gap[(x["in"], x["code"])]) for x in tr if (x["in"], x["code"]) in gap])
        res[k]["trades"] = len(tr)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
