#!/usr/bin/env python3
"""整併量價齊揚、創新高動能、族群點火、即將起漲（merge）。規格 docs/research/merge/prereg.md
ent → 量價齊揚的 1 分 K 進場（約 75 秒，存 /tmp）；check → 重建的三個策略和原回測比；is → 樣本內挑選；oos → 樣本外；report"""
from __future__ import annotations

import csv
import itertools
import multiprocessing as mp
import pickle
import sys

import research_launch as RL
from research_launch_lib import G, IS0, IS1, K, L, OOS, X, feats, groups, json, np, pd
from bt import Result, costs
import bt.validate as V

OUT = L.D / "merge"
ENT = "/tmp/merge_climb_ent.pkl"
RECENT = "2024-07-01"
NAMES = {"CL": "量價齊揚", "NH": "創新高動能", "TH": "族群點火", "LA": "即將起漲"}
EXIT = {"CL": ("ma20", 60), "NH": ("H", 12), "TH": ("H", 120), "LA": ("H", 61)}
SLOT = {"CL": 10, "NH": 10, "TH": 30, "LA": 10}   # 族群點火一次買 3 檔、抱 120 天，10 格裝不下（官方版平均用 29 份），單獨做給 30 格
REAL = "2020-03-02"
C: dict = {}


def climb_ent():
    import research_climb as CL
    e, _ = CL.live_entries(CL.hybrid_bars())
    pickle.dump({(CL.G["days"][t], CL.G["codes"][j]): (float(p), float(z)) for (t, j), (p, z) in e.items()}, open(ENT, "wb"))


def newhigh():
    """創新高動能的買進日（還沒套 10 檔上限），照 research_scorecard.newhigh_trades"""
    import research_new_high as nh
    import research_revtime as RT
    days, codes, A, cc = G["days"], G["codes"], G["AF"], G["ci"]
    O, Cl, Vv, BAD = G["O"] * G["K"], G["A"], X["V"], G["BAD"]
    sec, mkt = nh.sector_map(), nh.twii()
    dl = RT.deadlines(mkt)
    rev = {}
    f = L.D / "revenue_hist.json"
    if f.exists():
        rev.update(json.loads(f.read_text(encoding="utf-8")))
    for fp in sorted((L.D.parent / "fund" / "revenue").glob("20*.json")):
        rev[fp.stem] = {c: [v[3], v[4]] for c, v in json.loads(fp.read_text(encoding="utf-8")).items() if isinstance(v, list) and len(v) > 4}
    months = sorted(rev)
    r13 = json.loads((L.D / "entry_timing" / "px1315.json").read_text(encoding="utf-8"))

    def accel(c, day):
        lm = RT.latest_known(day, dl, decide_close=False)
        ks = [k for k in months if k <= lm][-4:]
        if not ks or ks[-1] != lm:
            return None
        yo = [(x[0] / x[1] - 1) * 100 if x and x[0] is not None and x[1] else None for x in (rev[k].get(c) for k in ks)]
        pv = [x for x in yo[:-1] if x is not None]
        return None if yo[-1] is None or not pv else yo[-1] - float(np.mean(pv))
    hi = L.sh(pd.DataFrame(A).rolling(250, min_periods=250).max().to_numpy())
    m120 = pd.DataFrame(A).rolling(120, min_periods=120).mean().to_numpy()
    v20 = L.sh(L.rs(Vv, 20, "mean", 20))
    val = np.nan_to_num(X["VAL"])
    r1, r20, r5 = X["r"], L.ret(20), L.ret(5)
    out = {}
    T = len(days)
    for i in range(251, T):
        if not mkt.get(days[i]):
            continue
        top = np.argsort(-val[i])[:50]
        lead: dict = {}
        for j in top:
            s = sec.get(codes[j])
            if s and np.isfinite(hi[i, j]) and np.isfinite(r20[i, j]) and (s not in lead or r20[i, j] > r20[i, lead[s]]):
                lead[s] = j
        for j in lead.values():
            if BAD[i, j] or not (A[i, j] > hi[i, j] and A[i, j] > m120[i, j] and r1[i, j] >= 0.04 and Vv[i, j] >= 2 * v20[i, j]):
                continue
            for k in (1, 2, 3):
                b = i + k
                if b >= T or BAD[b, j] or not np.isfinite(Cl[b, j]):
                    break
                p = A[b, j] * r13.get(f"{days[b]}|{codes[j]}", 1.0)
                if p >= hi[i, j] and p <= O[b, j] * 1.003 and p > (A[b - 4:b, j].sum() + p) / 5:
                    a = accel(codes[j], days[b])
                    if (a is None or a >= -3.1) and Cl[b, j] / A[b - 1, j] - 1 < (0.065 if days[b] < "2015-06-01" else 0.095):
                        q = (1 if r20[b, j] >= 0.31 else -1 if r20[b, j] <= 0.20 else 0) + (1 if r5[b, j] >= 0.157 else -1 if r5[b, j] <= 0.095 else 0)
                        out[(b, j)] = (float(Cl[b, j]), q + float(r20[b, j]) / 100)
                    break
                if A[b, j] < hi[i, j]:
                    break
    return out


