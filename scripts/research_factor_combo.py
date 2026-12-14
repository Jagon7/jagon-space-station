#!/usr/bin/env python3
"""
price_space（離 52 週高點的距離）因子 vs 上線的新高法（newHigh）：重疊程度、結合能不能優化（2026-12-13）

A. 重疊
  A1 newHigh 每筆的訊號日（進場前一天收盤），該股在股池的 price_space／amivest／CGO／arpp 百分位
  A2 每天 newHigh 持有的股票，有多少同時在 price_space 組合裡
  A3 newHigh 每日／每月報酬 和 price_space 組合報酬的相關係數
B. 結合
  B1 newHigh 交易內部再用因子分三組（切點只用 ≤ 2019 的交易）
  B2 price_space 組合的實用版：前 30 檔、大盤 60 日線濾網、三因子合成（price_space＋amivest＋CGO）
  B3 newHigh 和 price_space 組合按資金比例混合（每日再平衡近似）
口徑：組合＝月底收盤算分數 → 隔天開盤（還原）買 → 下個月底收盤；買進持有（月內不再平衡）；
     換股成本 stock_swing × 換手比例；夏普、回撤用 strat_metrics；newHigh 用 research_live_sop 的同一套（本金＝同時持有 p90）
輸出：data/research/factors/combo_newhigh.json
"""
from __future__ import annotations

import json
import math
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_factors as F  # noqa: E402
import research_factors_b2 as B2  # noqa: E402
import research_factors_b3 as B3  # noqa: E402
import strat_metrics as SM  # noqa: E402

IS_END = "2019-12-31"
OUT = F.OUTDIR / "combo_newhigh.json"


def _G():
    import research_newstrat_lib as N
    return N.G


def _cgo_daily():
    """CGO 每日版（遞迴近似 Grinblatt-Han）：RP_t＝(1−v_t)RP_{t−1}＋v_t P_t，v＝換手率（現在股本，有偏差）；CGO＝(P−RP)/P"""
    A = _G()["A"]
    v = np.clip(np.nan_to_num(B3._turn(), nan=0.0), 0, 1)
    rp = np.full(A.shape, np.nan)
    cur = np.full(A.shape[1], np.nan)
    for t in range(A.shape[0]):
        p = A[t]
        ok = np.isfinite(p)
        new = ok & ~np.isfinite(cur)
        cur[new] = p[new]
        upd = ok & np.isfinite(cur)
        cur[upd] = (1 - v[t, upd]) * cur[upd] + v[t, upd] * p[upd]
        rp[t] = cur
    with np.errstate(invalid="ignore", divide="ignore"):
        x = (A - rp) / A
    x[~np.isfinite(x)] = np.nan
    return x


def _pct_row(x, u):
    """股池內百分位（0～1，越大越「好」）"""
    out = np.full(x.shape, np.nan)
    ok = u & np.isfinite(x)
    if ok.sum() >= 20:
        out[ok] = F._rank(np.where(ok, x, np.nan))[ok]
    return out


def _twii_ma60(days):
    tw = F._twii()
    ks = sorted(tw)
    ix = {d: i for i, d in enumerate(ks)}
    res = {}
    for d in days:
        i = ix.get(d)
        if i is not None and i >= 59:
            res[d] = tw[d] > st.mean(tw[k] for k in ks[i - 59:i + 1])
    return res


