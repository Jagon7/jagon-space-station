#!/usr/bin/env python3
"""個股即將起漲（launch）共用：每檔每天的特徵、族群齊漲日、之後漲多少。規格 docs/research/launch/prereg.md"""
from __future__ import annotations

import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_lib as L  # noqa: E402
import research_takeoff_lib as K  # noqa: E402

warnings.filterwarnings("ignore", category=RuntimeWarning)
G, X = L.G, K.X
OUT = L.D / "launch"
IS0, IS1, OOS = "2012-06-01", "2019-12-31", "2020-01-01"
# 使用者 2026-12-31 給的清單：族群、日期（None＝只寫月份，月份在後面）、代號
USER = [("銅箔／玻纖布", "2025-07-09", None, "8358 1815"), ("記憶體", "2025-09-05", None, "2344 2408 6770"),
        ("ABF 載板", "2026-01-16", None, "8046 3189 3037"), ("光通訊", None, "2026-01", "3081 2455 4971 4991 3105"),
        ("ASIC", "2026-04-08", None, "3443 3661"), ("被動元件", None, "2026-05", "2327 2492 2472 3026 6173 6449 3090 8042"),
        ("資安（中華資安）", "2026-11-13", None, "7765"), ("資安（第二批）", None, "2026-12", "6690 6245 6590 7823"),
        ("網通", "2026-12-16", None, "5388 6285 3596 6263")]


def groups():
    g = json.loads((L.D.parent.parent / "config" / "main_business.json").read_text(encoding="utf-8"))["groups"]
    ci = G["ci"]
    return {k: np.array([ci[c] for c in v if c in ci], int) for k, v in g.items()}


def dates():
    """只寫月份的：那個月第一個「清單裡過半的股票同一天漲 ≥7%」的交易日"""
    r, out = X["r"], []
    for nm, d, m, cs in USER:
        js = [G["ci"][c] for c in cs.split() if c in G["ci"]]
        if d is None:
            for t, x in enumerate(G["days"]):
                if x[:7] == m and np.mean(np.nan_to_num(r[t, js]) >= 0.07) >= 0.5:
                    d = x
                    break
        out.append((nm, d, bool(m), js))
    return out


def feats():
    """特徵都只用當天收盤（或當晚公布）以前的資料"""
    if "F" in X:
        return X["F"]
    A, r, V = G["AF"], X["r"], X["V"]
    T, S = r.shape
    P = lambda n, how: getattr(pd.DataFrame(A).rolling(n, min_periods=int(n * 0.6)), how)().to_numpy()  # noqa: E731
    hi250p, hi60p, lo120 = L.sh(P(250, "max")), L.sh(P(60, "max")), P(120, "min")
    ma20, ma60, ma200 = P(20, "mean"), P(60, "mean"), P(200, "mean")
    val, tot = X["VAL"], np.maximum(X["TOT"], 1)[:, None]
    v20p = L.sh(L.rs(V, 20, "mean", 15))
    F = {"r1": r, "vr": L.div(V, v20p), "d250": L.div(A, hi250p) - 1, "d60": L.div(A, hi60p) - 1, "up120": L.div(A, lo120) - 1,
         "r5": L.ret(5), "r20": L.ret(20), "r60": L.ret(60), "ma200": L.div(A, ma200) - 1, "align": ((A > ma20) & (ma20 > ma60)).astype(float)}
    F["volc"] = L.div(L.rs(r, 20, "std"), L.rs(r, 120, "std", 90))
    F["amp"] = L.rs(r, 60, "std")
    sh_ = val / tot
    F["tv"] = L.div(L.rs(sh_, 20, "mean", 15), L.rs(sh_, 120, "mean", 90))
    v5, v20 = np.maximum(L.rs(val, 5, "sum", 4), 1), np.maximum(L.rs(val, 20, "sum", 15), 1)
    F["f5"], F["t5"] = L.rs(X["fv"], 5, "sum", 4) / v5, L.rs(X["tv"], 5, "sum", 4) / v5
    F["f20"], F["t20"] = L.rs(X["fv"], 20, "sum", 15) / v20, L.rs(X["tv"], 20, "sum", 15) / v20
    mg = L.ff(np.where(X["mg"] > 0, X["mg"], np.nan))
    F["mg20"] = L.div(mg, L.sh(mg, 20)) - 1
    F["ry"], F["rh"] = X["ry"], X["rh"]
    F["racc"] = X["ry"] - L.sh(X["ry"], 63)
    n5, n120 = L.rs(X["news"], 5, "mean", 4), L.sh(L.rs(X["news"], 120, "mean", 90), 5)
    F["nw"] = np.where(n120 >= 0, (n5 + 0.05) / (n120 + 0.05), np.nan)
    # 族群（不含自己）
    w = X["liq"] & np.isfinite(r)
    for k in ("gn7", "gshare", "gmean", "g20", "g60", "gry", "gab50"):
        F[k] = np.full((T, S), np.nan)
    F["gfirst"] = np.zeros((T, S))
    X["ev"] = {}
    for g, js in groups().items():
        if len(js) < 3:
            continue
        ww, rr = w[:, js], np.where(w[:, js], r[:, js], 0)
        n = ww.sum(1)
        ok = n >= 3
        s7 = ((rr >= 0.07) & ww).sum(1)
        a = np.where(ww, 1.0, np.nan)
        F["gn7"][:, js] = np.where(ok, s7, np.nan)[:, None] - ((rr >= 0.07) & ww)
        F["gshare"][:, js] = np.where(ok, s7 / np.maximum(n, 1), np.nan)[:, None]
        F["gmean"][:, js] = np.where(ok, rr.sum(1) / np.maximum(n, 1), np.nan)[:, None]
        for k, s in (("g20", "r20"), ("g60", "r60"), ("gry", "ry")):
            F[k][:, js] = np.where(ok, np.nanmedian(F[s][:, js] * a, 1), np.nan)[:, None]
        F["gab50"][:, js] = np.where(ok, np.nanmean(X["ab50"][:, js] * a, 1), np.nan)[:, None]
        X["ev"][g] = (js, ok, n, s7)
    # 大盤
    M = pd.Series(X["M"])
    X["mk60"] = (M / M.rolling(60).mean() - 1).to_numpy()
    X["mk20"] = (M / M.shift(20) - 1).to_numpy()
    X["br"] = np.nanmean(np.where(X["liq"], X["ab50"], np.nan), 1)
    X["F"] = F
    return F