def theme():
    """族群點火：官方逐筆的族群與進場日 → 點火日前 60 天漲最多 3 檔、收漲停的不買"""
    gs, r60, out = groups(), L.ret(60), {}
    di = {d: i for i, d in enumerate(G["days"])}
    X["ign"] = {}
    with open(L.D / "reports" / "live_theme_trades.csv", encoding="utf-8-sig") as f:
        for x in csv.DictReader(f):
            e, js = di.get(x["進場日"]), gs.get(x["代號"])
            if e is None or js is None:
                continue
            X["ign"].setdefault(x["代號"], []).append(e)
            q = [j for j in js if np.isfinite(r60[e - 1, j])]
            for n, j in enumerate(sorted(q, key=lambda j: -r60[e - 1, j])[:3]):
                if np.isfinite(G["A"][e, j]) and not G["C"][e, j] >= G["lu"][e, j]:
                    out[(e, j)] = (float(G["A"][e, j]), float(r60[e - 1, j]))
    return out


def setup():
    if C:
        return C
    c = RL.setup()
    import research_climb as RC
    days, ci = {d: i for i, d in enumerate(G["days"])}, G["ci"]
    ent = {(days[d], ci[q]): v for (d, q), v in pickle.load(open(ENT, "rb")).items() if d in days and q in ci}
    s = RL.others()["量價齊揚"]
    old = {(int(t), int(j)): (float(G["A"][t, j]), float(G["VAL"][t, j]) if "VAL" in G else 0.0) for t, j in np.argwhere(s)
           if np.isfinite(G["A"][t, j]) and not G["C"][t, j] >= G["lu"][t, j]}
    E = {"CL": {k: v for k, v in old.items() if G["days"][k[0]] < REAL} | ent, "NH": newhigh(), "TH": theme()}
    rk = c["rank"]
    e = L.Sig(RL.sets()["A"], rk, 60, lag=1).entries()
    E["LA"] = {(int(t), int(j)): (float(G["A"][t, j]), float(rk[t - 1, j])) for t, j in np.argwhere(e)}
    E["CLold"] = old
    sp = L.sh(c["sc"].astype(float))
    ign = np.zeros(sp.shape, bool)
    for g, es in X["ign"].items():
        for t in es:
            ign[np.ix_(np.arange(t, min(t + 120, len(ign))), groups()[g])] = True
    A = G["AF"]
    mas = {f"ma{n}": pd.DataFrame(A).rolling(n, min_periods=n).mean().to_numpy() for n in (20, 60)}
    C.update(E=E, sp=np.nan_to_num(sp), hot=ign | (np.nan_to_num(L.sh(feats()["g60"]), nan=-9) >= 0.10), **mas)
    return C


