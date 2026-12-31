#!/usr/bin/env python3
"""個股即將起漲（launch）：以使用者 2026-12-31 的個股起漲日為標準答案。calc → data/research/launch/result.json；report → docs/research/sw_launch.md"""
from __future__ import annotations

import multiprocessing as mp
import sys

from research_launch_lib import *  # noqa: F403
from research_launch_lib import CONDS, G, IS0, IS1, K, L, OOS, OUT, USER, X, dates, feats, future, groups, ignite, json, np, pd, score
import bt.validate as V

BASE = {"th": 9, "H": 60, "N": 10, "gap": 20}
RECENT = "2024-07-01"
C0: dict = {}


def fst(S, n=20):
    """前 n 天沒出過"""
    p = pd.DataFrame(L.sh(S.astype(float))).rolling(n, min_periods=1).max().to_numpy()
    return S & ~(np.nan_to_num(p) > 0)


def setup():
    if not C0:
        K.prep()
        F = feats()
        future()
        a, g = ignite()
        C0.update(sc=score(), a=a, g=g, D=np.array(G["days"]), rank=score() + np.nan_to_num(F["gshare"]))
    return C0


def run(p, cost_mult=1.0, seed=None, S=None, start=IS0, end=None, rnd=None, lag=1, sc=None, **k):
    c = setup()
    S = fst(c["sc"] >= p["th"], p["gap"]) if S is None else S
    s = L.Sig(S, c["rank"] if sc is None else sc, p["H"], lag=lag)
    if seed is not None:
        s = L.permuted(s, seed)
    r = L.slots(s, p["N"], start, end, cost_mult, rnd=rnd, **k)
    if seed is None:
        r.extra["curves"] = {"0050 含息": {d: v for d, v in L.bench_0050().items() if d >= start}}
    return r


def two(S=None, n=7, p=BASE, **k):
    """各期間 [夏普, 年化, 回撤, 筆數, 每筆, 隨機順序中位夏普, 隨機順序中位年化]"""
    o = {}
    for nm, a, b in (("is", IS0, IS1), ("oos", OOS, None), ("new", RECENT, None), ("full", IS0, None)):
        m = [V.metrics(run(p, S=S, start=a, end=b, rnd=r, **k)) for r in [None] + list(range(1, n + 1))]
        t = m[0].get("trades") or {}
        o[nm] = [round(float(v), 2) for v in (m[0]["sharpe"], V.annual(m[0]), m[0]["mdd"], t.get("n") or 0, t.get("avg") or 0,
                                              np.median([z["sharpe"] for z in m[1:]]), np.median([V.annual(z) for z in m[1:]]))]
    return o


PER = (("is", IS0, IS1), ("mid", OOS, "2024-06-30"), ("new", RECENT, "2099"))


def hit(S, mask=None):
    """訊號隔天收盤買：60 天內最高漲 ≥50% 的比例、60 天後贏全市場、t、中位最深跌幅"""
    c, f, o = setup(), future(), {}
    q0 = S & G["U"] & np.isfinite(f["mx"])
    if mask is not None:
        q0 = q0 & mask[None, :]
    for nm, a, b in PER:
        I = np.where(q0 & ((c["D"] >= a) & (c["D"] <= b))[:, None])
        n = len(I[0])
        if n < 5:
            o[nm] = {"n": n}
            continue
        m, t = K.mt(f["x"][I], pd.Series(c["D"][I[0]]))
        o[nm] = {"n": n, "hit": round(float(np.mean(f["mx"][I] >= 0.5)) * 100, 1), "x": round(float(np.nanmean(f["x"][I])) * 100, 1), "t": round(float(t), 1),
                 "med": round(float(np.nanmedian(f["ret"][I])) * 100, 1), "dn": round(float(np.nanmedian(f["mn"][I])) * 100, 1)}
    return o


def sets():
    c = setup()
    sc, a, g = c["sc"], c["a"], c["g"]
    return {"A": fst(sc >= 9), "B": fst(sc >= 8), "C": (sc >= 8) & a & g}


