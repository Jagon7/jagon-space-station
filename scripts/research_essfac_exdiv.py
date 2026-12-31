#!/usr/bin/env python3
"""除息日開盤放空（第 10 個）和除息黑K放空（第 14 個）是不是同一種錢；事前登記 docs/research/essfac/prereg_all.md 補充段
  python scripts/research_essfac_exdiv.py → data/research/essfac/exdiv.json"""
from __future__ import annotations

import json

import numpy as np

import essfac_lib as L
import research_essfac_all as M

P, DL, CI = M.P, M.DL, M.CI
C, O, H, REF, A, K, BAD = (P[k] for k in ("C", "O", "H", "REF", "A", "K", "BAD"))
COST = .23


def events(start="2014-01-06"):
    ex = np.full(K.shape, np.nan, np.float32)
    ex[1:] = K[1:] / K[:-1] - 1
    val = np.full(K.shape, np.nan)
    cv = np.nancumsum(np.nan_to_num(C * M.V), 0)
    val[21:] = (cv[20:-1] - cv[:-21]) / 20
    sf = set(json.loads((M.D / "strategy" / "stockfutures.json").read_text(encoding="utf-8"))["codes"])
    liq = (val >= 5e7) & ~BAD
    with np.errstate(all="ignore"):
        co = np.where(liq, C / O - 1, np.nan)
        cc = np.full(A.shape, np.nan)
        cc[1:] = np.where(liq[1:], A[1:] / A[:-1] - 1, np.nan)
    mo, mc = np.nanmean(co, 1) * 100, np.nanmean(cc, 1) * 100
    tw, out = P["tw"], []
    T, Jj = np.nonzero((ex >= .02) & (ex <= .3) & liq)
    for t, j in zip(T, Jj):
        if t < 25 or DL[t] < start or t + 4 > len(DL) or not C[t - 1, j] >= 10 or not np.isfinite(O[t, j]):
            continue
        c = str(M.codes[j])
        h = M.hq().get(f"{c}_{DL[t]}")
        r = [-(C[t, j] / O[t, j] - 1) * 100] + [-(A[t + k, j] / A[t + k - 1, j] - 1) * 100 * (A[t + k - 1, j] / (O[t, j] * K[t, j])) for k in (1, 2, 3)]
        if not np.isfinite(r).all():
            continue
        lim = .07 if DL[t] < "2015-06-01" else .1
        g = O[t, j] / REF[t, j] - 1
        d1 = r[0]
        if H[t, j] >= REF[t, j] * 1.075 and O[t, j] < REF[t, j] * 1.075:
            d1 = -(REF[t, j] * 1.075 / O[t, j] - 1) * 100
        out.append(dict(t=int(t), d=DL[t], c=c, y=float(ex[t, j]) * 100, hq=None if not h or h[0] is None else float(h[0]), sf=c in sf, r=[float(x) for x in r], d1=float(d1),
                        x=[float(r[0] + mo[t])] + [float(r[k] + mc[t + k]) for k in (1, 2, 3)], r20=float(A[t - 1, j] / A[t - 21, j] - 1) * 100, tw=float(tw[t - 1] / tw[t - 2] - 1) * 100,
                        val=float(val[t, j]), gap=float(g * 100), ok=bool(abs(g) < lim - .005)))
    return out


def book(tr, days_, cost=COST):
    """每筆 1 單位、本金＝同時筆數第 90 百分位；tr＝[(進場索引, [每天損益%])]"""
    a, b = days_
    x, n = np.zeros(b - a + 1), np.zeros(b - a + 1)
    rs = []
    for t, r in tr:
        r = list(r)
        r[-1] -= cost
        rs.append(sum(r))
        for k, v in enumerate(r):
            if t + k <= b:
                x[t + k - a] += v
                n[t + k - a] += 1
    cap = max(1., float(np.percentile(n[n > 0], 90)))
    x = x / cap / 100
    e = np.cumsum(x)
    rs = np.array(rs)
    yrs = {y: round(float(sum(x[i - a] for i in range(a, b + 1) if DL[i][:4] == y) * 100), 1) for y in sorted({DL[i][:4] for i in range(a, b + 1)})}
    return dict(sh=float(x.mean() / x.std(ddof=1) * np.sqrt(245)), avg=float(rs.mean()), win=float((rs > 0).mean() * 100), n=len(rs), dd=float((e - np.maximum.accumulate(np.r_[0, e])[1:]).min() * 100), ann=float(x.mean() * 24500), cap=cap, yr=yrs), x


def top(ev, n=10):
    by, o = {}, []
    for e in ev:
        by.setdefault(e["t"], []).append(e)
    for q in by.values():
        o += sorted(q, key=lambda e: -e["y"])[:n]
    return sorted(o, key=lambda e: e["t"])


