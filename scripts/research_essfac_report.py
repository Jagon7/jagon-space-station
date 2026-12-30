#!/usr/bin/env python3
"""
兩個從「策略本質」推出的因子（事前登記 docs/research/essfac/prereg.md，2026-12-30）
  A sw_volsurge_lowdt：出量做多＋放量那 5 天當沖比低（A1 主要；A2 沒有比之前高；A3 扣掉當沖後仍放量）
  B dt_margincall_cut：連跌後開低搶反彈＋融資 3 天減 ≥ 15%
先在 Actions 跑 research_essfac.py dump 產生 data/research/round7/essfac_{a,b}.npz（大檔，不進 main），再本機跑：
  python scripts/research_essfac_report.py num   # 全部實測 → data/research/essfac/num.json
  python scripts/research_essfac_report.py md    # 制式報告（文字在 docs/research/essfac/texts.py）
"""
from __future__ import annotations

import gzip
import json
import sys
import warnings
from collections import defaultdict

import numpy as np

import essfac_lib as L
from bt import Result, costs

warnings.filterwarnings("ignore")
OUT = L.RD / "essfac"

# ───────── A ─────────
E = L.z("a")
days = E["days"]
T, J = E["t"].astype(int), E["j"].astype(int)
Y = days[T]
MON = np.array([d[:7] for d in days])[T]
EVT = E["rnd"] == 0
GATE = np.r_[False, (E["tw"] > E["ma60"])[:-1]]
IS_END = "2019-12-31"
E["ouo"] = E["o"][:, 1] - 1 >= np.where(Y < "2015-06-01", .07, .10) - .005


def feats_a(lag=0):
    """lag＝0：T−5～T−1；lag＝1：資料晚一天到，用 T−6～T−2"""
    dt, has = L.dt_mat(days, E["codes"])
    V, C = E["v"].astype(float), E["c"].astype(float)
    lk = T[:, None] - np.arange(26, 0, -1)
    d, hs = dt[lk, J[:, None]].astype(float), has[lk]
    miss = np.isnan(d) & hs
    d[~hs] = np.nan
    up, lo = np.where(miss, np.minimum(3e7 / C, V), d), np.where(miss, 0, d)
    a, b = slice(21 - lag, 26 - lag), slice(1, 21)
    mid, nd = (up + lo) / 2, V * C - lo * C
    s = lambda x, q: x[:, q].sum(1)
    return {"up": s(up, a) / s(V, a), "lo": s(lo, a) / s(V, a), "m5": s(mid, a) / s(V, a), "m20": s(mid, b) / s(V, b),
            "ok": hs[:, 1:].all(1), "znd": (nd[:, a].mean(1) - nd[:, b].mean(1)) / nd[:, b].std(1, ddof=1)}


F = feats_a()
MODE = {"base": lambda f, p: np.ones(len(T), bool), "A1": lambda f, p: f["up"] < p.get("dt", .2),
        "A2": lambda f, p: f["m5"] <= f["m20"], "A3": lambda f, p: f["znd"] >= p.get("znd", 2.),
        "hi": lambda f, p: f["lo"] >= p.get("dt", .2)}


def run_a(p, cost_mult=1.0, seed=None, mode="A1", f=None, mask=None, **k):
    f = f or F
    if seed is not None:
        idx = np.flatnonzero(~EVT)
        sc = np.random.default_rng(seed).random(len(T))
        return L.port(E, idx, days, N=p["n"], H=p["hold"], cost_mult=cost_mult, gate=GATE, score=sc)
    m = EVT & (E["zv"] >= p["z"]) & MODE[mode](f, p)
    if mode != "base":
        m &= f["ok"]
    if mask is not None:
        m &= mask
    return L.port(E, np.flatnonzero(m), days, N=p["n"], H=p["hold"], cost_mult=cost_mult, gate=k.pop("gate", GATE), **k)


PA = {"dt": .2, "z": 2.0, "hold": 10, "n": 10}


