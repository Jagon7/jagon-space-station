"""essfac 本機部分：讀 dump、接當沖股數與融資、組合模擬（和 research_newstrat_lib.sw_sim／dt_sim 同規則）"""
from __future__ import annotations

import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from bt import Result, costs  # noqa: E402

RD = ROOT / "data" / "research"


def z(n):
    x = np.load(RD / "round7" / f"essfac_{n}.npz")
    return {k: x[k] for k in x.files}


def dt_mat(days, codes):
    """當沖股數（缺＝nan：當沖買進 < 3,000 萬或那天沒資料）；第二個回傳＝那天有沒有資料"""
    ci, di = {c: i for i, c in enumerate(codes)}, {d: i for i, d in enumerate(days)}
    M, has = np.full((len(days), len(codes)), np.nan, np.float32), np.zeros(len(days), bool)
    for f in sorted((RD / "dt_hist").glob("*.json")):
        for d, v in json.loads(f.read_text()).items():
            t = di.get(d)
            if t is None or not v:
                continue
            has[t] = True
            for m in v.values():
                for c, x in m.items():
                    if c in ci:
                        M[t, ci[c]] = x
    return M, has


def mg_mat(days, codes):
    ci, di = {c: i for i, c in enumerate(codes)}, {d: i for i, d in enumerate(days)}
    M = np.full((len(days), len(codes)), np.nan, np.float32)
    for n in ("margin_stock_hist", "margin_stock_recent"):
        d = json.load(gzip.open(RD / f"{n}.json.gz"))
        for c, rows in d["codes"].items():
            if c in ci:
                for day, r in zip(d["days"], rows):
                    if r and r[0] is not None and day in di:
                        M[di[day], ci[c]] = r[0]
    return M


def port(E, idx, days, N=10, H=10, cost_mult=1.0, start="2014-07-01", gate=None, score=None, exit="open", stop=None, entry="close"):
    """E：A 組事件；idx：可買的事件列；同 sw_sim（entry=close）"""
    cst = costs.cost("stock_swing", cost_mult)
    t0 = int(np.searchsorted(days, start))
    by = defaultdict(list)
    s = E["val1"] if score is None else score
    for i in idx[np.argsort(-s[idx], kind="stable")]:
        by[int(E["t"][i])].append(int(i))
    cash, pos, eq, tr, expo = 1.0, {}, {}, [], {}
    pend = []
    for t in range(t0, len(days)):
        for i in pend:                                   # 隔天開盤買
            j = int(E["j"][i])
            if len(pos) >= N or j in pos or E["bad"][i, 1] or E["ouo"][i]:
                continue
            tot = cash + sum(p["val"] for p in pos.values())
            amt = min(cash, tot / N)
            if amt <= tot * .005:
                break
            cash -= amt
            pos[j] = {"i": i, "t": t - 1, "amt": amt, "val": amt * (1 - cst / 2), "last": E["o"][i, 1], "px": E["o"][i, 1]}
        pend = []
        for j in list(pos):
            p = pos[j]
            i, k = p["i"], t - p["t"]
            if k == 0 or k >= E["a"].shape[1]:
                continue
            a = E["a"][i, k]
            if not np.isfinite(a) or E["bad"][i, k]:
                continue
            ex = why = None
            if exit == "open" and k >= H and not E["ldo"][i, k]:
                ex, why = E["o"][i, k], f"第 {H + 1} 天開盤"
            if ex is None and stop:
                sp = p["px"] * (1 - stop)
                if E["o"][i, k] <= sp:
                    ex, why = E["o"][i, k], "停損（跳空）"
                elif E["lo"][i, k] <= sp:
                    ex, why = sp, "停損"
                if ex is not None and E["ldc"][i, k]:
                    ex = None
            if ex is None and exit == "close" and k >= H and not E["ldc"][i, k]:
                ex, why = a, f"持有 {H} 天"
            if ex is not None:
                v = p["val"] * ex / p["last"] * (1 - cst / 2)
                cash += v
                tr.append({"in": str(days[p["t"]]), "out": str(days[t]), "ret": float(v / p["amt"] - 1), "hold": k, "code": str(E["codes"][j]), "why": why, "i": i})
                del pos[j]
            else:
                p["val"] *= a / p["last"]
                p["last"] = a
        if gate is None or gate[t]:
            c = by.get(t, [])[:N * 2]
            if entry == "open":
                pend = c
            else:
                for i in c:
                    j = int(E["j"][i])
                    if len(pos) >= N:
                        break
                    if j in pos or E["lu"][i]:
                        continue
                    tot = cash + sum(p["val"] for p in pos.values())
                    amt = min(cash, tot / N)
                    if amt <= tot * .005:
                        break
                    cash -= amt
                    pos[j] = {"i": i, "t": t, "amt": amt, "val": amt * (1 - cst / 2), "last": 1.0, "px": 1.0}
        nav = cash + sum(p["val"] for p in pos.values())
        eq[str(days[t])] = float(nav)
        expo[str(days[t])] = float((nav - cash) / nav)
    op = [{"code": str(E["codes"][j]), "in": str(days[p["t"]]), "ret": float(p["val"] / p["amt"] - 1)} for j, p in pos.items()]
    return Result(eq=eq, trades=tr, expo=expo, extra={"open": op})


def sharpe(res, a=None, b=None):
    r = np.array([v for d, v in res.rets().items() if (a is None or d >= a) and (b is None or d <= b)])
    return float(r.mean() / r.std(ddof=1) * np.sqrt(245)) if len(r) > 20 and r.std() > 0 else np.nan


def boot(x, y, gx, gy, n=4000, seed=0):
    """兩組平均差，以群（月份或日期）為單位重抽；回傳 差、標準誤、單尾 p"""
    gs = sorted(set(gx) | set(gy))
    gi = {g: i for i, g in enumerate(gs)}
    S = np.zeros((len(gs), 4))
    for v, g, c in ((x, gx, 0), (y, gy, 2)):
        ii = np.array([gi[k] for k in g], int)
        np.add.at(S[:, c], ii, v)
        np.add.at(S[:, c + 1], ii, 1)
    rng = np.random.default_rng(seed)
    W = rng.multinomial(len(gs), np.full(len(gs), 1 / len(gs)), size=n) @ S
    with np.errstate(invalid="ignore", divide="ignore"):
        d = W[:, 0] / W[:, 1] - W[:, 2] / W[:, 3]
    d = d[np.isfinite(d)]
    return float(np.mean(x) - np.mean(y)), float(d.std()), float((d <= 0).mean()), [float(q) for q in np.percentile(d, [2.5, 97.5])]