def pool(use="CL NH TH LA", N=10, start=IS0, end=None, rnd=None, smin=None, hot=False, vote=0, ex=None, order="score", keep=None, slip=0.0, own=None, cost_mult=1.0, seed=None, skip=None, delay=0):
    """同一個池子。smin：進場前一天分數下限；vote：20 天內至少幾個策略選到；ex：統一出場；own：每個策略各自最多幾格"""
    c = setup()
    E = c["E"]
    if seed is not None:                                        # 隨機對照：同一天、同樣筆數，股票換成隨機一檔（20 日均成交 ≥ 5,000 萬）
        g_, E = np.random.default_rng(seed), {}
        for k in use.split():
            E[k] = {}
            for (t, _), v in c["E"][k].items():
                u = np.flatnonzero(G["U"][t] & np.isfinite(G["A"][t]) & ~G["BAD"][t])
                if len(u):
                    j = int(g_.choice(u))
                    E[k][(t, j)] = (float(G["A"][t, j]), v[1])
    if delay:                                                   # 晚 delay 天的收盤才買
        E = {k: {(t + delay, j): (float(G["A"][t + delay, j]), z) for (t, j), (_, z) in v.items() if t + delay < len(G["days"]) and np.isfinite(G["A"][t + delay, j])
                 and not G["C"][t + delay, j] >= G["lu"][t + delay, j]} for k, v in E.items() if k in use.split()}
    by: dict = {}
    seen: dict = {}
    src = use.split()
    for k in src:
        for (t, j), (p, z) in E[k].items():
            by.setdefault(t, []).append((j, k, p, z))
    A, O, Cc, KK, BAD, ld = G["A"], G["O"], G["C"], G["K"], G["BAD"], G["ld"]
    days = G["days"]
    cst = costs.cost("stock_swing", cost_mult) + slip
    t0, t1 = int(np.searchsorted(days, start)), len(days) if end is None else int(np.searchsorted(days, end, "right"))
    rng = np.random.default_rng(rnd) if rnd is not None else None
    cash, pos, eq, expo, tr = 1.0, {}, {}, {}, []
    if vote:
        for t in range(max(0, t0 - 20), t0):
            for j, k, _, _ in by.get(t, ()):
                seen.setdefault(j, {})[k] = t
    for t in range(t0, t1):
        for j in list(pos):
            p = pos[j]
            if (p["out"] or t - p["t"] >= p["H"]) and np.isfinite(A[t, j]) and not BAD[t, j] and O[t, j] > ld[t, j]:
                px = O[t, j] * KK[t, j]
                v = p["val"] * px / p["last"] * (1 - cst / 2)
                cash += v
                tr.append({"in": days[p["t"]], "out": days[t], "ret": float(v / p["amt"] - 1), "hold": t - p["t"], "code": G["codes"][j], "why": p["out"] or "到期", "s": p["s"]})
                del pos[j]
        for j, p in pos.items():
            a = A[t, j]
            if not np.isfinite(a) or BAD[t, j]:
                continue
            p["val"] *= a / p["last"]
            p["last"] = a
            p["hi"] = max(p["hi"], a)
            if p["x"][:2] == "ma" and a < c[p["x"]][t, j]:
                p["out"] = f"跌破 {p['x'][2:]} 日線"
            elif p["x"] == "trail" and a <= p["hi"] * 0.8:
                p["out"] = "高點回落 20%"
        q = by.get(t, [])
        for j, k, _, _ in q:
            if k == "LA" and j in pos and pos[j]["s"] == "LA" and not ex:
                pos[j]["t0"] = t
                pos[j]["H"] = t - pos[j]["t"] + 61
            if vote:
                seen.setdefault(j, {})[k] = t
        if skip is not None and skip[t]:
            q = []
        if q:
            q = [x for x in q if x[0] not in pos and np.isfinite(A[t, x[0]]) and not BAD[t, x[0]] and (keep is None or keep(t, x[0]))
                 and (smin is None or c["sp"][t, x[0]] >= smin) and (not hot or x[1] == "TH" or c["hot"][t, x[0]])
                 and (not vote or sum(t - u <= 20 for u in seen[x[0]].values()) >= vote)]
            if rng is not None:
                q = [q[i] for i in rng.permutation(len(q))]
            elif len(src) == 1:
                q.sort(key=lambda x: -x[3])
            else:
                q.sort(key=lambda x: -c["rank0"][t, x[0]] if "rank0" in c else -c["sp"][t, x[0]])
            tot = cash + sum(p["val"] for p in pos.values())
            for j, k, px, _ in q:
                if len(pos) >= N:
                    break
                if j in pos or (own and sum(p["s"] == k for p in pos.values()) >= own):
                    continue
                amt = min(cash, tot / N)
                if amt < tot * min(0.02, 0.4 / N):
                    break
                cash -= amt
                x, H = ex or EXIT[k]
                pos[j] = {"t": t, "amt": amt, "val": amt * (1 - cst / 2) * A[t, j] / px, "last": A[t, j], "hi": A[t, j], "H": H, "x": x, "out": None, "s": k}
        v = cash + sum(p["val"] for p in pos.values())
        eq[days[t]] = v
        expo[days[t]] = 1 - cash / v
    op = [{"code": G["codes"][j], "in": days[p["t"]], "ret": float(p["val"] / p["amt"] - 1), "s": p["s"]} for j, p in pos.items()]
    return Result(eq=eq, trades=tr, expo=expo, extra={"open": op})


