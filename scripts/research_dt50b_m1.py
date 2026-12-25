#!/usr/bin/env python3
"""
當沖第二輪 C 組：個股盤中 12 個想法（規則登記在 research_dt50b_ideas.py；研究用、只算不下單）。本機可跑
股池：第一輪 10 個策略 2020-06～2026-12 的前一晚名單（data/research/dt50/signals.json.gz，全部補抓過 1 分 K → 沒有「當天爆量才有資料」的偏差）；同一天同一檔只算一次
樣本內 2020-06～2023-12、樣本外 2024 起；訊號那一分鐘收盤判斷 → 下一分鐘開盤空；停損昨收 +7.5%；收盤補；每天先觸發的 10 檔、每檔 1/10；成本 0.23%＋滑價 0.10%
對照：同一天股池裡全部股票在同一時間（5 分鐘一格）放空的平均
用法：python scripts/research_dt50b_m1.py is｜oos 代號…
"""
from __future__ import annotations

import glob
import gzip
import json
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50b_ideas as S  # noqa: E402
import research_dt50b_tx as TXB  # noqa: E402
from bt import costs  # noqa: E402

ROOT = TXB.ROOT
OUT = TXB.OUT
COST, TOP, STOP, CUT = costs.cost("stock_daytrade") + 0.001, 10, 0.075, "2023-12-31"
KS = [k for k in S.ORDER if k.startswith("BC")]
STOPS = {"BC7": 0.095}                                                  # BC7 進場前就漲過 8.5%，7.5% 停損永遠不能進場（登記時漏掉；跑出 0 筆、沒看到任何損益時修正）
GRID = list(range(5, 241, 5))
_P: dict = {}


def short(a, i, ref, c1, stop=STOP, z=None):
    """第 i 根開盤空 → 毛報酬；進場前已碰停損或接近漲跌停＝None；z＝第幾分鐘出場（None＝收盤）"""
    if i is None or i >= len(a):
        return None
    e, sp = a[i, 1], ref * (1 + stop)
    if e >= sp or e <= ref * 0.905 or (i and a[:i, 2].max() >= sp):
        return None
    n = len(a) if z is None else int(np.searchsorted(a[:, 0], z))
    q = np.flatnonzero(a[i:n, 2] >= sp)
    if len(q):
        j = i + int(q[0])
        return -((max(sp, a[j, 1]) if j > i else sp) / e - 1)
    return -((c1 if n >= len(a) else a[n, 1]) / e - 1)


def at(a, m, tol=2):
    i = int(np.searchsorted(a[:, 0], m))
    return i if i < len(a) and a[i, 0] <= m + tol else None


def vwap(a):
    return np.cumsum((a[:, 2] + a[:, 3] + a[:, 4]) / 3 * a[:, 5]) / np.maximum(np.cumsum(a[:, 5]), 1e-9)


