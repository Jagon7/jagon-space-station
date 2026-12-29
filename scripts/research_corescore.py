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
    bars = OV._bars(f, {k for k, _ in rs})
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
        b["s"], b["k"] = "股性黑K", [key.get((di.get(x, -1), ci.get(y, -1)), -1) for x, y in zip(b.d, b.c)]
        b = b[b.k >= 0]
        b["E"] = q.E[b.k]
        w = pd.concat([h[h.s != "股性黑K"], b])
        lst("乙｜股性黑K " + l, "E", z=w[w.d >= "2021-06-10"].groupby(["d", "c"]).agg(net=("net", "mean"), E=("E", "first")).reset_index())
    out["pnl"] = {"days": dd.tolist(), "甲": P1.round(6).tolist(), "乙": day(B).round(6).tolist(), "3 個並排": B3.round(6).tolist(), "9 個並排": B9.round(6).tolist()}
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
    days, L = np.array(r["pnl"]["days"]), (("9 個並排", "9 個策略各拿一份錢", "#257de0"), ("乙", "用分數替名單排名、挑 10 檔", "#f47230"), ("甲", "用分數獨立選股", "#00b894"))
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


if __name__ == "__main__":
    for a in sys.argv[1:]:
        globals()[a]()