def split(use="CL NH TH LA", w=None, reb=3, mul=1.0, per=None, hold=None, bench=0.0, **k):
    """各做各的、每 reb 個月調回固定比例；per：各策略自己的設定；bench：放多少在 0050"""
    rs = [pool(s, **{"N": max(1, round(SLOT[s] * mul)), **k, **(per or {}).get(s, {})}) for s in use.split()]
    if bench:
        b = L.bench_0050()
        rs.append(Result(eq={d: b[d] for d in rs[0].eq}, trades=[], expo={d: 1.0 for d in rs[0].eq}, extra={"open": []}))
        w = [(1 - bench) / (len(rs) - 1)] * (len(rs) - 1) + [bench]
    w = np.array(w or [1 / len(rs)] * len(rs))
    ds = sorted(rs[0].eq)
    M = np.array([[r.eq[d] for d in ds] for r in rs])
    R = np.c_[np.ones(len(rs)), M[:, 1:] / M[:, :-1]]
    v, eq = w.copy(), {}
    for i, d in enumerate(ds):
        if i and reb and (int(d[:4]) * 12 + int(d[5:7]) - 1) // reb != (int(ds[i - 1][:4]) * 12 + int(ds[i - 1][5:7]) - 1) // reb:
            v = w * v.sum() * (1 - 0.00471 * 0.5 * np.abs(v / v.sum() - w).sum())
        v = v * R[:, i]
        eq[d] = float(v.sum())
    ex = {d: float(np.dot(w, [r.expo[d] for r in rs])) for d in ds}
    return Result(eq=eq, trades=sorted([x for r in rs for x in r.trades], key=lambda x: x["out"]), expo=ex, extra={"open": [o for r in rs for o in r.extra["open"]]})


def q(eq, a=None, z=None):
    x = pd.Series({d: v for d, v in eq.items() if (a or "") <= d <= (z or "9")})
    r = x.pct_change().dropna()
    return [round(float(r.mean() / r.std() * 245 ** 0.5), 2), round((float(x.iloc[-1] / x.iloc[0]) ** (245 / len(x)) - 1) * 100, 1), round(float((x / x.cummax() - 1).min()) * 100, 1)]


def rate(f, a, z, n=10):
    """照排序的一次＋隨機順序 n 次的中位數：[夏普, 年化, 回撤, 筆數, 每筆, 夏普中位, 年化中位, 回撤中位, 夏普最差一成]"""
    r = f(start=a, end=z)
    m = [q(f(start=a, end=z, rnd=i).eq) for i in range(1, n + 1)]
    t = [x["ret"] for x in r.trades]
    return q(r.eq) + [len(t), round(float(np.mean(t)) * 100, 2) if t else None] + [round(float(np.median([x[i] for x in m])), 2) for i in range(3)] + [round(float(np.quantile([x[0] for x in m], 0.1)), 2)]


def variants():
    P = lambda *a, **k: (lambda **z: pool(*a, **k, **z))  # noqa: E731
    S = lambda *a, **k: (lambda **z: split(*a, **k, **z))  # noqa: E731
    al = "CL NH TH LA"
    o = {f"單獨：{v}": P(k, N=SLOT[k]) for k, v in NAMES.items()}
    o["分開做：四份"] = S(al)
    for n in (10, 20, 30):
        o[f"同池 {n} 檔"] = P(al, N=n)
    for s in (5, 6, 7, 8):
        for n in (10, 20):
            o[f"同池 {n} 檔＋{s} 分以上"] = P(al, N=n, smin=s)
    o["兩個策略都選到（各自出場）"] = P(al, vote=2)
    for nm, e in (("抱 60 天", ("H", 61)), ("跌破 20 日線", ("ma20", 60)), ("跌破 60 日線", ("ma60", 250)), ("高點回落 20%", ("trail", 250))):
        o[f"兩個策略都選到＋{nm}"] = P(al, vote=2, ex=e)
        o[f"同池 10 檔＋{nm}"] = P(al, ex=e)
        o[f"同池 10 檔＋7 分以上＋{nm}"] = P(al, ex=e, smin=7)
    for n in (10, 20):
        o[f"同池 {n} 檔＋族群先熱"] = P(al, N=n, hot=True)
    for r in (2, 3):
        for u in itertools.combinations(NAMES, r):
            u, nm = " ".join(u), "＋".join(NAMES[x] for x in u)
            o[f"同池 10 檔：{nm}"] = P(u)
            o[f"分開做：{nm}"] = S(u)
    return o