def others():
    """現有策略的進場條件在日線上重算"""
    import research_climb as RC
    RC.N.load() if hasattr(RC.N, "load") else None
    s = RC.signal(RC.FINAL)
    if list(RC.G["days"]) != list(G["days"]):                     # 兩邊剔除的日期不同 → 依日期對齊
        ix = {d: i for i, d in enumerate(RC.G["days"])}
        cx = {q: i for i, q in enumerate(RC.G["codes"])}
        z = np.zeros((len(G["days"]), len(G["codes"])), bool)
        jj = [(j, cx[q]) for j, q in enumerate(G["codes"]) if q in cx]
        for t, d in enumerate(G["days"]):
            if d in ix:
                z[t, [j for j, _ in jj]] = s[ix[d], [k for _, k in jj]]
        s = z
    F = feats()
    top = (-np.nan_to_num(X["VAL"])).argsort(1).argsort(1) < 50
    nh = top & (F["d250"] > 0) & (np.nan_to_num(F["r1"]) >= 0.04) & (F["vr"] >= 2)
    ti = np.zeros(s.shape, bool)
    for _, js in groups().items():
        if len(js) >= 3:
            o = K.frame(js)
            e = K.stages(o)[4]
            ti[np.ix_(np.flatnonzero(e), js)] = True
    return {"量價齊揚": s, "創新高突破日": nh, "族群點火": ti}


FACETS = ("技術", "量價", "基本面", "籌碼", "族群")


def users(ot):
    c, F, f, S = setup(), feats(), future(), sets()
    D, A = c["D"], G["AF"]
    rows = []
    for nm, d, inf, js in dates():
        t = int(np.searchsorted(D, d))
        for j in js:
            def near(s, lo=30, hi=10):
                u = np.flatnonzero(s[max(0, t - lo):t + hi + 1, j]) + max(0, t - lo)
                if not len(u):
                    return None
                u = int(u[np.argmin(np.where(u <= t, t - u, u - t + 0.5))])                # 離起漲日最近的一次
                return [u - t, round(float(A[u, j] / A[t, j] - 1) * 100)]
            met = lambda u: [i for i, (_, _, k, v) in enumerate(CONDS) if np.nan_to_num(F[k][u, j], nan=-9) >= v]  # noqa: E731
            g_ = lambda k, u=t: None if not np.isfinite(F[k][u, j]) else round(float(F[k][u, j]), 3)  # noqa: E731
            e = min(X["T"] - 1, t + 60)
            rows.append({"g": nm, "d": d, "inf": inf, "c": G["codes"][j], "r1": g_("r1"), "vr": g_("vr"), "d250": g_("d250", t - 1), "up120": g_("up120", t - 1), "r20": g_("r20", t - 1),
                         "volc": g_("volc", t - 1), "ry": g_("ry"), "racc": g_("racc"), "f20": g_("f20", t - 1), "t20": g_("t20", t - 1), "f5": g_("f5", t - 1), "mg20": g_("mg20", t - 1),
                         "gn7": g_("gn7"), "gshare": g_("gshare"), "g60": g_("g60", t - 1), "nw": g_("nw", t - 1), "nw0": g_("nw"), "score": [int(c["sc"][t + k, j]) for k in (-20, -10, -5, -1, 0)],
                         "met": met(t - 1), "a": bool(c["a"][t, j]), "g_ig": bool(c["g"][t, j]), "mx": round(float(np.nanmax(A[t + 1:e + 1, j]) / A[t, j] - 1) * 100), "days": e - t,
                         "A": near(S["A"]), "B": near(S["B"]), "C": near(S["C"]), **{k: near(v) for k, v in ot.items()}})
    return rows