def st(r, a=None):
    x = np.array([t["ret"] for t in r.trades]) * 100
    e = np.array(list(r.eq.values()))
    yrs = len(e) / 245
    return dict(sh=L.sharpe(r), i=L.sharpe(r, None, IS_END), o=L.sharpe(r, "2020-01-01"), n=len(x), avg=x.mean(), win=(x > 0).mean() * 100,
                dd=float((e / np.maximum.accumulate(e) - 1).min() * 100), ann=float((e[-1] ** (1 / yrs) - 1) * 100), expo=float(np.mean(list(r.expo.values())) * 100))


def num_a():
    R = {}
    for m in ("base", "A1", "A2", "A3", "hi"):
        R[m] = st(run_a(PA, mode=m))
    net = (E["o"][:, 10] - 1 - costs.cost("stock_swing")) * 100
    exc = (E["o"][:, 10] - 1 - E["pm"][T]) * 100
    pool = EVT & (E["zv"] >= 2) & GATE[T] & F["ok"] & ~E["lu"] & np.isfinite(exc) & ~E["bad"][:, 10] & (Y >= "2014-07-01")
    S = np.flatnonzero(pool)
    per = {"全": Y > "2", "內": Y <= IS_END, "外": Y > IS_END}
    H = {"A1": (F["up"] < .2, F["lo"] >= .2), "A2": (F["m5"] <= F["m20"], F["m5"] > F["m20"]), "A3": (F["znd"] >= 2, F["znd"] < 2)}
    for h, (p, q) in H.items():
        for nm, m in per.items():
            a, b = S[(p & m)[S]], S[(q & m)[S]]
            d, se, pv, ci = L.boot(exc[a], exc[b], MON[a], MON[b])
            R[f"檢定 {h} {nm}"] = dict(na=len(a), nb=len(b), a=exc[a].mean(), b=exc[b].mean(), d=d, se=se, p=pv, ci=ci)
    R["不知道筆數"] = int((~(F["up"] < .2) & ~(F["lo"] >= .2))[S].sum())
    b0, rng = np.flatnonzero(EVT & (E["zv"] >= 2) & F["ok"]), np.random.default_rng(1)
    for h in H:
        k = int(H[h][0][b0].sum())
        sh = [L.sharpe(L.port(E, np.sort(rng.choice(b0, k, replace=False)), days, gate=GATE), "2020-01-01") for _ in range(200)]
        R[f"隨機丟 {h}"] = dict(keep=k / len(b0), q=[float(x) for x in np.percentile(sh, [5, 50, 95])])

    def two(nm, p=PA, **k):
        for m in ("base", "A1", "A3"):
            R[f"{nm}|{m}"] = st(run_a(p, mode=m, **k))
    for v in (5, 15, 20):
        two(f"抱 {v} 天", {**PA, "hold": v})
    for v in (5, 20):
        two(f"{v} 檔", {**PA, "n": v})
    for v in (.08, .10, .15):
        two(f"停損 {v:.0%}", stop=v)
    for v in (1.5, 2.5, 3):
        two(f"放量 {v}", {**PA, "z": v})
    for v in (.1, .15, .25, .3, .4):
        R[f"當沖比 <{v:.0%}"] = st(run_a({**PA, "dt": v}))
    for v in (1.5, 2.5, 3):
        R[f"扣當沖放量 ≥{v}"] = st(run_a({**PA, "znd": v}, mode="A3"))
    R["當沖比 ≥40%"] = st(run_a({**PA, "dt": .4}, mode="hi"))
    two("不看大盤", gate=None)
    two("前 5 天漲 >15%", mask=E["r5"] > .15)
    two("前 5 天漲 ≤15%", mask=E["r5"] <= .15)
    two("20 日均額 ≥3 億", mask=E["val20"] >= 3e8)
    two("20 日均額 <3 億", mask=E["val20"] < 3e8)
    two("隔天開盤買", entry="open")
    two("收盤賣", exit="close")
    two("量沒有縮(昨量≥5日均)", mask=(E["v"][:, 25] >= E["v"][:, 21:26].mean(1)))
    two("量縮(昨量<5日均)", mask=(E["v"][:, 25] < E["v"][:, 21:26].mean(1)))
    two("排序:當沖比低優先", score=-F["m5"])
    two("排序:放量大優先", score=E["zv"])
    M = L.mg_mat(days, E["codes"])
    mc = (M[T - 1, J] - M[T - 6, J]) * 1000 / E["v"][:, 21:].sum(1)
    two("融資增 >5% 量", mask=mc > .05)
    two("融資增 ≤5% 量", mask=mc <= .05)
    for c in (1.21, 1.42, 1.64, 2):
        two(f"成本×{c}", **{"cost_mult": c})
    two("資料晚一天", f=feats_a(1))
    rs = np.random.default_rng(3)
    for m in ("A1", "A3"):
        R[f"漏掉 20% 訊號|{m}"] = float(np.median([L.sharpe(run_a(PA, mode=m, mask=rs.random(len(T)) > .2)) for _ in range(20)]))
    # 同年三等分、同規模
    yr = np.array([int(d[:4]) for d in Y])
    q3 = np.full(len(T), -1)
    for y in range(2014, 2027):
        s = S[yr[S] == y]
        q3[s] = np.searchsorted(np.nanpercentile(F["m5"][s], [33.3, 66.7]), F["m5"][s])
    for q in range(3):
        R[f"同年三等分 {q}"] = {k: [int(len(z := S[((q3 == q) & m)[S]])), float(exc[z].mean())] for k, m in per.items()}
    sz = E["val20"]
    for a, b in ((0, 1e8), (1e8, 3e8), (3e8, 1e9), (1e9, 1e13)):
        for g, w in (("低", F["up"] < .2), ("高", F["lo"] >= .2)):
            R[f"均額 {a / 1e8:g}～{b / 1e8:g} 億 {g}"] = {k: [int(len(z := S[(w & m & (sz >= a) & (sz < b))[S]])), float(exc[z].mean())] for k, m in per.items()}
    # 延續性
    for h in (1, 3, 5, 10, 15, 20):
        x = (E["o"][:, h] - 1) * 100
        R[f"毛報酬 第{h}天"] = {g: [float(np.nanmean(x[S[(w & m)[S]]])) for m in (per["內"], per["外"])] for g, w in (("低", F["up"] < .2), ("高", F["lo"] >= .2))}
    # 集中、最慘、跌停、漲停買不到
    for m in ("base", "A1", "A3"):
        r = run_a(PA, mode=m)
        x = sorted(((t["ret"] * 100, t["in"], t["out"], t["code"]) for t in r.trades), reverse=True)
        v = np.array([q[0] for q in x])
        mo = defaultdict(float)
        for q in x:
            mo[q[1][:7]] += q[0]
        ii = np.array([t["i"] for t in r.trades])
        ys = defaultdict(lambda: 1.0)
        for d, w in r.rets().items():
            ys[d[:4]] *= 1 + w
        R[f"集中 {m}"] = dict(total=v.sum(), top10=v[:10].sum(), top5m=sorted(mo.values())[-5:], best=x[:4], worst=x[-4:], last=[(t["ret"] * 100, t["in"], t["out"], t["code"]) for t in r.trades[-5:]],
                            cap1pct=float(np.percentile(E["val20"][ii], 10) * .01), late=int(sum(t["hold"] > 10 for t in r.trades)), yr={k: (q - 1) * 100 for k, q in ys.items()})
    R["訊號當天收漲停"] = {m: float((E["lu"] & pool0).sum() / pool0.sum()) for m, pool0 in (("base", EVT & (E["zv"] >= 2) & GATE[T]), ("A1", EVT & (E["zv"] >= 2) & GATE[T] & (F["up"] < .2)))}
    return R