def _w(a):
    nm, s, e, n = a
    return nm, rate(variants()[nm], s, e, n)


def scan(names, s, e, n=10):
    setup()
    with mp.get_context("fork").Pool(4) as p:
        return dict(p.imap(_w, [(x, s, e, n) for x in names], chunksize=1))


def show(R):
    for k, v in sorted(R.items(), key=lambda x: -x[1][5]):
        print(k, v)


def check():
    c = setup()
    print({k: len(v) for k, v in c["E"].items()})
    di = {d: i for i, d in enumerate(G["days"])}
    for k, fn in (("NH", "live_newhigh"), ("TH", None), ("CL", "sw_climb_hybrid")):
        r = pool(k, start=REAL if k == "CL" else IS0)
        print(k, q(r.eq), len(r.trades), round(float(np.mean([x["ret"] for x in r.trades])) * 100, 2))
        if fn:
            with open(L.D / "reports" / f"{fn}_trades.csv", encoding="utf-8-sig") as f:
                o = {(x["進場日"], x["代號"]): float(x["報酬%（扣成本）"]) for x in csv.DictReader(f)}
            E = {(G["days"][t], G["codes"][j]) for t, j in c["E"][k]}
            mine = {(x["in"], x["code"]): x["ret"] * 100 for x in r.trades}
            both = [(mine[z], o[z]) for z in mine if z in o]
            print("  官方", len(o), "在我的訊號裡", sum(z in E for z in o), "同筆", len(both), "報酬差中位", round(float(np.median([abs(a - b) for a, b in both])), 3), [z for z in o if z not in E][:5])
    return di


ALL, THREE = "CL NH TH LA", "CL NH TH"
PER = (("is", IS0, IS1), ("mid", OOS, "2024-06-30"), ("new", RECENT, None), ("full", IS0, None))


def opts():
    S = lambda *a, **k: (lambda **z: split(*a, **k, **z))  # noqa: E731
    P = lambda *a, **k: (lambda **z: pool(*a, **k, **z))  # noqa: E731
    bad = L.shb((X["mk60"] <= 0)[:, None], 1)[:, 0]
    o = {"現行：四份各 25%": S(ALL), "三份（不含即將起漲）": S(THREE), "同池 10 檔＋7 分以上": P(ALL, N=10, smin=7), "同池 40 檔、每個策略最多 10 檔": P(ALL, N=40, own=10)}
    o |= {f"調回比例：{n}": S(ALL, reb=r) for n, r in (("每月", 1), ("每年", 12), ("從不", 0))}
    o |= {f"每個策略格數 × {m}": S(ALL, mul=m) for m in (0.5, 2)}
    o |= {f"量價齊揚＋創新高只買 {k} 分以上": S(ALL, per={"CL": {"smin": k}, "NH": {"smin": k}}) for k in (5, 7)}
    o |= {f"族群點火只買 {k} 分以上": S(ALL, per={"TH": {"smin": k}}) for k in (5, 7)}
    o["大盤在 60 日線下不買"] = S(ALL, skip=bad)
    o["即將起漲改跌破 60 日線賣"] = S(ALL, per={"LA": {"ex": ("ma60", 250)}})
    o["量價齊揚改跌破 60 日線賣"] = S(ALL, per={"CL": {"ex": ("ma60", 250)}})
    o["全部加高點回落 20% 賣"] = S(ALL, ex=("trail", 250))
    o |= {f"滑價來回多 {n}%": S(ALL, slip=n / 100) for n in (0.3, 0.6)}
    o["全部晚 1 天收盤買"] = S(ALL, delay=1)
    o["三份＋0050 各 25%"] = S(THREE, bench=0.25)
    o["量價齊揚 40%、其他各 20%"] = S(ALL, w=[.4, .2, .2, .2])
    o["依 2019 以前的波動反比分錢"] = S(ALL, w=C["ivw"])
    o["成交額 2 億以上才買"] = S(ALL, keep=lambda t, j: np.nan_to_num(G["val20"][t - 1, j]) >= 2e8)
    for k in NAMES:
        o[f"單獨：{NAMES[k]}"] = P(k, N=SLOT[k])
        if k != "LA":
            o[f"拿掉{NAMES[k]}"] = S(" ".join(x for x in NAMES if x != k))
    return o


