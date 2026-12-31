#!/usr/bin/env python3
"""題材族群起飛點（takeoff）共用：族群指數、特徵、進場階梯、大行情標記。規格 docs/research/takeoff/prereg.md"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_lib as L  # noqa: E402
import theme_groups as tg  # noqa: E402

warnings.filterwarnings("ignore", category=RuntimeWarning)
OUT = L.D / "takeoff"
G = L.G
X: dict = {}
STAGES = {1: "剛離開低點", 2: "創 60 日相對新高", 3: "創 120 日相對新高", 4: "創 250 日相對新高（現行點火）", 5: "60 天已漲 50%"}
FEATS = {"rs20": "20 天相對漲幅", "rs60": "60 天相對漲幅", "d250": "離一年高", "d750": "離三年高", "volc": "波動收縮（20÷120 日）",
         "ab50": "站上 50 日線比例", "br60": "創 60 日新高比例", "lu10": "10 天內有漲停的比例", "corr": "同漲同跌程度增加",
         "tv": "成交占比 20÷120 日", "f20": "外資 20 天買超比", "t20": "投信 20 天買超比", "mg20": "融資 20 天增減",
         "ry": "營收年增中位數", "racc": "營收加速", "rh12": "營收創 12 個月新高比例", "nw": "新聞則數 20÷120 日"}


def prep(end=None):
    """個股層級的底稿（只算一次）"""
    if X:
        return X
    L.load(end)
    A, C = G["AF"], G["C"]
    T, S = C.shape
    r = np.where(np.abs(G["r1"]) > 0.11, np.nan, G["r1"])
    r = np.where(np.isfinite(C), r, np.nan)
    liq = L.shb(np.nan_to_num(G["val20"]) >= 2e7) & L.shb(np.nan_to_num(L.ff(C)) >= 5)
    mk = np.nanmean(np.where(liq, r, np.nan), 1)
    mk = np.nan_to_num(mk)
    M = np.cumprod(1 + mk)
    lim = np.where(np.array(G["days"]) < "2015-06-01", 0.07, 0.10)[:, None]
    ma50 = pd.DataFrame(A).rolling(50, min_periods=40).mean().to_numpy()
    hi60 = pd.DataFrame(A).rolling(60, min_periods=45).max().to_numpy()
    ins = L.insti()
    V, VAL = np.nan_to_num(G["V"]), np.nan_to_num(G["VAL"])
    has = np.isfinite(ins["f"]).any(1)
    mg = L.margin()["bal"]
    rv = L.revenue()
    yoy, R = rv["yoy"], rv["rev"]
    ry, rh = np.full((T, S), np.nan), np.full((T, S), np.nan)
    rmax12 = pd.DataFrame(R).rolling(12, min_periods=10).max().to_numpy()
    for i, t in sorted(L.rev_days().items()):
        ry[t:], rh[t:] = yoy[i], np.where(np.isfinite(R[i]) & np.isfinite(rmax12[i]), R[i] >= rmax12[i], np.nan)
    news = np.full((T, S), np.nan)
    acc, ds = {}, G["days"]
    for f in sorted(OUT.glob("news_*.json.gz")):
        for d, v in L._gz(f).items():
            k = int(np.searchsorted(ds, d))                       # 假日的新聞算到下一個交易日
            if k < T and v["n"]:
                acc.setdefault(k, []).append(v["c"])
    for k, vs in acc.items():
        news[k] = 0.0
        for v in vs:
            for c, n in v.items():
                j = G["ci"].get(c)
                if j is not None:
                    news[k, j] += n
    X.update(T=T, S=S, r=r, liq=liq, mk=mk, M=M, ex=r - mk[:, None], ab50=np.where(np.isfinite(ma50), A > ma50, np.nan),
             br60=np.where(np.isfinite(hi60), A >= hi60, np.nan), lu=(np.nan_to_num(r) >= lim - 0.006).astype(float), VAL=VAL, V=V,
             TOT=VAL.sum(1), fv=np.where(has[:, None], np.nan_to_num(ins["f"]) * 1000 * np.nan_to_num(C), np.nan),
             tv=np.where(has[:, None], np.nan_to_num(ins["t"]) * 1000 * np.nan_to_num(C), np.nan), mg=mg, ry=ry, rh=rh, news=news,
             lu10=pd.DataFrame((np.nan_to_num(r) >= lim - 0.006).astype(float)).rolling(10, min_periods=1).max().to_numpy())
    return X


def roll(x, n, how="sum", mp=None):
    return getattr(pd.Series(x).rolling(n, min_periods=mp or max(2, int(n * 0.8))), how)().to_numpy()


def lag(x, k):
    y = np.full(len(x), np.nan)
    if k < len(x):
        y[k:] = x[:-k]
    return y


def frame(js, a=0, b=None, full=True):
    """一個族群在 [a, b) 這段的指數與特徵（只用當天以前的資料）"""
    b = b or X["T"]
    s = slice(a, b)
    r, w = X["r"][s][:, js], X["liq"][s][:, js]
    n = (w & np.isfinite(r)).sum(1)
    ok = n >= 3
    g = np.where(ok, np.nanmean(np.where(w, r, np.nan), 1), np.nan)
    first = int(np.argmax(ok)) if ok.any() else len(ok)
    idx = np.cumprod(1 + np.nan_to_num(g))
    idx[:first] = np.nan
    M = X["M"][s]
    rs = idx / M
    o = {"g": g, "idx": idx, "rs": rs, "n": n, "ok": ok, "M": M}
    if not full:
        return o
    W = np.where(w, 1.0, np.nan)
    mean = lambda x: np.nanmean(x[s][:, js] * W, 1)  # noqa: E731
    o["rs20"], o["rs60"] = rs / lag(rs, 20) - 1, rs / lag(rs, 60) - 1
    o["r60"] = idx / lag(idx, 60) - 1
    o["d250"], o["d750"] = idx / roll(idx, 250, "max", 150) - 1, idx / roll(idx, 750, "max", 400) - 1
    o["volc"] = roll(g, 20, "std") / roll(g, 120, "std")
    o["ab50"], o["br60"], o["lu10"] = mean(X["ab50"]), mean(X["br60"]), mean(X["lu10"])
    e = np.where(w, X["ex"][s][:, js], np.nan)
    ge = np.nanmean(e, 1)

    def rho(k):                                                    # 平均兩兩相關（由平均數的變異反推）
        sd = pd.DataFrame(e).rolling(k, min_periods=int(k * 0.8)).std().to_numpy()
        m = np.isfinite(sd).sum(1)
        ss, sv = np.nansum(sd, 1), np.nansum(sd ** 2, 1)
        return (roll(ge, k, "var") * m ** 2 - sv) / np.maximum(ss ** 2 - sv, 1e-12)
    o["corr"] = rho(20) - rho(120)
    val = np.where(w, X["VAL"][s][:, js], 0).sum(1)
    sh = val / np.maximum(X["TOT"][s], 1)
    o["tv"] = roll(sh, 20, "mean") / roll(sh, 120, "mean")
    v20 = np.maximum(roll(val, 20), 1)
    o["f20"], o["t20"] = (roll(np.where(w, X[k][s][:, js], 0).sum(1), 20) / v20 for k in ("fv", "tv"))
    mb = X["mg"][s][:, js]
    mb20 = np.vstack([np.full((20, len(js)), np.nan), mb[:-20]])
    q = np.isfinite(mb) & np.isfinite(mb20) & w
    o["mg20"] = np.where(q.sum(1) >= 2, np.where(q, mb, 0).sum(1) / np.maximum(np.where(q, mb20, 0).sum(1), 1) - 1, np.nan)
    y = X["ry"][s][:, js] * W
    o["ry"] = np.where(np.isfinite(y).sum(1) >= 3, np.nanmedian(y, 1), np.nan)
    o["racc"] = o["ry"] - lag(o["ry"], 63)
    o["rh12"] = mean(X["rh"])
    nw = np.where(w, X["news"][s][:, js], 0).sum(1)
    n120 = roll(nw, 120, "mean")
    o["nw"] = np.where(n120 > 0, (roll(nw, 20, "mean") + 0.05) / (n120 + 0.05), np.nan)
    lo = pd.Series(idx).rolling(120, min_periods=60).min().to_numpy()
    o["up"] = idx / lo - 1
    return o


def first(c, gap):
    """c 成立，而且前 gap 天都沒成立"""
    c = np.nan_to_num(c.astype(float)).astype(bool)
    p = pd.Series(c.astype(float)).rolling(gap, min_periods=1).max().shift(1).fillna(1).to_numpy()
    return c & (p == 0)


def newhigh(x, n):
    return x >= roll(x, n, "max", int(n * 0.9))


def stages(o) -> dict:
    age = np.cumsum(np.isfinite(o["idx"])) > 270
    e = {1: first((o["up"] >= 0.10) & (o["rs60"] < 0), 40), 2: first(newhigh(o["rs"], 60), 40), 3: first(newhigh(o["rs"], 120), 60),
         4: first(newhigh(o["rs"], 250), 120), 5: first(o["r60"] >= 0.5, 60)}
    return {k: v & age & o["ok"] for k, v in e.items()}


def legs(idx, M, gain=1.0, ex=0.5, dd=0.25):
    """大行情：低點→高點，途中回落不超過 dd；回傳 [(低點, 高點)]"""
    out, ok = [], np.flatnonzero(np.isfinite(idx))
    if len(ok) < 100:
        return out
    lo = hi = ok[0]
    for t in ok:
        if idx[t] > idx[hi]:
            hi = t
        if idx[t] <= idx[hi] * (1 - dd) or t == ok[-1]:           # 這一段結束
            seg = np.arange(lo, hi + 1)
            if len(seg) > 1:
                g = idx[hi] / idx[lo] - 1
                if g >= gain and g - (M[hi] / M[lo] - 1) >= ex:
                    out.append((int(lo), int(hi)))
            lo = hi = t
        elif idx[t] < idx[lo]:
            lo = hi = t
    return out


def outcome(o, t):
    """訊號日 t → 隔天收盤買"""
    i, M = o["idx"], o["M"]
    e = t + 1
    if e >= len(i):
        return None
    r = {}
    for k in (20, 60, 120):
        r[f"x{k}"] = (i[e + k] / i[e] - M[e + k] / M[e]) if e + k < len(i) else np.nan
        r[f"a{k}"] = i[e + k] / i[e] - 1 if e + k < len(i) else np.nan
    f = i[e:e + 121]
    r["hit"] = float(f.max() / i[e] - 1 >= 0.5) if len(f) >= 121 or f.max() / i[e] >= 1.5 else np.nan
    r["dn"] = float(i[e:e + 61].min() / i[e] - 1)
    return r


def named():
    return {g: np.array([G["ci"][c] for c in cs if c in G["ci"]]) for g, cs in tg.main_groups().items() if sum(c in G["ci"] for c in cs) >= 3}


def clusters(t, win=120, cut=0.85, lo=4, hi=25):
    """走勢分群：過去 win 天（到 t−1）扣大盤日報酬的相關，平均連結階層分群"""
    from scipy.cluster.hierarchy import fcluster, linkage
    from scipy.spatial.distance import squareform
    w = X["ex"][t - win:t]
    ok = np.flatnonzero((np.isfinite(w).mean(0) >= 0.9) & X["liq"][t - 1])
    z = np.nan_to_num(w[:, ok] - np.nanmean(w[:, ok], 0))
    z /= np.sqrt((z ** 2).sum(0)) + 1e-12
    d = np.clip(1 - z.T @ z, 0, 2)
    np.fill_diagonal(d, 0)
    lab = fcluster(linkage(squareform(d, checks=False), "average"), cut, "distance")
    return [ok[lab == k] for k in np.unique(lab) if lo <= (lab == k).sum() <= hi]


def events_named():
    ev, FR = [], {}
    for g, js in named().items():
        o = frame(js)
        FR[g] = o
        for k, e in stages(o).items():
            for t in np.flatnonzero(e):
                q = outcome(o, t)
                if q:
                    ev.append({"g": g, "k": k, "t": int(t), "d": G["days"][t], **{f: float(o[f][t]) for f in FEATS}, "up": float(o["up"][t]), "r60": float(o["r60"][t]), **q})
    return pd.DataFrame(ev), FR


def events_cluster(start="2012-06-01"):
    ds, T, ev, size = G["days"], X["T"], [], []
    ms = [t for t in range(420, T) if ds[t][:7] != ds[t - 1][:7] and ds[t] >= start]
    for i, t0 in enumerate(ms):
        t1 = ms[i + 1] if i + 1 < len(ms) else T
        cl = clusters(t0)
        size.append((len(cl), sum(len(c) for c in cl)))
        a = max(0, t0 - 760)
        for js in cl:
            o = frame(js, a, min(T, t1 + 125))
            for k, e in stages(o).items():
                for t in np.flatnonzero(e):
                    if t0 <= t + a < t1:
                        q = outcome(o, t)
                        if q:
                            ev.append({"g": "+".join(G["codes"][j] for j in js), "k": k, "t": int(t + a), "d": ds[t + a], **{f: float(o[f][t]) for f in FEATS},
                                       "up": float(o["up"][t]), "r60": float(o["r60"][t]), **q})
    print("走勢分群：每月平均", np.mean([s[0] for s in size]).round(1), "群、", np.mean([s[1] for s in size]).round(0), "檔")
    return pd.DataFrame(ev)


def mt(x, d):
    """用月份當樣本的平均與 t"""
    m = pd.Series(np.asarray(x, float)).groupby(np.asarray([s[:7] for s in d])).mean().dropna()
    return (float(np.nanmean(x)), float(m.mean() / (m.std() / np.sqrt(len(m)))) if len(m) > 2 else np.nan)


# ------------------------------------------------------------------ 策略
def member_feats():
    if "MF" in X:
        return X["MF"]
    A = G["AF"]
    hi = pd.DataFrame(A).rolling(250, min_periods=150).max().to_numpy()
    X["MF"] = {"r60": L.ret(60), "d250": A / hi - 1, "racc": X["ry"] - L.sh(X["ry"], 63)}
    return X["MF"]


def group_events(kind, start="2012-06-01"):
    """[(族群名, 成員, 在全期的起點 a, frame)]；走勢版每月重分群，訊號只認當月"""
    if kind == "名單":
        return [(g, js, 0, frame(js), 0, X["T"]) for g, js in named().items()]
    ds, T, out = G["days"], X["T"], []
    ms = [t for t in range(420, T) if ds[t][:7] != ds[t - 1][:7] and ds[t] >= start]
    for i, t0 in enumerate(ms):
        t1 = ms[i + 1] if i + 1 < len(ms) else T
        a = max(0, t0 - 760)
        for js in clusters(t0):
            out.append(("+".join(G["codes"][j] for j in js), js, a, frame(js, a, min(T, t1 + 250)), t0, t1))
    return out


def signal(evs, ks=(2, 3, 4), d250=-0.05, racc=0.0, sel="score", top=3, extra=None, cutma=50):
    """→ S 訊號、分數、cut（族群跌破自己的 50 日線）、每筆訊號的族群名"""
    F = member_feats()
    T, S_ = X["T"], X["S"]
    S, sc, cut = np.zeros((T, S_), bool), np.full((T, S_), np.nan), np.zeros((T, S_), bool)
    who, ne = {}, []
    for g, js, a, o, t0, t1 in evs:
        e = np.zeros(len(o["idx"]), bool)
        st = o.setdefault("_st", None) or stages(o)
        o["_st"] = st
        for k in ks:
            e |= st[k]
        if d250 is not None:
            e &= np.nan_to_num(o["d250"], nan=-9) >= d250
        if racc is not None:
            e &= np.nan_to_num(o["racc"], nan=-9) > racc
        if extra is not None:
            e &= extra(o, a)
        below = o["idx"] < roll(o["idx"], cutma, "mean")
        for u in np.flatnonzero(e):
            t = u + a
            if not (t0 <= t < t1):
                continue
            q = js[X["liq"][t][js] & np.isfinite(G["C"][t][js])]
            if len(q) < 3:
                continue
            rk = {k: pd.Series(F[k][t][q]).rank(pct=True).fillna(0).to_numpy() for k in F}
            v = {"score": rk["r60"] + rk["d250"] + rk["racc"], "r60": rk["r60"], "low": -rk["r60"], "all": np.zeros(len(q))}[sel]
            pick = q if sel == "all" else q[np.argsort(-v, kind="stable")[:top]]
            S[t, pick] = True
            sc[t, pick] = np.nan_to_num(o["racc"][u]) + 0.001 * np.array([v[list(q).index(j)] for j in pick])
            ne.append((g, t))
            for j in pick:
                who[(t, int(j))] = g
            z = min(T, a + len(below))
            for j in pick:
                nx = min(z, t + 260)
                cut[t + 1:nx, j] = below[t + 1 - a:nx - a]
    return S, sc, cut, who, ne


def sim(sg, H=60, N=10, cut=True, start="2012-06-01", **k):
    S, sc, c, who, _ = sg
    s = L.Sig(S, sc, H, lag=1)
    r = L.slots(s, N, start, cut=c if cut else None, **k)
    return r
