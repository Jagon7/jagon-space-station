#!/usr/bin/env python3
"""
題材族群起飛點（takeoff；2026-12-31 使用者要求：怎樣捕捉 PCB、ABF、記憶體、被動元件、資安、低軌衛星、網通這類題材，時機要恰到好處）
只研究，不改上線設定。規格 docs/research/takeoff/prereg.md、凍結 freeze.md；共用函式 research_takeoff_lib.py
  calc    族群事件、時機曲線、個案、優化點、攻防數字 → data/research/takeoff/result.json
  report  制式八步驗證＋報告 docs/research/sw_takeoff.md（文字在 research_takeoff_texts.py）
重建版規則：族群等權指數第一次比 120 日低點高 ≥ 40%（前 60 天沒到過）、成員營收年增中位數 ≥ 10%
  → 隔天收盤買族群裡 60 天漲最多的 3 檔、抱 60 個交易日、隔天開盤賣，10 檔等權
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_takeoff_lib as K  # noqa: E402
from bt import validate as V  # noqa: E402

L, G, X = K.L, K.G, K.X
IS_END, START, OOS = "2019-12-31", "2012-06-01", "2020-01-01"
BASE = {"x": 0.4, "ry": 0.1, "top": 3, "H": 60, "N": 10}
CASES = ["印刷電路板", "電路板材料", "電路板設備與鑽孔", "IC載板", "記憶體", "被動元件", "資訊安全", "網通設備", "光通訊", "天線與射頻零組件"]
_EV: dict = {}


def evs(kind="名單"):
    if kind not in _EV:
        K.prep()
        _EV[kind] = K.group_events(kind)
    return _EV[kind]


def trig(o, x):
    k = ("_t", x)
    if k not in o:
        age = np.cumsum(np.isfinite(o["idx"])) > 270
        o[k] = K.first(o["up"] >= x, 60) & age & o["ok"]
    return o[k]


def sig(x=0.4, ry=0.1, top=3, kind="名單", sel="r60", extra=None, cutma=50, ryhi=9e9):
    E = []
    for g, js, a, o, t0, t1 in evs(kind):
        o2 = {**o, "_st": {1: trig(o, x)}}
        E.append((g, js, a, o2, t0, t1))
    cond = lambda o, a: (np.nan_to_num(o["ry"], nan=-9) >= ry) & (np.nan_to_num(o["ry"], nan=-9) < ryhi) & (extra(o, a) if extra else True)  # noqa: E731
    return K.signal(E, (1,), None, None, sel, top, cond, cutma)


def run(p, cost_mult=1.0, seed=None, kind="名單", start=START, end=None, sg=None, cut=False, delay=0, rnd=None, **k):
    sg = sg or sig(p["x"], p["ry"], p["top"], kind)
    s = L.Sig(sg[0], sg[1], p["H"], lag=1 + delay)
    if seed is not None:
        s = L.permuted(s, seed)
    r = L.slots(s, p["N"], start, end, cost_mult, rnd=rnd, cut=sg[2] if cut else None, **k)
    if seed is None:
        r.extra["curves"] = {"0050 含息": {d: v for d, v in L.bench_0050().items() if d >= start}}
    return r


def two(f, n=5):
    """樣本內、樣本外、全期：[夏普, 年化, 回撤, 筆數, 每筆, 隨機順序中位夏普]"""
    o = {}
    for nm, a, b in (("is", START, IS_END), ("oos", OOS, None), ("full", START, None)):
        m = [V.metrics(f(start=a, end=b, rnd=r)) for r in [None] + list(range(1, n + 1))]
        t = m[0].get("trades") or {}
        o[nm] = [round(float(v), 2) for v in (m[0]["sharpe"], V.annual(m[0]), m[0]["mdd"], t.get("n") or 0, t.get("avg") or 0,
                                              np.median([z["sharpe"] for z in m[1:]]))]
    return o


def events(x=0.4, kind="名單"):
    r = []
    for g, js, a, o, t0, t1 in evs(kind):
        for u in np.flatnonzero(trig(o, x)):
            t = u + a
            if t0 <= t < t1:
                q = K.outcome(o, u)
                if q:
                    r.append({"g": g, "t": int(t), "d": G["days"][t], **{f: float(o[f][u]) for f in K.FEATS}, "rs_new": float(o["rs60"][u] > 0), **q})
    return pd.DataFrame(r)


def ev_stat(q):
    o = {}
    for nm, z in (("is", q[(q.d >= START) & (q.d <= IS_END)]), ("oos", q[q.d >= OOS])):
        o[nm] = {"n": len(z), "hit": round(float(z.hit.mean()), 3) if len(z) else None, "dn": round(float(z.dn.mean()) * 100, 1) if len(z) else None}
        for h in (20, 60, 120):
            a, t = K.mt(z[f"x{h}"], z.d) if len(z) > 2 else (np.nan, np.nan)
            o[nm][f"x{h}"] = [round(a * 100, 1), round(t, 1)]
    return o


def flat(R):
    """資料檢核：族群當天不到 3 檔符合成交門檻，指數就停住不動。前 120 天有兩成以上這種日子的訊號，拿掉後差多少"""
    ok120 = lambda o: pd.Series(o["ok"].astype(float)).rolling(120, min_periods=1).mean().to_numpy()  # noqa: E731
    r = []
    for g, js, a, o, t0, t1 in evs("名單"):
        v = ok120(o)
        for u in np.flatnonzero(trig(o, 0.4)):
            if t0 <= u + a < t1 and o["ry"][u] >= 0.1:
                r.append({"g": g, "d": G["days"][u + a], "v": v[u], "n": int(o["n"][u]), **(K.outcome(o, u) or {})})
    q = pd.DataFrame(r)
    q = q[q.d >= START]
    sg = sig(BASE["x"], BASE["ry"], BASE["top"], extra=lambda o, a: ok120(o) >= 0.8)
    R["flat"] = {"n": [len(q), int((q.v < 0.8).sum())], "ev": ev_stat(q[q.v >= 0.8]), "opt": two(lambda **k: run(BASE, sg=sg, **k)),
                 "thin": {f"{z.d} {z.g}": [int(z.n), round(z.v * 100)] for z in q[(q.v < 0.8) & (q.d >= "2024-07")].itertuples()}}


def calc():
    from multiprocessing import Pool
    evs("名單"), evs("走勢")
    K.member_feats()
    R: dict = {"last": G["days"][-1]}
    # 1 時機曲線
    R["curve"] = {k: {str(x): {"all": ev_stat(q := events(x, k)), "rev": ev_stat(q[q.ry >= 0.1]), "norev": ev_stat(q[q.ry < 0.1])}
                      for x in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.0)} for k in ("名單", "走勢")}
    b = [(K.outcome(o, t), G["days"][t]) for _, _, _, o, _, _ in evs("名單") for t in range(270, X["T"] - 2, 10) if o["ok"][t] and np.isfinite(o["idx"][t - 250])]
    R["base"] = {nm: {k: round(float(np.nanmean([z[k] for z, d in b if z and lo <= d <= hi])), 4) for k in ("x60", "x120", "hit", "dn")}
                 for nm, lo, hi in (("is", START, IS_END), ("oos", OOS, "2099"))}
    # 2 特徵三等分（四成那一刻）
    q = events(0.4)
    R["feat"] = {}
    for f in K.FEATS:
        R["feat"][f] = {}
        for nm, z in (("is", q[(q.d >= START) & (q.d <= IS_END)]), ("oos", q[q.d >= OOS])):
            z = z[np.isfinite(z[f])]
            if len(z) < 45:
                continue
            c = z[f].quantile([1 / 3, 2 / 3]).values
            h, lo = z[z[f] >= c[1]], z[z[f] <= c[0]]
            A, B = (v.groupby(v.d.str[:7]).x60.mean().dropna() for v in (h, lo))
            t = (A.mean() - B.mean()) / np.sqrt(A.var() / max(len(A), 1) + B.var() / max(len(B), 1))
            R["feat"][f][nm] = [round((h.x60.mean() - lo.x60.mean()) * 100, 1), round(float(t), 1), round(float(h.hit.mean() - lo.hit.mean()), 2)]
    # 3 個案
    R["cases"] = {}
    for g, js, a, o, t0, t1 in evs("名單"):
        if g in CASES:
            i = o["idx"]
            R["cases"][g] = [{"d": G["days"][t], "ry": round(float(o["ry"][t]) * 100), "d250": round(float(o["d250"][t]) * 100), "ab50": round(float(o["ab50"][t]) * 100),
                              "tv": round(float(o["tv"][t]), 2), "lo": G["days"][max(0, t - 119) + int(np.nanargmin(i[max(0, t - 119):t + 1]))],
                              "x60": round(float(i[min(t + 61, len(i) - 1)] / i[t + 1] - 1) * 100), "max250": round(float(i[t + 1:t + 251].max() / i[t + 1] - 1) * 100),
                              "days": int(min(250, len(i) - t - 1))}
                             for t in np.flatnonzero(trig(o, 0.4)) if G["days"][t] >= "2024-07" and t + 2 < len(i)]
    # 4 優化點與攻防（策略層級，平行跑）
    M_ = X["M"]
    ma60 = np.nan_to_num(M_ > K.roll(M_, 60, "mean")).astype(bool)
    tw = pd.Series(G["TW"])
    tw60 = (tw > tw.rolling(60).mean()).to_numpy()
    p = BASE
    J = {"現行": dict()}
    for x in (0.2, 0.3, 0.5, 0.6):
        J[f"漲幅門檻 {x:.0%}"] = dict(sg=dict(x=x))
    for r in (-9, 0.0, 0.2, 0.3):
        J["不看營收" if r < -1 else f"營收年增 ≥ {r:.0%}"] = dict(sg=dict(ry=r))
    J["反過來：營收年增 < 10%"] = dict(sg=dict(ry=-8.9, ryhi=0.1))
    for t in (1, 2, 5):
        J[f"每族買 {t} 檔"] = dict(sg=dict(top=t))
    for s, n in (("low", "買漲最少的 3 檔（補漲）"), ("all", "族群全買"), ("score", "漲幅＋近一年高＋營收加速綜合前 3")):
        J[n] = dict(sg=dict(sel=s))
    for h in (20, 40, 90, 120, 180):
        J[f"抱 {h} 天"] = dict(p=dict(H=h))
    J["抱最多 120 天、族群破 50 日線就賣"] = dict(p=dict(H=120), k=dict(cut=True))
    J["抱最多 60 天、族群破 50 日線就賣"] = dict(k=dict(cut=True))
    for s in (0.1, 0.15, 0.2):
        J[f"停損 −{s:.0%}"] = dict(k=dict(stop=s))
    J["從高點回落 20% 就賣（最多 120 天）"] = dict(p=dict(H=120), k=dict(trail=0.2))
    J["加權在 60 日線上才買"] = dict(k=dict(gate=tw60))
    J["全市場等權在 60 日線上才買"] = dict(k=dict(gate=ma60))
    for n in (5, 20):
        J[f"同時 {n} 檔"] = dict(p=dict(N=n))
    J["隔天開盤買"] = dict(k=dict(entry="open"))
    for d in (1, 2, 5, 10, 20):
        J[f"晚 {d} 天買"] = dict(k=dict(delay=d))
    J["另外要求離一年高 5% 內"] = dict(sg=dict(), ex="d250")
    J["另外要求外資 20 天買超"] = dict(sg=dict(), ex="f20")
    J["另外要求營收加速"] = dict(sg=dict(), ex="racc")
    J["另外要求成交占比放大 1.5 倍"] = dict(sg=dict(), ex="tv")
    J["另外要求 8 成成員站上 50 日線"] = dict(sg=dict(), ex="ab50")
    J["滑價每邊多 0.15%"] = dict(k=dict(slip=0.003))
    J["走勢分群（沒有名單後見之明）"] = dict(kind="走勢")
    J["走勢分群、不看營收"] = dict(kind="走勢", sg=dict(ry=-9))
    global _JOB
    ex = {"d250": lambda o, a: np.nan_to_num(o["d250"], nan=-9) >= -0.05, "f20": lambda o, a: np.nan_to_num(o["f20"], nan=-9) > 0,
          "racc": lambda o, a: np.nan_to_num(o["racc"], nan=-9) > 0, "tv": lambda o, a: np.nan_to_num(o["tv"]) >= 1.5, "ab50": lambda o, a: np.nan_to_num(o["ab50"]) >= 0.8}

    def job(n):
        j = J[n]
        s = sig(**{**{k: p[k] for k in ("x", "ry", "top")}, **(j.get("sg") or {})}, kind=j.get("kind", "名單"), extra=ex.get(j.get("ex")))
        pp = {**p, **(j.get("p") or {})}
        return n, two(lambda **k: run(pp, sg=s, **{**(j.get("k") or {}), **k}))
    _JOB = job
    with Pool(4) as pool:
        R["opt"] = dict(pool.map(_go, list(J)))
    # 5 攻防數字
    s0 = sig(p["x"], p["ry"], p["top"])
    r = run(p, sg=s0)
    T = pd.DataFrame(r.trades)
    di, ci = G["di"], G["ci"]
    te = [di[d] for d in T["in"]]
    jj = [ci[c] for c in T.code]
    v20 = np.array([G["val20"][t, j] for t, j in zip(te, jj)])
    who = {}
    for (t, j), g in s0[3].items():
        who[(t + 1, j)] = g
    T["g"] = [who.get((t, j), "?") for t, j in zip(te, jj)]
    Eall = L.shb(s0[0] & G["U"], 1)
    lu = L.b(G["C"] >= G["lu"])
    eq = r.eq
    top5 = T.ret.sort_values(ascending=False)
    k5 = max(1, int(len(T) * 0.05))
    daily = {}
    for a, z, g in zip(te, [di[d] for d in T.out], T.g):
        for t in range(a, z):
            daily.setdefault(t, []).append(g)
    mx = [max(pd.Series(v).value_counts()) / len(v) for v in daily.values() if len(v) >= 8]
    b0 = L.bench_0050()
    ds = sorted(eq)
    rets = {d: eq[d] / eq[q] - 1 for q, d in zip(ds, ds[1:])}
    yr = lambda e: {y: round((e[max(d for d in e if d[:4] == y)] / e[max([d for d in e if d < y] or [min(e)])] - 1) * 100, 1) for y in sorted({d[:4] for d in ds})}  # noqa: E731
    bm = {}
    for nm, a in (("is", START), ("oos", OOS), ("full", START)):
        v = np.array([b0[d] for d in G["days"] if d >= a and (nm != "is" or d <= IS_END)])
        q_ = v[1:] / v[:-1] - 1
        bm[nm] = [round(float(z), 2) for z in (q_.mean() / q_.std() * 245 ** .5, ((v[-1] / v[0]) ** (245 / len(q_)) - 1) * 100, (v / np.maximum.accumulate(v) - 1).min() * 100)]
    lucks = [V.metrics(run(p, sg=s0, rnd=k)) for k in range(1, 21)]
    R["fight"] = {"n": len(T), "val20_med": round(float(np.median(v20)) / 1e8, 2), "val20_p10": round(float(np.percentile(v20, 10)) / 1e8, 2),
                  "share100w": round(float(np.median(1e5 / v20)) * 100, 3), "share1000w": round(float(np.median(1e6 / v20)) * 100, 2), "share1e_p90": round(float(np.percentile(1e7 / v20, 90)) * 100, 1),
                  "sig_n": int(Eall.sum()), "lu_skip": int((Eall & lu).sum()), "top5share": round(float(top5[:k5].sum() / T.ret.sum()) * 100),
                  "avg_wo_top5": round(float(top5[k5:].mean()) * 100, 2), "max_group_share": round(float(np.mean(mx)) * 100), "groups": int(T.g.nunique()),
                  "months": int(T["in"].str[:7].nunique()), "best_groups": {g: [round(float(v), 2), int(n)] for g, v, n in T.groupby("g").ret.agg(["sum", "count"]).sort_values("sum", ascending=False).head(8).itertuples()},
                  "alpha": {k: round(float(v), 2) for k, v in L.alpha(rets, b0).items()}, "alpha_oos": {k: round(float(v), 2) for k, v in L.alpha({d: v for d, v in rets.items() if d >= OOS}, b0).items()},
                  "yearly": yr(eq), "yearly0050": yr({d: b0[d] for d in ds}), "bench": bm,
                  "luck": [round(float(np.median([m["sharpe"] for m in lucks])), 2), round(float(np.median([V.annual(m) for m in lucks])), 1), round(float(np.median([m["mdd"] for m in lucks])), 1), round(float(min(m["mdd"] for m in lucks)), 1)],
                  "orders_per_year": round(len(T) * 2 / 14.5), "win_hold": round(float((T.ret > 0).mean()) * 100)}
    # 名單後見之明的下限：每族拿掉整段期間漲最多的 1 檔、2 檔（實際上事前不會知道，故意往壞的方向算）
    A = G["AF"]
    tot_r = np.array([np.nan if not np.isfinite(A[:, j]).any() else A[-1, j] / A[np.argmax(np.isfinite(A[:, j])), j] for j in range(X["S"])])
    R["drop"] = {}
    keep_ev = _EV["名單"]
    for n in (1, 2):
        ev2 = []
        for g, js in K.named().items():
            k = js[np.argsort(-np.nan_to_num(tot_r[js]), kind="stable")[n:]]
            if len(k) >= 3:
                ev2.append((g, k, 0, K.frame(k), 0, X["T"]))
        _EV["名單"] = ev2
        q = events(0.4)
        s = sig(p["x"], p["ry"], p["top"])
        R["drop"][str(n)] = {"ev": ev_stat(q[q.ry >= 0.1]), "strat": two(lambda **k: run(p, sg=s, **k))}
    _EV["名單"] = keep_ev
    # 走勢分群抓不抓得到：名單事件當月，成員最多有幾成在同一個走勢群
    q = events(0.4)
    ov = []
    months = {}
    for g, js, a, o, t0, t1 in evs("走勢"):
        months.setdefault(t0, []).append(set(js.tolist()))
    st_ = np.array(sorted(months))
    N = K.named()
    for g, t, ry, x60 in zip(q.g, q.t, q.ry, q.x60):
        k = np.searchsorted(st_, t, "right") - 1
        if k < 0 or not ry >= 0.1:
            continue
        m = set(N[g][X["liq"][t][N[g]]].tolist())
        later = min(k + 6, len(st_) - 1)
        f = lambda kk: max((len(m & c) / len(m) for c in months[st_[kk]]), default=0)  # noqa: E731
        ov.append((f(k), f(later)))
    R["overlap"] = {"n": len(ov), "at": round(float(np.mean([v[0] for v in ov])) * 100), "later": round(float(np.mean([v[1] for v in ov])) * 100)}
    # 大行情裡，漲四成那一刻的營收
    big, tot, seen = [], 0, 0
    for g, js, a, o, t0, t1 in evs("名單"):
        for lo, hi in K.legs(o["idx"], o["M"]):
            if G["days"][lo] >= START:
                tot += 1
                u = np.flatnonzero(trig(o, 0.4)[lo:hi])
                if len(u):
                    t = lo + u[0]
                    big.append((G["days"][t], o["ry"][t], o["idx"][t] / o["idx"][lo] - 1, o["idx"][hi] / o["idx"][t] - 1, u[0]))
    B = pd.DataFrame(big, columns=["d", "ry", "gone", "left", "days"])
    R["big"] = {nm: {"n": len(z), "gone": round(float(z.gone.median()) * 100), "left": round(float(z.left.median()) * 100), "days": int(z["days"].median()), "rev_lt10": round(float((~(z.ry >= 0.1)).mean()) * 100)}
                for nm, z in (("is", B[B.d <= IS_END]), ("oos", B[B.d >= OOS]))}
    R["big"]["total"] = tot
    hits = {}
    for nm, lo_, hi_ in (("is", START, IS_END), ("oos", OOS, "2099")):
        n = k = 0
        for g, js, a, o, t0, t1 in evs("名單"):
            lg = K.legs(o["idx"], o["M"])
            for t in np.flatnonzero(trig(o, 0.4) & (np.nan_to_num(o["ry"], nan=-9) >= 0.1)):
                if lo_ <= G["days"][t] <= hi_:
                    n += 1
                    k += any(x <= t < y and o["idx"][y] / o["idx"][t] >= 1.5 for x, y in lg)
        hits[nm] = [n, k]
    R["big"]["signals"] = hits
    # 新聞：起漲日前後（只看 2016 起的大行情）
    if np.isfinite(X["news"]).any():
        nw = {}
        for g, js, a, o, t0, t1 in evs("名單"):
            for lo, hi in K.legs(o["idx"], o["M"]):
                if G["days"][lo] >= "2017":
                    t4 = np.flatnonzero(trig(o, 0.4)[lo:hi])
                    for nm, t in (("low", lo), ("trig", lo + t4[0] if len(t4) else None)):
                        if t is not None:
                            for off in (-40, -20, 0, 20, 40, 60, 120):
                                if 0 <= t + off < X["T"] and np.isfinite(o["nw"][t + off]):
                                    nw.setdefault(nm, {}).setdefault(off, []).append(float(o["nw"][t + off]))
        R["news_path"] = {k: {str(o): [round(float(np.median(v)), 2), len(v)] for o, v in d.items()} for k, d in nw.items()}
        q = events(0.4)
        q = q[np.isfinite(q.nw) & (q.d >= "2016-07")]
        c = q.nw.quantile([1 / 3, 2 / 3]).values
        R["news_terc"] = {"cut": [round(float(v), 2) for v in c], "low": ev_stat(q[q.nw <= c[0]]), "mid": ev_stat(q[(q.nw > c[0]) & (q.nw < c[1])]), "high": ev_stat(q[q.nw >= c[1]])}
    # 最近的觸發（使用者參考用）
    now = []
    F = K.member_feats()["r60"]
    for g, js, a, o, t0, t1 in evs("名單"):
        for t in np.flatnonzero(trig(o, 0.4)):
            if t >= X["T"] - 60 and o["ry"][t] >= 0.1:
                k = js[X["liq"][t][js]]
                k = k[np.argsort(-np.nan_to_num(F[t][k], nan=-9), kind="stable")[:3]]
                now.append([G["days"][t], g, round(float(o["up"][t]) * 100), round(float(o["ry"][t]) * 100), [G["codes"][j] for j in k], round(float(o["idx"][-1] / o["idx"][min(t + 1, X["T"] - 1)] - 1) * 100, 1)])
    R["now"] = sorted(now)
    flat(R)
    K.OUT.mkdir(parents=True, exist_ok=True)
    (K.OUT / "result.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("ok", len(R["opt"]))


def _go(n):
    return _JOB(n)


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        import research_takeoff_texts as TX
        TX.report_main(run, BASE)
    elif sys.argv[1:] == ["flat"]:
        f = K.OUT / "result.json"
        R = json.loads(f.read_text(encoding="utf-8"))
        flat(R)
        f.write_text(json.dumps(R, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    else:
        calc()
