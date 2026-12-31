#!/usr/bin/env python3
"""
因子清單裡所有「可測」因子一次測完（事前登記 docs/research/essfac/prereg_all.md，2026-12-30）
  先在 Actions 產生暫存：research_essfac.py dump_px、research_factrades.py <策略>（data/research/round7/px_*.npz、tr_*.json，不進 main）
  本機：python scripts/research_essfac_all.py [代號…] → data/research/essfac/all.json
每個因子只看事前寫死的方向和門檻；加上因子＝只留符合的，不補別的股票。
"""
from __future__ import annotations

import csv
import functools
import gzip
import json
import sys
import warnings
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import numpy as np

import essfac_lib as L

warnings.filterwarnings("ignore")
D = L.ROOT / "data"
RD, TMP = L.RD, L.RD / "round7"
EXF = sys.argv[sys.argv.index("--exflow") + 1] if "--exflow" in sys.argv else "/mnt/project-files/research/exflow"
once = functools.lru_cache(maxsize=None)


def J(p):
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_text(encoding="utf-8"))


# ───────── 資料 ─────────
def load():
    g = {}
    for i in range(1, 5):
        z = np.load(TMP / f"px_{i}.npz")
        g.update({k: z[k] for k in z.files})
    for k in "OHLC":
        g[k] = np.where(g[k] > 0, g[k] / 100, np.nan).astype(np.float32)
    g["REF"] = np.where(g["REF"] > 0, g["REF"] / 100, np.nan).astype(np.float32)
    g["A"] = g["C"] * g["K"]
    g["V"] = np.where(np.isfinite(g["C"]), g["V"], np.nan).astype(np.float64)
    return g


P = load()
days, codes = P["days"], P["codes"]
DL = [str(d) for d in days]
DI, CI = {d: i for i, d in enumerate(DL)}, {c: i for i, c in enumerate(codes)}
A, V = P["A"], P["V"]


def ix(d):
    """日期 → 交易日索引（不是交易日就取下一個）"""
    return DI.get(d, bisect_left(DL, d))


@once
def v20():
    c = np.nancumsum(np.nan_to_num(V), 0)
    x = np.full(V.shape, np.nan, np.float32)
    x[20:] = (c[20:] - c[:-20]) / 20
    return x


@once
def dt():
    m, has = L.dt_mat(days, codes)
    return m, has


def dtr(t, j, n=1):
    """到第 t 天為止 n 天的當沖比；當沖買進 < 3,000 萬沒有紀錄的那天，用一半當估計（上限的中點），n 天裡有整天沒資料就不知道"""
    m, has = dt()
    r = np.arange(t - n + 1, t + 1)
    if r[0] < 0 or not has[r].all() or not np.isfinite(V[r, j]).all() or V[r, j].sum() <= 0:
        return np.nan
    d = m[r, j].astype(float)
    mis = ~np.isfinite(d)
    d[mis] = np.minimum(3e7 / P["C"][r, j][mis], V[r, j][mis]) / 2
    return float(d.sum() / V[r, j].sum())


@once
def mg():
    return L.mg_mat(days, codes)


@once
def short_bal():
    M = np.full(V.shape, np.nan, np.float32)
    for n in ("margin_stock_hist", "margin_stock_recent"):
        d = J(RD / f"{n}.json.gz")
        for c, rows in d["codes"].items():
            if c in CI:
                for day, r in zip(d["days"], rows):
                    if r and len(r) > 4 and r[4] is not None and day in DI:
                        M[DI[day], CI[c]] = r[4]
    return M


@once
def insti():
    """外資、投信買賣超（股）；那天有資料但沒這檔＝0，整天沒資料＝nan"""
    F, T = np.full(V.shape, np.nan, np.float32), np.full(V.shape, np.nan, np.float32)
    for f in sorted((RD / "swing50").glob("insti_*.json.gz")):
        for d, m in J(f).items():
            t = DI.get(d)
            if t is None or not m:
                continue
            F[t], T[t] = 0, 0
            for c, x in m.items():
                if c in CI:
                    F[t, CI[c]], T[t, CI[c]] = x[0] * 1000, x[1] * 1000
    return F, T


@once
def shares():
    """月底發行股數（股）：{索引: 陣列}，用進場前最近一個月底"""
    q = J(RD / "swing50" / "qfii.json.gz")
    ks = sorted(q)
    M = np.full((len(ks), len(codes)), np.nan)
    for i, k in enumerate(ks):
        for c, x in (q[k] or {}).items():
            if c in CI and x and x[0]:
                M[i, CI[c]] = x[0] * 1000
    return ks, M


def shr(t, j):
    ks, M = shares()
    i = bisect_left(ks, DL[t]) - 1
    while i >= 0 and not np.isfinite(M[i, j]):
        i -= 1
    return M[i, j] if i >= 0 else np.nan


@once
def rev():
    raw = J(RD / "revenue_hist.json")
    for f in sorted((D / "fund" / "revenue").glob("20*.json")):
        raw[f.stem] = {c: [v[3], v[4]] for c, v in J(f).items() if isinstance(v, list) and len(v) > 4}
    ms = sorted(raw)
    Y = np.full((len(ms), len(codes)), np.nan)
    for i, m in enumerate(ms):
        for c, v in raw[m].items():
            if c in CI and v and v[0] is not None and v[1] and v[1] > 0:
                Y[i, CI[c]] = v[0] / v[1] - 1
    return ms, Y


def rev_i(d, early=False):
    """進場日 d 之前已經公布的最新營收月份索引；11 日以後算上個月（early：10 日以前也算，只給公布後馬上買的策略）"""
    y, m, dd = int(d[:4]), int(d[5:7]), int(d[8:])
    k = 1 if dd >= 11 or early else 2
    m -= k
    if m <= 0:
        y, m = y - 1, m + 12
    ms, _ = rev()
    return bisect_right(ms, f"{y}-{m:02d}") - 1