def path(R):
    """10 個格子的運氣：2024-07 後的夏普，看是重新起跑、延續舊持股，還是所有訊號平均買"""
    c, S = setup(), sets()

    def sh(eq, a, b="9"):
        x = pd.Series({d: v for d, v in eq.items() if a <= d <= b})
        q = x.pct_change().dropna()
        return [round(float(q.mean() / q.std() * 245 ** 0.5), 2), round(float((x.iloc[-1] / x.iloc[0]) ** (245 / len(x)) - 1) * 100, 1), round(float((x / x.cummax() - 1).min()) * 100, 1)]
    A = G["AF"]
    r = A / L.sh(A) - 1
    R["path"] = {"cont": sh(run(BASE).eq, RECENT), "all": {}}
    for k, v in S.items():
        H = L.shb(L.b(L.rs(L.Sig(v, None, 60, lag=1).entries().astype(float), 60, "max", 1)))
        q = np.nan_to_num(np.nanmean(np.where(H & np.isfinite(r), r, np.nan), 1)) - 0.00471 / 60
        eq = dict(zip(G["days"], np.cumprod(1 + q)))
        R["path"]["all"][k] = {n: sh(eq, a, b) for n, a, b in PER} | {"n": round(float(H[c["D"] >= RECENT].sum(1).mean()))}


def news_part(R):
    """新聞則數：只影響清單的兩個欄位和訊號分組，不影響策略"""
    F, S = feats(), sets()
    if np.isfinite(X["news"]).any():
        nw = F["nw"]
        has = np.isfinite(nw)
        R["news"] = {k: {"冷（≤1 倍）": hit(v & has & (nw <= 1)), "熱（1～3 倍）": hit(v & has & (nw > 1) & (nw < 3)), "爆（≥3 倍）": hit(v & has & (nw >= 3))} for k, v in S.items()}
        t_ = {(nm, G["codes"][j]): (int(np.searchsorted(G["days"], d)), j) for nm, d, _, js in dates() for j in js}
        for u in R["users"]:
            t, j = t_[(u["g"], u["c"])]
            u["nw"], u["nw0"] = (None if not np.isfinite(nw[k, j]) else round(float(nw[k, j]), 3) for k in (t - 1, t))


def _job(q):
    nm, S, k = q
    return nm, two(S, **k)


