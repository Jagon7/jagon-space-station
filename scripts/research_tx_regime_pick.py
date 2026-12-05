#!/usr/bin/env python3
"""
台指期 regime 切換：先判斷今天是哪種盤，再挑對應的策略，會不會比固定用一種好？
（另見舊版 research_tx_regime_switch.py：BO／MR／逆勢加碼／順勢加碼四種打法的切換）

策略池（每天、1 口大台、扣成本；資料：data/futures/day 日盤 1 分 K、regime_rows.json）：
  BO   開盤區間突破（regime_rows 的 bo：09:15 後先突破哪邊做哪邊，停損在另一側，13:30 出場）
  MR   開盤區間均值回歸（regime_rows 的 mr）
  S21  現行 2:1（09:15 型態判斷挑 BO／MR 訊號，停損 0.4 ATR、停利 2 倍，research_tx_pm.sim_day，不反手）
  MOMO 日內順勢 BO 狀態機（research_tx_momo LIVE）
  FLAT 不做（0）
特徵（09:15 前就知道）：regime_rows 的 gapATR absGapATR openOutside prevRangeATR nr7 prevEff atrPct nightRangeATR nightDir
  usEvent settle orATR gapFilled30 vwapCross30 rvol30 pos915；另加 波動狀態 volRatio＝ATR20÷ATR120、趨勢 trend20＝近 20 天漲跌÷ATR20
單位：點，以及 %ATR（當天點數 ÷ ATR20 × 100，跨年代可比）
① 上限：每天事後挑最好的（不可能做到，只看值不值得研究）
② 各特徵分組：每個策略的平均 %ATR，看哪種盤適合哪個策略
③ 逐年滾動：只用之前年份訓練（每個分組挑過去最好的策略／樹模型），預測下一年，跟固定策略比
輸出 data/research/tx_regime_pick.json；用法：python scripts/research_tx_regime_pick.py
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_momo as M  # noqa: E402
import research_tx_pm as pm  # noqa: E402
import research_tx_scalp as rs  # noqa: E402
import tx_regime_review as trv  # noqa: E402

DATA = M.DATA
STRATS = ["BO", "MR", "S21", "MOMO", "FLAT"]
FEATS = ["gapATR", "absGapATR", "openOutside", "prevRangeATR", "nr7", "prevEff", "atrPct", "nightRangeATR", "nightDir", "usEvent",
         "settle", "orATR", "gapFilled30", "vwapCross30", "rvol30", "pos915", "volRatio", "trend20"]


def build():
    M._init()
    reg = {r["date"]: r for r in json.loads((DATA / "futures" / "regime_rows.json").read_text(encoding="utf-8"))}
    P = trv.params()["current"]
    ranges, closes = [], []
    rows = []
    for d in sorted(M.DAY):
        b = M.DAY[d]
        if len(b) < 250:
            continue
        rng = max(x[1] for x in b.values()) - min(x[2] for x in b.values())
        cl = b[max(b)][3]
        if d in M.ATR and d in reg and len(ranges) >= 120:
            atr = M.ATR[d]
            r = reg[d]
            plan = trv.decide(r, P)[1]
            sig = rs.signals(b, "REGIME_BO" if plan == "BO" else "REGIME_MR", atr, plan, 0, None) if plan in ("BO", "MR") else {}
            s21 = pm.sim_day(b, sig, atr, 0.4, "RR2", 0, False, 0, 3.0)[0] if sig else 0.0
            momo = sum(e["pts"] for e in M.sim(b, atr, M.LIVE) if e["kind"] == "exit")
            m30 = sum(e["pts"] for e in M.sim(b, atr, {**M.LIVE, "start": 30}) if e["kind"] == "exit")
            x = {"d": d, "atr": atr, "BO": r["bo"], "MR": r["mr"], "S21": s21, "MOMO": momo, "M30": m30, "FLAT": 0.0, "plan": plan,
                 "volRatio": atr / st.mean(ranges[-120:]), "trend20": (closes[-1] - closes[-21]) / atr if len(closes) > 21 else 0.0}
            for f in FEATS:
                if f in r:
                    v = r[f]
                    x[f] = float(v) if isinstance(v, (int, float, bool)) and v is not None else 0.0
            rows.append(x)
        ranges.append(rng)
        closes.append(cl)
    return rows


def pct(x, s):
    return x[s] / x["atr"] * 100


def part(d):
    return "2020-22" if d < "2023" else "2023-24" if d < "2025" else "2025+"


def summary(rows, pick):
    """pick(row) → 策略名；回傳各段每天平均點數、%ATR"""
    out = {}
    for p in ("2020-22", "2023-24", "2025+"):
        xs = [x for x in rows if part(x["d"]) == p]
        if xs:
            out[p] = (round(st.mean(x[pick(x)] for x in xs), 1), round(st.mean(pct(x, pick(x)) for x in xs), 2))
    return out


def fmt(o):
    return "｜".join(f"{p} {a:+.1f}點/天（{b:+.2f}%ATR）" for p, (a, b) in o.items())


POS_MID = (0.30, 0.73)   # 09:15 價格在開盤區間的位置落在中間 → 方向不明（tx_scalp_live 試行規則同一組）


def dd(seq):
    """seq＝[(日期, 點數)] → 最大回撤（點）、回撤期間、最長回撤天數、最長連虧天數、最差一天、最差月、虧損月比例"""
    eq = peak = 0.0
    mdd, mdd_from, mdd_to, pk_d = 0.0, None, None, seq[0][0]
    long_uw, uw_start = 0, None
    streak = worst_streak = 0
    months = defaultdict(float)
    for i, (d, p) in enumerate(seq):
        eq += p
        months[d[:7]] += p
        if eq >= peak:
            peak, pk_d = eq, d
            if uw_start is not None:
                long_uw = max(long_uw, i - uw_start)
            uw_start = None
        else:
            uw_start = i if uw_start is None else uw_start
            if peak - eq > mdd:
                mdd, mdd_from, mdd_to = peak - eq, pk_d, d
        streak = streak + 1 if p < 0 else 0
        worst_streak = max(worst_streak, streak)
    if uw_start is not None:
        long_uw = max(long_uw, len(seq) - uw_start)
    wm = min(months, key=months.get)
    return {"total": round(eq), "mdd": round(mdd), "mddFrom": mdd_from, "mddTo": mdd_to, "longestUnderwaterDays": long_uw,
            "lossStreak": worst_streak, "worstDay": round(min(p for _, p in seq)), "worstMonth": [wm, round(months[wm])],
            "lossMonths": f"{sum(v < 0 for v in months.values())}/{len(months)}"}


def risk(rows):
    """試行規則（09:15 起才做順勢；pos915 在中間改做 2:1）跟其他做法的回撤比較，大台點數、已扣成本"""
    mid = lambda x: POS_MID[0] <= x["pos915"] < POS_MID[1]  # noqa: E731
    ways = {"現行順勢（09:00 起）": lambda x: x["MOMO"], "順勢 09:15 起": lambda x: x["M30"],
            "試行規則（中間改做 2:1）": lambda x: x["S21"] if mid(x) else x["M30"], "現行 2:1": lambda x: x["S21"],
            "順勢＋2:1 兩口": lambda x: x["MOMO"] + x["S21"], "試行規則＋2:1 兩口": lambda x: x["S21"] + (0 if mid(x) else x["M30"])}
    out = {}
    print(f"■ ④ 回撤（大台點數、扣成本；{rows[0]['d']}～{rows[-1]['d']}，ATR 從 2020 約 200 點到現在約 1,700 點，點數越後面越大）")
    for name, f in ways.items():
        seq = [(x["d"], f(x)) for x in rows]
        # 另算 %ATR 版（每天點數 ÷ 當天 ATR20 × 100，不同年代可比）
        r = dd(seq)
        r["pctATR"] = dd([(x["d"], f(x) / x["atr"] * 100) for x in rows])
        r["byYear"] = {y: round(sum(f(x) for x in rows if x["d"][:4] == y)) for y in sorted({x["d"][:4] for x in rows})}
        out[name] = r
        print(f"  {name}：總計 {r['total']:+,} 點｜最大回撤 {r['mdd']:,} 點（{r['mddFrom']}→{r['mddTo']}）｜最長破底 {r['longestUnderwaterDays']} 個交易日"
              f"｜最長連虧 {r['lossStreak']} 天｜最差一天 {r['worstDay']:+,}｜最差月 {r['worstMonth'][0]} {r['worstMonth'][1]:+,}｜虧損月 {r['lossMonths']}"
              f"｜%ATR 版最大回撤 {r['pctATR']['mdd']}%ATR（{r['pctATR']['mddFrom']}→{r['pctATR']['mddTo']}）")
        print("    每年：" + "、".join(f"{y} {v:+,}" for y, v in r["byYear"].items()))
    return out


def main():
    rows = build()
    print(f"樣本 {rows[0]['d']}～{rows[-1]['d']}，{len(rows)} 天（需要前 120 天算波動狀態）")
    out = {"fixed": {}, "bins": {}, "walk": {}}
    print("■ 固定用一種策略")
    for s in STRATS[:-1]:
        o = summary(rows, lambda x, s=s: s)
        out["fixed"][s] = o
        print(f"  {s:5s} {fmt(o)}")
    o = summary(rows, lambda x: max(STRATS, key=lambda s: x[s]))
    out["oracle"] = o
    print(f"  ① 上限（每天事後挑最好的）{fmt(o)}")
    o2 = summary(rows, lambda x: max(("BO", "MR"), key=lambda s: x[s]))
    print(f"  　上限（只在 BO／MR 之間挑）{fmt(o2)}")
    # 策略之間的相關
    for a, b in (("BO", "MR"), ("S21", "MOMO"), ("BO", "MOMO"), ("MR", "MOMO")):
        print(f"  相關 {a}×{b}：{np.corrcoef([pct(x, a) for x in rows], [pct(x, b) for x in rows])[0, 1]:+.2f}")
    # ② 各特徵分三組（用全樣本分位數，只看方向）
    print("■ ② 各特徵分三組：每個策略平均 %ATR（BO／MR／S21／MOMO）；→ 該組最好的策略")
    for f in FEATS:
        vals = sorted(x[f] for x in rows if f in x)
        if len(set(vals)) < 3:
            continue
        q1, q2 = vals[len(vals) // 3], vals[2 * len(vals) // 3]
        grp = {"低": [x for x in rows if x.get(f, 0) < q1], "中": [x for x in rows if q1 <= x.get(f, 0) < q2], "高": [x for x in rows if x.get(f, 0) >= q2]}
        if q1 == q2:
            grp = {"否": [x for x in rows if x.get(f, 0) < q2], "是": [x for x in rows if x.get(f, 0) >= q2]}
        line = []
        out["bins"][f] = {}
        for g, xs in grp.items():
            if len(xs) < 50:
                continue
            m = {s: st.mean(pct(x, s) for x in xs) for s in STRATS[:-1]}
            best = max(m, key=m.get)
            out["bins"][f][g] = {"n": len(xs), **{s: round(v, 2) for s, v in m.items()}}
            line.append(f"{g}(n{len(xs)}) " + "/".join(f"{m[s]:+.1f}" for s in STRATS[:-1]) + f"→{best}")
        print(f"  {f:14s} " + "｜".join(line))
    # ③ 逐年滾動：樹模型預測每個策略的 %ATR，挑預測最高的（含不做）
    from sklearn.ensemble import HistGradientBoostingRegressor
    years = sorted({x["d"][:4] for x in rows})
    feats = [f for f in FEATS if all(f in x for x in rows)]
    pickd = {}
    for y in years[1:]:
        tr = [x for x in rows if x["d"][:4] < y]
        te = [x for x in rows if x["d"][:4] == y]
        X = np.array([[x[f] for f in feats] for x in tr])
        Xt = np.array([[x[f] for f in feats] for x in te])
        pred = {}
        for s in STRATS[:-1]:
            m = HistGradientBoostingRegressor(max_depth=3, learning_rate=0.05, max_iter=150, min_samples_leaf=40, l2_regularization=1.0)
            m.fit(X, np.array([pct(x, s) for x in tr]))
            pred[s] = m.predict(Xt)
        for i, x in enumerate(te):
            cand = {s: pred[s][i] for s in pred}
            best = max(cand, key=cand.get)
            pickd[x["d"]] = best if cand[best] > 0 else "FLAT"
    oos = [x for x in rows if x["d"] in pickd]
    o = summary(oos, lambda x: pickd[x["d"]])
    out["walk"]["gbm"] = o
    print(f"■ ③ 逐年滾動（{years[1]} 起樣本外）")
    print(f"  樹模型挑策略：{fmt(o)}")
    print("  　挑選次數：" + "、".join(f"{s} {sum(1 for d in pickd.values() if d == s)}" for s in STRATS))
    for s in STRATS[:-1]:
        print(f"  固定 {s:5s}（同期間）：{fmt(summary(oos, lambda x, s=s: s))}")
    # 簡單版：只看波動狀態三組，每組用過去最好的策略
    pick2 = {}
    for y in years[1:]:
        tr = [x for x in rows if x["d"][:4] < y]
        vals = sorted(x["volRatio"] for x in tr)
        q1, q2 = vals[len(vals) // 3], vals[2 * len(vals) // 3]
        g = lambda x: 0 if x["volRatio"] < q1 else 1 if x["volRatio"] < q2 else 2  # noqa: E731
        best = {k: max(STRATS, key=lambda s: st.mean(pct(x, s) for x in tr if g(x) == k)) for k in range(3)}
        for x in rows:
            if x["d"][:4] == y:
                pick2[x["d"]] = best[g(x)]
    o = summary(oos, lambda x: pick2[x["d"]])
    out["walk"]["vol3"] = o
    print(f"  只看波動狀態（低／中／高各挑過去最好的）：{fmt(o)}")
    out["risk"] = risk(rows)
    (DATA / "research" / "tx_regime_pick.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
