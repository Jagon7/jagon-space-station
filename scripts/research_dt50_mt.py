#!/usr/bin/env python3
"""當沖 50 想法：多重檢定（樣本內每日損益）。Romano-Wolf 逐步最大 t（同一批日子一起重抽、區塊 10 天）＋ BH 錯誤發現率
本機可跑；讀 data/research/dt50/is_scan.json、is_daily.json.gz、is_m1.json、is_m1_daily.json.gz → is_mt.json"""
from __future__ import annotations

import gzip
import json
from math import erf
from pathlib import Path

import numpy as np

D = Path(__file__).resolve().parent.parent / "data" / "research" / "dt50"


def rw(daily: dict, win: dict, B=1000, L=10, seed=1):
    """daily {id: {日: 損益}}、win {id: (起, 迄)} → {id: (t, 單尾 p, 校正後 p)}；t 用全部日子（沒交易＝0）"""
    days = sorted({d for v in daily.values() for d in v})
    ids = list(daily)
    X = np.full((len(days), len(ids)), np.nan)
    for i, k in enumerate(ids):
        a, z = win[k]
        X[:, i] = [daily[k].get(d, 0.0) if a <= d <= z else np.nan for d in days]
    ok = np.isfinite(X)
    n = ok.sum(0)
    mu = np.nansum(X, 0) / n
    Y = np.where(ok, X - mu, 0.0)
    sd = np.sqrt((Y ** 2).sum(0) / (n - 1))
    t = mu / (sd / n ** .5)
    rng = np.random.default_rng(seed)
    T, nb = len(days), len(days) // L + 1
    bt = np.empty((B, len(ids)))
    for b in range(B):
        s = (rng.integers(0, T, nb)[:, None] + np.arange(L)).ravel()[:T] % T
        y, o = Y[s], ok[s]
        m = np.maximum(o.sum(0), 2)
        q = y.sum(0) / m
        v = np.sqrt(np.maximum((y ** 2).sum(0) / m - q ** 2, 1e-18))
        bt[b] = q / (v / m ** .5)
    order, adj, last = np.argsort(-t), {}, 0.0
    for r, i in enumerate(order):
        p = float((bt[:, order[r:]].max(1) >= t[i]).mean())
        last = max(last, p)
        adj[ids[i]] = last
    return {k: (float(t[i]), float(1 - 0.5 * (1 + erf(t[i] / 2 ** .5))), adj[k]) for i, k in enumerate(ids)}


def main():
    S = json.loads((D / "is_scan.json").read_text(encoding="utf-8"))
    S.update({k: v for k, v in json.loads((D / "is_m1.json").read_text(encoding="utf-8")).items() if k != "base"})
    dl = json.loads(gzip.decompress((D / "is_daily.json.gz").read_bytes()))
    dl.update({k: v for k, v in json.loads(gzip.decompress((D / "is_m1_daily.json.gz").read_bytes())).items() if k != "base"})
    ok = {k: v for k, v in dl.items() if S[k].get("n", 0) >= 30 and "net" in S[k]}
    r = rw(ok, {k: (S[k]["from"], S[k]["to"]) for k in ok})
    m = len(S)
    ps = sorted(ok, key=lambda k: r[k][1])
    q, last = {}, 1.0
    for i in range(len(ps) - 1, -1, -1):
        last = min(last, r[ps[i]][1] * m / (i + 1))
        q[ps[i]] = last
    out = {k: {**S[k], "t": r[k][0], "p": r[k][1], "p_adj": r[k][2], "q": q[k]} for k in ps}
    (D / "is_mt.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for k in ps:
        v = out[k]
        print(f"{k:4s} n {v['n']:6d} 毛 {v['gross']:+.3f} 淨 {v['net']:+.3f}% 夏普 {v['sharpe']:+.2f} DD {v['mdd']:.0f} t {v['t']:+.2f} q {v['q']:.3f} 校正p {v['p_adj']:.3f} 超額 {v.get('excess', float('nan')):+.3f}（t {v.get('t_ex', float('nan')):+.1f}）")
    print("沒算出來的", {k: v for k, v in S.items() if k not in ok})


if __name__ == "__main__":
    main()