def _o(a):
    nm, (p, s, e) = a
    return nm, p, rate(opts()[nm], s, e, 5)


def calc():
    c = setup()
    R: dict = {}
    D = G["days"]
    eq = {k: pd.Series(pool(k, N=SLOT[k]).eq) for k in NAMES}
    r = pd.DataFrame(eq).pct_change().dropna()
    b = L.bench_0050()
    r["0050"] = pd.Series(b).pct_change()
    iv = 1 / r.loc[:IS1, list(NAMES)].std()
    C["ivw"] = [float(x) for x in iv / iv.sum()]
    R["ivw"] = C["ivw"]
    R["corr"] = {n: r.loc[a:z].corr().round(2).to_dict() for n, a, z in (("全期", IS0, "9"), ("2024-07 後", RECENT, "9"))}
    down = r["0050"] <= r["0050"].quantile(0.05)
    R["corr_down"] = r[down].corr().round(2).to_dict()
    R["yr"] = {k: {y: round(float((1 + v).prod() - 1) * 100, 1) for y, v in r[k].groupby(r.index.str[:4])} for k in r}
    jobs = [(n, p) for n in opts() for p in PER]
    with mp.get_context("fork").Pool(4) as pl:
        R["opt"] = {}
        for n, p, v in pl.imap_unordered(_o, jobs, chunksize=1):
            R["opt"].setdefault(n, {})[p] = v
    R["opt"] = {n: R["opt"][n] for n in opts()}
    R["b0050"] = {p: q(b, a, z) for p, a, z in PER}
    # 為什麼同池變差：每個策略單獨做買得到幾筆、同池買到幾筆、每筆報酬
    pr = pool(ALL, N=10)
    R["crowd"] = {}
    for k in NAMES:
        x, y = [t["ret"] for t in pool(k, N=SLOT[k]).trades], [t["ret"] for t in pr.trades if t["s"] == k]
        d = sum(t["hold"] for t in pr.trades if t["s"] == k)
        R["crowd"][k] = {"sig": len([1 for t, _ in c["E"][k] if D[t] >= IS0]), "solo": [len(x), round(float(np.mean(x)) * 100, 2)], "pool": [len(y), round(float(np.mean(y)) * 100, 2)], "days": d}
    # 重疊：同一檔、前後 20 天內另一個策略也選到；重疊的之後比較會漲嗎
    x60 = RL.future()["x"]
    mk = {}
    for k in NAMES:
        z = np.zeros(G["A"].shape, bool)
        for t, j in c["E"][k]:
            z[t, j] = True
        mk[k] = z
    past = {k: L.rs(v.astype(float), 21, "max", 1) > 0 for k, v in mk.items()}
    R["overlap"] = {}
    for k in NAMES:
        o = np.any([past[m] for m in NAMES if m != k], 0)
        v = {}
        for p, a, z in PER[:3]:
            m = np.array([a <= d <= (z or "9") for d in D])[:, None]
            f = lambda s: [int(s.sum()), round(float(np.nanmean(x60[s])) * 100, 1)]  # noqa: E731
            v[p] = {"有重疊": f(mk[k] & o & m), "沒重疊": f(mk[k] & ~o & m)}
        R["overlap"][k] = v | {m: round(float((mk[k] & past[m]).sum() / mk[k].sum()) * 100) for m in NAMES if m != k}
    # 分數對現有三個策略有沒有用
    R["score"] = {k: {p: [f(mk[k] & (c["sp"] >= lo) & (c["sp"] <= hi) & np.array([a <= d <= (z or "9") for d in D])[:, None]) for lo, hi in ((0, 4), (5, 6), (7, 10))] for p, a, z in PER[:3]} for k in ("CL", "NH", "TH")}
    m4, m3 = split(ALL), split(THREE)
    rr = lambda z: dict(pd.Series(z.eq).pct_change().dropna())  # noqa: E731
    R["alpha"] = {n: {p: L.alpha({d: v for d, v in rr(z).items() if a <= d <= (e or "9")}, b) for p, a, e in PER} for n, z in (("四份", m4), ("三份", m3))}
    # 區塊重抽（20 天一塊）：四份的夏普有多少機會贏過 0050、同池
    pp = pd.DataFrame({"m4": pd.Series(m4.eq), "m3": pd.Series(m3.eq), "pool": pd.Series(pool(ALL, N=10, smin=7).eq), "b": pd.Series(b)}).dropna().pct_change().dropna()
    g = np.random.default_rng(1)
    R["boot"] = {}
    for p, a, z in PER:
        w = pp.loc[a:(z or "9")].to_numpy()
        n = len(w) // 20
        sh = []
        for _ in range(1000):
            i = (g.integers(0, len(w) - 20, n)[:, None] + np.arange(20)).ravel()
            sh.append(w[i].mean(0) / w[i].std(0))
        sh = np.array(sh)
        R["boot"][p] = {"四份贏 0050": round(float((sh[:, 0] > sh[:, 3]).mean()) * 100), "三份贏 0050": round(float((sh[:, 1] > sh[:, 3]).mean()) * 100), "四份贏同池": round(float((sh[:, 0] > sh[:, 2]).mean()) * 100), "三份贏四份": round(float((sh[:, 1] > sh[:, 0]).mean()) * 100)}
    t = pd.DataFrame(m4.trades)
    u = t.ret.sort_values(ascending=False)
    same = {}
    for o in m4.extra["open"]:
        same.setdefault(o["code"], []).append(o["s"])
    ind = L.revenue()["ind"]
    v20 = np.array([G["val20"][int(np.searchsorted(D, a)) - 1, G["ci"][k]] for a, k in zip(t["in"], t.code)])
    W = t.s.map({k: 0.25 / SLOT[k] for k in SLOT}).to_numpy()
    R["fight"] = {"n": len(t), "avg": round(float(t.ret.mean()) * 100, 2), "med": round(float(t.ret.median()) * 100, 2), "win": round(float((t.ret > 0).mean()) * 100), "worst": round(float(u.min()) * 100, 1), "best": round(float(u.max()) * 100, 1),
                  "top5": round(float(u[:len(u) // 20].sum() / u.sum()) * 100), "ind": pd.Series([ind.get(x, "?") for x in t.code]).value_counts(normalize=True).head(3).round(2).to_dict(), "cap": {s: [round(float(np.quantile(s * 1e4 * W / v20, x)) * 100, 2) for x in (0.5, 0.9, 0.99)] for s in (1000, 10000, 50000)},
                  "hold": [round(float(t.hold.mean()), 1), float(t.hold.median()), int(t.hold.max())], "dup": {k: v for k, v in same.items() if len(v) > 1}, "npos": len(m4.extra["open"])}
    exs = {}
    for k in NAMES:
        z = t[t.s == k].sort_values("ret")
        exs[k] = [[a, b_, k2, round(float(v) * 100, 1)] for a, b_, k2, v in zip(z["in"].iloc[[-1, -2, 0]], z["out"].iloc[[-1, -2, 0]], z.code.iloc[[-1, -2, 0]], z.ret.iloc[[-1, -2, 0]])]
    R["ex"] = exs
    from research_launch_lib import dates
    R["users"] = [[nm, G["codes"][j]] + [next((int(k_ - np.searchsorted(D, d)) for k_ in sorted(np.flatnonzero(mk[k][max(0, np.searchsorted(D, d) - 30):np.searchsorted(D, d) + 11, j]) + max(0, np.searchsorted(D, d) - 30), key=lambda u_: abs(u_ - np.searchsorted(D, d)))), None) for k in NAMES] for nm, d, _, js in dates() for j in js]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "result.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=lambda z: z.item() if hasattr(z, "item") else str(z)), encoding="utf-8")


if __name__ == "__main__":
    a = sys.argv[1]
    if a == "ent":
        climb_ent()
    elif a == "check":
        check()
    elif a == "is":
        R = scan(list(variants()), IS0, IS1)
        OUT.mkdir(parents=True, exist_ok=True)
        (OUT / "is.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
        show(R)
    elif a == "oos":
        R = {n: scan(list(variants()), x, y, 7) for n, x, y in (("mid", OOS, "2024-06-30"), ("new", RECENT, None))}
        (OUT / "oos.json").write_text(json.dumps(R, ensure_ascii=False, indent=1), encoding="utf-8")
        for n in R:
            print("==", n)
            show(R[n])
    elif a == "calc":
        calc()
    elif a == "report":
        import research_merge_texts as TX
        TX.main()