def main():
    E = [e for e in events() if e["ok"]]
    R = {"事件": len(E)}
    f = lambda q, k="x": [len(q)] + [round(float(np.mean([e[k][i] for e in q])), 3) for i in range(4)] if q else [0]
    se = lambda q: [round(float(np.std([e["x"][i] for e in q], ddof=1) / np.sqrt(len(q))), 3) for i in range(4)] if len(q) > 2 else None
    for y in (3, 4):
        for nm, m in (("全部", lambda e: True), ("總公司 ≥2%", lambda e: e["hq"] is not None and e["hq"] >= 2), ("總公司 <2%", lambda e: e["hq"] is not None and e["hq"] < 2), ("總公司不知道", lambda e: e["hq"] is None)):
            for sn, s in (("有個股期", lambda e: e["sf"]), ("沒有個股期", lambda e: not e["sf"]), ("都算", lambda e: True)):
                q = [e for e in E if e["y"] >= y and m(e) and s(e)]
                R[f"逐日超額 殖利率≥{y} {nm} {sn}"] = dict(x=f(q), se=se(q), raw=f(q, "r"), frm=q[0]["d"] if q else None)
    # 總公司 ≥2% 減 <2%：第 1 天、第 2～4 天
    q = [e for e in E if e["y"] >= 3 and e["hq"] is not None]
    for sn, s in (("有個股期", lambda e: e["sf"]), ("都算", lambda e: True)):
        w = [e for e in q if s(e)]
        for nm, g in (("第 1 天", lambda e: e["x"][0]), ("第 2～4 天", lambda e: sum(e["x"][1:]))):
            a, b = [e for e in w if e["hq"] >= 2], [e for e in w if e["hq"] < 2]
            d = L.boot(np.array([g(e) for e in a]), np.array([g(e) for e in b]), np.array([e["d"][:7] for e in a]), np.array([e["d"][:7] for e in b]))
            R[f"總公司差 {sn} {nm}"] = dict(a=float(np.mean([g(e) for e in a])), b=float(np.mean([g(e) for e in b])), n=[len(a), len(b)], d=d[0], p=d[2])
    # 第 14 個的條件套到第 10 個（2014 起全部；總公司只有 2022 起）
    ten = top([e for e in E if e["sf"] and 3 <= e["y"]])
    b = (M.ix("2014-01-06"), len(DL) - 1)
    R["第10個 全期"] = book([(e["t"], [e["d1"]]) for e in ten], b)[0]
    TT = [dict(d=e["d"], o=e["d"], c=e["c"], r=e["d1"] - COST, e=e) for e in ten]
    for id_, lab, fn in (("10d", "除息前 20 日漲 ≥ 4%", lambda z: z["e"]["r20"] >= 4), ("10e", "前一天加權沒跌 1%", lambda z: z["e"]["tw"] > -1), ("10b", "總公司 30 天買超 ≥ 2%", lambda z: None if z["e"]["hq"] is None else z["e"]["hq"] >= 2)):
        R[id_] = M.test(id_, "除息日開盤放空", lab, fn, TT)
    # 同一段期間比較做法（只做有個股期）
    s0 = min(e["t"] for e in E if e["hq"] is not None)
    w = (s0, len(DL) - 1)
    F = [e for e in E if e["t"] >= s0 and e["sf"]]
    HQ = [e for e in F if e["hq"] is not None and e["hq"] >= 2 and e["tw"] > -1]
    X, S = {}, {}
    S["第10個現行（殖利率≥3%、當天）"] = [(e["t"], [e["d1"]]) for e in top([e for e in F if e["y"] >= 3])]
    S["第14個現行條件、只做有個股期（殖利率≥4%、抱 4 天）"] = [(e["t"], e["r"]) for e in HQ if e["y"] >= 4]
    S["第14個名單、只做當天"] = [(e["t"], [e["r"][0]]) for e in HQ if e["y"] >= 4]
    S["第10個名單、抱 4 天"] = [(e["t"], e["r"]) for e in top([e for e in F if e["y"] >= 3])]
    S["合成：殖利率≥3%＋總公司≥2%＋前一天沒跌 1%，抱 4 天"] = [(e["t"], e["r"]) for e in HQ if e["y"] >= 3]
    S["合成：同上，只做當天"] = [(e["t"], [e["r"][0]]) for e in HQ if e["y"] >= 3]
    S["合成：全部做當天，總公司≥2% 的續抱到第 4 天"] = [(e["t"], e["r"] if e["hq"] is not None and e["hq"] >= 2 and e["tw"] > -1 else [e["d1"]]) for e in top([e for e in F if e["y"] >= 3])]
    for k, v in S.items():
        for c in (.23, .43):
            r, x = book(v, w, c)
            R[f"做法 {k}" + ("" if c == .23 else "（多 0.2% 滑價）")] = r
            if c == .23:
                X[k] = x
    a, b2 = X["第10個現行（殖利率≥3%、當天）"], X["第14個現行條件、只做有個股期（殖利率≥4%、抱 4 天）"]
    m = (a + b2) / 2
    e = np.cumsum(m)
    R["做法 分開做，各一半錢"] = dict(sh=float(m.mean() / m.std(ddof=1) * np.sqrt(245)), dd=float((e - np.maximum.accumulate(np.r_[0, e])[1:]).min() * 100), ann=float(m.mean() * 24500))
    act = (a != 0) | (b2 != 0)
    R["每日損益相關"] = dict(全部=float(np.corrcoef(a, b2)[0, 1]), 有做的日子=float(np.corrcoef(a[act], b2[act])[0, 1]))
    ks = [{(e_[0]) for e_ in S[k]} for k in (list(S)[0], list(S)[1])]
    n10 = {(e_["t"], e_["c"]) for e_ in top([e_ for e_ in F if e_["y"] >= 3])}
    n14 = {(e_["t"], e_["c"]) for e_ in HQ if e_["y"] >= 4}
    a14 = {(e_["t"], e_["c"]) for e_ in E if e_["t"] >= s0 and e_["hq"] is not None and e_["hq"] >= 2 and e_["tw"] > -1 and e_["y"] >= 4}
    R["名單重疊"] = dict(第10個=len(n10), 第14個有個股期=len(n14), 第14個全部=len(a14), 兩個都有=len(n10 & n14), 期間=[DL[w[0]], DL[w[1]]], 有進場的日子=[len(k) for k in ks])
    (M.RD / "essfac" / "exdiv.json").write_text(json.dumps(R, ensure_ascii=False, indent=1, default=lambda x: x.item() if hasattr(x, "item") else str(x)), encoding="utf-8")
    for k, v in R.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: x.item() if hasattr(x, "item") else str(x))[:420])


if __name__ == "__main__":
    main()