# ------------------------------------------------------------------ 月頻組合
def portfolio(score, univ, topn=None, regime=None, frac=0.2, cost_mult=1.0):
    """score 越大越好。topn=None → 前 frac（五分位頂端）。回傳 (每日報酬 dict, 每月持股 list[(日期, set)], 統計)"""
    from bt import costs
    G = _G()
    days, O, A, K, BAD = G["days"], G["O"], G["A"], G["K"], G["BAD"]
    cst = costs.cost("stock_swing", cost_mult)
    me = [i for i in F._month_ends(days) if days[i] >= "2012-01-01"]
    ret, hold, prev, nhold, turns, mtr = {}, [], set(), [], [], []
    for a, b in zip(me[:-1], me[1:]):
        if a + 1 >= len(days):
            break
        with np.errstate(invalid="ignore"):
            e0 = O[a + 1] * K[a + 1]
        ok = univ[a] & np.isfinite(score[a]) & ~BAD[a + 1] & np.isfinite(e0) & (e0 > 0)
        sel = []
        if ok.sum() >= 20 and (regime is None or regime.get(days[a], False)):
            idx = np.flatnonzero(ok)
            o = idx[np.argsort(-score[a][idx], kind="stable")]
            k = topn or max(1, int(len(o) * frac))
            sel = o[:k].tolist()
        s = set(sel)
        turn = (1 - len(s & prev) / len(s)) if s else 0.0
        turns.append(turn)
        nhold.append(len(s))
        hold.append((days[a + 1], s))
        if not sel:
            for t in range(a + 1, b + 1):
                ret[days[t]] = 0.0
            prev = s
            continue
        js = np.array(sel)
        base = e0[js]
        last = np.ones(len(js))
        pv = 1.0
        for t in range(a + 1, b + 1):
            v = A[t, js] / base
            v = np.where(np.isfinite(v) & (v > 0), v, last)
            last = v
            nv = float(np.mean(v))
            r = nv / pv - 1
            if t == a + 1:
                r = nv - 1 - cst * turn
            ret[days[t]] = r
            pv = nv
        mtr.append({"in": days[a + 1], "out": days[b], "ret": pv * (1 - cst * turn) - 1, "hold": b - a, "code": f"{len(js)} 檔"})
        prev = s
    return ret, hold, {"avgHold": st.mean(nhold), "avgTurn": st.mean(turns), "monthsInCash": sum(1 for n in nhold if n == 0), "trades": mtr}


def _eq(ret):
    ds = sorted(ret)
    v, out = 1.0, {}
    for d in ds:
        v *= 1 + ret[d]
        out[d] = v
    return out


def _metrics(ret, expo=None):
    m = SM.report(_eq(ret), expo=expo)
    ins = {d: r for d, r in ret.items() if d <= IS_END}
    oos = {d: r for d, r in ret.items() if d > IS_END}
    m["sharpeIS"] = SM.report(_eq(ins))["sharpe"] if len(ins) > 30 else None
    m["sharpeOOS"] = SM.report(_eq(oos))["sharpe"] if len(oos) > 30 else None
    return m


def _corr(x, y):
    ks = sorted(set(x) & set(y))
    a, b = np.array([x[k] for k in ks]), np.array([y[k] for k in ks])
    return float(np.corrcoef(a, b)[0, 1]) if len(ks) > 30 else None


def _monthly(ret):
    m = defaultdict(lambda: 1.0)
    for d, r in ret.items():
        m[d[:7]] *= 1 + r
    return {k: v - 1 for k, v in m.items()}


# ------------------------------------------------------------------ newHigh
def newhigh():
    import research_live_sop as L
    res = L.sw_run("newHigh")({"hold": 11})
    cap = res.capital
    r = {d: p / cap for d, p in res.pnl.items()}
    legs, _ = L._legs("newHigh")
    return res, r, legs


