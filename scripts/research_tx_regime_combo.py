#!/usr/bin/env python3
"""
台指期盤勢判斷：因子「組合」能不能讓試行規則更好？（單一因子見 research_tx_regime_factors.py，36 個都沒通過）

損益、因子、試行規則同 research_tx_regime_factors.py（大台、扣成本；試行＝09:15 pos915 在中間做 2:1、兩側做順勢 09:15 起）
三種組合測法（逐年滾動：門檻、選擇都只用過去年份；樣本外 2022～2026）：
  A 兩因子疊加：兩側日依兩個因子各自中位數切成 2×2＝4 格，過去這格順勢平均 %ATR < 0 就改做 2:1（2:1 也 < 0 就不做）
  B pos915 × 一個因子：pos915 三等分 × 因子中位數 2 組＝6 格，每格挑過去最好的 {順勢, 2:1, 不做}（取代試行規則的固定做法）
  C 全部因子一起：梯度提升樹預測兩側日的順勢與 2:1 %ATR，預測順勢 < 0 就改做 2:1（2:1 預測也 < 0 就不做）
通過：樣本外 5 年至少 4 年比試行規則好，而且總點數、最大回撤都改善
多重檢定：A 有 630 組、B 有 36 組，就算因子全是雜訊也可能有幾組碰巧通過 →
  安慰劑：把每個因子的值隨機打亂到別天（保留分布、拿掉跟損益的關係），同樣測一遍，重複 5 次，看平均有幾組「通過」
  真實通過數沒有明顯多過安慰劑 → 視為運氣
輸出 data/research/tx_regime_combo.json；用法：python scripts/research_tx_regime_combo.py [--cache 路徑.pkl]
"""
from __future__ import annotations

import argparse
import itertools
import json
import pickle
import random
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_regime_factors as F  # noqa: E402
import research_tx_regime_pick as R  # noqa: E402

DATA = R.DATA
FACT = [f for f in F.NEW + F.OLD if f not in ("fNet", "fD1", "retail")]   # 外資部位 2023/12 才有，樣本外太短，不放進組合
YEARS = ["2022", "2023", "2024", "2025", "2026"]


def pct(x, s):
    return 0.0 if s == "FLAT" else x[s] / x["atr"] * 100


def med(xs, f):
    v = sorted(x[f] for x in xs)
    return v[len(v) // 2]


def evaluate(rows, pick):
    """pick: {日期: 策略}（樣本外天）→ 每年、總點數、回撤、跟試行比"""
    oos = [x for x in rows if x["d"] in pick]
    by = lambda fn: {y: sum(fn(x) for x in oos if x["d"][:4] == y) for y in YEARS}  # noqa: E731
    base = by(F.trial)
    got = by(lambda x: 0.0 if pick[x["d"]] == "FLAT" else x[pick[x["d"]]])
    r = {"total": round(sum(got.values())), "better": sum(got[y] > base[y] for y in YEARS),
         "mdd": R.dd([(x["d"], 0.0 if pick[x["d"]] == "FLAT" else x[pick[x["d"]]]) for x in oos])["mdd"],
         "byYear": {y: round(v) for y, v in got.items()}}
    return r


def baseline(rows):
    oos = [x for x in rows if x["d"][:4] in YEARS]
    return {"total": round(sum(F.trial(x) for x in oos)), "mdd": R.dd([(x["d"], F.trial(x)) for x in oos])["mdd"],
            "byYear": {y: round(sum(F.trial(x) for x in oos if x["d"][:4] == y)) for y in YEARS}}


def passed(r, base):
    return r["better"] >= 4 and r["total"] > base["total"] and r["mdd"] <= base["mdd"]


def side_choice(xs):
    m, s = (st.mean(pct(x, k) for x in xs) if xs else 0 for k in ("M30", "S21"))
    return "M30" if m >= 0 or not xs else ("S21" if s >= 0 else "FLAT")


def test_A(rows, f, g):
    pick = {}
    for y in YEARS:
        tr = [x for x in rows if x["d"][:4] < y and not F.mid(x)]
        mf, mg = med(tr, f), med(tr, g)
        cell = lambda x: (x[f] >= mf) * 2 + (x[g] >= mg)  # noqa: E731
        ch = {c: side_choice([x for x in tr if cell(x) == c]) for c in range(4)}
        for x in rows:
            if x["d"][:4] == y:
                pick[x["d"]] = "S21" if F.mid(x) else ch[cell(x)]
    return evaluate(rows, pick)


def test_B(rows, f):
    pick = {}
    for y in YEARS:
        tr = [x for x in rows if x["d"][:4] < y]
        mf = med(tr, f)
        cell = lambda x: (0 if x["pos915"] < R.POS_MID[0] else 1 if x["pos915"] < R.POS_MID[1] else 2) * 2 + (x[f] >= mf)  # noqa: E731
        ch = {}
        for c in range(6):
            xs = [x for x in tr if cell(x) == c]
            ch[c] = max(("M30", "S21", "FLAT"), key=lambda s: st.mean(pct(x, s) for x in xs) if xs else 0)
        for x in rows:
            if x["d"][:4] == y:
                pick[x["d"]] = ch[cell(x)]
    return evaluate(rows, pick)


def test_C(rows):
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingRegressor
    pick = {}
    for y in YEARS:
        tr = [x for x in rows if x["d"][:4] < y and not F.mid(x)]
        te = [x for x in rows if x["d"][:4] == y]
        X = np.array([[x[f] for f in FACT] for x in tr])
        Xt = np.array([[x[f] for f in FACT] for x in te])
        pr = {}
        for s in ("M30", "S21"):
            m = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=150, min_samples_leaf=40, l2_regularization=1.0, random_state=0)
            m.fit(X, np.array([pct(x, s) for x in tr]))
            pr[s] = m.predict(Xt)
        for i, x in enumerate(te):
            pick[x["d"]] = "S21" if F.mid(x) else ("M30" if pr["M30"][i] >= 0 else "S21" if pr["S21"][i] >= 0 else "FLAT")
    return evaluate(rows, pick)


