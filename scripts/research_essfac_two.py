#!/usr/bin/env python3
"""
因子普查過關的兩個策略做完整回測（事前登記 docs/research/essfac/prereg_all.md；只研究，線上規則不動）
  dt_covernext_sb：融券最後回補日隔天放空＋5 天融券減少張數 ≥ 20 日均量 10%
  dt_exday_run20：除息日開盤放空＋除息前 20 日漲 ≥ 4%（另比總公司分點買超 ≥ 2%）
  python scripts/research_essfac_two.py num → data/research/essfac/two.json；md → 制式報告（文字在 scripts/essfac_texts.py）
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict

import numpy as np

import essfac_lib as L
import research_essfac_all as M
from bt import Result, costs

P, DL, CI = M.P, M.DL, M.CI
C, O, H, LO, REF, A, K, BAD, V = (P[k] for k in ("C", "O", "H", "L", "REF", "A", "K", "BAD", "V"))
N0 = len(DL)
LIM = np.where(M.days < "2015-06-01", .07, .10)
SF = set(json.loads((M.D / "strategy" / "stockfutures.json").read_text(encoding="utf-8"))["codes"])
SFM = np.array([c in SF for c in M.codes])
val = np.full(K.shape, np.nan)
_c = np.nancumsum(np.nan_to_num(C * V), 0)
val[20:] = (_c[20:] - _c[:-20]) / 20
LIQ = (val >= 5e7) & (C >= 10) & ~BAD   # 前一天收盤看
with np.errstate(all="ignore"):
    POOL = np.array([np.nan] + [float(np.nanmean(np.where(LIQ[t - 1] & ~BAD[t], C[t] / O[t] - 1, np.nan))) for t in range(1, N0)]) * 100


def feat(t, j):
    f = {"t": t, "j": j}
    a = lambda n: float(A[t - 1, j] / A[t - 1 - n, j] - 1)
    f.update(gap=float(O[t, j] / REF[t, j] - 1), r5=a(5), r20=a(20), val=float(val[t - 1, j]), px=float(C[t - 1, j]), tw=float(P["tw"][t - 1] / P["tw"][t - 2] - 1),
             tw20=float(P["tw"][t - 1] / P["tw"][t - 21] - 1), up=bool(P["tw"][t - 1] > np.nanmean(P["tw"][t - 60:t])), red=bool(C[t - 1, j] > O[t - 1, j]))
    s, m, v = M.short_bal(), M.mg(), M.v20()[t - 1, j] / 1000
    f.update(sb=float((s[t - 6, j] - s[t - 1, j]) / v), sb2=float((s[t - 7, j] - s[t - 2, j]) / v), sr=float(s[t - 6, j] / m[t - 6, j]) if m[t - 6, j] > 0 else np.nan, sz=float(s[t - 6, j] / v), left=float(s[t - 1, j] / v))
    return f


def ok(t, j):
    return LIQ[t - 1, j] and not BAD[t, j] and np.isfinite(O[t, j]) and abs(O[t, j] / REF[t, j] - 1) < LIM[t] - .005


def ev_cover(off=1, sf=True):
    o = {}
    for mk, c, a, z, w in M.J(M.RD / "swing51" / "term.json.gz"):
        if a in DI and c in CI and a >= "2015-01-05" and w != "減資":
            t, j = DI[a] + off, CI[c]
            if 25 < t < N0 - 1 and (sf is None or SFM[j] == sf) and ok(t, j):
                o[(t, j)] = w
    out = []
    for (t, j), w in sorted(o.items()):
        f = feat(t, j)
        f["why"] = "股東會" if "股東" in w else "現增" if "增" in w else "除權息"
        f["key"] = f["val"]
        out.append(f)
    return out


DI = M.DI
EXJ = np.full(K.shape, np.nan, np.float32)
EXJ[1:] = K[1:] / K[:-1] - 1


def ev_ex(sf=True, y=.02):
    T, Jj = np.nonzero((EXJ >= y) & (EXJ <= .2))
    out = []
    for t, j in zip(T, Jj):
        if t < 25 or t >= N0 - 1 or DL[t] < "2014-01-06" or (sf is not None and SFM[j] != sf) or not ok(t, j):
            continue
        f = feat(int(t), int(j))
        h = M.hq().get(f"{M.codes[j]}_{DL[t]}")
        f.update(y=float(EXJ[t, j]), hq=None if not h or h[0] is None else float(h[0]), key=float(EXJ[t, j]))
        out.append(f)
    return out


def pnl1(f, stop=.075, ex="c"):
    """空單毛損益（小數）與出場原因"""
    t, j = f["t"], f["j"]
    o = float(O[t, j])
    if stop and H[t, j] >= REF[t, j] * (1 + stop) > o:
        return 1 - float(REF[t, j]) * (1 + stop) / o, "停損"
    k = K[t + 1, j] / K[t, j]
    nx = float(O[t + 1, j] * k)
    if ex == "c":
        if C[t, j] / REF[t, j] - 1 >= LIM[t] - .003 and np.isfinite(nx):
            return 1 - nx / o, "漲停補不回→隔天開盤"
        return 1 - float(C[t, j]) / o, "收盤"
    x = nx if ex == "no" else float(C[t + 1, j] * k)
    return (1 - x / o, "隔天") if np.isfinite(x) else (1 - float(C[t, j]) / o, "收盤")


def top(ev, n):
    by = defaultdict(list)
    for f in ev:
        by[f["t"]].append(f)
    return [f for t in sorted(by) for f in sorted(by[t], key=lambda f: -f["key"])[:n]]


def run(ev, start, n=10, stop=.075, ex="c", cm=1.0, slip=0.0, w=None):
    cst = costs.cost("stock_daytrade", cm) + slip
    pnl = {d: 0.0 for d in DL if d >= start and d < DL[-1]}
    tr_, cnt = [], defaultdict(float)
    for f in top(ev, n):
        g, why = pnl1(f, stop, ex)
        r = float(g) - cst
        u = 1.0 if w is None else w(f)
        d = DL[f["t"]]
        if d not in pnl or not np.isfinite(r):
            continue
        pnl[d] += r * u
        cnt[d] += u
        tr_.append({"in": d, "out": d, "ret": r, "hold": 0, "code": str(M.codes[f["j"]]), "side": "空", "why": why, "f": f})
    return Result(pnl=pnl, capital=max(1.0, float(np.percentile(list(cnt.values()), 90))) if cnt else 1.0, trades=tr_)


def st(r, cut=None):
    x = np.array([t["ret"] for t in r.trades]) * 100
    if len(x) < 2:
        return dict(n=len(x))
    e = np.cumsum(list(r.rets().values()))
    o = dict(sh=L.sharpe(r), n=len(x), avg=x.mean(), med=float(np.median(x)), win=(x > 0).mean() * 100, dd=float((e - np.maximum.accumulate(np.r_[0, e])[1:]).min() * 100), cap=r.capital, ann=float(np.mean(list(r.rets().values())) * 24500),
             stop=sum(t["why"] == "停損" for t in r.trades))
    if cut:
        o["i"], o["o"] = L.sharpe(r, None, cut), L.sharpe(r, M.DL[M.ix(cut) + 1])
        for k, q in (("ai", [t["ret"] for t in r.trades if t["in"] <= cut]), ("ao", [t["ret"] for t in r.trades if t["in"] > cut])):
            o[k], o["n" + k] = (float(np.mean(q)) * 100 if q else None), len(q)
    return o


def rnd_ev(ev, seed, same_day=True):
    """同一天、同樣檔數，改從有個股期、流動性同門檻的股票隨機挑"""
    rng, by, out = np.random.default_rng(seed), defaultdict(int), []
    for f in ev:
        by[f["t"]] += 1
    for t, k in by.items():
        q = np.flatnonzero(LIQ[t - 1] & ~BAD[t] & SFM & np.isfinite(O[t]) & (np.abs(O[t] / REF[t] - 1) < LIM[t] - .005))
        for j in rng.choice(q, min(k, len(q)), replace=False):
            out.append({"t": t, "j": int(j), "key": 0.0})
    return out


def m1x(tr_):
    """有 1 分 K 的筆數裡：晚一點進、早一點出"""
    o = defaultdict(list)
    for q in sorted(tr_, key=lambda q: q["in"]):
        b = M.M1.get(q["in"], q["code"])
        if b is None or not len(b):
            continue
        p = 1 + b[:, 4] / 1e4
        o0 = 1 + b[0, 1] / 1e4
        at = lambda m: p[max(0, int((b[:, 0] <= m).sum()) - 1)]
        o["收盤（開盤進）"].append(1 - p[-1] / o0)
        for nm, m in (("09:01", 0), ("09:05", 4), ("09:15", 14), ("09:30", 29)):
            o["進 " + nm].append(1 - p[-1] / at(m))
        for nm, m in (("09:30", 29), ("10:00", 59), ("11:00", 119), ("12:00", 179), ("13:00", 239)):
            o["出 " + nm].append(1 - at(m) / o0)
    return {k: [len(v), float(np.mean(v)) * 100 - .23] for k, v in o.items()}


def common(ALL, good, start, cut, n=10):
    """兩個策略共用的實測；good(f)＝符合因子"""
    G_ = [f for f in top(ALL, n) if good(f)]
    B = top(ALL, n)
    R = {}
    s = lambda ev, **k: st(run(ev, start, **k), cut)
    R["原策略"], R["加上因子"] = s(B), s(G_)
    R["不符合的"] = s([f for f in B if not good(f)])
    R["先篩再取前 10"] = s([f for f in ALL if good(f)])
    for x in (.03, .05, .10, None):
        R[f"停損 {x}"] = s(G_, stop=x)
    R["隔天開盤補"], R["隔天收盤補"] = s(G_, ex="no", stop=None), s(G_, ex="nc", stop=None)
    for k in (1, 3, 5, 20):
        R[f"一天 {k} 檔"] = s([f for f in ALL if good(f)], n=k)
    for nm, q in {"均額 ≥3 億": lambda f: f["val"] >= 3e8, "均額 <3 億": lambda f: f["val"] < 3e8, "均額 ≥10 億": lambda f: f["val"] >= 1e9, "開高": lambda f: f["gap"] > 0, "開低": lambda f: f["gap"] <= 0, "開高 ≥2%": lambda f: f["gap"] >= .02,
                  "前一天加權跌 ≥1%": lambda f: f["tw"] <= -.01, "前一天加權漲 ≥1%": lambda f: f["tw"] >= .01, "加權在季線上": lambda f: f["up"], "加權在季線下": lambda f: not f["up"], "前一天收紅": lambda f: f["red"], "前一天收黑": lambda f: not f["red"],
                  "股價 <50": lambda f: f["px"] < 50, "股價 ≥50": lambda f: f["px"] >= 50, "20 日漲 ≥4%": lambda f: f["r20"] >= .04, "20 日漲 <4%": lambda f: f["r20"] < .04, "5 日漲 ≥5%": lambda f: f["r5"] >= .05, "5 日漲 <5%": lambda f: f["r5"] < .05,
                  "融券減 ≥10%": lambda f: f["sb"] >= .1, "融券減 <10%": lambda f: f["sb"] < .1}.items():
        R[nm] = s([f for f in G_ if q(f)])
        R[nm + "｜不符合因子的"] = s([f for f in B if q(f) and not good(f)])
    R["符合的押 2 倍"] = s(B, w=lambda f: 2.0 if good(f) else 1.0)
    for x in (.1, .2, .3, .5):
        R[f"多 {x}% 滑價"], R[f"多 {x}% 滑價｜原策略"] = s(G_, slip=x / 100), s(B, slip=x / 100)
    R["成本加倍"] = s(G_, cm=2)
    rs = np.random.default_rng(5)
    R["漏掉 20%（20 次中位夏普）"] = float(np.median([L.sharpe(run([f for f in G_ if rs.random() > .2], start)) for _ in range(20)]))
    R["同一天隨機空（20 次）"] = [float(np.mean([st(run(rnd_ev(G_, i), start))["avg"] for i in range(20)])), float(np.max([L.sharpe(run(rnd_ev(G_, i), start)) for i in range(20)]))]
    r = run(G_, start)
    x = sorted(((t["ret"] * 100, t["in"], t["code"], t["why"]) for t in r.trades), reverse=True)
    v = np.array([q[0] for q in x])
    dy, yr, by = defaultdict(float), defaultdict(list), defaultdict(list)
    for q in x:
        dy[q[1]] += q[0]
        yr[q[1][:4]].append(q[0])
    for t in run(B, start).trades:
        if not good(t["f"]):
            by[t["in"][:4]].append(t["ret"] * 100)
    sd = sorted(dy.values(), reverse=True)
    R["集中"] = dict(sum=float(v.sum()), n=len(v), wo5pct=float(v[max(1, len(v) // 20):].mean()), days=len(dy), top5day=float(sum(sd[:5])), worstday=sorted((round(q, 1), d) for d, q in dy.items())[:3], best=x[:4], worst=x[-4:], last=sorted(x, key=lambda q: q[1])[-6:],
                  yr={k: [len(q), float(np.mean(q)), len(by[k]), float(np.mean(by[k])) if by[k] else None] for k, q in sorted(yr.items())}, maxday=int(max(np.bincount([f["t"] for f in G_]))),
                  cap1pct=float(np.percentile([f["val"] for f in G_], 10) * .01), stopavg=float(np.mean([q[0] for q in x if q[3] == "停損"] or [np.nan])), months=dict(zip(*[z.tolist() for z in np.unique([DL[f["t"]][5:7] for f in G_], return_counts=True)])))
    lk = [f for f in G_ if C[f["t"], f["j"]] / REF[f["t"], f["j"]] - 1 >= LIM[f["t"]] - .003]
    R["收漲停"] = len(lk)
    R["1 分 K"] = m1x(r.trades)
    R["1 分 K｜原策略"] = m1x(run(B, start).trades)
    ex_ = lambda q: float(np.mean([pnl1(f)[0] * 100 + POOL[f["t"]] for f in q])) if q else None
    R["減同日股池（毛）"] = dict(符合=ex_(G_), 不符合=ex_([f for f in B if not good(f)]))
    return R


def reg(ev, cols):
    """每筆毛損益對多個條件一起迴歸；以日期重抽"""
    ev = [f for f in ev if all(np.isfinite(float(c(f))) for c in cols.values())]
    y = np.array([pnl1(f)[0] * 100 for f in ev])
    X = np.c_[np.ones(len(ev)), np.array([[float(c(f)) for c in cols.values()] for f in ev])]
    t = np.array([f["t"] for f in ev])
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    rng, ds = np.random.default_rng(0), np.unique(t)
    loc = {d: np.flatnonzero(t == d) for d in ds}
    B = np.array([np.linalg.lstsq(X[s], y[s], rcond=None)[0] for s in (np.concatenate([loc[d] for d in rng.choice(ds, len(ds))]) for _ in range(600))])
    return {k: [float(b[i + 1]), float((B[:, i + 1] <= 0).mean())] for i, k in enumerate(cols)}


SB = lambda f: f["sb"] >= .1
RU = lambda f: f["r20"] >= .04
S0, S1, CUT = "2015-01-05", "2014-01-06", "2020-12-31"


def num():
    R = {}
    U = ev_cover()
    c = common(U, SB, S0, CUT)
    q = lambda ev, **k: st(run(ev, S0, **k), CUT)
    B = top(U, 10)
    for x in (.02, .05, .1, .2, .3, .5):
        c[f"融券減 ≥{x:.0%}"] = q([f for f in B if f["sb"] >= x])
    for a, b in ((-9, 0), (0, .02), (.02, .05), (.05, .1), (.1, .2), (.2, 9)):
        c[f"分組 {a}～{b}"] = q([f for f in B if a <= f["sb"] < b])
    for off in (0, 2, 3):
        c[f"最後回補日 +{off} 天"] = q([f for f in top(ev_cover(off), 10) if f["sb"] >= .1])
    Z = ev_cover(sf=False)
    c["沒有個股期"], c["沒有個股期｜不符合"] = q([f for f in Z if SB(f)]), q([f for f in Z if not SB(f)])
    for w in ("股東會", "除權息", "現增"):
        c[f"原因 {w}"], c[f"原因 {w}｜不符合"] = q([f for f in B if SB(f) and f["why"] == w]), q([f for f in B if not SB(f) and f["why"] == w])
    c["資料晚一天"] = q([f for f in B if f["sb2"] >= .1])
    c["券資比 ≥5%"], c["券資比 ≥5% 但融券沒減"] = q([f for f in B if f["sr"] >= .05]), q([f for f in B if f["sr"] >= .05 and not SB(f)])
    c["融券餘額大（≥均量 10%）但沒減"] = q([f for f in B if f["sz"] >= .1 and not SB(f)])
    c["還剩很多沒補（餘額 ≥ 均量 10%）"], c["幾乎補完"] = q([f for f in B if SB(f) and f["left"] >= .1]), q([f for f in B if SB(f) and f["left"] < .1])
    c["迴歸"] = reg(B, {"融券減≥10%": SB, "5日漲≥5%": lambda f: f["r5"] >= .05, "20日漲≥4%": RU, "均額≥10億": lambda f: f["val"] >= 1e9, "券資比≥5%": lambda f: f["sr"] >= .05})
    c["兩個都要（融券減＋5 日漲 ≥5%）"] = q([f for f in B if SB(f) and f["r5"] >= .05])
    # 不在回補日的股票，融券同樣大減，隔天空有沒有用
    s, v = M.short_bal(), M.v20() / 1000
    red = np.zeros(s.shape, bool)
    red[6:] = (s[:-6] - s[5:-1]) / v[5:-1] >= .1     # 第 t 天可用
    ev = {(f["t"], f["j"]) for o in (0, 1, 2) for f in ev_cover(o, None)}
    T, Jj = np.nonzero(red & np.vstack([np.zeros((1, len(SFM)), bool), LIQ[:-1]]) & ~BAD & SFM)
    x = [(t, -(C[t, j] / O[t, j] - 1) * 100 + POOL[t]) for t, j in zip(T, Jj) if DL[t] >= S0 and (t, j) not in ev and np.isfinite(O[t, j])]
    c["平常日子融券大減隔天（減同日股池，毛）"] = [len(x), float(np.nanmean([k[1] for k in x]))]
    R["cover"] = c

    U = ev_ex()
    E3 = [f for f in U if f["y"] >= .03]
    c = common(E3, RU, S1, CUT)
    q = lambda ev, **k: st(run(ev, S1, **k), CUT)
    B = top(E3, 10)
    for x in (0, .02, .04, .06, .08, .12):
        c[f"20 日漲 ≥{x:.0%}"] = q([f for f in B if f["r20"] >= x])
    for a, b in ((-9, -.05), (-.05, 0), (0, .04), (.04, .08), (.08, .15), (.15, 9)):
        c[f"分組 {a}～{b}"] = q([f for f in B if a <= f["r20"] < b])
    for a, b in ((.02, .03), (.03, .04), (.04, .05), (.05, .2)):
        c[f"殖利率 {a:.0%}～{b:.0%}"], c[f"殖利率 {a:.0%}～{b:.0%}｜不符合"] = q([f for f in U if a <= f["y"] < b and RU(f)]), q([f for f in U if a <= f["y"] < b and not RU(f)])
    Z = [f for f in ev_ex(False) if f["y"] >= .03]
    c["沒有個股期"], c["沒有個股期｜不符合"] = q([f for f in Z if RU(f)]), q([f for f in Z if not RU(f)])
    c["比大盤多漲 ≥4%"] = q([f for f in B if f["r20"] - f["tw20"] >= .04])
    c["漲 ≥4% 但沒贏大盤"] = q([f for f in B if RU(f) and f["r20"] - f["tw20"] <= 0])
    hk = [f for f in B if f["hq"] is not None]
    for nm, w in {"總公司≥2%": lambda f: f["hq"] >= 2, "總公司≥2%＋漲≥4%": lambda f: f["hq"] >= 2 and RU(f), "總公司≥2%＋漲<4%": lambda f: f["hq"] >= 2 and not RU(f), "總公司<2%＋漲≥4%": lambda f: f["hq"] < 2 and RU(f), "總公司<2%＋漲<4%": lambda f: f["hq"] < 2 and not RU(f), "任一個符合": lambda f: f["hq"] >= 2 or RU(f), "全部（同期）": lambda f: True}.items():
        z = st(run([f for f in hk if w(f)], "2022-03-16"))
        c["2022 起 " + nm] = z
    a20 = lambda t, j: A[t - 1, j] / A[t - 21, j] - 1 if t > 21 else np.nan
    ex_all = EXJ >= .005
    z = []
    for t in sorted({f["t"] for f in B}):
        js = np.flatnonzero(LIQ[t - 1] & ~BAD[t] & SFM & ~ex_all[t] & np.isfinite(O[t]))
        r = np.array([a20(t, j) for j in js])
        js = js[r >= .04]
        if len(js):
            z.append(float(np.nanmean(-(C[t, js] / O[t, js] - 1)) * 100))
    c["同一天沒除息、也漲 ≥4% 的股票（毛）"] = [len(z), float(np.mean(z))]
    # 再抱下去
    for nm, w in (("符合", RU), ("不符合", lambda f: not RU(f))):
        w_ = [f for f in B if w(f) and f["t"] + 3 < N0]
        c[f"第 2～4 天（毛，{nm}）"] = [float(np.nanmean([-(A[f["t"] + k, f["j"]] / A[f["t"] + k - 1, f["j"]] - 1) * 100 for f in w_])) for k in (1, 2, 3)]
    c["迴歸"] = reg(B, {"20日漲≥4%": RU, "5日漲≥3%": lambda f: f["r5"] >= .03, "殖利率≥4%": lambda f: f["y"] >= .04, "均額≥10億": lambda f: f["val"] >= 1e9, "前一天加權沒跌1%": lambda f: f["tw"] > -.01})
    c["5 日漲 ≥3%"] = q([f for f in B if f["r5"] >= .03])
    c["漲 ≥4%＋前一天加權沒跌 1%"] = q([f for f in B if RU(f) and f["tw"] > -.01])
    R["exday"] = c
    (M.RD / "essfac" / "two.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=lambda x: x.item() if hasattr(x, "item") else str(x)), encoding="utf-8")
    g = lambda v: f"{v:.2f}" if isinstance(v, float) else "[" + ",".join(map(g, v)) + "]" if isinstance(v, (list, tuple)) else " ".join(f"{k}={g(x)}" for k, x in v.items()) if isinstance(v, dict) else str(v)
    for a, d in R.items():
        for k, x in d.items():
            print(a, k, ":", g(x))


if __name__ == "__main__":
    if sys.argv[1] == "num":
        num()
    else:
        import essfac_texts
        getattr(essfac_texts, "v2" if sys.argv[1] == "v2" else "two")(sys.modules[__name__])
