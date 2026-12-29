#!/usr/bin/env python3
"""股性黑K 重做，本機段 2：只針對現行股池（黑K幅度 Z>1＋昨天收紅），算各種進場時間／出場時間／停損的空單毛報酬。研究用
  build → /tmp/bk3_bars.json.gz {cols, m:{"日期|代號":[...]}}"""
from __future__ import annotations

import glob
import gzip
import json
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ENTS = [0, 1, 2, 3, 5, 10, 20, 30, 60]
EXITS = [120, 180, 240, 260]
STOPS = {"進場+3%": ("e", .03), "進場+5%": ("e", .05), "昨收+5%": ("p", .05), "昨收+9%": ("p", .09), "不停損": ("p", 9.0)}
COLS = [f"進{m}" for m in ENTS] + [f"出{m}" for m in EXITS] + list(STOPS) + ["破開盤", "破低點", "停損最差價"]
_W: dict = {}


def sh(a, i, C, REF, stop=("p", .075), z=None, worst=False):
    if i is None or i >= len(a):
        return None
    ent = a[i, 1]
    sp = REF * (1 + stop[1]) if stop[0] == "p" else ent * (1 + stop[1])
    if stop[0] == "p" and ((i and a[:i, 2].max() >= sp) or ent >= sp):
        return None
    zz = len(a) if z is None else int(np.searchsorted(a[:, 0], z))
    if zz <= i:
        return None
    h = np.flatnonzero(a[i:zz, 2] >= sp)
    if len(h):
        j = i + int(h[0])
        return round(float(-((a[j, 2] if worst else max(sp, a[j, 1] if j > i else sp)) / ent - 1)), 5)
    return round(float(-((C if zz >= len(a) else a[zz, 1]) / ent - 1)), 5)


def one(r, bars):
    REF, O, H, L, C = r
    if bars[0][0] > 5 or not REF or not O:
        return None
    a = np.array(bars, float)
    a[:, 1:5] = O / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
    at = lambda m: (lambda i: i if i < len(a) and a[i, 0] <= m + 2 else None)(int(np.searchsorted(a[:, 0], m)))  # noqa: E731
    i5 = at(5)
    out = [sh(a, at(m), C, REF) for m in ENTS] + [sh(a, i5, C, REF, z=z) for z in EXITS] + [sh(a, i5, C, REF, stop=s) for s in STOPS.values()]
    lim = int(np.searchsorted(a[:, 0], 120))
    # 等轉弱：09:05 後、11:00 前，第一根收盤跌破開盤價／跌破前面最低價 → 下一根開盤空
    b1 = next((j + 1 for j in range(5, lim) if a[j, 4] < O), None) if i5 is not None else None
    b2 = next((j + 1 for j in range(5, lim) if a[j, 4] < a[:j, 3].min()), None) if i5 is not None else None
    return out + [sh(a, b1, C, REF), sh(a, b2, C, REF), sh(a, i5, C, REF, worst=True)]


def month(p):
    want = _W.get(Path(p).name[:7]) or {}
    out = {}
    if want:
        for k, v in json.loads(gzip.decompress(Path(p).read_bytes())).items():
            if k in want and v and v[1]:
                x = one(want[k], v[1])
                if x:
                    out[k] = x
    return out


def build():
    z = json.loads(gzip.decompress((ROOT / "data/research/blackk3/rows.json.gz").read_bytes()))
    ci = {c: i for i, c in enumerate(z["cols"])}
    for r in z["rows"]:
        if r[ci["股池"]] >> 5 & 1:
            _W.setdefault(r[0][:7], {})[f"{r[0]}|{r[2]}"] = tuple(r[ci[k]] for k in ("REF", "O", "H", "L", "C"))
    M: dict = {}
    with Pool(2) as p:
        for o in p.imap_unordered(month, sorted(glob.glob(str(ROOT / "data/research/intraday_1m/*.json.gz")))):
            M.update(o)
    Path("/tmp/bk3_bars.json.gz").write_bytes(gzip.compress(json.dumps({"cols": COLS, "m": M}, ensure_ascii=False).encode(), 3))
    print(len(M))


if __name__ == "__main__":
    {"build": build}[sys.argv[1]]()