def run_all(rows, base):
    A = {}
    for f, g in itertools.combinations(FACT, 2):
        A[f"{f}+{g}"] = test_A(rows, f, g)
    B = {f: test_B(rows, f) for f in FACT}
    return A, B


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache")
    ap.add_argument("--placebo", type=int, default=5)
    a = ap.parse_args()
    if a.cache and Path(a.cache).exists():
        rows = pickle.loads(Path(a.cache).read_bytes())
        import research_tx_momo as M
        M._init()
    else:
        rows = R.build()
        if a.cache:
            Path(a.cache).write_bytes(pickle.dumps(rows))
    F.add_factors(rows)
    rows = [x for x in rows if all(x.get(f) is not None for f in FACT)]
    base = baseline(rows)
    print(f"樣本 {rows[0]['d']}～{rows[-1]['d']}，{len(rows)} 天（{len(FACT)} 個因子都有資料的天）；樣本外 {YEARS[0]}～{YEARS[-1]}，大台點數、扣成本")
    print(f"試行規則：{base['total']:+,}（最大回撤 {base['mdd']:,}）每年 " + "、".join(f"{y} {v:+,}" for y, v in base["byYear"].items()))
    A, B = run_all(rows, base)
    out = {"base": base, "A": A, "B": B}
    for name, res in (("A 兩因子疊加（630 組）", A), ("B pos915 × 一個因子（33 組）", B)):
        ok = [k for k, r in res.items() if passed(r, base)]
        print(f"■ {name}：通過 {len(ok)} 組；4 年以上較好 {sum(r['better'] >= 4 for r in res.values())} 組；總點數贏試行 {sum(r['total'] > base['total'] for r in res.values())} 組")
        for k, r in sorted(res.items(), key=lambda kv: -kv[1]["total"])[:8]:
            print(f"   {k}：{r['total']:+,}（{r['better']}/5 年較好，回撤 {r['mdd']:,}）每年 " + "、".join(f"{v:+,}" for v in r["byYear"].values())
                  + ("  ✔通過" if k in ok else ""))
    C = test_C(rows)
    out["C"] = C
    print(f"■ C 全部因子一起（樹模型）：{C['total']:+,}（{C['better']}/5 年較好，回撤 {C['mdd']:,}）每年 " + "、".join(f"{v:+,}" for v in C["byYear"].values()))
    # 安慰劑
    pa, pb = [], []
    rnd = random.Random(7)
    for i in range(a.placebo):
        sh = [dict(x) for x in rows]
        for f in FACT:
            v = [x[f] for x in sh]
            rnd.shuffle(v)
            for x, z in zip(sh, v):
                x[f] = z
        Ap, Bp = run_all(sh, base)
        pa.append(sum(passed(r, base) for r in Ap.values()))
        pb.append(sum(passed(r, base) for r in Bp.values()))
        print(f"   安慰劑第 {i + 1} 次：A 通過 {pa[-1]} 組、B 通過 {pb[-1]} 組")
    out["placebo"] = {"A": pa, "B": pb}
    print(f"■ 安慰劑（因子打亂 {a.placebo} 次）平均：A 通過 {st.mean(pa):.1f} 組（最多 {max(pa)}）、B 通過 {st.mean(pb):.1f} 組（最多 {max(pb)}）"
          f"｜真實：A {sum(passed(r, base) for r in A.values())}、B {sum(passed(r, base) for r in B.values())}")
    (DATA / "research" / "tx_regime_combo.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