def sig(k, r, a, tx):
    """→ (進場那根的位置, 排序分數) 或 None；r＝訊號列（第一輪欄位）、tx＝當天台指期 {09:00 起第幾分鐘: 收盤}"""
    m, c, o, ref = a[:, 0], a[:, 4], a[0, 1], r[2]
    if k == "BC1":
        v = vwap(a)
        below = c < v
        run = 0
        for i in range(len(a) - 1):
            if m[i] > 150:
                return None
            if m[i] >= 20 and run >= 15 and a[i, 2] >= v[i] and below[i]:
                return i + 1, 0
            run = run + 1 if a[i, 2] < v[i] else 0
        return None
    if k == "BC2":
        i = at(a, 120)
        if i is None:
            return None
        hi, lo = a[:i, 2].max(), a[:i, 3].min()
        h = a[m < 60, 2].max()
        return (i, 0) if hi > lo and (c[i - 1] - lo) / (hi - lo) >= .8 and hi <= h else None
    if k in ("BC3", "BC4", "BC9"):
        i = at(a, 30 if k == "BC3" else 60)
        if not i:
            return None
        x = c[i - 1] / o - 1
        if k == "BC3":
            return (i, x) if x <= -.01 else None
        if k == "BC4":
            return (i, -x) if x >= .02 and c[i - 1] <= ref * 1.08 else None
        return (i, x) if x < 0 and tx.get(59) and tx.get(-1) and tx[59] / tx[-1] - 1 >= .003 else None
    if k == "BC5":
        for i in range(1, len(a) - 2):
            if m[i] > 120:
                return None
            if m[i] >= 10 and a[i, 5] >= 5 * a[:i, 5].mean() and c[i] / a[i, 1] - 1 >= .01 and a[i, 2] > a[:i, 2].max() and c[i + 1] < c[i]:
                return i + 2, 0
        return None
    if k == "BC6":
        if o < ref * 1.005:
            return None
        for i in range(1, len(a) - 1):
            if m[i] > 120:
                return None
            if c[i] < ref:
                return (i + 1, 0) if m[i] >= 10 else None
        return None
    if k == "BC7":
        hi = 0.0
        for i in range(len(a) - 1):
            hi = max(hi, a[i, 2])
            if m[i] > 180 or hi >= ref * 1.095:
                return None
            if hi >= ref * 1.085 and c[i] <= hi * .98:
                return i + 1, 0
        return None
    if k == "BC8":
        for i in range(1, len(a) - 1):
            if m[i] > 210:
                return None
            if m[i] < 60:
                continue
            w = a[(m >= m[i] - 30) & (m < m[i])]
            if len(w) >= 10 and w[:, 2].max() / w[:, 3].min() - 1 <= .01 and c[i] < a[:i, 3].min():
                return i + 1, 0
        return None
    if k == "BC10":
        if tx.get(-1) is None:
            return None
        lo = min(v for q, v in tx.items() if q < 30) if tx else 0
        for q in range(30, 151):
            if q not in tx:
                continue
            if tx[q] < lo and tx[q] / tx[-1] - 1 <= -.003:
                i = at(a, q + 1)
                return (i, -(c[i - 1] / o - 1)) if i and c[i - 1] > o else None
            lo = min(lo, tx[q])
        return None
    if k == "BC11":
        i = at(a, 5)
        lots = r[8] * 1e8 / ref / 1000
        return (i, a[:i, 5].sum() / lots) if i and o >= ref * 1.01 and a[:i, 5].sum() < .02 * lots else None
    lo = o                                                               # BC12
    for i in range(len(a) - 1):
        if m[i] > 90:
            return None
        if lo <= o * .98 and a[i, 2] >= o:
            return i + 1, 0
        lo = min(lo, a[i, 3])
    return None


def month(f):
    """一個月：每檔每個想法的 (進場分鐘, 分數, 毛報酬)＋股池每 5 分鐘放空的報酬"""
    U, T = _P["u"], _P["tx"]
    ym, out = os.path.basename(f)[:7], []
    M = json.loads(gzip.decompress(Path(f).read_bytes()))
    for (d, c), r in U.items():
        v = M.get(f"{d}|{c}") if d[:7] == ym else None
        if not v or not v[1] or v[1][0][0] != 0:
            continue
        a = np.array(v[1], float)
        a[:, 1:5] = r[3] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
        g = [short(a, at(a, q), r[2], r[6]) for q in GRID]
        s = {}
        for k in _P["ks"]:
            z = sig(k, r, a, T.get(d) or {})
            if z and z[0] is not None and z[0] < len(a):
                x = short(a, z[0], r[2], r[6], STOPS.get(k, STOP))
                if x is not None:
                    s[k] = (int(a[z[0], 0]), float(z[1]), x)
        out.append((d, c, g, s))
    return out


def universe():
    sg = json.loads(gzip.decompress((ROOT / "data" / "research" / "dt50" / "signals.json.gz").read_bytes()))
    U = {}
    for k, v in sg.items():
        for r in v:
            U.setdefault((r[0], r[1]), r)
    return U


