#!/usr/bin/env python3
"""
新研究共用：個股日線陣列（Yahoo 還原日線 data/research/yahoo_adj，只有現在還掛牌的股票）
  load() → dict：days、codes、O/H/L/C（原始價）、A（還原收盤）、K（還原因子 A÷C）、V（股數）、VAL（成交金額）、
                  REF（當天參考價＝前一天收盤 × 還原因子比，除權息日也對）、LIM（當天漲跌幅限制：2015-06-01 前 7%、之後 10%）、
                  BAD（這天價格不可信：開／高／低／收超出漲跌幅、≤ 0、缺值）、TW／OTC（加權、櫃買收盤）
  快取：data/research/px_cache.npz（gitignore；原始資料有更新就刪掉重建）
"""
from __future__ import annotations

import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
CACHE = DATA / "research" / "px_cache.npz"
START = "2011-01-01"
_G: dict = {}


def _build():
    raw = {}
    for f in glob.glob(str(DATA / "research" / "yahoo_adj" / "*.json")):
        j = json.loads(Path(f).read_text(encoding="utf-8"))
        c = j["code"]
        if not (len(c) == 4 and c.isdigit() and c[0] != "0"):
            continue
        rows = [r for r in j["d"] if r[0] >= START and all(r[1:5]) and r[6]]
        if len(rows) > 250:
            raw[c] = rows
    days = sorted({r[0] for rows in raw.values() for r in rows})
    di = {d: i for i, d in enumerate(days)}
    codes = sorted(raw)
    T, S = len(days), len(codes)
    O, H, L, C, A, V = (np.full((T, S), np.nan, dtype=np.float64) for _ in range(6))
    for s, c in enumerate(codes):
        for d, o, h, lo, cl, v, a in raw[c]:
            t = di[d]
            O[t, s], H[t, s], L[t, s], C[t, s], A[t, s], V[t, s] = o, h, lo, cl, a, v or 0
    np.savez_compressed(CACHE, days=np.array(days), codes=np.array(codes), O=O, H=H, L=L, C=C, A=A, V=V)


def load() -> dict:
    if _G:
        return _G
    if not CACHE.exists():
        _build()
    z = np.load(CACHE)
    days, codes = [str(x) for x in z["days"]], [str(x) for x in z["codes"]]
    O, H, L, C, A, V = (z[k] for k in "OHLCAV")
    with np.errstate(invalid="ignore", divide="ignore"):
        K = A / C
        Kp = np.vstack([np.full((1, C.shape[1]), np.nan), K[:-1]])
        Cp = np.vstack([np.full((1, C.shape[1]), np.nan), C[:-1]])
        REF = Cp * Kp / K
    LIM = np.where(np.array(days) < "2015-06-01", 0.07, 0.10)[:, None] * np.ones((1, len(codes)))
    with np.errstate(invalid="ignore"):
        tol = LIM + 0.006
        BAD = (np.isnan(REF) | np.isnan(O) | (O <= 0) | (np.abs(O / REF - 1) > tol) | (np.abs(C / REF - 1) > tol)
               | (H / REF - 1 > tol) | (L / REF - 1 < -tol) | (H < np.maximum(O, C) - 1e-6) | (L > np.minimum(O, C) + 1e-6))
    VAL = C * V
    tw = {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    try:
        otc = {r[0]: r[4] for r in json.loads((DATA / "research" / "otc_index.json").read_text(encoding="utf-8"))}
    except OSError:
        otc = {}
    TW = pd.Series([tw.get(d) for d in days], dtype=float).ffill().to_numpy()
    OTC = pd.Series([otc.get(d) for d in days], dtype=float).ffill().to_numpy()
    _G.update(days=days, codes=codes, O=O, H=H, L=L, C=C, A=A, K=K, V=V, VAL=VAL, REF=REF, LIM=LIM, BAD=BAD, TW=TW, OTC=OTC,
              di={d: i for i, d in enumerate(days)})
    return _G


def rmean(x, n, minp=None):
    return pd.DataFrame(x).rolling(n, min_periods=minp or n).mean().to_numpy()


def rmax(x, n, minp=None):
    """前 n 天（不含今天）最高"""
    return pd.DataFrame(x).rolling(n, min_periods=minp or int(n * 0.9)).max().shift(1).to_numpy()


def rmin(x, n, minp=None):
    return pd.DataFrame(x).rolling(n, min_periods=minp or int(n * 0.9)).min().shift(1).to_numpy()


def ma1(x, n):
    return pd.Series(x).rolling(n).mean().to_numpy()


def tick(p):
    return np.select([p < 10, p < 50, p < 100, p < 500, p < 1000], [0.01, 0.05, 0.1, 0.5, 1.0], 5.0)


def limits(ref, lim):
    """漲停、跌停價（照 tick 取整）"""
    up, dn = ref * (1 + lim), ref * (1 - lim)
    tu, td = tick(up), tick(dn)
    return np.floor(up / tu + 1e-6) * tu, np.ceil(dn / td - 1e-6) * td


if __name__ == "__main__":
    import time
    t0 = time.time()
    g = load()
    print(len(g["days"]), len(g["codes"]), g["days"][0], g["days"][-1], f"{time.time() - t0:.0f}s", "bad%", np.nanmean(g["BAD"][~np.isnan(g["C"])]) * 100)
