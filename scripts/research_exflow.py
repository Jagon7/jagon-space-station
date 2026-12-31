#!/usr/bin/env python3
"""
早盤拉抬是散戶還是法人（2026-12-29 使用者要求）：事前登記 docs/research/exflow/prereg.md
  test  本機：身分驗證 (a)、加進策略的效果 (b) → data/research/exflow/test.json、/tmp/exflow.pkl
先跑 research_dtentry.py cache、sim（1 分 K 底稿）與 Actions 的 research_exflow_fetch.py ticks／brokers／bars
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dtentry as R  # noqa: E402
import research_exflow_lib as L  # noqa: E402

IS, OOS, ALL = R.IS, R.OOS, (R.IS[0], R.OOS[1])
LOW = {"F1": -1, "F2": -1, "F3": 1, "F4": -1, "F5": -1, "F6": 1, "F7": -1, "F8": -1, "F9": -1, "F10": 1}      # 散戶方向：＋1＝越高越像散戶
NAME = {"F1": "大單占外盤買進的比例", "F2": "大單買減賣", "F3": "拉高段外盤比", "F4": "退潮段外盤比減拉高段", "F5": "外盤平均每筆金額", "F6": "小單占外盤買進的比例",
        "F7": "大單比例（門檻隨個股成交值）", "F8": "前一天法人買賣超", "F9": "平常法人參與度", "F10": "前一天融資買進占比"}


def rho(x, y):
    ok = np.isfinite(x) & np.isfinite(y)
    import pandas as pd
    return float(np.corrcoef(pd.Series(x[ok]).rank(), pd.Series(y[ok]).rank())[0, 1])


def auc(x, y):
    import pandas as pd
    ok = np.isfinite(x)
    r, y = pd.Series(x[ok]).rank().to_numpy(), y[ok]
    p = y.sum()
    return float((r[y].sum() - p * (p + 1) / 2) / (p * (len(y) - p)))


def partial(x, y, z):
    """扣掉 z（進場前漲幅）後的排序相關"""
    import pandas as pd
    ok = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    a, b, c = (pd.Series(v[ok]).rank().to_numpy() for v in (x, y, z))
    f = lambda v: v - np.polyval(np.polyfit(c, v, 1), c)  # noqa: E731
    return float(np.corrcoef(f(a), f(b))[0, 1])


def terc(s, f, cut=None):
    """依樣本內三分位分三組：[(筆數, 每筆, 勝率)]"""
    x = s[f].to_numpy(float)
    i = (s.d <= IS[1]).to_numpy()
    if cut is None:
        cut = np.nanquantile(x[i], [1 / 3, 2 / 3])
    g = np.where(np.isfinite(x), np.digitize(x, cut), -1)
    r = s.r.to_numpy()
    return cut, g, {nm: [(int(m.sum()), round(float(r[m].mean()), 3), round(float((r[m] > 0).mean() * 100), 1)) if (m := w & (g == k)).any() else (0, None, None) for k in range(3)] for nm, w in (("內", i), ("外", ~i))}


def perm(s, f, sg, n=2000):
    """樣本內：散戶組減法人組的每筆差，隨機重排的單尾 p"""
    _, g, _ = terc(s, f)
    i = (s.d <= IS[1]).to_numpy() & (g >= 0)
    g, r = g[i], s.r.to_numpy()[i]
    hi, lo = (2, 0) if sg > 0 else (0, 2)
    d = lambda q: r[q == hi].mean() - r[q == lo].mean()  # noqa: E731
    o, rnd = d(g), np.random.default_rng(3)
    return float(o), float((1 + sum(d(rnd.permutation(g)) >= o for _ in range(n))) / (n + 1))


def met(s, keep, a, b, cap=3, cost=R.COST):
    m = R.met(s, s.base.where(keep), cap, a, b, cost)
    return {k: (int(v) if k == "n" else round(float(v), 3)) for k, v in m.items()}


def test():
    s = L.table()
    s.to_pickle("/tmp/exflow.pkl")
    x = s[s.F1.notna()].reset_index(drop=True)
    x["進場漲幅"] = x.e_ex45
    out = {"n": len(s), "ticks": len(x)}
    i = (x.d <= IS[1]).to_numpy()
    print(len(s), "有逐筆", len(x), "樣本內", i.sum(), "現行", {k: met(x, x.r.notna(), *w) for k, w in (("內", IS), ("外", OOS))})
    print("\n(a) 對身分：相關 內/外｜扣掉進場漲幅 內/外｜分辨法人買超≥5% AUC 內/外")
    A = {}
    fs = [f"F{k}" for k in range(1, 8)] + [f"大淨{q}" for q in L.TH] + [f"買大占{q}" for q in L.TH] + [f"拉大淨{q}" for q in (100, 300)] + [f"退大淨{q}" for q in (100, 300)] + [f"小淨{q}" for q in (30, 100)] + ["退外盤比", "全外盤比", "昨值比", "進場漲幅"]
    for f in fs:
        v = x[f].to_numpy(float)
        A[f] = {y: [round(rho(v[m], x[y].to_numpy(float)[m]), 2) for m in (i, ~i)] for y in ("法人今", "外資今", "投信今", "買前15今", "外資分點今", "當沖今", "融買今")}
        A[f]["扣漲幅"] = [round(partial(v[m], x["法人今"].to_numpy(float)[m], x["進場漲幅"].to_numpy(float)[m]), 2) for m in (i, ~i)]
        A[f]["auc"] = [round(auc(v[m], (x["法人今"] >= .05).to_numpy()[m]), 2) for m in (i, ~i)]
        print(f, A[f])
    out["a"] = A
    print("\n(b)")
    Bb = {}
    for f, sg in LOW.items():
        y = s if f in ("F8", "F9", "F10") else x
        cut, g, t = terc(y, f)
        d, p = perm(y, f, sg)
        inst = 0 if sg > 0 else 2
        k = g != inst
        Bb[f] = {"cut": [float(c) for c in cut], "terc": t, "diff": d, "p": p, "base": [met(y, y.r.notna(), *w) for w in (IS, OOS)], "keep": [met(y, k, *w) for w in (IS, OOS)],
                 "p_rev": perm(y, f, -sg)[1]}
        print(f, NAME[f], "切", np.round(cut, 3), "散戶方向", "高" if sg > 0 else "低", t, "差", round(d, 2), "p", round(p, 3), "反向p", round(Bb[f]["p_rev"], 3), "\n    去掉法人組夏普/每筆", [(Bb[f][w][q]["sh"], Bb[f][w][q]["avg"]) for w in ("base", "keep") for q in (0, 1)])
    out["b"] = Bb
    (L.OUTD / "test.json").write_text(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    {"test": test}[sys.argv[1]]()
