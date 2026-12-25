#!/usr/bin/env python3
"""
當沖 50 想法的第七類（盤中，I1～I6）：用已經有的 1 分 K，本機可跑
股池：blackk2 的前 10 檔訊號（股性黑K、弱勢股急漲，前一晚就選好、全部補抓過 1 分 K → 沒有「當天爆量才有資料」的偏差）
樣本內 2020-06～2023-12；樣本外 2024 起只在加 oos 時算。成本 0.23%＋滑價 0.10%，停損：空 昨收 +7.5%、多 昨收 −7.5%
用法：python scripts/research_dt50_m1.py [oos]
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.argv, ARGS = [sys.argv[0], "m1"], sys.argv[1:]      # blackk2 看到 m1 才不會去載日線
sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_blackk2 as B  # noqa: E402

COST, TOP = B.costs.cost("stock_daytrade") + 0.001, 10
CUT = "2023-12-31"
OUT = B.P.DATA / "research" / "dt50"


def px(a, m, tol=2):
    i = int(np.searchsorted(a[:, 0], m))
    return i if i < len(a) and a[i, 0] <= m + tol else None


def trade(r, a, side, i, exit_m=None):
    """第 i 根 K 棒開盤進場；停損或 exit_m（None＝日線收盤）出場 → 毛報酬"""
    ref, ent = r[2], a[i, 1]
    lu, ld = ref * 1.095, ref * 0.905
    if not ld < ent < lu:
        return None
    sp = ref * (1 - side * B.STOP)
    if side * (ent - sp) <= 0:
        return None
    z = len(a) if exit_m is None else int(np.searchsorted(a[:, 0], exit_m))
    if z <= i:
        return None
    hit = np.flatnonzero(a[i:z, 2] >= sp if side < 0 else a[i:z, 3] <= sp)
    if len(hit):
        q = i + int(hit[0])
        ex = sp if q == i else (max(sp, a[q, 1]) if side < 0 else min(sp, a[q, 1]))
    else:
        ex = r[6] if exit_m is None or z >= len(a) else a[z, 1]
    return side * (ex / ent - 1)


def vwap(a, i):
    """到第 i 根之前（不含）的成交均價"""
    p, v = (a[:i, 2] + a[:i, 3] + a[:i, 4]) / 3, a[:i, 5]
    return float((p * v).sum() / v.sum()) if v.sum() > 0 else np.nan


def sig(k, r, a):
    """回傳 (進場 K 棒, 方向, 出場分)"""
    o = a[0, 1]
    if k == "I1":
        i = px(a, 30)
        return (i, -1, None) if i and a[i - 1, 4] < o and a[i - 1, 4] < vwap(a, i) else None
    if k == "I2":
        hi, new = a[0, 2], False
        cv = np.cumsum((a[:, 2] + a[:, 3] + a[:, 4]) / 3 * a[:, 5]) / np.maximum(np.cumsum(a[:, 5]), 1e-9)
        for i in range(1, len(a) - 1):
            if a[i, 0] > 180:
                return None
            if a[i, 2] > hi:
                hi = a[i, 2]
                new = new or 15 <= a[i, 0] <= 90
            if new and a[i, 4] < cv[i]:
                return i + 1, -1, None
        return None
    if k in ("I3", "I4"):
        i = px(a, 210)
        if not i:
            return None
        c = a[i - 1, 4]
        if k == "I3":
            return (i, 1, 260) if c / o - 1 <= -0.03 and c > r[2] * 0.91 else None
        return (i, -1, 260) if c / o - 1 >= 0.03 and c < r[2] * 1.08 else None
    i = px(a, 5)
    if not i:
        return None
    c = a[i - 1, 4]
    if k == "I5":
        prevlots = r[8] * 1e8 / r[2] / 1000
        return (i, -1, None) if c / o - 1 >= 0.02 and a[:i, 5].sum() >= 0.1 * prevlots else None
    return (i, 1, 60) if c / o - 1 <= -0.03 else None


def main():
    R, _, sg = B.m1_rows()
    uni = {}
    for k in ("A", "B"):
        for r, a in R[k]:
            uni.setdefault((r[0], r[1]), (r, a))
    days = sorted({r[0] for rows in sg.values() for r in rows})
    oos = "oos" in ARGS
    ds = [d for d in days if (d > CUT) == oos]
    res, daily = {}, {}
    for k in ("base", "I1", "I2", "I3", "I4", "I5", "I6"):
        by = {}
        for (d, c), (r, a) in uni.items():
            if (d > CUT) != oos:
                continue
            s = (px(a, 5), -1, None) if k == "base" else sig(k, r, a)
            if not s or s[0] is None:
                continue
            g = trade(r, a, s[1], s[0], s[2])
            if g is not None:
                by.setdefault(d, []).append((a[s[0], 0], -(r[7] or 0), g))
        tr, pnl = [], {d: 0.0 for d in ds}
        for d, x in by.items():
            x = [q[2] - COST for q in sorted(x)[:TOP]]
            tr += x
            pnl[d] = sum(x) / TOP
        v = np.array(list(pnl.values()))
        act = np.array([pnl[d] for d in by])
        cum = np.cumsum(v)
        res[k] = {"n": len(tr), "days": len(by), "from": ds[0], "to": ds[-1], "net": float(np.mean(tr) * 100), "gross": float(np.mean(tr) + COST) * 100, "win": float(np.mean(np.array(tr) > 0) * 100),
                  "sharpe": float(v.mean() / v.std(ddof=1) * 245 ** .5), "t_net": float(act.mean() / (act.std(ddof=1) / len(act) ** .5)), "ann": float(v.mean() * 24500),
                  "mdd": float((cum - np.maximum.accumulate(np.maximum(cum, 0))).min() * 100)}
        daily[k] = {d: round(x, 6) for d, x in pnl.items() if x}
        print(k, {a: round(b, 3) if isinstance(b, float) else b for a, b in res[k].items()}, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    t = "oos" if oos else "is"
    (OUT / f"{t}_m1.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / f"{t}_m1_daily.json.gz").write_bytes(gzip.compress(json.dumps(daily).encode(), 9, mtime=0))


if __name__ == "__main__":
    main()
