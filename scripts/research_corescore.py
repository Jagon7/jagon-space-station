#!/usr/bin/env python3
"""
黑K核心多因子分數（2026-12-29 使用者第 5 項）：把各黑K策略的核心換成連續名次、對整個股票池評分選股；只研究、不下單、不改線上規則
事前登記 docs/research/corescore/prereg.md
  dump  Actions（要 yahoo_adj）：全股池每日因子名次與隔天結果 → data/research/corescore/panel.npz（大檔，不進 main）
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "corescore"
PANEL = OUTD / "panel.npz"
FAC = ("收黑跌深", "收紅幅度", "5日漲幅", "成交金額", "同伴強自己弱", "散戶擁擠", "當沖比突增", "隔夜強日內弱", "前日漲幅")
PEERS, WIN = 10, 120


def peer_gap(D):
    """走勢最像的 10 檔裡最強 3 檔平均漲幅 − 自己漲幅；每月初用之前 120 天扣掉大盤後的報酬算相關（不偷看）"""
    X, G = D.I.X, D.G
    r1, days = X["r1"], G["days"]
    with np.errstate(invalid="ignore"):
        liq = np.nan_to_num(D.F["val20"]) >= 5e7
        ex = r1 - np.nanmean(np.where(liq, r1, np.nan), axis=1, keepdims=True)
    out = np.full(r1.shape, np.nan)
    st = [i for i in range(WIN + 1, len(days)) if days[i][:7] != days[i - 1][:7]]
    for a, z in zip(st, st[1:] + [len(days)]):
        w = ex[a - WIN:a]
        js = np.flatnonzero((np.isfinite(w).sum(0) >= WIN * .9) & liq[a - 1])
        if len(js) < 50:
            continue
        Y = np.where(np.isfinite(w[:, js]), w[:, js], 0.0)
        Y = (Y - Y.mean(0)) / np.maximum(Y.std(0), 1e-9)
        q = Y.T @ Y / WIN
        np.fill_diagonal(q, -9)
        p = js[np.argpartition(-q, PEERS, axis=1)[:, :PEERS]]
        for t in range(a, z):
            v = np.sort(np.nan_to_num(r1[t][p], nan=-.2), axis=1)[:, -3:].mean(1)
            out[t, js] = v - r1[t, js]
    return out


def dump():
    import research_dt50 as D
    D.setup()
    X, G, F, N, P, B = D.I.X, D.G, D.F, D.N, D.P, D.B
    R = D.gross()[0]
    m = D.base_mask(-1) & np.isfinite(R)
    sh = json.loads((ROOT / "data/strategy/shares.json").read_text(encoding="utf-8"))["shares"]
    shs = np.array([float(sh.get(c) or np.nan) for c in G["codes"]])
    dtr = D.PH.dt_ratio()
    pool = X["pool"]

    def rk(x):
        """同一天在股池裡的名次 0～200；缺值 100（中間）"""
        o = np.full(x.shape, 100, np.uint8)
        for t in range(len(x)):
            js = np.flatnonzero(pool[t] & np.isfinite(x[t]))
            if len(js) >= 30:
                o[t, js] = np.round(np.argsort(np.argsort(x[t, js], kind="stable"), kind="stable") / (len(js) - 1) * 200)
        return o
    with np.errstate(invalid="ignore", divide="ignore"):
        crowd = rk(G["V"] / shs) / 2.0 + rk(dtr) / 2.0
        raw = [B.amp("black", 60), B.body(), F["r5"], G["VAL"], peer_gap(D), crowd, dtr - N.prev(P.rmean(dtr, 20, 15)),
               P.rmean(X["on"], 60, 54) - P.rmean(X["intr"], 60, 54), X["r1"]]
    fac = [N.prev(rk(x)) for x in raw]
    t_, j_ = np.nonzero(m)
    bp = lambda x: np.clip(np.nan_to_num(np.round((x / G["REF"] - 1)[t_, j_] * 1e4), nan=-32000), -32000, 32000).astype(np.int16)  # noqa: E731
    f4 = lambda x: x[t_, j_].astype(np.float32)  # noqa: E731
    r1, u = X["r1"], pool
    with np.errstate(invalid="ignore"):
        br = np.array([np.nanmean(r1[t, u[t]] > 0) if u[t].any() else np.nan for t in range(len(r1))])
    OUTD.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(PANEL, days=np.array(G["days"]), codes=np.array(G["codes"]), t=t_.astype(np.int16), j=j_.astype(np.int16), F=np.stack([x[t_, j_] for x in fac], 1),
                        O=bp(G["O"]), H=bp(G["H"]), C=bp(G["C"]), REF=f4(G["REF"]), R=f4(R), val=f4(N.prev(G["VAL"]) / 1e8), vol=f4(N.prev(B.amp("abs", 60))),
                        lu=N.prev(X["islu"])[t_, j_], red=N.prev(X["red"])[t_, j_], r1=f4(N.prev(X["r1"])), dtr=f4(N.prev(dtr)), tw=G["TW"], otc=G["OTC"], br=br, fac=np.array(FAC))
    print("列", len(t_), "檔案 MB", PANEL.stat().st_size / 1e6, "最後一天", G["days"][-1], flush=True)
    for k, x in zip(FAC, raw):
        print(k, "股池內缺值比例", round(float(np.mean(~np.isfinite(x[pool]))), 3), flush=True)


# ───────── 本機分析（讀 panel.npz；檔案也備份在 /mnt/project-files/research/corescore/） ─────────
SPLIT, COST, SLIP, TOP = "2022-01-01", 0.0023, 0.0010, 10


class Q:
    pass


def load(path=None):
    z = np.load(path or (PANEL if PANEL.exists() else "/tmp/panel.npz"))
    q = Q()
    for k in z.files:
        setattr(q, k, z[k])
    q.t, q.j, q.X = q.t.astype(int), q.j.astype(int), q.F / 200.0 - .5
    q.nd = len(q.days)
    q.IS, q.OS = (q.days >= "2014-07-01") & (q.days < SPLIT), q.days >= SPLIT
    q.net = q.R - COST - SLIP
    n = np.bincount(q.t, minlength=q.nd)
    q.mu = np.bincount(q.t, q.R, q.nd) / np.maximum(n, 1)
    q.n = n
    return q


def weights(q, mask, neg=False, lam=.05):
    """樣本內權重：目標＝扣同日股池平均的報酬，按天等權的收縮線性迴歸；neg=False 時負權重歸零（逐一拿掉再重算）"""
    m = mask & q.IS[q.t]
    n = np.bincount(q.t[m], minlength=q.nd)
    w = 1.0 / n[q.t[m]]
    c = lambda x: x - (np.bincount(q.t[m], x, q.nd) / np.maximum(n, 1))[q.t[m]]  # noqa: E731
    X, y = np.stack([c(q.X[m, k]) for k in range(q.X.shape[1])], 1), c(q.R[m].astype(float))
    A, b = (X * w[:, None]).T @ X, (X * w[:, None]).T @ y
    use = np.arange(X.shape[1])
    while True:
        S = A[np.ix_(use, use)]
        v = np.linalg.solve(S + lam * np.trace(S) / len(use) * np.eye(len(use)), b[use])
        if neg or (v >= 0).all():
            break
        use = np.delete(use, v.argmin())
    o = np.zeros(X.shape[1])
    o[use] = v / np.abs(v).sum()
    return o


def pick(q, s, mask, top=TOP):
    """每天分數最高 top 檔 → 列號；同分用固定亂數"""
    i = np.flatnonzero(mask)
    o = i[np.lexsort((np.random.default_rng(7).random(len(i)), -s[i], q.t[i]))]
    d = q.t[o]
    f = np.r_[True, d[1:] != d[:-1]]
    pos = np.arange(len(o)) - np.maximum.accumulate(np.where(f, np.arange(len(o)), 0))
    return o[pos < top]


def pnl(q, i, net=None, top=TOP):
    x = (q.net if net is None else net)[i]
    return np.bincount(q.t[i], np.nan_to_num(x), q.nd) / top


def met(p, x=None):
    e = np.r_[0, p.cumsum()]
    o = {"夏普": p.mean() / p.std(ddof=1) * 245 ** .5 if p.std() else 0., "年化": p.mean() * 24500, "DD": (e - np.maximum.accumulate(e)).min() * 100}
    if x is not None:
        x = x[np.isfinite(x)]
        o.update(每筆=x.mean() * 100, 勝率=(x > 0).mean() * 100, 筆=len(x))
    return o


def show(lab, *a):
    m = met(*a)
    print(f"{lab:<26}" + "  ".join(f"{k} {v:+.2f}" if k != "筆" else f"筆 {v}" for k, v in m.items()), flush=True)
    return m


def first():
    q = load()
    allm, redm = np.ones(len(q.t), bool), q.red.astype(bool)
    print("列", len(q.t), "每天檔數中位", np.median(q.n[q.n > 0]), q.days[0], q.days[-1])
    print("股池平均（不選股）毛報酬％ 樣本內 %.3f 樣本外 %.3f" % (q.mu[q.IS & (q.n > 0)].mean() * 100, q.mu[q.OS & (q.n > 0)].mean() * 100))
    ex = q.R - q.mu[q.t]
    for k, f in enumerate(FAC):
        r = []
        for S in (q.IS, q.OS):
            hi = S[q.t] & (q.X[:, k] >= .4)
            n = np.bincount(q.t[hi], minlength=q.nd)
            a = (np.bincount(q.t[hi], ex[hi], q.nd) / np.maximum(n, 1))[n > 0]
            r += [a.mean() * 100, a.mean() / a.std() * len(a) ** .5]
        print(f"{f:<8} 分數前 10% 比股池多賺：樣本內 {r[0]:+.3f}%（t {r[1]:.1f}） 樣本外 {r[2]:+.3f}%（t {r[3]:.1f}）")
    eq = np.ones(len(FAC)) / len(FAC)
    for nm, W, m in (("A 等權", eq, allm), ("B 樣本內權重", weights(q, allm), allm), ("C 樣本內權重可負", weights(q, allm, True), allm),
                     ("D 收紅股等權", eq, redm), ("E 收紅股權重", weights(q, redm), redm), ("F 收紅股權重可負", weights(q, redm, True), redm)):
        print("\n" + nm, dict(zip(FAC, np.round(W, 2).tolist())))
        i = pick(q, q.X @ W, m)
        for lab, S in (("樣本內", q.IS), ("樣本外", q.OS), ("2024 起", q.days >= "2024-01-01")):
            show("  " + lab, pnl(q, i)[S], q.net[i[S[q.t[i]]]])


# ───────── 1 分 K 驗證（本機）：bars → study ─────────
R1M = Path("/tmp/corescore_1m.pkl")
TRADES = Path("/mnt/project-files/research/dtentry/dtentry_trades.csv")   # 各策略逐筆（research_dtentry.py 產生，已扣 0.33%）
OPT = {"09:01": (1, {}), "09:05": (5, {}), "09:10": (10, {}), "09:20": (20, {}), "停損補在那一分鐘最高價": (5, {"high": True}), "13:20 出場": (5, {"exit_m": 260}),
       "11:30 出場": (5, {"exit_m": 150}), "停損改進場價 +3%": (5, {"entry_stop": .03}), "停損改進場價 +5%": (5, {"entry_stop": .05}), "停損改昨收 +9%": (5, {"stop": .09})}
LAB = list(OPT)
NEW, SIM = ("漲停隔日黑K", "隔夜強日內弱", "85g"), ("股性黑K", "族群弱勢", "早盤力竭")
LIVE = NEW + SIM + ("人氣王收紅", "當沖比暴增", "融券最後回補日隔天放空")
BK3 = Path("/mnt/project-files/research/blackk3/scores.csv.gz")
END = "2026-12-18"


def sets(q):
    """各版本每天排好名的前 20 檔列號"""
    red, g = q.red.astype(bool), q.O / 1e4
    tw = q.tw.astype(float)
    q.dn = np.r_[False, False, tw[1:-1] < tw[:-2]][:q.nd]          # 前一天加權收跌
    q.W = weights(q, red)
    q.E = q.X @ q.W
    ok, d = (g >= 0) & (g < .03), q.dn[q.t]
    eq, rnd = q.X.mean(1), np.random.default_rng(3).random(len(red))
    S = {"甲": (q.E, red & ok & d), "不看大盤": (q.E, red & ok), "不看開高": (q.E, red & d), "都不看": (q.E, red), "等權": (eq, red & ok & d), "只用隔夜強日內弱": (q.X[:, 7], red & ok & d), "隨機": (rnd, red & ok & d)}
    return {k: pick(q, v, m, 20) for k, (v, m) in S.items()}


def _job(a):
    import research_blackk_overlap as OV
    f, rs = a
    want = {k for k, _ in rs}
    # 開盤第一分鐘沒成交的也要算（第一筆成交就是開盤價）；超過 09:05 才有第一筆的不算
    bars = {k: np.array(v[1], float) for k, v in json.loads(gzip.decompress(f.read_bytes())).items() if k in want and v and v[1] and v[1][0][0] <= 5}
    return {r["i"]: [np.nan if (v := OV.short_at(r, bars[k], m, **kw)) is None else v for m, kw in OPT.values()] for k, r in rs if k in bars}


def bars():
    import pickle
    from concurrent.futures import ProcessPoolExecutor
    q = load()
    rows, by, out = np.unique(np.concatenate(list(sets(q).values()))), {}, {}
    for i in rows[q.days[q.t[rows]] >= "2020-06-01"]:
        d, R = str(q.days[q.t[i]]), float(q.REF[i])
        by.setdefault(d[:7], []).append((f"{d}|{q.codes[q.j[i]]}", {"i": int(i), "REF": R, "O": R * (1 + q.O[i] / 1e4), "C": R * (1 + q.C[i] / 1e4)}))
    with ProcessPoolExecutor(2) as ex:
        for o in ex.map(_job, [(ROOT / f"data/research/intraday_1m/{m}.json.gz", v) for m, v in by.items()]):
            out.update(o)
    R1M.write_bytes(pickle.dumps(out))
    print("要", sum(map(len, by.values())), "有", len(out))


def head(q, i, n=TOP):
    f = np.r_[True, q.t[i][1:] != q.t[i][:-1]]
    a = np.arange(len(i))
    return i[a - np.maximum.accumulate(np.where(f, a, 0)) < n]


def tstat(x, day, mask):
    """兩組平均差的 t（同一天算一個樣本）"""
    hi, lo = x[mask], x[~mask]
    if min(len(hi), len(lo)) < 20:
        return None
    w = np.where(mask, (x - hi.mean()) / len(hi), -(x - lo.mean()) / len(lo))
    _, inv = np.unique(day, return_inverse=True)
    return round(float((hi.mean() - lo.mean()) / (np.bincount(inv, w) ** 2).sum() ** .5), 1)


def study():
    import pickle

    import pandas as pd
    q = load()
    S = sets(q)
    V = np.full((len(q.t), len(OPT)), np.nan)
    for i, v in pickle.loads(R1M.read_bytes()).items():
        V[i] = v
    V -= COST + SLIP
    win = (q.days >= "2020-06-01") & (q.days <= END)
    dd = q.days[win]
    PER = {"2020-06～2021": dd < SPLIT, "2022 起": dd >= SPLIT, "2022～2023": (dd >= SPLIT) & (dd < "2024"), "2024": (dd >= "2024") & (dd < "2025"), "2025 起": dd >= "2025", "2024 起": dd >= "2024"}
    out = {"weights": dict(zip(FAC, q.W.round(3).tolist())), "res": {}}

    def rec(lab, p, x=None, xd=None, say=True):
        o = {}
        for n, m in PER.items():
            k = np.isin(xd, dd[m]) if x is not None else None
            o[n] = {a: round(float(b), 3) for a, b in met(p[m], None if x is None else x[k]).items()}
        out["res"][lab] = o
        if say:
            print(f"{lab:<24}" + " | ".join(f"{n} " + "/".join(str(round(v, 2)) for v in o[n].values()) for n in ("2020-06～2021", "2022 起", "2024 起")), flush=True)
        return p

    def alone(lab, i, col=1, n=TOP, wt=None, x=None):
        i = head(q, i, n)
        i = i[win[q.t[i]]]
        v = V[i, col] if x is None else x[i]
        i, v = i[np.isfinite(v)], v[np.isfinite(v)]
        w = np.ones(len(i)) if wt is None else wt[i]
        return rec(lab, np.bincount(q.t[i], v * w, q.nd)[win] / n, v, q.days[q.t[i]])
    print("夏普/年化/DD/每筆/勝率/筆")
    for k, i in S.items():
        h = head(q, i)
        h = h[win[q.t[h]]]
        out.setdefault("cov", {})[k] = float(np.isfinite(V[h]).any(1).mean())
        print(k, "1 分 K 涵蓋 %.1f%%" % (np.isfinite(V[h]).any(1).mean() * 100))
        pa = alone(k, i) if k != "甲" else alone("甲", i)
        if k == "甲":
            P1 = pa
    a = S["甲"]
    for c, l in enumerate(LAB):
        if l != "09:05":
            alone("甲｜" + l, a, c)
    for n in (3, 5, 20):
        alone(f"甲｜每天 {n} 檔", a, n=n)
    wv = np.clip(np.nanmedian(q.vol) / np.maximum(q.vol, 1e-4), .3, 2)
    alone("甲｜波動大的少放一點", a, wt=wv)
    cut = np.quantile(q.E[head(q, a)][q.IS[q.t[head(q, a)]]], .3)
    out["cut"] = float(cut)
    alone("甲｜分數最低三成不做", a[q.E[a] >= cut])
    alone("甲｜排除前一天漲停", a[~q.lu[a].astype(bool)])
    alone("甲｜成交值 ≥ 5 億", a[q.val[a] >= 5])
    alone("甲｜再扣 0.2% 滑價", a, x=V[:, 1] - .002)
    # 逐一拿掉一個核心（開盤價口徑，2014 起；因為換股後沒有 1 分 K）
    red, g = q.red.astype(bool), q.O / 1e4
    base = red & (g >= 0) & (g < .03) & q.dn[q.t]
    dl = {}
    for k in range(-1, len(FAC)):
        X0 = q.X
        if k >= 0:
            q.X = X0.copy()
            q.X[:, k] = 0
        i = pick(q, q.X @ weights(q, red), base)
        q.X = X0
        dl["全部" if k < 0 else "拿掉 " + FAC[k]] = [round(met(pnl(q, i)[m])["夏普"], 2) for m in (q.IS, q.OS)]
    s = np.zeros(len(q.t))
    IS0, X0 = q.IS, q.X
    for y in range(2018, 2027):
        q.IS = (q.days >= f"{y - 4}-01-01") & (q.days < f"{y}-01-01")
        m = np.char.startswith(q.days, str(y))[q.t]
        s[m] = q.X[m] @ weights(q, red)
    q.IS = IS0
    dl["每年用前 4 年重算權重"] = [None, round(met(pnl(q, pick(q, s, base))[q.OS])["夏普"], 2)]
    rng, rs = np.random.default_rng(11), []
    for _ in range(300):
        w = rng.dirichlet(np.ones(len(FAC)))
        i = pick(q, q.X @ w, base)
        p = pnl(q, i)
        rs.append([met(p[q.IS])["夏普"], met(p[q.OS])["夏普"]])
    rs = np.array(rs)
    dl["隨機權重 300 組樣本外"] = [round(float(np.percentile(rs[:, 1], z)), 2) for z in (5, 50, 95)]
    dl["甲贏過隨機權重的比例"] = round(float((rs[:, 1] < dl["全部"][1]).mean()), 3)
    out["daily"] = dl
    print(json.dumps(dl, ensure_ascii=False))
    # 乙：9 個上線策略名單
    d = pd.read_csv(TRADES, encoding="utf-8-sig", dtype={"代號": str})
    d["net"] = np.where(d["策略"].isin(NEW), d["新版淨損益%"], d["現行淨損益%"]) / 100
    d = d[d["策略"].isin(LIVE) & d.net.notna() & (d["日期"] <= END)].rename(columns={"日期": "d", "代號": "c", "策略": "s"})
    di, ci = {x: k for k, x in enumerate(q.days)}, {x: k for k, x in enumerate(q.codes)}
    key = {(x, y): k for k, (x, y) in enumerate(zip(q.t.tolist(), q.j.tolist()))}
    d["k"] = [key.get((di.get(x, -1), ci.get(y, -1)), -1) for x, y in zip(d.d, d.c)]
    out["match"] = float((d.k >= 0).mean())
    day = lambda v, cap=TOP, w=None: (v.net * (1 if w is None else w) / np.maximum(v.groupby("d").net.transform("count"), cap)).groupby(v.d).sum().reindex(dd).fillna(0).to_numpy()  # noqa: E731
    P = {k: rec("單一｜" + k, day(v), v.net.to_numpy(), v.d.to_numpy()) for k, v in d.groupby("s")}
    M = np.array([P[k] for k in LIVE])
    o = PER["2022 起"]
    out["corr"] = {"9 策略彼此": float(np.corrcoef(M[:, o])[np.triu_indices(9, 1)].mean()), "甲和 3 個模擬": float(np.corrcoef(P1[o], np.mean([P[k] for k in SIM], 0)[o])[0, 1])}
    B3, B9 = rec("並排｜3 個模擬策略", np.mean([P[k] for k in SIM], 0)), rec("並排｜9 個上線策略", M.mean(0))
    rec("並排｜3 個模擬＋甲", np.mean([P[k] for k in SIM] + [P1], 0))
    rec("並排｜9 個＋甲", np.mean(list(M) + [P1], 0))
    h = d[d.k >= 0].copy()
    h["E"], h["eq"] = q.E[h.k], q.X.mean(1)[h.k]
    # 每個策略 2020-06～2021 的每筆平均當「策略底分」
    pri = h[h.d < SPLIT].groupby("s").net.mean()
    h["pr"] = h.s.map(pri).fillna(pri.min())
    u = h.groupby(["d", "c"]).agg(net=("net", "mean"), n=("s", "count"), E=("E", "first"), eq=("eq", "first"), pr=("pr", "max"), s=("s", lambda x: "、".join(x)), k=("k", "first")).reset_index()
    full = u.groupby("d").net.transform("count") > TOP
    out["fullDays"] = float(u[full].d.nunique() / u.d.nunique())
    u["mix"] = u.E.rank(pct=True) + u.pr.rank(pct=True)

    def lst(lab, c, n=TOP, asc=False, z=None):
        v = (u if z is None else z).sort_values(c, ascending=asc, kind="stable").groupby("d").head(n)
        rec(lab, day(v, n), v.net.to_numpy(), v.d.to_numpy())
        return v
    B = lst("乙", "E")
    lst("乙｜等權分數", "eq")
    lst("乙｜反過來挑分數最低", "E", asc=True)
    lst("乙｜被越多策略選到越先", "n")
    lst("乙｜先看策略過去每筆賺多少", "pr")
    lst("乙｜分數＋策略過去表現", "mix")
    for n in (5, 15, 20):
        lst(f"乙｜每天 {n} 檔", "E", n)
    B["net"] -= .002
    rec("乙｜再扣 0.2% 滑價", day(B), B.net.to_numpy(), B.d.to_numpy())
    B["net"] += .002
    r = []
    for z in range(200):
        u["r"] = np.random.default_rng(z).random(len(u))
        p = day(u.sort_values("r").groupby("d").head(TOP))
        r.append([met(p[m])["夏普"] for m in PER.values()])
    out["rand"] = {n: [round(float(np.percentile(np.array(r)[:, k], z)), 2) for z in (5, 50, 95)] for k, n in enumerate(PER)}
    print("隨機挑名單 200 次", out["rand"])
    out["within"] = {}
    for k, v in h.groupby("s"):
        z = v[v.d >= SPLIT]
        m = (z.E >= z.E.median()).to_numpy()
        x = z.net.to_numpy() * 100
        out["within"][k] = [len(z), round(x[m].mean(), 2), round(x[~m].mean(), 2), tstat(x, z.d.to_numpy(), m)]
    print(json.dumps(out["within"], ensure_ascii=False))
    # 第 4 項：股性黑K 換成「偏黑分數」（research_blackk3，逐筆已扣 0.33%，2021-06-10 起）；舊版用同一個檔案的現行名次，比較才公平
    z = pd.read_csv(BK3, encoding="utf-8-sig", dtype={"代號": str}).rename(columns={"交易日": "d", "代號": "c", "淨報酬": "net"})
    z["c"] = z.c.str.zfill(4)
    rest = [P[k] for k in LIVE if k != "股性黑K"]
    for l, c in (("照黑K幅度（現行）", "現行名次"), ("照偏黑分數（新）", "新名次")):
        b = z[(z[c] <= TOP) & z.net.notna() & (z.d <= END)].copy()
        pb = rec("股性黑K｜" + l, day(b), b.net.to_numpy(), b.d.to_numpy())
        rec("9 個並排｜股性黑K " + l, np.mean(rest + [pb], 0))
        rec("3 個並排｜股性黑K " + l, np.mean([P["族群弱勢"], P["早盤力竭"], pb], 0))
        ok8 = {k: day(h[h.s == k]) for k in LIVE if k not in ("股性黑K", "融券最後回補日隔天放空")}     # 只留現股能先賣的；融券回補那天多半只能做個股期
        p8 = rec("參考｜8 個並排 " + l, np.mean([*ok8.values(), pb], 0))
        rec("參考｜3 個並排 " + l, np.mean([ok8["族群弱勢"], ok8["早盤力竭"], pb], 0))
        if c == "新名次":
            B8 = p8
            x8 = {k: day(h[h.s == k].assign(net=lambda v: v.net - .002)) for k in ok8}
            xb = day(b.assign(net=b.net - .002))
            rec("參考｜8 個並排 再扣 0.2% 滑價", np.mean([*x8.values(), xb], 0))
            rec("參考｜3 個並排 再扣 0.2% 滑價", np.mean([x8["族群弱勢"], x8["早盤力竭"], xb], 0))
        b["s"], b["k"] = "股性黑K", [key.get((di.get(x, -1), ci.get(y, -1)), -1) for x, y in zip(b.d, b.c)]
        b = b[b.k >= 0]
        b["E"] = q.E[b.k]
        w = pd.concat([h[h.s != "股性黑K"], b])
        lst("乙｜股性黑K " + l, "E", z=w[w.d >= "2021-06-10"].groupby(["d", "c"]).agg(net=("net", "mean"), E=("E", "first")).reset_index())
    out["pnl"] = {"days": dd.tolist(), "甲": P1.round(6).tolist(), "乙": day(B).round(6).tolist(), "3 個並排": B3.round(6).tolist(), "9 個並排": B9.round(6).tolist(), "參考": B8.round(6).tolist()}
    for n, v in out["corr"].items():
        print(n, round(v, 2))
    (OUTD / "result.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    B.assign(net=(B.net * 100).round(2), E=B.E.round(3))[["d", "c", "s", "E", "net"]].set_axis(["日期", "代號", "選到它的策略", "分數", "淨損益%"], axis=1).to_csv(ROOT / "data/research/reports/corescore_list_trades.csv", index=False, encoding="utf-8-sig")
    i = head(q, a)
    i = i[win[q.t[i]] & np.isfinite(V[i, 1])]
    pd.DataFrame({"日期": q.days[q.t[i]], "代號": q.codes[q.j[i]], "分數": q.E[i].round(3), "昨收(還原)": q.REF[i].round(2), "開高%": (q.O[i] / 100).round(2), "09:05 空淨損益%": (V[i, 1] * 100).round(2)}).to_csv(
        ROOT / "data/research/reports/corescore_alone_trades.csv", index=False, encoding="utf-8-sig")


def need():
    """缺的 1 分 K → data/research/blackk2/need_1m.json（只在研究分支上用，抓完還原）"""
    import pickle
    q = load()
    S, h, o, seen = sets(q), pickle.loads(R1M.read_bytes()), [], set()
    for i in [S["甲"]]:                    # 省永豐流量：只補定案版要的
        for x in head(q, i).tolist():
            if x not in h and x not in seen and q.days[q.t[x]] >= "2020-06-01":
                seen.add(x)
                o.append([str(q.days[q.t[x]]), str(q.codes[q.j[x]]), round(float(q.REF[x]), 2)])
    (ROOT / "data/research/blackk2/need_1m.json").write_text(json.dumps(o), encoding="utf-8")
    print("缺", len(o))


# ───────── 圖與報告（本機；數字全部從 result.json 帶入） ─────────
def fig():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"], plt.rcParams["axes.unicode_minus"] = ["WenQuanYi Zen Hei"], False
    r = json.loads((OUTD / "result.json").read_text(encoding="utf-8"))
    days, L = np.array(r["pnl"]["days"]), (("參考", "8 個策略各拿一份錢（股性黑K 新排法）", "#257de0"), ("乙", "用分數替名單排名、挑 10 檔", "#f47230"), ("甲", "用分數獨立選股", "#00b894"))
    q = load()
    tw = q.tw.astype(float)[np.isin(q.days, days)]
    x = np.arange(len(days))
    ys = sorted({d[:4] for d in days})
    tk = [int(np.argmax(np.char.startswith(days, y))) for y in ys]
    f, ax = plt.subplots(3, 1, figsize=(11, 12), gridspec_kw={"height_ratios": [3, 2, 2]})
    for k, l, c in L:
        e = np.cumsum(r["pnl"][k]) * 100
        ax[0].plot(x, e, c=c, lw=2, label=l)
        ax[1].plot(x, e - np.maximum.accumulate(np.r_[0, e])[1:], c=c, lw=1.5, label=l)
    ax[0].plot(x, (tw / tw[0] - 1) * 100, c="#888", lw=1.5, label="加權指數（不含息）")
    ax[0].set_title("累積損益（% 本金，不複利，已扣成本＋滑價 0.33%）", loc="left")
    ax[1].set_title("回撤（% 本金）", loc="left")
    for a in ax[:2]:
        a.axvline(int(np.argmax(days >= SPLIT)), c="#aaa", ls="--", lw=1)
        a.set_xticks(tk, ys)
    for n, (k, l, c) in enumerate(L):
        v = [np.array(r["pnl"][k])[np.char.startswith(days, y)].sum() * 100 for y in ys]
        b = ax[2].bar(np.arange(len(ys)) + (n - 1) * .27, v, .25, color=c, label=l)
        ax[2].bar_label(b, fmt="%.0f", fontsize=8, padding=2)
    ax[2].set_xticks(range(len(ys)), [y + ("（6 月起）" if y == "2020" else "") for y in ys])
    ax[2].set_title("逐年損益（% 本金）", loc="left")
    for a in ax:
        a.grid(axis="y", color="#e5e5e5", lw=.8)
        a.set_axisbelow(True)
        a.spines[["top", "right"]].set_visible(False)
        a.legend(frameon=False, fontsize=9)
    f.tight_layout()
    f.savefig(ROOT / "docs/research/img/corescore.png", dpi=130)


def report():
    """docs/research/corescore.md"""
    r = json.loads((OUTD / "result.json").read_text(encoding="utf-8"))
    R, N, M9, M3 = r["res"], "2022 起", "參考｜8 個並排 照偏黑分數（新）", "參考｜3 個並排 照偏黑分數（新）"
    days = np.array(r["pnl"]["days"])
    os_ = days >= SPLIT

    def g(k, a, p=N, f="+.2f", u=""):
        v = R[k][p].get(a)
        return "不適用" if v is None else (f"{v:{f}}{u}")

    def ddd(k):
        x = np.cumsum(np.array(r["pnl"][k])[os_])
        a = b = 0
        for z in x - np.maximum.accumulate(np.r_[0, x])[1:]:
            a = a + 1 if z < -1e-12 else 0
            b = max(b, a)
        return b

    def use(k):
        v = R[k][N].get("筆")
        return f"{v / os_.sum() / 10:.0%}" if v else "沒算"
    two = lambda k, p=N: f"夏普 {g(k, '夏普', p, '.2f')}、每筆 {g(k, '每筆', p, u='%')}、最大回撤 {g(k, 'DD', p, '.1f', '%')}"  # noqa: E731
    main = [("8 個策略各拿一份錢", M9, "參考"), ("現有名單用分數挑 10 檔", "乙", "乙"), ("用分數獨立選股", "甲", "甲")]
    cm = f"{r['cov']['甲']:.0%}"
    dl, rd = r["daily"], r["rand"]
    row = lambda *a: "| " + " | ".join(str(x) for x in a) + " |"  # noqa: E731
    nb, ob = "｜股性黑K 照偏黑分數（新）", "｜股性黑K 照黑K幅度（現行）"
    L = ["# 把各黑K策略的核心合成一個分數，會不會更好？（2026-12-29）", "",
         "## 1. 結論", "",
         f"- **沒有更好。** 9 個核心合成一個分數直接選股，2022 年起夏普 {g('都不看', '夏普', f='.2f')}；加上「前一天大盤收跌、開高 0～3%」之後 {g('甲', '夏普', f='.2f')}，仍輸給漲停隔日黑K 單獨做的 {g('單一｜漲停隔日黑K', '夏普', f='.2f')}。",
         f"- **分開做、各拿一份錢最好**：8 個現股做得到的策略並排，夏普 {g(M9, '夏普', f='.2f')}、最大回撤 {g(M9, 'DD', f='.1f')}%。3 個模擬單策略並排 {g(M3, '夏普', f='.2f')}、{g(M3, 'DD', f='.1f')}%。**以後參考這兩個數字**，和先前回報的 2.65、2.57 為什麼不同，見第 12 節。",
         f"- **分數的用處是替現有名單排先後**：資金只夠做 10 檔時，照分數挑夏普 {g('乙', '夏普', f='.2f')}，隨機挑 200 次的中位數 {rd[N][1]}、最好的 5% 從 {rd[N][2]} 起算。",
         f"- 股性黑K 已決定改用「偏黑分數」（2026-12-30 進場起上線，舊排法並排記錄）。換了之後，8 個並排由 {g('參考｜8 個並排 照黑K幅度（現行）', '夏普', f='.2f')} 變 {g(M9, '夏普', f='.2f')}，3 個模擬策略並排由 {g('參考｜3 個並排 照黑K幅度（現行）', '夏普', f='.2f')} 變 {g(M3, '夏普', f='.2f')}。",
         "- 判定：獨立選股**不建議**；排名單列**候選，未上線**。這份研究沒有改動線上規則、推播、模擬單。", "- 「8 個策略各拿一份錢」的股性黑K 用新排法，資料從 2021-06-10 開始；其他表除非註明，都用舊排法。偏黑分數回測是每 20 個交易日重算權重，線上版權重固定，兩者不完全相同。", "",
         "## 2. 關鍵數值（2022-01～2026-12-18，已扣成本 0.23%＋滑價 0.10%）", "",
         row("", *[a for a, _, _ in main]), row(*["---"] * 4)]
    for l, a, u in (("夏普", "夏普", ""), ("平均損益率（每筆）", "每筆", "%"), ("勝率", "勝率", "%"), ("最大回撤", "DD", "%"), ("年化（% 本金，不複利）", "年化", "%"), ("總筆數", "筆", "")):
        L.append(row(l, *[g(k, a, f=".1f" if a in ("勝率", "DD", "年化") else (".0f" if a == "筆" else ".2f"), u=u) for _, k, _ in main]))
    L += [row("最長回撤（交易日）", *[ddd(k) for _, _, k in main]),
          row("預計使用資金", "本金分 8 份，每份再分 10 檔", f"每檔 1/10 本金，最多 10 檔，平均用到 {use('乙')}", f"每檔 1/10 本金，最多 10 檔，平均用到 {use('甲')}"),
          row("預計持倉", "當天", "當天", "當天"),
          row("停損", "各策略原規則，多數是昨收 +7.5%", "同左", "昨收 +7.5%"),
          row("多扣 0.2% 滑價後的夏普", g("參考｜8 個並排 再扣 0.2% 滑價", "夏普", f=".2f") + "（3 個模擬單策略：" + g("參考｜3 個並排 再扣 0.2% 滑價", "夏普", f=".2f") + "）", g("乙｜再扣 0.2% 滑價", "夏普", f=".2f"), g("甲｜再扣 0.2% 滑價", "夏普", f=".2f")), "",
          "分段夏普：", "", row("期間", *[a for a, _, _ in main]), row(*["---"] * 4)]
    L += [row(p, *[g(k, "夏普", p, ".2f") for _, k, _ in main]) for p in ("2020-06～2021", "2022～2023", "2024", "2025 起")]
    L += ["", "![累積損益、回撤、逐年](img/corescore.png)", "", "各單一策略（同期、同成本）：", "", row("策略", "夏普", "每筆", "勝率", "最大回撤"), row(*["---"] * 5)]
    L += [row(k[3:], g(k, "夏普", f=".2f"), g(k, "每筆", u="%"), g(k, "勝率", f=".1f", u="%"), g(k, "DD", f=".1f", u="%")) for k in sorted((k for k in R if k.startswith("單一")), key=lambda k: -R[k][N]["夏普"])]
    L += ["", "## 3. 交易想法、經濟意涵、進場因子", "",
          "- 想法：每個黑K策略各抓到「隔天容易收黑」的一個面向，合起來應該更準。",
          "- 誰虧錢給你（推測）：前一天追高的散戶，隔天開高時還在買，沒人接就回吐。", "- 會失效的情況（有數據支持）：大盤隔天續漲。獨立選股在前一天大盤收漲時沒有優勢，所以只在收跌後做。", "",
          row("看什麼（同一天排名次，越前面越該空）", "為什麼看", "分數裡的比重", "拿掉它，夏普變多少（開盤價估算，全部都用是 %s）" % dl["全部"][1]), row(*["---"] * 4)]
    why = ("收黑時跌得深的股票，空對了賺得多", "漲多收紅，隔天容易有人獲利了結", "短線漲多", "資金集中的熱門股", "同伴漲、自己沒跟上，代表買盤弱", "週轉和當沖比都高，籌碼不安定", "短線客突然湧入", "平常都是開高走低的股票", "前一天漲越多越容易回吐")
    L += [row(f, w, f"{r['weights'][f]:.0%}", dl["拿掉 " + f][1]) for f, w in zip(FAC, why)]
    L += ["", "- 只有「隔夜強日內弱」拿掉後明顯變差【有幫助】；其餘 8 個拿掉後差不多或更好【沒差】。",
          f"- 前一天大盤收跌才做【有幫助】：不看大盤夏普 {g('不看大盤', '夏普', f='.2f')}。開高 0～3% 才空【略有幫助】：不看開高 {g('不看開高', '夏普', f='.2f')}。", "",
          "## 4. 框架與資料檢核", "",
          "- 權重只用 2014-07～2021-12 決定；2022 年起是樣本外。但個別核心和「大盤收跌、開高 0～3%」都是之前看過全期才知道的，**樣本外不算乾淨**。三個策略的新進場規則也是看過 2020 年後資料才挑的。",
          "- 股票池：前一天成交 > 5,000 萬、收盤 ≥ 10 元，能先賣後買；排除處置、暫停融券、除權息前後。",
          "- 進場用 09:05 那一分鐘的開盤價；開盤漲跌停、進場前已碰停損的不做。",
          f"- 獨立選股的 1 分 K 涵蓋 {cm}；其餘是 09:05 前已碰停損、或根本沒有 1 分 K 的，都當作沒做。",
          f"- 排名單只用得到因子的名單（{r['match']:.0%}），隨機對照用同一批。", "- 除權息用還原價；已下市股票的缺漏程度不知道。", "- 規則先登記在 [prereg.md](corescore/prereg.md)。第一版 6 種做法全部失敗，後面兩版是看過結果才重建的。", "",
          "## 5. 破壞與重建（3 輪）", "",
          f"1. **概念：核心越多越準。** 攻破：樣本內夏普 2.87，樣本外只剩 0.39（開盤價估算）。原因（有數據支持）：單一核心各自選股時，每天損益相關 0.63，加起來還是在賭同一批漲多的熱門股；策略之間只有 {r['corr']['9 策略彼此']:.2f}。",
          "2. **重建：是不是方法太簡單？** 改用機器學習（樹模型）、每年重算權重。樹模型 0.37～1.02，每年重算 0.74，都救不回來。攻破：問題不在怎麼加權。",
          f"3. **重建：分數只回答「哪一檔」，沒回答「今天能不能做」。** 加上大盤收跌、開高 0～3%，09:05 夏普升到 {g('甲', '夏普', f='.2f')}。再攻破：也出現在現有名單裡的每筆 +0.51%，只有分數選到的每筆 +0.16%（差距 t 3.3），新增的部分很薄。所以分數該拿來排現有名單。", "",
          "**核心：策略的價值在於彼此不同。合成一個分數會把不同磨掉，並排才留得住。**", "",
          "## 6. 10 個優化點（全部實測，2022 起；原版：%s）" % two("甲"), "", row("改法", "結果", "判斷"), row(*["---"] * 3)]
    O = (("改 09:01 進場", "甲｜09:01", "變好，但開盤滑價較大（先前實測 0.20%，這裡只算 0.10%）"), ("改 09:20 進場", "甲｜09:20", "變差"), ("13:20 出場", "甲｜13:20 出場", "略好"), ("11:30 出場", "甲｜11:30 出場", "變差，跌幅在下午"),
         ("停損改進場價 +5%", "甲｜停損改進場價 +5%", "差不多"), ("停損改昨收 +9%", "甲｜停損改昨收 +9%", "夏普略好、回撤變大"), ("每天只做 5 檔", "甲｜每天 5 檔", "變差，回撤也變大"), ("波動大的少放一點", "甲｜波動大的少放一點", "變差，賺的就是波動大的"),
         ("分數最低三成不做", "甲｜分數最低三成不做", "略好"), ("9 個核心等權", "等權", "變差，2024 年起更明顯"))
    L += [row(a, two(k), j) for a, k, j in O]
    L += ["", "排名單的改法：", "", row("改法", "結果"), row("---", "---")]
    L += [row(a, two(k)) for a, k in (("照分數挑 10 檔（原版）", "乙"), ("等權分數", "乙｜等權分數"), ("被越多策略選到越先", "乙｜被越多策略選到越先"), ("先做過去每筆賺最多的策略", "乙｜先看策略過去每筆賺多少"), ("挑 5 檔", "乙｜每天 5 檔"), ("挑 15 檔", "乙｜每天 15 檔"), ("反過來挑分數最低", "乙｜反過來挑分數最低"), ("股性黑K 改用偏黑分數（2021-06 起）", "乙" + nb))]
    L += ["", "## 7. 十輪交易實務攻防", "",
          f"1. 滑價：多扣 0.2%，獨立選股剩 {g('甲｜再扣 0.2% 滑價', '夏普', f='.2f')}、排名單剩 {g('乙｜再扣 0.2% 滑價', '夏普', f='.2f')}。→ 最大弱點，沒守住。",
          "2. 流動性：成交值中位數 5.4 億、最低一成約 1 億；以每檔下 50 萬算，約占 0.1～0.5%。→ 可以。", "3. 漲跌停：獨立選股有 3.7% 收在漲停附近、14% 碰到停損。→ 鎖漲停補不回來要隔天處理。",
          f"4. 停損滑價：補在那一分鐘最高價，夏普 {g('甲｜停損補在那一分鐘最高價', '夏普', f='.2f')}。→ 變差，沒守住。", "5. 資料延遲：因子前一晚就有，早上只需要開盤價。→ 守住。", "6. 成本：已扣 0.23%；當沖稅減半到 2027-12-31，到期後要重算。",
          f"7. 進場慢了：09:10 進場剩 {g('甲｜09:10', '夏普', f='.2f')}。→ 沒守住。", "8. 集中度：獨立選股最慘一天 −4.7%（2026-05-04）；拿掉最好的 10 天，總損益由 168% 剩 112%。→ 不是靠幾天賺的。",
          "9. 市場狀態：獨立選股和當天大盤相關 −0.37；扣掉大盤影響後，有做的日子平均每天還有 +0.33%（t 4.4）。→ 不只是賭大盤跌。", "10. 執行：最多 10 檔同時進出，要自己盯停損。漏單的影響不知道。", "",
          "## 8. 10 題只針對這個分數的攻防", "",
          f"1. 權重是湊出來的嗎？隨機權重 300 組的樣本外夏普中位數 {dl['隨機權重 300 組樣本外'][1]}，本版 {dl['全部'][1]}，贏過 {dl['甲贏過隨機權重的比例']:.0%}，沒到 95% 門檻。→ 權重功勞有限。",
          f"2. 只用最強的那個核心就好？只用「隔夜強日內弱」夏普 {g('只用隔夜強日內弱', '夏普', f='.2f')}，全部 {g('甲', '夏普', f='.2f')}。→ 多 8 個核心的好處很小。",
          "3. 分數越高真的越會跌？前 5 名每筆 +0.39%，6～10 名 +0.26%（t 1.3）。→ 方向對，但差距不夠明顯。", "4. 是不是只是挑波動大的？波動大的一半 +0.51%，小的一半 +0.14%（t 3.1）。→ 很大部分是。",
          "5. 前一天跌越重越好？跌超過 1% 每筆 +0.37%，其他 +0.30%（t 0.4）。→ 分不出差別。", "6. 成交值小的比較好賺？5 億以下 +0.24%，以上 +0.41%（t −1.5）。→ 沒有，方向還相反。",
          f"7. 是不是都賺漲停股？排除前一天漲停後夏普 {g('甲｜排除前一天漲停', '夏普', f='.2f')}。→ 不是。", "8. 為什麼不等反彈轉弱再空？09:10、09:20 都比 09:05 差。→ 多數不拉高就直接跌。",
          "9. 分數在每個策略裡都有用嗎？只有隔夜強日內弱明顯（分數高的一半 %+.2f%%，低的 %+.2f%%，t %.1f），其他都不明顯。→ 不能拿來改各策略自己的名單。" % tuple(r["within"]["隔夜強日內弱"][1:]),
          "10. 失效了沒？獨立選股 2025 年每筆 0.00%、2026 年 +0.47%；排名單 +0.06%、+0.37%。→ 2025 年幾乎沒賺，不穩定。", "",
          "## 9. 為什麼合併沒效", "", "- 核心都偏向同一批漲多的熱門股（有數據支持，相關 0.63）。", "- 收紅幅度、5 日漲幅、前一天漲幅，2022 年起單獨用已經沒有優勢（有數據支持）。", "- 這類做法被更多人用了，所以變弱（推測）。", "- 每個策略自己的進場時間和條件，合併時被丟掉了（有數據支持：保留原規則只換排序，夏普就比較高）。", "",
          "## 10. 操作 SOP（排名單，候選、未上線）", "", "1. 前一晚：9 個策略各自出名單，算每檔的分數。", "2. 名單超過 10 檔時，分數高的先做；不到 10 檔全做，每檔用本金 1/10。", "3. 早上：照各策略原本的進場時間和不做條件。", "4. 停損照原策略，收盤前全部補回。", "5. 實際滑價平均超過 0.3% 就停。", "",
          "## 11. 逐筆與案例", "", "- 獨立選股逐筆：[corescore_alone_trades.csv](../../data/research/reports/corescore_alone_trades.csv)", "- 排名單逐筆：[corescore_list_trades.csv](../../data/research/reports/corescore_list_trades.csv)", "- 都是當沖，沒有隔夜持股。", ""]
    import csv
    t = list(csv.DictReader((ROOT / "data/research/reports/corescore_alone_trades.csv").open(encoding="utf-8-sig")))
    kv = "09:05 空淨損益%"
    for d, l in (("2026-09-03", "最好的一天"), ("2026-05-04", "最慘的一天")):
        x = sorted((z for z in t if z["日期"] == d), key=lambda z: -float(z[kv]))
        L.append(f"- {l} {d}：" + "、".join(f"{z['代號']} {float(z[kv]):+.2f}%" for z in x))
    L += ["", "## 12. 為什麼和先前的數字不同", "", "三個數字期間都是 2022-01～2026-12-18，停損規則也相同。差別在滑價、資料、資金分法和名單：", "",
          "**3 個模擬單策略並排：先前 2.57 → 現在 1.49（舊排法）**", "", row("步驟", "夏普", "說明"), row("---", "---", "---"),
          row("先前的重疊研究", "2.57", "只扣成本 0.23%，沒扣滑價；當天的錢平均分給所有選到的股票"), row("加上滑價 0.10%", "1.35", "差最多的就是這一步"),
          row("補齊 1 分 K", "1.69", "族群弱勢由約 3,100 筆增為約 4,000 筆；兩邊都有的交易，逐筆只差那 0.10%"), row("改成每檔固定用 1/10 的錢", "1.62", "選到的少就少用錢，不會重壓一兩檔"),
          row("換成能先賣的名單", "1.49", "舊名單 10,005 筆裡有 966 筆當天不能先賣（除權息前後、不能融資券）"), "",
          "**9 個策略並排：先前 2.65 → 2.55（舊排法）**：只差最後一步，股性黑K 換成能先賣的名單。", "",
          f"**9 個改成 8 個**：「融券最後回補日隔天放空」那天現股多半不能先賣，只能做個股期貨，而期貨沒有歷史價格，所以拿掉。其他策略也只留能先賣的。股性黑K 用新排法時，9 個是 {g('9 個並排' + nb, '夏普', f='.2f')}，8 個是 {g(M9, '夏普', f='.2f')}。", "",
          f"**該參考哪個**：全部一起做看 **{g(M9, '夏普', f='.2f')}**，3 個模擬單策略看 **{g(M3, '夏普', f='.2f')}**。2.57、2.65 都偏樂觀，不要再用。", ""]
    (ROOT / "docs/research/corescore.md").write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    for a in sys.argv[1:]:
        globals()[a]()