# ───────── B ─────────
B = L.z("b")
bd = B["days"]
bt_, bj = B["t"].astype(int), B["j"].astype(int)
MG = L.mg_mat(bd, B["codes"])
BD = bd[bt_]
GAP = B["o"] / B["ref"] - 1
PB = {"cut": .15, "drop": .12, "lim": .04, "n": 5}
BIS = "2022-02-28"


def chg(k=3, lag=0):
    a, b = MG[bt_ - 1 - lag, bj].astype(float), MG[bt_ - 1 - lag - k, bj].astype(float)
    c = a / b - 1
    c[~(b >= 50)] = np.nan
    return c


CH = chg()


def pick(p, rnd=False):
    m = (B["rnd"] == 1) if rnd else (B["rnd"] == 0) & (B["r3"] <= -p["drop"]) & (B["rk"] < p["n"]) & (GAP <= -p["lim"])
    return m & (GAP > -(B["lim"] - .005)) & ~B["lu_o"] & (BD >= "2014-01-06")


def exitp(kind="c", stop=None):
    c = np.where(B["ld_c"] & ~B["bad1"], B["no"], B["c"])
    if kind != "c":
        c = np.where(B["bad1"], c, B[kind])
    if stop:
        sp = B["o"] * (1 - stop)
        c = np.where(B["l"] <= sp, sp, c)
    return c