def collect(ks, oos):
    from multiprocessing import get_context
    U = {x: r for x, r in universe().items() if (x[0] > CUT) == oos}
    tx = {}
    for f in glob.glob(str(ROOT / "data" / "futures" / "day" / "*.json")):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            q = {b[0] - 15: b[4] for b in v["bars"]}                     # 0＝09:00 那一分鐘；−1＝09:00 前最後一根
            tx[d] = q
    _P.update(u=U, tx=tx, ks=ks)
    yms = {d[:7] for d, _ in U}
    fs = [f for f in sorted(glob.glob(str(ROOT / "data" / "research" / "intraday_1m" / "*.json.gz"))) if os.path.basename(f)[:7] in yms]
    R = []
    with get_context("fork").Pool(2, maxtasksperchild=3) as p:
        for x in p.imap_unordered(month, fs):
            R += x
    days = sorted({d for d, _ in U})
    print("股票日", len(U), "有完整 1 分 K", len(R), flush=True)
    return R, days


def pick(R, k):
    """每天先觸發的先做，同一分鐘分數小的優先，最多 10 檔"""
    by = {}
    for d, c, g, s in R:
        if k in s:
            by.setdefault(d, []).append((*s[k], c))
    return {d: sorted(v)[:TOP] for d, v in by.items()}


def go(ks, oos):
    R, days = collect(ks, oos)
    ctl = {}
    for d, c, g, _ in R:
        ctl.setdefault(d, []).append([np.nan if x is None else x for x in g])
    with np.errstate(all="ignore"):
        ctl = {d: np.nanmean(np.array(v, float), axis=0) for d, v in ctl.items()}
    res, daily, tr = {}, {}, {}
    for k in ks:
        P = pick(R, k)
        t = {d: [(1, x[2], COST, x[0], None, x[3]) for x in v] for d, v in P.items()}
        n = sum(map(len, t.values()))
        if n < 30:
            res[k] = {"n": n}
            print(k, n)
            continue
        p = {d: sum(x[1] - COST for x in t.get(d, [])) / TOP for d in days}
        v = np.array([p[d] for d in days])
        act = sorted(t)
        ex = [float(np.nanmean([x[1] - ctl[d][min(max(round(x[3] / 5) - 1, 0), len(GRID) - 1)] for x in t[d]])) for d in act]
        ex = [x for x in ex if np.isfinite(x)]
        r = np.array([x[1] - COST for d in act for x in t[d]])
        c = np.cumsum(v)
        dd = c - np.maximum.accumulate(np.maximum(c, 0))
        h = len(ex) // 2
        res[k] = {"n": n, "days": len(act), "from": days[0], "to": days[-1], "gross": float(r.mean() + COST) * 100, "net": float(r.mean()) * 100, "win": float((r > 0).mean()) * 100, "t_net": TXB.tstat([p[d] for d in act]),
                  "excess": float(np.mean(ex)) * 100, "t_ex": TXB.tstat(ex), "ex1": float(np.mean(ex[:h])) * 100, "ex2": float(np.mean(ex[h:])) * 100, "sharpe": float(v.mean() / v.std(ddof=1) * 245 ** .5),
                  "mdd": float(dd.min()) * 100, "ann": float(v.mean()) * 24500, "yearly": {y: round(float(sum(p[d] for d in days if d[:4] == y)) * 100, 1) for y in sorted({d[:4] for d in days})}}
        daily[k] = {d: round(x, 7) for d, x in p.items() if d in t}
        tr[k] = {d: [(x[5], x[3], round(x[1] - COST, 5)) for x in w] for d, w in t.items()}
        print(k, S.I.IDEAS[k]["name"], {a: round(b, 3) if isinstance(b, float) else b for a, b in res[k].items()}, flush=True)
    return res, daily, tr


if __name__ == "__main__":
    era, *a = sys.argv[1:]
    R_, P_, T_ = go(a or KS, era == "oos")
    OUT.mkdir(parents=True, exist_ok=True)
    for f, x in ((f"{era}_c.json", R_), (f"{era}_c_daily.json.gz", P_), (f"{era}_c_trades.json.gz", T_)):
        gz = f.endswith(".gz")
        old = json.loads(gzip.decompress((OUT / f).read_bytes()) if gz else (OUT / f).read_bytes()) if a and (OUT / f).exists() else {}
        b = json.dumps({**old, **x}, ensure_ascii=False, indent=None if gz else 1).encode()
        (OUT / f).write_bytes(gzip.compress(b, 9, mtime=0) if gz else b)