def main():
    import research_newstrat_lib as N
    G = _G()
    days, di = G["days"], G["di"]
    univ = N.liquid(False)
    ps, _ = B2.f_price_space()
    amv, _ = B2.f_amivest()
    cgo = _cgo_daily()
    arpp, _ = B3.f_arpp_d()
    score = {"price_space": -ps, "amivest": amv, "cgo": cgo, "arpp": arpp}
    out = {"note": __doc__}

    # ---------------- newHigh 基準
    res, r_nh, legs = newhigh()
    nh_m = SM.from_daily_pnl(res.pnl, res.capital, res.trades)
    out["newHigh"] = {"metrics": nh_m, "capUnits": res.extra["capUnits"], "n": len(res.trades)}
    print("newHigh sharpe", nh_m["sharpe"], "n", len(res.trades), flush=True)

    # ---------------- A1 訊號日百分位
    rows = []
    for t in res.trades:
        e = di.get(t["in"])
        if e is None or e < 1:
            continue
        rows.append((t, e - 1))
    ci = {c: k for k, c in enumerate(G["codes"])}
    pcts = defaultdict(list)
    recs = []
    cache = {}
    for t, s in rows:
        j = ci.get(t["code"])
        if j is None:
            continue
        rec = {"in": t["in"], "code": t["code"], "ret": t["ret"] * 100}
        for n, x in score.items():
            if (n, s) not in cache:
                cache[(n, s)] = _pct_row(x[s], univ[s])
            p = cache[(n, s)][j]
            rec[n] = None if not np.isfinite(p) else float(p)
        rec["atHigh"] = bool(np.isfinite(ps[s, j]) and ps[s, j] <= 1.0001)
        recs.append(rec)
    A1 = {}
    for n in score:
        v = [r[n] for r in recs if r[n] is not None]
        A1[n] = {"n": len(v), "meanPct": st.mean(v) if v else None,
                 "top20": sum(x >= 0.8 for x in v) / len(v) if v else None,
                 "bottom50": sum(x < 0.5 for x in v) / len(v) if v else None}
    A1["atHigh250"] = sum(r["atHigh"] for r in recs) / len(recs) if recs else None
    A1["inUniverse"] = sum(r["price_space"] is not None for r in recs) / len(recs) if recs else None
    out["A1_signalPct"] = A1
    print("A1", json.dumps(A1, ensure_ascii=False), flush=True)

    # ---------------- B2 組合
    reg = _twii_ma60(days)
    ranks = {}
    me = set(F._month_ends(days))
    comp = np.full(ps.shape, np.nan)
    for t in me:
        pr = [_pct_row(score[n][t], univ[t]) for n in ("price_space", "amivest", "cgo")]
        comp[t] = np.mean(pr, axis=0)
    ps_tb = -ps + 1e-6 * np.nan_to_num(amv)          # 很多股票都在 250 天高點（price_space＝1）→ 用 amivest 打破平手
    variants = {
        "ps_Q1": dict(score=-ps),
        "ps_Q1_ma60": dict(score=-ps, regime=reg),
        "ps_top30": dict(score=ps_tb, topn=30),
        "ps_top30_ma60": dict(score=ps_tb, topn=30, regime=reg),
        "comp_Q1": dict(score=comp),
        "comp_top30": dict(score=comp, topn=30),
        "comp_top30_ma60": dict(score=comp, topn=30, regime=reg),
        "universe_ew": dict(score=np.where(univ, 0.0, np.nan), frac=1.0),
    }
    port = {}
    out["B2_portfolios"] = {}
    for n, kw in variants.items():
        r, hold, info = portfolio(kw["score"], univ, topn=kw.get("topn"), regime=kw.get("regime"), frac=kw.get("frac", 0.2))
        port[n] = (r, hold)
        m = _metrics(r)
        out["B2_portfolios"][n] = {**{k: v for k, v in info.items() if k != "trades"}, "metrics": m}
        print(n, "sharpe", m["sharpe"], "IS", m["sharpeIS"], "OOS", m["sharpeOOS"], "cagr", m["cagr"], "mdd", m["mdd"], "hold", info["avgHold"], flush=True)

    # ---------------- A2 持股重疊、A3 報酬相關
    held_nh = defaultdict(set)
    for leg in legs:
        for d, _v in leg["raw"]:
            held_nh[d].add(leg["code"])
    A2 = {}
    for n in ("ps_Q1", "ps_top30", "comp_top30"):
        hold = port[n][1]
        hs = sorted(hold)
        both = tot = 0
        k = 0
        for d in sorted(held_nh):
            while k + 1 < len(hs) and hs[k + 1][0] <= d:
                k += 1
            if hs and hs[k][0] <= d:
                codes = {G["codes"][j] for j in hs[k][1]}
                tot += len(held_nh[d])
                both += len(held_nh[d] & codes)
        A2[n] = {"shareOfNewHighPositionsAlsoHeld": both / tot if tot else None}
    out["A2_holdingOverlap"] = A2
    A3 = {}
    for n in ("ps_Q1", "ps_top30", "comp_top30", "universe_ew"):
        A3[n] = {"dailyCorr": _corr(r_nh, port[n][0]), "monthlyCorr": _corr(_monthly(r_nh), _monthly(port[n][0]))}
    ex = {d: port["ps_Q1"][0][d] - port["universe_ew"][0].get(d, 0) for d in port["ps_Q1"][0]}
    A3["ps_Q1_excess"] = {"dailyCorr": _corr(r_nh, ex), "monthlyCorr": _corr(_monthly(r_nh), _monthly(ex))}
    out["A3_returnCorr"] = A3
    print("A2", A2, "A3", A3, flush=True)

    # ---------------- B1 newHigh 內部再分組
    B1 = {}
    for n in score:
        isv = sorted(r[n] for r in recs if r[n] is not None and r["in"] <= IS_END)
        if len(isv) < 30:
            continue
        c1, c2 = isv[len(isv) // 3], isv[2 * len(isv) // 3]
        g = {}
        for lab, f in (("low", lambda x: x < c1), ("mid", lambda x: c1 <= x < c2), ("high", lambda x: x >= c2)):
            sub = [r for r in recs if r[n] is not None and f(r[n])]
            ins = [r["ret"] for r in sub if r["in"] <= IS_END]
            oos = [r["ret"] for r in sub if r["in"] > IS_END]
            g[lab] = {"n": len(sub), "mean": st.mean([r["ret"] for r in sub]) if sub else None,
                      "win": sum(r["ret"] > 0 for r in sub) / len(sub) if sub else None,
                      "isMean": st.mean(ins) if ins else None, "isN": len(ins),
                      "oosMean": st.mean(oos) if oos else None, "oosN": len(oos)}
        B1[n] = {"cuts": [c1, c2], "groups": g}
    out["B1_withinNewHigh"] = B1
    print("B1", json.dumps({k: {g: (round(v['isMean'] or 0, 2), round(v['oosMean'] or 0, 2), v['n']) for g, v in b['groups'].items()} for k, b in B1.items()}), flush=True)

    # ---------------- B3 混合
    B3m = {}
    alld = sorted(set(r_nh) | set(port["ps_Q1"][0]))
    alld = [d for d in alld if d >= max(min(r_nh), min(port["ps_Q1"][0]))]
    for n in ("ps_Q1", "ps_top30", "comp_top30", "ps_top30_ma60"):
        rp = port[n][0]
        for w in (0.0, 0.25, 0.5, 0.75, 1.0):
            r = {d: w * r_nh.get(d, 0.0) + (1 - w) * rp.get(d, 0.0) for d in alld}
            m = _metrics(r)
            B3m[f"{n}_w{int(w * 100)}"] = {k: m[k] for k in ("sharpe", "sharpeIS", "sharpeOOS", "cagr", "mdd", "mddDays", "yearly")}
            print("blend", n, w, round(m["sharpe"] or 0, 2), round(m["cagr"] or 0, 1), round(m["mdd"], 1), flush=True)
    out["B3_blend"] = B3m
    out["newHighCompoundedSameWindow"] = {k: v for k, v in _metrics({d: r_nh.get(d, 0.0) for d in alld}).items() if k in ("sharpe", "sharpeIS", "sharpeOOS", "cagr", "mdd")}

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", OUT)


if __name__ == "__main__":
    main()