def nets(cm=1.0, **k):
    return exitp(**k) / B["o"] - 1 - costs.cost("stock_daytrade", cm)


def run_b(p, cost_mult=1.0, seed=None, mask=None, ch=None, **k):
    ch = CH if ch is None else ch
    r = nets(cost_mult, **k)
    m = pick(p) & np.isfinite(r)
    if mask is None:
        m &= ch <= -p["cut"] if p["cut"] else True
    else:
        m &= mask
    idx = np.flatnonzero(m)
    if seed is not None:
        rng, by = np.random.default_rng(seed), defaultdict(list)
        for i in np.flatnonzero((B["rnd"] == 1) & ~B["lu_o"] & np.isfinite(r)):
            by[bt_[i]].append(i)
        new = []
        cnt = defaultdict(int)
        for i in idx:
            cnt[bt_[i]] += 1
        for d, c in cnt.items():
            q = by.get(d, [])
            new += list(rng.choice(q, min(c, len(q)), replace=False)) if q else []
        idx = np.array(sorted(new), int)
    pnl = {str(d): 0.0 for d in bd if "2014-01-06" <= d < bd[-1]}
    tr, cnt = [], defaultdict(int)
    for i in idx[np.argsort(bt_[idx], kind="stable")]:
        d = str(BD[i])
        if d not in pnl:
            continue
        pnl[d] += float(r[i])
        cnt[d] += 1
        tr.append({"in": d, "out": d, "ret": float(r[i]), "hold": 0, "code": str(B["codes"][bj[i]]), "why": "收盤跌停→隔天開盤" if B["ld_c"][i] and not B["bad1"][i] else "收盤", "i": int(i)})
    cap = max(1.0, float(np.percentile(list(cnt.values()), 90))) if cnt else 1.0
    return Result(pnl=pnl, capital=cap, trades=tr)


def sb(r):
    x = np.array([t["ret"] for t in r.trades]) * 100
    if not len(x):
        return dict(n=0)
    v = np.array([t["in"] <= BIS for t in r.trades])
    e = np.cumsum(list(r.rets().values()))
    f = lambda q: [int(len(q)), float(q.mean()) if len(q) else None]
    return dict(sh=L.sharpe(r), n=len(x), avg=x.mean(), med=float(np.median(x)), win=(x > 0).mean() * 100, val=f(x[v]), seen=f(x[~v]),
                dd=float((e - np.maximum.accumulate(np.r_[0, e])[1:]).min() * 100), cap=r.capital)


def m1_paths(idx):
    """已有的 1 分 K（基準用開盤對齊）：{i: (開盤, 分鐘陣列, 收)}"""
    want = {f"{BD[i]}|{B['codes'][bj[i]]}": i for i in idx}
    out = {}
    for ym in sorted({k[:7] for k in want}):
        f = L.RD / "intraday_1m" / f"{ym}.json.gz"
        if not f.exists():
            continue
        d = json.load(gzip.open(f))
        for k, i in want.items():
            if k[:7] == ym and d.get(k) and d[k][1]:
                out[i] = np.array(d[k][1], float)
    return out