def future(H=60, lag=1):
    """隔天收盤買：之後 H 天內收盤最高漲多少、H 天後漲多少、贏全市場多少、中間最深跌多少"""
    k = ("fut", H, lag)
    if k not in X:
        A = G["AF"]
        T = len(A)
        rev = lambda x, how: getattr(pd.DataFrame(x[::-1]).rolling(H, min_periods=1), how)().to_numpy()[::-1]  # noqa: E731
        b = L.sh(A, -lag)
        mx, mn = L.sh(rev(A, "max"), -lag - 1), L.sh(rev(A, "min"), -lag - 1)
        e = L.sh(A, -lag - H)
        mk = X["M"]
        me = np.full(T, np.nan)
        me[:T - lag - H] = mk[lag + H:] / mk[lag:T - H] - 1
        full = np.arange(T) < T - lag - H
        X[k] = {"mx": np.where(full[:, None], mx / b - 1, np.nan), "mn": np.where(full[:, None], mn / b - 1, np.nan), "ret": e / b - 1, "x": e / b - 1 - me[:, None],
                "mxp": mx / b - 1}
    return X[k]


CONDS = [("技術", "離一年高 10% 內", "d250", -0.10), ("技術", "比 200 日均線高 15% 以上", "ma200", 0.15), ("技術", "比 120 日低點高 30% 以上", "up120", 0.30),
         ("技術", "股性活：60 日每天波動 ≥ 2.5%", "amp", 0.025), ("量價", "成交占比 20 日是 120 日的 1.2 倍以上", "tv", 1.2),
         ("基本面", "月營收年增 ≥ 10%", "ry", 0.10), ("基本面", "營收年增比 3 個月前高 5 個百分點以上", "racc", 0.05),
         ("籌碼", "投信 20 天買超", "t20", 1e-6), ("籌碼", "外資 20 天買超 ≥ 成交的 1%", "f20", 0.01), ("族群", "同族群 60 天漲幅中位數 ≥ 10%", "g60", 0.10)]


def score(drop=None):
    """蓄勢分數 0～10：每項符合得 1 分；沒資料算不符合"""
    F = feats()
    return sum((np.nan_to_num(F[k], nan=-9) >= v).astype(int) for i, (_, _, k, v) in enumerate(CONDS) if i != drop)


def ignite(own=0.07, n=2, share=0.2):
    """點火：自己漲 ≥7%（A），或同族群 ≥2 檔且 ≥20% 成員漲 ≥7%（B）"""
    F = feats()
    a = np.nan_to_num(F["r1"]) >= own
    g = (np.nan_to_num(F["gshare"]) >= share) & (np.nan_to_num(F["gn7"]) + a >= n)
    return a, g