def calc():
    c = setup()
    F, f, D, U = feats(), future(), c["D"], G["U"]
    sc, a, g = c["sc"], c["a"], c["g"]
    S = sets()
    listed = np.zeros(X["S"], bool)
    lg = np.zeros(X["S"], bool)
    for _, _, _, js in dates():
        listed[js] = True
    for _, js in groups().items():
        if listed[js].any():
            lg[js] = True
    R = {"last": G["days"][-1], "n": X["S"], "conds": [[x[0], x[1]] for x in CONDS]}
    R["users"] = users(others())
    one = np.ones_like(U)
    R["tab"] = {"全部股票每天": hit(one), **{f"分數 {s}": hit(sc == s) for s in range(11)}, "自己漲 ≥7%": hit(a), "同族群齊漲": hit(g), "自己漲＋同族齊漲": hit(a & g),
                "自己漲＋同族齊漲＋分數 ≤5": hit(a & g & (sc <= 5)), "自己漲＋同族齊漲＋分數 6～7": hit(a & g & (sc >= 6) & (sc <= 7)), **{k: hit(v) for k, v in S.items()}}
    R["nolist"] = {k: {"stock": hit(v, ~listed), "group": hit(v, ~lg)} for k, v in S.items()}
    fires = {"每天": (np.arange(len(D)) % 5 == 0)[:, None] & U, "點火日": a & g}
    R["cond"] = {nm: {} for nm in fires}
    for nm, s in fires.items():
        for i, (_, t, k, v) in enumerate(CONDS):
            m = np.nan_to_num(F[k], nan=-9) >= v
            R["cond"][nm][t] = {"yes": hit(s & m), "no": hit(s & ~m)}
    mk = {"全市場等權在 60 日線上": X["mk60"] > 0, "過半股票在 50 日線上": X["br"] >= 0.5}
    R["mkt"] = {n: {k: {"yes": hit(v & m[:, None]), "no": hit(v & ~m[:, None])} for k, v in S.items()} for n, m in mk.items()}
    ev = {n: x for n, x in (("融資 20 天增 ≥10%", F["mg20"] >= 0.1), ("量 ≥ 20 日均量 2 倍", F["vr"] >= 2), ("離一年高 3% 內或創新高", F["d250"] >= -0.03), ("波動收縮（20 日 < 120 日的 0.9）", F["volc"] < 0.9), ("外資 5 天買超 ≥5%", F["f5"] >= 0.05))}
    R["extra"] = {n: {k: {"yes": hit(v & m), "no": hit(v & ~m)} for k, v in S.items()} for n, m in ev.items()}
    news_part(R)
    # 同一天其他股票
    R["sameday"] = []
    for d in sorted({x["d"] for x in R["users"]}):
        t = int(np.searchsorted(D, d))
        u = U[t] & np.isfinite(f["mxp"][t])
        z = lambda m: [int((u & m).sum()), int((u & m & (f["mxp"][t] >= 0.5)).sum())]  # noqa: E731
        R["sameday"].append({"d": d, "days": min(60, X["T"] - 2 - t), "mk60": round(X["mk60"][t] * 100, 1), "mk20": round(X["mk20"][t] * 100, 1), "br": round(X["br"][t] * 100), "all": z(one[t]), "a": z(a[t]),
                             "s8": z(sc[t] >= 8), "C": z(S["C"][t]), "listed": z(listed)})
    # 大漲股有多少被抓到：60 天內漲一倍的起點（同一檔 120 天算一次），前 20～後 10 天有沒有訊號
    R["recall"] = {}
    big = (f["mx"] >= 1.0) & U
    for nm, s0, s1 in PER:
        E = np.argwhere(fst(big, 120) & ((D >= s0) & (D <= s1))[:, None])
        R["recall"][nm] = {"n": len(E), **{k: round(float(np.mean([v[max(0, t - 20):t + 11, j].any() for t, j in E])) * 100, 1) for k, v in S.items()},
                           **{k + "_base": round(float(np.nanmean(np.where(U, L.sh(L.rs(v.astype(float), 31, "max", 1), -10), np.nan)[(D >= s0) & (D <= s1)])) * 100, 1) for k, v in S.items()}}
    wr = lambda v: [round(float((v[(D >= OOS)] & U[D >= OOS]).sum(1).mean()), 1), round(float(((v[(D >= OOS)] & U[D >= OOS]).sum(1) > 0).mean()) * 100)]  # noqa: E731
    R["perday"] = {k: wr(v) for k, v in S.items()} | {"池8": wr(sc >= 8), "池9": wr(sc >= 9)}
    # 機器學習天花板
    from sklearn.ensemble import HistGradientBoostingClassifier as HG
    nms = [k for k in F if k not in ("nw", "gfirst")]
    Z = np.stack([F[k] for k in nms], -1).astype(np.float32)
    ok = U & np.isfinite(f["x"]) & np.isfinite(f["mx"])
    tr = ok & ((D >= IS0) & (D <= "2019-09-30"))[:, None]
    tr[np.arange(len(D)) % 5 != 0] = False
    P = np.full(U.shape, np.nan)
    P[U] = HG(max_iter=150, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=300, l2_regularization=5, random_state=0).fit(Z[tr], f["x"][tr] >= 0.15).predict_proba(Z[U])[:, 1]
    pr = pd.DataFrame(P).rank(axis=1, pct=True).to_numpy()
    ML = fst(pr >= 0.99)
    R["ml"] = {"前 1%": hit(pr >= 0.99), "前 5%": hit(pr >= 0.95), "分數 ≥9 的比例": round(float((sc >= 9)[U & (D >= OOS)[:, None]].mean()) * 100, 1)}
    # 策略：主版、改法
    mg, bg = np.r_[False, X["mk60"][:-1] > 0], X["mk60"] > 0
    del mg
    H = lambda **k: {**BASE, **k}  # noqa: E731
    A, B, C = S["A"], S["B"], S["C"]
    tr2 = {"p": H(H=120), "trail": 0.2}
    J = [("A", A, {}), ("B", B, {}), ("C", C, tr2)]
    J += [(f"門檻 {t} 分", fst(sc >= t), {}) for t in (6, 7, 10)]
    J += [(f"抱 {h} 天", A, {"p": H(H=h)}) for h in (20, 40, 90, 120)]
    J += [(f"停損 {int(s * 100)}%", A, {"stop": s}) for s in (0.1, 0.15, 0.2)] + [(f"高點回落 {int(s * 100)}%", A, {"p": H(H=120), "trail": s}) for s in (0.15, 0.2, 0.3)]
    J += [(f"同時 {n} 檔", A, {"p": H(N=n)}) for n in (5, 15, 20)] + [("隔天開盤買", A, {"entry": "open"}), ("當天收盤買", A, {"lag": 0})]
    J += [(f"前 {n} 天沒到過", fst(sc >= 9, n), {}) for n in (5, 60, 120)] + [("全市場等權在 60 日線上才買", A, {"gate": bg})]
    J += [(f"同產業最多 {n} 檔", A, {"maxind": n}) for n in (2, 3)]
    J += [("排序：成交金額大", A, {"sc": X["VAL"]}), ("排序：60 天漲最多", A, {"sc": F["r60"]}), ("排序：營收年增最高", A, {"sc": F["ry"]})]
    J += [(f"拿掉「{x[1]}」", fst(score(i) >= 8), {}) for i, x in enumerate(CONDS)]
    late = lambda n, s: L.shb(s, n)  # noqa: E731
    J += [(f"晚 {n} 天買", late(n, A), {}) for n in (1, 2, 5, 10)]
    w20 = L.b(L.rs(A.astype(float), 20, "max", 1))
    J += [("到 9 分後 20 天內等點火才買", fst(w20 & a), {}), ("到 9 分後 20 天內等回檔 5% 才買", fst(w20 & (F["d60"] <= -0.05) & (F["d60"] >= -0.15)), {})]
    J += [("拿掉清單股票", A & ~listed[None, :], {}), ("拿掉清單整個族群", A & ~lg[None, :], {}), ("機器學習前 1%", ML, {}), ("滑價每邊多 0.15%", A, {"slip": 0.003}), ("只看營收兩項＋離一年高", fst((np.nan_to_num(F["ry"], nan=-9) >= 0.1) & (np.nan_to_num(F["racc"], nan=-9) >= 0.05) & (F["d250"] >= -0.1)), {})]
    J += [("當天漲 ≥7% 的不買", A & ~a, {}), ("只買當天漲 ≥7% 的", A & a, {}), ("成交額 ≥ 2 億", A & (np.nan_to_num(G["val20"]) >= 2e8), {})]
    global _J
    _J = J
    with mp.get_context("fork").Pool(4) as pool:
        R["opt"] = dict(pool.imap(_w, range(len(J)), chunksize=1))
    # 實務攻防
    r = run(BASE)
    t = pd.DataFrame(r.trades)
    top = t.ret.sort_values(ascending=False)
    k5 = max(1, len(t) // 20)
    E = A & U & (D >= IS0)[:, None]
    nx = lambda x: L.sh(x, -1)  # noqa: E731
    ind = L.revenue()["ind"]
    v20 = [G["val20"][int(np.searchsorted(D, x["in"])) - 1, G["ci"][x["code"]]] for x in r.trades]
    lucky = [V.metrics(run(BASE, rnd=i)) for i in range(1, 21)]
    lo = [V.metrics(run(BASE, start=OOS, rnd=i)) for i in range(1, 21)]
    ra = V.metrics(r)
    rets = {d: v for d, v in zip(list(r.eq)[1:], np.diff(np.log(list(r.eq.values()))))}
    e2 = list(r.eq.items())
    rets = {e2[i][0]: e2[i][1] / e2[i - 1][1] - 1 for i in range(1, len(e2))}
    b = L.bench_0050()

    def bs(s, e):
        x = pd.Series({d: v for d, v in b.items() if s <= d <= e})
        q = x.pct_change().dropna()
        return [round(q.mean() / q.std() * 245 ** 0.5, 2), round(((x.iloc[-1] / x.iloc[0]) ** (245 / len(x)) - 1) * 100, 1), round((x / x.cummax() - 1).min() * 100, 1)]
    R["fight"] = {"top5share": round(float(top[:k5].sum() / t.ret.sum()) * 100), "avg_wo_top5": round(float(top[k5:].mean()) * 100, 2), "sig": int(E.sum()), "limit": int((E & nx((G["C"] >= G["lu"]).astype(float)).astype(bool)).sum()),
                  "v20med": round(float(np.median(v20)) / 1e8, 2), "v20p10": round(float(np.quantile(v20, 0.1)) / 1e8, 2), "ind": pd.Series([ind.get(x, "?") for x in t.code]).value_counts().head(5).to_dict(),
                  "luck": [round(float(np.quantile([m[k] for m in lucky], q)), 2) for k, q in (("sharpe", 0.1), ("sharpe", 0.5), ("mdd", 0.5), ("mdd", 0.0))],
                  "luck_oos": [round(float(np.quantile([m["sharpe"] for m in lo], q)), 2) for q in (0.1, 0.5, 0.9)],
                  "alpha": L.alpha(rets, b), "alpha_oos": L.alpha({d: v for d, v in rets.items() if d >= OOS}, b), "alpha_new": L.alpha({d: v for d, v in rets.items() if d >= RECENT}, b),
                  "bench": {"full": bs(IS0, "2099"), "is": bs(IS0, IS1), "oos": bs(OOS, "2099"), "new": bs(RECENT, "2099")}, "yr_n": round(len(t) / 14.5), "sh": ra["sharpe"], "worst": round(float(t.ret.min()) * 100, 1), "best": round(float(t.ret.max()) * 100, 1),
                  "gap": None}
    # 波動相同的對照：同一天、波動十分位相同的股票之後 60 天
    dec = np.ceil(pd.DataFrame(np.where(U, F["amp"], np.nan)).rank(axis=1, pct=True).to_numpy() * 10)
    o = {}
    for nm, s0, s1 in PER:
        for k, v in S.items():
            I = np.argwhere(v & U & np.isfinite(f["mx"]) & ((D >= s0) & (D <= s1))[:, None])
            h_, x_ = [], []
            for t_, j in I[:: max(1, len(I) // 1500)]:
                m = (dec[t_] == dec[t_, j]) & U[t_] & np.isfinite(f["mx"][t_])
                h_.append(np.mean(f["mx"][t_][m] >= 0.5))
                x_.append(np.nanmean(f["x"][t_][m]))
            o.setdefault(k, {})[nm] = [round(float(np.mean(h_)) * 100, 1), round(float(np.mean(x_)) * 100, 1)]
    R["samevol"] = o
    # 最近的名單
    T = X["T"]
    mg_ = {G["codes"][j]: k for k, js in groups().items() for j in js}
    now = {}
    for k, v in S.items():
        for t_, j in np.argwhere(v[T - 10:] & U[T - 10:]):
            t_ += T - 10
            now.setdefault(k, []).append([G["days"][t_], G["codes"][j], mg_.get(G["codes"][j], ""), int(sc[t_, j]), round(float(G["AF"][-1, j] / G["AF"][t_, j] - 1) * 100, 1)])
    R["now"] = now
    # 每年：主版訊號命中
    R["yr"] = {}
    for y in range(2012, 2027):
        m = np.array([d[:4] == str(y) for d in D])[:, None]
        for k, v in S.items():
            q = v & U & m & np.isfinite(f["mx"])
            if q.sum() >= 5:
                R["yr"].setdefault(k, {})[y] = [int(q.sum()), round(float((f["mx"][q] >= 0.5).mean()) * 100, 1), round(float(np.nanmean(f["x"][q])) * 100, 1)]
    path(R)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "result.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=lambda z: z.item() if hasattr(z, "item") else str(z)), encoding="utf-8")
    print("ok", len(R["opt"]))


_J: list = []


def _w(i):
    return _job(_J[i])


if __name__ == "__main__":
    if sys.argv[1:] == ["report"]:
        import research_launch_texts as TX
        TX.report_main(run, BASE)
    elif sys.argv[1:] == ["patch"]:
        R_ = json.loads((OUT / "result.json").read_text(encoding="utf-8"))
        path(R_)
        news_part(R_)
        (OUT / "result.json").write_text(json.dumps(R_, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    else:
        calc()