@once
def groups():
    import theme_groups as tg
    G = {g: [CI[c] for c in cs if c in CI] for g, cs in tg.main_groups().items()}
    return G, {j: g for g, js in G.items() for j in js}


@once
def mdj():
    o = defaultdict(list)
    for g in J(D / "industry" / "moneydj.json")["industries"].values():
        for lf in g["leaves"].values():
            js = [CI[c] for c in lf["codes"] if c in CI]
            for j in js:
                o[j].append(js)
    return o


def lim_up(t, j):
    return P["C"][t, j] / P["REF"][t, j] - 1 >= (.065 if DL[t] < "2015-06-01" else .093)


class M1:
    mon, d = None, None

    @classmethod
    def get(cls, day, c):
        if cls.mon != day[:7]:
            f = RD / "intraday_1m" / f"{day[:7]}.json.gz"
            cls.mon, cls.d = day[:7], J(f) if f.exists() else {}
        x = cls.d.get(f"{day}|{c}")
        return np.array(x[1], float) if x and x[1] else None

    @classmethod
    def day(cls, day):
        cls.get(day, "")
        return cls.d


# ───────── 逐筆 ─────────
def rep(f, enc="utf-8-sig"):
    return list(csv.DictReader(open(RD / "reports" / f"{f}_trades.csv", encoding=enc)))


def dte(s):
    return [dict(d=r["日期"], o=r["日期"], c=r["代號"], r=float(r["新版淨損益%"]), at=r["新版進場"]) for r in csv.DictReader(open(RD / "reports" / "dtentry_trades.csv", encoding="utf-8-sig"))
            if r["策略"] == s and r["新版淨損益%"] and r["新版進場"]]


def std(f, frm="0"):
    return [dict(d=r["進場日"], o=r["出場日"], c=r["代號"], r=float(r["報酬%（扣成本）"]), why=r["出場原因"]) for r in rep(f) if r["進場日"] >= frm]


def d50(f):
    k = "報酬%（扣 0.33%）"
    return [dict(d=r["日期"], o=r["日期"], c=r["代號"], r=float(r[k]), at=r["進場"]) for r in rep(f)]


def tr(n):
    x = J(TMP / f"tr_{n}.json")
    lg = x.get("legs")
    out = []
    for i, t in enumerate(x["trades"]):
        q = dict(d=t["in"], o=t["out"], c=t.get("code", ""), r=t["ret"] * 100)
        if lg and len(lg) == len(x["trades"]):
            q["leg"] = None
        out.append(q)
    if lg:   # trades 有排序過，用（進場日、代號）對回逐日路徑
        m = {(l["raw"][0][0], l["code"]): l for l in lg}
        for q in out:
            l = m.get((q["d"], q["c"]))
            if l:
                p = [list(z) for z in l["raw"]]
                p[-1][1] = q["r"]
                q["path"] = p
    return out


def exflow():
    import glob
    p = [f for f in glob.glob(f"{EXF}/*.csv")][0]
    return [dict(d=r["日期"], o=r["日期"], c=r["代號"], r=float(r["原版淨損益%"]), m=int(float(r["進場分鐘"]))) for r in csv.DictReader(open(p, encoding="utf-8-sig"))]


@once
def ticks():
    import glob
    o = {}
    for f in glob.glob(f"{EXF}/*.json.gz"):
        o.update(json.load(gzip.open(f)))
    return o


# ───────── 因子 ─────────
def lock(q):
    """漲停日（進場前一天）前 15 名分點"""
    t = ix(q["d"]) - 1
    y = DL[t][:4]
    b = brk(y).get(f"{DL[t]}|{q['c']}")
    return t, CI.get(q["c"]), b


@once
def brk(y):
    f = RD / "limitup_brokers" / f"{y}.json"
    return J(f) if f.exists() else {}


FOR = ("摩根", "瑞銀", "美林", "高盛", "花旗", "匯豐", "麥格理", "野村", "大和", "法銀", "巴黎", "瑞士信貸", "瑞信", "德意志", "巴克萊", "滙豐", "東方匯理", "里昂", "上海匯豐", "聯昌", "星展")


def f1a(q, th=.15):
    t, j, b = lock(q)
    return None if not b or not b["b"] or j is None else b["b"][0][4] * 1000 / V[t, j] >= th


def f1c(q):
    _, _, b = lock(q)
    return None if not b or len(b["b"]) < 2 else b["b"][1][4] / b["b"][0][4] <= 1 / 3


@once
def lock_hist():
    """{分點: [(漲停日索引, 隔天開盤到收盤%)…]}"""
    o = defaultdict(list)
    for y in range(2022, 2027):
        for k, b in brk(str(y)).items():
            d, c = k.split("|")
            t, j = DI.get(d), CI.get(c)
            if t is None or j is None or t + 1 >= len(days) or not b["b"] or not lim_up(t, j):
                continue
            r = P["C"][t + 1, j] / P["O"][t + 1, j] - 1
            if np.isfinite(r):
                o[b["b"][0][0]].append((t, float(r)))
    return {k: sorted(v) for k, v in o.items()}


def f1d(q):
    t, _, b = lock(q)
    if not b or not b["b"]:
        return None
    h = [r for s, r in lock_hist().get(b["b"][0][0], []) if s < t]   # 隔天結果在 t 收盤前已知
    return None if len(h) < 3 else float(np.mean(h)) < 0


def f1e(q):
    _, _, b = lock(q)
    if not b or not b["s"]:
        return None
    x = np.array([s[4] for s in b["s"]], float)
    return x[[any(k in s[0] for k in FOR) for s in b["s"]]].sum() / x.sum() >= .2