def num_b():
    R = {}
    allm = np.ones(len(bt_), bool)
    fin = np.isfinite(MG)
    noM = np.array([not fin[max(0, t - 20):t, j].any() for t, j in zip(bt_, bj)])
    R["對照"] = sb(run_b(PB, mask=allm))
    R["B1"] = sb(run_b(PB))
    r = nets() * 100
    base = pick(PB) & np.isfinite(r)
    W = {"原": PB, "放寬": {**PB, "drop": .10, "lim": .03, "n": 10}}
    dv, cu = MG[bt_ - 1, bj] * 1000 / B["v20"], (MG[bt_ - 4, bj] - MG[bt_ - 1, bj]) * 1000 / B["v3"]
    pers = (("驗證", BD <= BIS), ("看過", BD > BIS), ("全", BD > "2"))
    for w, p in W.items():
        m0 = pick(p) & np.isfinite(r)
        for nm, m in pers:
            q = np.flatnonzero(m0 & m & np.isfinite(CH))
            for h, c in (("B1", CH[q] <= -.15), ("融資沒增", CH[q] <= 0), ("B2", dv[q] > np.nanmedian(dv[q])), ("B3", cu[q] > np.nanmedian(cu[q]))):
                a, b = q[c], q[~c]
                d, se, pv, ci = L.boot(r[a], r[b], BD[a], BD[b])
                R[f"{w} {h} {nm}"] = dict(na=len(a), nb=len(b), a=r[a].mean(), b=r[b].mean(), d=d, se=se, p=pv, ci=ci)
    G = {"融資減": CH <= -.15, "融資沒減 15%": CH > -.15, "融資增加": CH > 0, "融資沒增加": CH <= 0, "近 20 天完全沒融資": noM}
    for g, m in G.items():
        R[f"組 {g}"] = sb(run_b(PB, mask=m))
        R[f"組放寬 {g}"] = sb(run_b(W["放寬"], mask=m))
    for v in (.05, .10, .20, .25):
        R[f"減 ≥{v:.0%}"] = sb(run_b({**PB, "cut": v}))
    for k in (1, 2, 5):
        R[f"{k} 天減 ≥15%"] = sb(run_b(PB, ch=chg(k)))
    R["晚一天資料"] = sb(run_b(PB, ch=chg(3, 1)))

    def two(nm, p=PB, m=None, **k):
        m = allm if m is None else m
        R[f"{nm}|對照"], R[f"{nm}|B1"], R[f"{nm}|沒增"] = (sb(run_b(p, mask=m & c, **k)) for c in (allm, CH <= -.15, CH <= 0))
    for v in (.10, .15):
        two(f"跌 {v:.0%}", {**PB, "drop": v})
    for v in (.03, .05):
        two(f"掛 −{v:.0%}", {**PB, "lim": v})
    for v in (3, 10):
        two(f"{v} 檔", {**PB, "n": v})
    for v in (.03, .05, .07):
        two(f"停損 {v:.0%}", stop=v)
    two("隔天開盤賣", kind="no")
    two("隔天收盤賣", kind="nc")
    two("量 <1.2 倍", m=B["vr"] < 1.2)
    two("量 ≥2 倍", m=B["vr"] >= 2)
    two("排除前一天量 ≥2 倍", m=B["vr"] < 2)
    two("3 日跌 ≥18%", m=B["r3"] <= -.18)
    two("3 日跌 12～18%", m=B["r3"] > -.18)
    two("連 2 天跌停", m=B["ldp"].astype(bool) & B["ldp2"].astype(bool))
    two("股價 <50", m=B["ref"] < 50)
    two("股價 ≥50", m=B["ref"] >= 50)
    tw1 = np.r_[np.nan, B["tw"][1:] / B["tw"][:-1] - 1]
    pt = tw1[bt_ - 1]
    two("前一天加權跌 ≥1%", m=pt <= -.01)
    two("前一天加權沒跌 1%", m=pt > -.01)
    up60 = (B["tw"] > B["ma60"])[bt_ - 1]
    two("季線上", m=up60)
    two("季線下", m=~up60)
    for c in (1.43, 1.87, 2, 3.17):
        two(f"成本×{c}", cost_mult=c)
    for g, m in (("B1", CH <= -.15), ("沒增", CH <= 0), ("對照", allm)):
        rr = run_b(PB, mask=m)
        x = sorted(((t["ret"] * 100, t["in"], t["code"], round(float(CH[t["i"]] * 100), 1)) for t in rr.trades), reverse=True)
        v = np.array([q[0] for q in x])
        dd = defaultdict(list)
        for q in x:
            dd[q[1]].append(q[0])
        ys = defaultdict(list)
        for q in x:
            ys[q[1][:4]].append(q[0])
        ii = np.array([t["i"] for t in rr.trades])
        R[f"集中 {g}"] = dict(n=len(v), sum=v.sum(), wo3=v[3:].mean(), days=len(dd), topday=sorted(((sum(q), k, len(q)) for k, q in dd.items()), reverse=True)[:3], best=x[:4], worst=x[-4:],
                            last=sorted(x, key=lambda q: q[1])[-6:], yr={k: [len(q), float(np.mean(q))] for k, q in sorted(ys.items())}, ldc=int(B["ld_c"][ii].sum()), cap1pct=float(np.percentile(B["val20"][ii], 10) * .01), vol=float(np.median(B["val20"][ii])))
    # 跌幅、量控制後的迴歸
    q = np.flatnonzero(base & np.isfinite(CH))
    X = np.c_[np.ones(len(q)), CH[q] <= -.15, B["r3"][q], GAP[q], B["vr"][q] < 1.2, B["r20"][q]]
    be, *_ = np.linalg.lstsq(X, r[q], rcond=None)
    rng, ds = np.random.default_rng(0), sorted(set(bt_[q]))
    loc = {d: np.flatnonzero(bt_[q] == d) for d in ds}
    bs = []
    for _ in range(1000):
        s = np.concatenate([loc[d] for d in rng.choice(ds, len(ds))])
        bs.append(np.linalg.lstsq(X[s], r[q][s], rcond=None)[0][1])
    R["控制後 B1"] = dict(b=float(be[1]), se=float(np.std(bs)), p=float(np.mean(np.array(bs) <= 0)))
    # 1 分 K：買貴多少、早賣
    p1 = m1_paths(np.flatnonzero(base))
    R["1 分 K 涵蓋"] = dict(對照=[len(p1), int((base & (BD >= "2020-03")).sum())], B1=[sum(CH[i] <= -.15 for i in p1), int((base & (BD >= "2020-03") & (CH <= -.15)).sum())])
    for g, f in (("對照", lambda i: True), ("B1", lambda i: CH[i] <= -.15), ("沒增", lambda i: CH[i] <= 0)):
        ii = [i for i in p1 if f(i)]
        at = lambda a, m: a[max(0, int((a[:, 0] <= m).sum()) - 1), 4]   # 那時還沒成交就用第一筆
        co = costs.cost("stock_daytrade")
        res = {"n": len(ii)}
        for nm, m in (("09:01", 0), ("09:05", 4), ("09:10", 9)):
            res["買 " + nm] = float(np.mean([p1[i][-1, 4] / at(p1[i], m) - 1 - co for i in ii]) * 100)
        for nm, m in (("09:30", 29), ("10:00", 59), ("11:00", 119), ("13:00", 239), ("收盤", 999)):
            res["賣 " + nm] = float(np.mean([at(p1[i], m) / p1[i][0, 1] - 1 - co for i in ii]) * 100)
        R[f"1 分 K {g}"] = res
    return R


def main():
    if sys.argv[1] == "num":
        OUT.mkdir(exist_ok=True)
        R = {"A": num_a(), "B": num_b()}
        (OUT / "num.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=lambda x: x.item() if hasattr(x, "item") else str(x)), encoding="utf-8")
    else:
        import essfac_texts
        essfac_texts.build(sys.modules[__name__])


if __name__ == "__main__":
    main()
