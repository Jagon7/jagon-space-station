#!/usr/bin/env python3
"""
股性黑K 重做，本機段：rows.json.gz（日線特徵）接 1 分 K → 09:05 前的量價與 09:05 進場報酬。研究用
  build  逐月讀 1 分 K → /tmp/bk3.npz 等級的中間檔 /tmp/bk3.json.gz
欄位（09:05 前收完的 K 棒，第 0～4 分）：v5 前 5 分鐘量（張）、r5 09:05 進場價 ÷ 開盤 − 1、hi5／lo5；ent 09:05 那根開盤價
  S 空單毛報酬（停損昨收 +7.5%）、Sx 停損否；Lg 多單毛報酬（停損昨收 −7.5%）；cl 09:05 → 收盤漲跌；vday 當天全天量（張，只用來算「典型占比」）
"""
from __future__ import annotations

import glob
import gzip
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUTD, TMP = ROOT / "data" / "research" / "blackk3", Path("/tmp/bk3.json.gz")
STOP = 0.075
_W: dict = {}


def one(r, bars):
    REF, O, H, L, C = r
    if bars[0][0] > 5 or not REF or not O:
        return None
    a = np.array(bars, float)
    q = O / (1 + a[0, 1] / 1e4)          # 1 分 K 第一根開盤對齊日線開盤
    a[:, 1:5] = q * (1 + a[:, 1:5] / 1e4)
    i = int(np.searchsorted(a[:, 0], 5))
    if i >= len(a) or a[i, 0] > 7 or i == 0:
        return None
    ent = a[i, 1]
    su, sd = REF * (1 + STOP), REF * (1 - STOP)
    S = Sx = Lg = None
    if a[:i, 2].max() < su and ent < su:
        h = np.flatnonzero(a[i:, 2] >= su)
        if len(h):
            j = i + int(h[0])
            S, Sx = -(max(su, a[j, 1] if j > i else su) / ent - 1), 1
        else:
            S, Sx = -(C / ent - 1), 0
    if a[:i, 3].min() > sd and ent > sd:
        h = np.flatnonzero(a[i:, 3] <= sd)
        j = i + int(h[0]) if len(h) else 0
        Lg = (min(sd, a[j, 1] if j > i else sd) if len(h) else C) / ent - 1
    f = lambda v: None if v is None else round(float(v), 5)  # noqa: E731
    k30 = int(np.searchsorted(a[:, 0], 30))
    return [f(a[:i, 5].sum()), f(ent / O - 1), f(a[:i, 2].max() / O - 1), f(a[:i, 3].min() / O - 1), f(ent), f(S), Sx, f(Lg), f(C / ent - 1), f(a[:, 5].sum()),
            f(a[k30 - 1, 4] / ent - 1) if k30 > i else None]


NEW = ["v5", "r5", "hi5", "lo5", "ent", "S", "Sx", "Lg", "cl", "vday", "r30"]


def month(p):
    m = Path(p).name[:7]
    want = _W.get(m) or {}
    out = {}
    if want:
        for k, v in json.loads(gzip.decompress(Path(p).read_bytes())).items():
            if k in want and v and v[1]:
                x = one(want[k], v[1])
                if x:
                    out[k] = x
    return out


def build():
    z = json.loads(gzip.decompress((OUTD / "rows.json.gz").read_bytes()))
    ci = {c: i for i, c in enumerate(z["cols"])}
    for r in z["rows"]:
        _W.setdefault(r[0][:7], {})[f"{r[0]}|{r[ci['c']]}"] = tuple(r[ci[k]] for k in ("REF", "O", "H", "L", "C"))
    M: dict = {}
    with Pool(4) as p:
        for o in p.imap_unordered(month, sorted(glob.glob(str(ROOT / "data" / "research" / "intraday_1m" / "*.json.gz")))):
            M.update(o)
    TMP.write_bytes(gzip.compress(json.dumps({"cols": NEW, "m": M}).encode(), 3))
    n = len(z["rows"])
    print("列", n, "有 1 分 K", len(M), f"{len(M) / n:.0%}")
    for i, k in enumerate(z["pools"]):
        s = [f"{r[0]}|{r[2]}" in M for r in z["rows"] if r[ci["股池"]] >> i & 1]
        print(k, len(s), f"{np.mean(s):.0%}")


if __name__ == "__main__":
    {"build": build}[sys.argv[1]]()