def f1f(q):
    t, j, _ = lock(q)
    return None if j is None else fin(V[t, j] / v20()[t - 1, j], lambda z: z < 3)


def fin(x, f):
    return f(x) if x is not None and np.isfinite(x) else None


def tj(q):
    t = ix(q["d"])
    return t, CI.get(q["c"])


def DT(n, f, lag=1):
    def g(q):
        t, j = tj(q)
        return None if j is None else fin(dtr(t - lag, j, n), f)
    return g


def ret(t, j, n):
    return A[t, j] / A[t - n, j] - 1


def f2b(q):
    t, j = tj(q)
    g = groups()[1].get(j)
    if g is None:
        return None
    js = groups()[0][g]
    r = A[t - 1, js] / A[t - 2, js] - 1
    return None if np.isfinite(r).sum() < 3 else bool(A[t - 1, j] / A[t - 2, j] - 1 < np.nanmax(r) - 1e-9)


def f3a(q):
    t, j = tj(q)
    if j is None:
        return None
    me = ret(t - 1, j, 1)
    for js in mdj().get(j, []):
        r = A[t - 1, js] / A[t - 2, js] - 1
        if any(lim_up(t - 1, k) for k in js if k != j) and (r > 0).sum() >= 3:
            return bool(me < np.median(r[r > 0]))
    return None


def f3b(q):
    t, j = tj(q)
    if j is None:
        return None
    s = slice(t - 20, t)
    return fin(np.nanmean((P["H"][s, j] - P["L"][s, j]) / P["REF"][s, j]), lambda z: z >= .05)


def big(q, amt):
    x = ticks().get(f"{q['d']}|{q['c']}")
    if not x:
        return None
    x = np.array(x, float)
    ms = np.cumsum(x[:, 0]) * TICK_MS
    m = (ms < q["m"] * 60000) & (x[:, 1] * x[:, 2] * 1000 >= amt)
    a = x[m, 1] * x[m, 2]
    return bool(a[x[m, 3] == 1].sum() - a[x[m, 3] == 2].sum() <= 0)


TICK_MS = 1   # 逐筆第一欄是和前一筆差幾毫秒


def f4c(q):
    b = M1.get(q["d"], q["c"])
    if b is None:
        return None
    e = q["m"]
    b = b[b[:, 0] < e]
    if e < 10 or not len(b):
        return None
    v = [b[(b[:, 0] >= e - 5 * (i + 1)) & (b[:, 0] < e - 5 * i), 5].sum() for i in range(e // 5)]
    return bool(v[0] / max(v) <= .5) if max(v) > 0 else None


def f4d(q):
    b = M1.get(q["d"], q["c"])
    t, j = tj(q)
    if b is None or j is None:
        return None
    b = b[b[:, 0] < q["m"]]
    if not len(b):
        return None
    hi = b[:, 2].max() / b[0, 1]   # 基準可能不同，改用「÷ 第一根開盤」再對日線開盤
    hp = (1 + b[:, 2].max() / 1e4) / (1 + b[0, 1] / 1e4) * P["O"][t, j]
    ph = P["H"][t - 1, j] * P["K"][t - 1, j] / P["K"][t, j]
    del hi
    return fin(hp / ph, lambda z: z <= 1 + 1e-6)


def nsum(M, t, j, n):
    x = M[t - n:t, j]
    return float(x.sum()) if np.isfinite(x).all() else np.nan


def f5b(q):
    t, j = tj(q)
    if j is None:
        return None
    s = slice(t - 60, t)
    w = np.nansum(A[s, j] * V[s, j]) / np.nansum(V[s, j])
    return fin(A[t - 1, j] / w, lambda z: z < 1)


def gap(q):
    t, j = tj(q)
    return np.nan if j is None else P["O"][t, j] / P["REF"][t, j] - 1


def f6b(q):
    t, j = tj(q)
    if j is None:
        return None
    S = short_bal()
    return fin((S[t - 6, j] - S[t - 1, j]) * 1000 / v20()[t - 1, j], lambda z: z >= .1)


def f8a(tr_):
    ds = [q["d"] for q in tr_]

    def g(q):
        i = bisect_left(ds, q["d"])
        return None if i < 10 else float(np.mean([x["r"] for x in tr_[i - 10:i]])) > 0
    return g


@once
def small(which, lim=100):
    """人氣王的小單比例：單筆 < lim 萬的外盤買進 ÷ 全部外盤買進。which：Y 訊號日整天、T 進場當天 09:00～09:04"""
    k = [0, 10, 30, 50, 100, 300, 500, 1000].index(lim)
    x = J(RD / "essfac" / "a24_flow.json.gz")
    return {q: sum(v[which][0][:k]) / sum(v[which][0]) for q, v in x.items() if which in v and sum(v[which][0]) > 0}


def f8s(which, lim=100):
    """符合＝比例 ≥ 之前所有訊號的中位數（同一天的不算在「之前」；前 30 筆不知道）"""
    @once
    def cut():
        o, seen, day = {}, [], None
        for d, c in sorted(k.split("|") for k in small(which, lim)):
            if d != day:
                day, m = d, float(np.median(seen)) if len(seen) >= 30 else None
            o[f"{d}|{c}"] = m
            seen.append(small(which, lim)[f"{d}|{c}"])
        return o

    def g(q):
        k = f"{q['d']}|{q['c']}"
        m = cut().get(k)
        return None if m is None else small(which, lim)[k] >= m
    return g


@once
def curve():
    """全天量到第 m 分鐘平均完成幾成（2020-03～2020-05 的 1 分 K，樣本開始前）"""
    acc, n = np.zeros(271), 0
    for mo in ("2020-03", "2020-04", "2020-05"):
        for x in J(RD / "intraday_1m" / f"{mo}.json.gz").values():
            if not x or not x[1]:
                continue
            b = np.array(x[1], float)
            v = np.zeros(271)
            np.add.at(v, np.minimum(b[:, 0].astype(int), 270), b[:, 5])
            if v.sum() > 0:
                acc += np.cumsum(v) / v.sum()
                n += 1
    return acc / n


def f9a(q):
    b = M1.get(q["d"], q["c"])
    t, j = tj(q)
    if b is None or j is None:
        return None
    e = (int(q["at"][:2]) - 9) * 60 + int(q["at"][3:5])
    est = b[b[:, 0] < e, 5].sum() * 1000 / curve()[e - 1]
    return fin(est / V[t - 1, j], lambda z: z < 1)


@once
def hq():
    return J(D / "strategy" / "exdiv_hq_hist.json")


def f10b(q):
    x = hq().get(f"{q['c']}_{q['d']}")
    return None if not x or x[0] is None else x[0] >= 2


def f10c(q):
    t, j = tj(q)
    g = groups()[1].get(j)
    js = [k for k in groups()[0].get(g, []) if k != j]
    r = P["O"][t, js] / P["REF"][t, js] - 1 if js else np.array([])
    return None if np.isfinite(r).sum() < 3 else bool(np.nanmean(r) <= 0)


def f13b(q):
    t, j = tj(q)
    return None if j is None else fin(mg()[t - 1, j] * 1000 / shr(t, j), lambda z: z >= .05)


def f14b(q):
    t, j = tj(q)
    return None if j is None else fin(insti()[0][t, j], lambda z: z <= 0)


def f15a(q):
    t, j = tj(q)
    if j is None:
        return None
    k = max(range(t - 4, t), key=lambda x: (ret(x, j, 1) if np.isfinite(ret(x, j, 1)) else -9))
    return fin(np.nanmean(V[k + 1:t + 1, j]) / V[k, j], lambda z: z <= .5)


def grp(q):
    return groups()[0].get(q["c"])


def f16a(q):
    js, (ms, Y) = grp(q), rev()
    i = rev_i(q["d"])
    if not js or i < 3:
        return None
    return fin(np.nanmedian(Y[i, js]) - np.nanmedian(Y[i - 3, js]), lambda z: z > 0)


def f16b(q):
    js, t = grp(q), ix(q["d"])
    if not js:
        return None
    F, T = insti()
    return fin(np.nansum((F + T)[t - 60:t, js]) / np.nansum(V[t - 60:t, js]) if np.isfinite(F[t - 60:t, 0]).mean() > .9 else np.nan, lambda z: z < .02)


@once
def mgsum():
    return np.nansum(mg(), 1), np.isfinite(mg()).any(1)


def f17a(q):
    t = bisect_right(DL, q["d"]) - 1
    s, ok = mgsum()
    if t < 25 or not ok[t - 20:t].all():
        return None
    x = s[t - 20:t]
    return bool(x[-1] / x.max() - 1 <= -.05 and x[-1] / x[-4] - 1 >= -.005)


def f20a(q):
    e = int(q["why"][:2]) * 60 + int(q["why"][3:5]) - 540
    j = CI.get(q["c"])
    js = [k for k in groups()[0].get(groups()[1].get(j), []) if k != j]
    n = 0
    for k in js:
        b = M1.get(q["d"], codes[k])
        if b is None:
            continue
        n += 1
        b = b[b[:, 0] < e]
        if len(b) and b[-1, 4] >= 930 and b[-1, 4] >= b[:, 2].max() - .5:
            return True
    return False if js else None


@once
def disp():
    o = defaultdict(list)
    for r in J(RD / "disposal_hist.json")["rows"]:
        o[r[1]].append(r[3])
    return {k: sorted(v) for k, v in o.items()}


def d0(q):
    v = [x for x in disp().get(q["c"], []) if x <= q["d"]]
    return ix(v[-1]) if v else None


def f21a(q):
    t, j = d0(q), CI.get(q["c"])
    return None if t is None or j is None else fin(dtr(t - 1, j, 5), lambda z: z >= .4)


def f21b(q):
    t, j = d0(q), CI.get(q["c"])
    return None if t is None or j is None else fin(np.nanmean(V[t - 5:t, j]) / shr(t, j), lambda z: z >= .05)


def revb(th, early=False):
    """去年同月的營收年增"""
    def g(q):
        ms, Y = rev()
        i, j = rev_i(q["d"], early) - 12, CI.get(q["c"])
        return None if j is None or i < 0 else fin(Y[i, j], lambda z: z >= th)
    return g


def trust(n, f):
    def g(q):
        t, j = tj(q)
        return None if j is None else f(insti()[1][t - n:t, j]) if np.isfinite(insti()[1][t - n:t, 0]).all() else None
    return g


def f24a(q):
    ms, Y = rev()
    i, j = rev_i(q["d"]), CI.get(q["c"])
    return None if j is None or i < 3 else fin(Y[i, j] - Y[i - 3, j], lambda z: z > 0)


def f24b(q):
    t, j = tj(q)
    return None if j is None else fin(ret(t - 1, j, 5) / ret(t - 1, j, 20), lambda z: z <= .5)


@once
def ivol():
    o = {}
    for f in sorted((D / "market" / "index_vol").glob("20*.json")):
        for d, v in J(f).items():
            if v.get("tse"):
                o[d] = v["tse"]
    return o


@once
def cash15():
    iv = ivol()
    ds = sorted(iv)
    c = np.array([sum(b[5] for b in iv[d] if b[0] < 15) for d in ds], float)
    return {ds[i]: c[i] / c[i - 20:i].mean() for i in range(20, len(ds))}


def f26a(q):
    b = M1.get(q["d"], "2330")
    iv, t = ivol(), DI.get(q["d"])
    if b is None or t is None or q["d"] not in iv:
        return None
    s = [x for x in b if x[0] < 15]
    u = [x for x in iv[q["d"]] if x[0] < 15]
    j = CI["2330"]
    a = (1 + s[-1][4] / 1e4) / (1 + s[0][1] / 1e4) * P["O"][t, j] / P["REF"][t, j] - 1
    pc = P["tw"][t - 1]
    return bool((a > 0) == (u[-1][4] / pc - 1 > 0)) if a else None


def f26b(q):
    return fin(cash15().get(q["d"], np.nan), lambda z: z >= 1)


@once
def nside():
    """夜盤每晚的方向（和 research_live_sop._night_daily 同一套突破判斷）"""
    import research_live_sop as S
    import research_tx_multi as mu
    orb, o = S.JOBS["txNight"][0].params["orb"], {}
    for d, b, s0, _, end in mu.sessions()["夜盤美股段"]:
        bars = [b[m] for m in range(s0, s0 + orb) if m in b]
        if len(bars) < orb * 2 // 3:
            continue
        hi, lo = max(x[1] for x in bars), min(x[2] for x in bars)
        for m in range(s0 + orb, end + 1):
            x = b.get(m)
            if x and (x[1] > hi or x[2] < lo):
                o[d] = (1 if x[1] > hi else -1, s0, m)
                break
    return o


@once
def nq():
    return {r[0]: r for r in J(RD / "tx_overseas" / "NQ_F.json")}


def f27a(q):
    s = nside().get(q["d"])
    if not s:
        return None
    y, m, d = map(int, q["d"].split("-"))
    op = datetime(y, m, d, 7, tzinfo=timezone.utc) + timedelta(minutes=s[1])   # 15:00 台北＝07:00 UTC
    if s[2] < s[1] + 60 - op.minute:   # 那根小時線還沒走完就進場了：事前不知道（第一次跑漏了這個檢查，會偷看最多 10 分鐘，已修正）
        return None
    r = nq().get(int(op.replace(minute=0).timestamp()))
    return None if not r else bool(np.sign(r[4] - r[1]) == s[0])


@once
def spx():
    return {r["date"]: r["spx1"] for r in J(RD / "bottom_rows.json")}


@once
def notices():
    o = defaultdict(set)
    for _, c, d in J(RD / "swing50" / "notice.json.gz"):
        if d in DI:
            o[c].add(DI[d])
    return o


def f29b(q):
    t = ix(q["d"])
    s = notices().get(q["c"], set())
    n = lambda k: sum(x in s for x in range(t - k, t))
    return bool(n(2) == 2 or n(10) >= 5 or n(30) >= 11) if s else None


@once
def fset():
    o = defaultdict(list)
    for x in J(RD / "factset" / "news.json").values():
        o[x["code"]].append((x["date"][:10], x["title"]))
    return o


def f30b(q):
    a = (date.fromisoformat(q["d"]) - timedelta(days=60)).isoformat()
    x = [t for d, t in fset().get(q["c"], []) if a <= d < q["d"]]
    return None if not x else not any("上修" in t or "調升" in t for t in x)


def f31a(q):
    t, j = tj(q)
    return None if j is None else fin(v20()[t - 1, j] / shr(t, j), lambda z: z <= .005)


@once
def bsheet():
    return J(RD / "swing51" / "bs.json.gz")


def f32a(q):
    d, B = q["d"], bsheet()
    y, md = int(d[:4]), d[5:]
    k = f"{y}Q3" if md >= "11-15" else f"{y}Q2" if md >= "08-15" else f"{y}Q1" if md >= "05-16" else f"{y - 1}Q4" if md >= "04-01" else f"{y - 1}Q3"
    a, b = (B.get(x, {}).get(q["c"]) for x in (k, f"{int(k[:4]) - 1}{k[4:]}"))
    if not a or not b or not a.get("cl") or not b.get("cl") or not a.get("ta"):
        return None
    return (a["cl"] - b["cl"]) / a["ta"] <= .02


def f33a(q):
    t, j = tj(q)
    if j is None:
        return None
    x = mg()[t - 60:t, j]
    x = x[np.isfinite(x)]
    if len(x) < 40 or x.max() < 50:
        return None
    return bool((x / np.maximum.accumulate(x)).min() - 1 <= -.2)


@once
def bb():
    o = defaultdict(list)
    for r in J(D / "fund" / "buyback.json"):
        y, m, d = r[3].split("/")
        o[r[0]].append((f"{int(y) + 1911}-{m}-{d}", r[5]))
    return o


def f37a(q):
    x = sorted(v for v in bb().get(q["c"], []) if v[0] < q["d"])
    t, j = tj(q)
    return None if not x or j is None else fin(x[-1][1] / v20()[t - 1, j], lambda z: z >= 1)


FO = lambda q: (lambda t, j: None if j is None else fin(insti()[0][t - 1, j] + insti()[1][t - 1, j], lambda z: z <= 0))(*tj(q))
GP = lambda f: (lambda q: fin(gap(q), f))
R5 = lambda n, th: (lambda q: (lambda t, j: None if j is None else fin(ret(t - 1, j, n), lambda z: z >= th))(*tj(q)))
P0 = lambda x: bool(x.sum() > 0)

SRC = {"漲停隔日黑K": lambda: dte("漲停隔日黑K"), "85g 開高走低": lambda: dte("85g"), "族群中的弱勢股": lambda: dte("族群弱勢"), "早盤力竭反轉": exflow,
       "股性黑K": lambda: std("dt_blackk3"), "融券最後回補日隔天": lambda: std("dt_covernext"), "隔夜強日內弱": lambda: dte("隔夜強日內弱"),
       "人氣王收紅": lambda: d50("dt50b_a24_0905"), "當沖比暴增": lambda: d50("dt50_v1x_0905"), "除息日開盤放空": lambda: dte("除息日開盤放空"),
       "連跌後開低搶反彈": lambda: mcut(), "除息黑K放空": lambda: tr("exdiv"), "創新高動能": lambda: tr("newHigh"), "族群點火": lambda: tr("theme"), "底部訊號": lambda: tr("bottom"),
       "量價齊揚": lambda: std("sw_climb_hybrid"), "鎖漲停打開低接": lambda: std("sw_ovndip"), "處置股下跌": lambda: std("sw_disprule"), "營收搶跑": lambda: std("sx_early_rev"),
       "大型低當沖比創新高": lambda: tr("nh_lowdt"), "動能輪動": lambda: tr("momo"), "台指一天一筆": lambda: tr("txRegime"), "台指夜盤": lambda: [q for q in tr("txNight") if q["r"]],
       "下殺量縮反彈": lambda: tr("txRebound"), "剛被列注意股": lambda: d50("dt50_r2_0905"), "營收連三月驚喜": lambda: std("sw_month_start"), "慢漲＋營收好＋不貴": lambda: std("sw_slow_climb"),
       "低應計＋營收加速": lambda: std("sx_low_accrual"), "類股轉強跌深反彈": lambda: std("sw_grouprb"), "改良版跳空突破": lambda: tr("ep"), "庫藏股宣告": lambda: tr("buyback")}


def mcut():
    import research_essfac_report as R
    return [dict(d=x["in"], o=x["in"], c=x["code"], r=x["ret"] * 100) for x in R.run_b(R.PB, mask=np.ones(len(R.bt_), bool)).trades]


TESTS = [("1a", "漲停隔日黑K", "主鎖買超 ÷ 漲停日量 ≥ 15%", f1a), ("1b", "漲停隔日黑K", "主鎖買超 ÷ 漲停日量 ≥ 20%", lambda q: f1a(q, .2)), ("1c", "漲停隔日黑K", "單人鎖（第二大 ≤ 第一大的 1/3）", f1c),
         ("1d", "漲停隔日黑K", "主鎖分點過去隔天多半收黑", f1d), ("1e", "漲停隔日黑K", "賣超裡外資分點 ≥ 20%", f1e), ("1f", "漲停隔日黑K", "漲停日量 < 20 日均量 3 倍", f1f),
         ("2a", "85g 開高走低", "前一天當沖比 ≥ 50%", DT(1, lambda z: z >= .5)), ("2b", "85g 開高走低", "不是同產業漲最多的", f2b),
         ("3a", "族群中的弱勢股", "漲幅低於同族群上漲股中位數", f3a), ("3b", "族群中的弱勢股", "20 日平均高低差 ≥ 5%", f3b),
         ("4a", "早盤力竭反轉", "500 萬大單沒有淨買", lambda q: big(q, 5e6)), ("4b", "早盤力竭反轉", "1,000 萬大單沒有淨買", lambda q: big(q, 1e7)),
         ("4c", "早盤力竭反轉", "進場前 5 分鐘量縮到一半以下", f4c), ("4d", "早盤力竭反轉", "沒過昨天最高價", f4d),
         ("5a", "股性黑K", "投信近 5 天賣超", trust(5, lambda x: bool(x.sum() < 0))), ("5b", "股性黑K", "低於 60 天成交均價", f5b), ("5c", "股性黑K", "今天開高 < 3%", GP(lambda z: z < .03)),
         ("6a", "融券最後回補日隔天", "前 5 天漲 ≥ 5%", R5(5, .05)), ("6b", "融券最後回補日隔天", "5 天融券減少 ≥ 20 日均量 10%", f6b),
         ("7a", "隔夜強日內弱", "前一天當沖比 ≥ 50%", DT(1, lambda z: z >= .5)), ("7b", "隔夜強日內弱", "前一天法人沒買超", FO),
         ("8a", "人氣王收紅", "最近 10 筆平均賺錢", None), ("8b", "人氣王收紅", "前一天小單比例高", f8s("Y")), ("8c", "人氣王收紅", "開盤前 5 分鐘小單比例高", f8s("T")),
         ("9a", "當沖比暴增", "預估量 < 昨天量", f9a),
         ("10a", "除息日開盤放空", "除息前 5 天漲 ≥ 3%", R5(5, .03)), ("10b", "除息日開盤放空", "總公司 30 天買超 ≥ 2%", f10b), ("10c", "除息日開盤放空", "同產業開盤平均 ≤ 0", f10c),
         ("13b", "連跌後開低搶反彈", "融資 ÷ 股本 ≥ 5%", f13b), ("14b", "除息黑K放空", "除息當天外資沒買超（續抱用）", f14b), ("15a", "創新高動能", "拉回量 ≤ 突破日一半", f15a),
         ("16a", "族群點火", "族群營收加速", f16a), ("16b", "族群點火", "法人 60 天買超 < 成交量 2%", f16b), ("17a", "底部訊號", "融資減完了", f17a),
         ("19a", "量價齊揚", "進場當天當沖比 ≤ 40%（續抱用）", DT(1, lambda z: z <= .4, 0)), ("20a", "鎖漲停打開低接", "同產業還有別檔鎖著", f20a),
         ("21a", "處置股下跌", "處置前 5 天當沖比 ≥ 40%", f21a), ("21b", "處置股下跌", "處置前週轉率 ≥ 5%", f21b),
         ("22a", "營收搶跑", "前 6 天投信買超", trust(6, P0)), ("22b", "營收搶跑", "去年同月年增 ≥ −10%", revb(-.1, True)),
         ("23a", "大型低當沖比創新高", "投信 5 天有 3 天買超", trust(5, lambda x: bool((x > 0).sum() >= 3))),
         ("24a", "動能輪動", "營收年增比 3 個月前快", f24a), ("24b", "動能輪動", "5 天漲幅占 20 天 ≤ 50%", f24b),
         ("26a", "台指一天一筆", "台積電和大盤同方向", f26a), ("26b", "台指一天一筆", "09:15 現貨量 ≥ 20 天平均", f26b), ("27a", "台指夜盤", "那斯達克期貨同方向", f27a),
         ("28a", "下殺量縮反彈", "前一晚美股跌", lambda q: fin(spx().get(q["d"]), lambda z: z < 0)),
         ("29a", "剛被列注意股", "前一天當沖比 ≥ 60%", DT(1, lambda z: z >= .6)), ("29b", "剛被列注意股", "再一次就可能處置", f29b),
         ("30a", "營收連三月驚喜", "去年同月年增 ≥ 0", revb(0.)), ("30b", "營收連三月驚喜", "近 60 天沒調高預估", f30b),
         ("31a", "慢漲＋營收好＋不貴", "20 日週轉率 ≤ 0.5%", f31a), ("31b", "慢漲＋營收好＋不貴", "近 5 天當沖比 ≤ 20%", DT(5, lambda z: z <= .2)),
         ("32a", "低應計＋營收加速", "流動負債增加 ≤ 資產 2%", f32a), ("33a", "類股轉強跌深反彈", "60 天內融資減 ≥ 20%", f33a),
         ("34a", "改良版跳空突破", "前 5 天當沖比 ≤ 40%", DT(5, lambda z: z <= .4)), ("37a", "庫藏股宣告", "預定買回 ≥ 20 日均量", f37a)]
HOLD = {"14b", "19a"}   # 進場後才知道，只能決定隔天要不要續抱
OPEN = {"營收搶跑", "大型低當沖比創新高", "營收連三月驚喜", "慢漲＋營收好＋不貴", "低應計＋營收加速", "庫藏股宣告"}   # 開盤進場的


def path(q, name):
    """[(交易日索引, 到那天收盤的累積損益%)]，最後一天＝實際損益"""
    if q.get("path"):
        return [(ix(d), v) for d, v in q["path"]]
    a, b = ix(q["d"]), ix(q["o"])
    if a >= b:
        return [(a, q["r"])]
    j = CI.get(q["c"])
    if j is None:
        return [(b, q["r"])]
    base = P["O"][a, j] * P["K"][a, j] if name in OPEN else A[a, j]
    out, last = [], 0.0
    for t in range(a, b):
        x = (A[t, j] / base - 1) * 100
        last = float(x) if np.isfinite(x) else last
        out.append((t, last))
    return out + [(b, q["r"])]


def sharpe_dd(rows, cap, w):
    x = np.zeros(w[1] - w[0] + 1)
    np.add.at(x, rows[0] - w[0], rows[1])
    x = x / cap / 100
    s = x.std(ddof=1)
    e = np.cumsum(x)
    return (float(x.mean() / s * np.sqrt(245)) if s > 0 else np.nan), float((e - np.maximum.accumulate(np.r_[0, e])[1:]).min() * 100), float(x.mean() * 24500)


def test(id_, name, label, f, T, nr=200):
    T = sorted(T, key=lambda q: q["d"])
    f = f or f8a(T)
    v = [f(q) for q in T]
    k = [i for i, x in enumerate(v) if x is not None]
    out = dict(id=id_, strat=name, label=label, n_all=len(T), n_unknown=len(T) - len(k))
    T, g = [T[i] for i in k], np.array([bool(v[i]) for i in k])
    if not len(T):
        return {**out, "verdict": "沒有資料"}
    r = np.array([q["r"] for q in T])
    day = r is None or all(q["d"] == q["o"] for q in T)
    paths = [path(q, name) for q in T]
    alt = None
    if id_ in HOLD:   # 比較「第 2 天開盤起」的損益；不符合的改成隔天開盤就出
        sg = -1 if id_ == "14b" else 1
        cut = np.zeros(len(T))
        for i, q in enumerate(T):
            t, j = tj(q)
            e = P["O"][t, j] * P["K"][t, j] if id_ == "14b" else A[t, j]
            z = (P["O"][t + 1, j] * P["K"][t + 1, j] / e - 1) * 100 * sg if j is not None and t + 1 < len(days) else np.nan
            if id_ == "19a":   # 進場價不一定是收盤：用收盤到出場的漲跌當「留著的部分」
                full = (A[ix(q["o"]), j] / A[t, j] - 1) * 100
                z = q["r"] - (full - z)
            cut[i] = z if np.isfinite(z) else q["r"]
        alt, r0 = [paths[i][:1] + [(paths[i][0][0] + 1, cut[i])] for i in range(len(T))], r
        r = r - cut
    m = np.array([q["d"] if day else q["d"][:7] for q in T])
    h = len(T) // 2
    cutday = T[h]["d"]
    first = np.array([q["d"] < cutday for q in T])
    S = {}
    for nm, q in (("全", np.ones(len(T), bool)), ("前", first), ("後", ~first)):
        a, b = r[q & g], r[q & ~g]
        S[nm] = dict(n1=len(a), n0=len(b), a=float(a.mean()) if len(a) else None, b=float(b.mean()) if len(b) else None)
        if len(a) > 4 and len(b) > 4:
            d, se, p, ci = L.boot(a, b, m[q & g], m[q & ~g])
            S[nm].update(d=d, se=se, p=p, ci=ci)
    out.update(S=S, frm=T[0]["d"], to=T[-1]["d"], half=cutday, win=float((r[g] > 0).mean() * 100) if g.any() else None, win0=float((r > 0).mean() * 100))
    # 每天損益
    w = (min(p[0][0] for p in paths), max(p[-1][0] for p in paths))

    def inc(ps):
        o = []
        for p in ps:
            z, a = 0.0, []
            for t, x in p:
                a.append((t, x - z))
                z = x
            o.append(np.array(a, float))
        return o
    I = inc(paths)
    conc = np.zeros(w[1] - w[0] + 1)
    for z in I:
        conc[z[:, 0].astype(int) - w[0]] += 1
    cap = max(1.0, float(np.percentile(conc[conc > 0], 90)))
    cat = lambda idx, J_=None: (lambda q: (q[:, 0].astype(int), q[:, 1]))(np.concatenate([(J_[i] if J_ is not None and not g[i] else I[i]) for i in idx]))
    al = np.arange(len(T))
    b0 = sharpe_dd(cat(al), cap, w)
    out["base"] = dict(sh=b0[0], dd=b0[1], ann=b0[2], n=len(T), avg=float(np.mean([q["r"] for q in T])), cap=cap)
    n1 = int(g.sum())
    if n1 >= 10:
        if alt is not None:
            I2 = inc(alt)
            f1 = sharpe_dd(cat(al, I2), cap, w)
            out["with"] = dict(sh=f1[0], dd=f1[1], ann=f1[2], n=len(T), avg=float(np.where(g, r0, cut).mean()))
        else:
            f1 = sharpe_dd(cat(al[g]), cap, w)
            out["with"] = dict(sh=f1[0], dd=f1[1], ann=f1[2], n=n1, avg=float(r[g].mean()))
        rng, q = np.random.default_rng(7), []
        for _ in range(nr):
            if alt is not None:
                g_, g[:] = g.copy(), rng.permutation(g)
                q.append(sharpe_dd(cat(al, I2), cap, w)[0])
                g[:] = g_
            else:
                q.append(sharpe_dd(cat(rng.choice(al, n1, replace=False)), cap, w)[0])
        out["rand95"] = float(np.nanpercentile(q, 95))
        # 看完結果才加的線索：不篩掉，改成符合的押 2 倍
        if alt is None:
            both = lambda gg: (lambda a, b: (np.r_[a[0], b[0]], np.r_[a[1], b[1]]))(cat(al), cat(al[gg]))
            z = sharpe_dd(both(g), cap, w)
            q = [sharpe_dd(both(rng.permutation(g)), cap, w)[0] for _ in range(nr)]
            out["double"] = dict(sh=z[0], dd=z[1], ann=z[2], rand95=float(np.nanpercentile(q, 95)))
    n0 = len(T) - n1
    small = n1 < 30 or n0 < 30 or n1 < .2 * out["n_all"] * (len(T) / out["n_all"])
    c = dict(halves=bool((S["前"].get("d") or -1) > 0 and (S["後"].get("d") or -1) > 0), p=bool((S["全"].get("p") if S["全"].get("p") is not None else 1) <= .05),
             sharpe=bool("with" in out and out["with"]["sh"] > max(out["base"]["sh"], out["rand95"])), enough=not small)
    out["checks"] = c
    out["verdict"] = "不能下結論" if n1 < 30 or n0 < 30 else "過關" if all(c.values()) else "沒過"
    return out


def main():
    want = [a for a in sys.argv[1:] if not a.startswith("--") and "/" not in a]
    p = RD / "essfac" / "all.json"
    R = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    cache = {}
    for id_, s, lab, f in TESTS:
        if want and id_ not in want:
            continue
        try:
            if s not in cache:
                cache[s] = SRC[s]()
            x = test(id_, s, lab, f, cache[s])
        except FileNotFoundError as e:
            print(id_, s, "缺檔", e.filename)
            continue
        R[id_] = x
        S = x.get("S", {}).get("全", {})
        g = lambda v, n=2: "—" if v is None or not np.isfinite(v) else f"{v:.{n}f}"
        q = lambda k: g(x["S"][k].get("d")) if "S" in x else ""
        print(f"{id_:4s}{s[:8]:9s}{lab[:18]:20s} 知道{x['n_all'] - x['n_unknown']}/{x['n_all']} 符合{S.get('n1')} {g(S.get('a'))}｜不符 {S.get('n0')} {g(S.get('b'))} 差{g(S.get('d'))} p{g(S.get('p'), 3)} 前{q('前')} 後{q('後')} "
              f"夏普 {g(x.get('base', {}).get('sh'))}→{g(x.get('with', {}).get('sh'))}（隨機95 {g(x.get('rand95'))}） DD {g(x.get('base', {}).get('dd'), 1)}→{g(x.get('with', {}).get('dd'), 1)} {x['verdict']}", flush=True)
    ps = sorted((v["S"]["全"]["p"], k) for k, v in R.items() if v.get("S", {}).get("全", {}).get("p") is not None and v["verdict"] != "不能下結論")
    ok = True
    for i, (pv, k) in enumerate(ps):
        ok = ok and max(pv, 1 / 4000) <= .05 / (len(ps) - i)
        R[k]["holm"] = bool(ok)
    p.write_text(json.dumps(R, ensure_ascii=False, indent=1, default=lambda x: x.item() if hasattr(x, "item") else str(x)), encoding="utf-8")
    print("測了", len(ps), "過關", [k for k, v in R.items() if v["verdict"] == "過關"], "過 Holm", [k for k, v in R.items() if v.get("holm")])


if __name__ == "__main__":
    main()
