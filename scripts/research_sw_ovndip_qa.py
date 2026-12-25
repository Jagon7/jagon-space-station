#!/usr/bin/env python3
"""
sw_ovndip 專屬攻防 10 題的實測（報告第 10B 節）→ data/research/ovndip/qa.json；只算、不下單、不改規則
全部是已經看過的資料，結果只能用來解釋機制或提出待驗條件，不能當樣本外證據
第 7 題要全市場事件表 ev_is／ev_oos（不在 repo，用 Actions 重產），沒有就略過
用法：python scripts/research_sw_ovndip_qa.py（約 1 分鐘）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ovndip as R  # noqa: E402
import research_sw_ovndip as S  # noqa: E402

COST, LAST = R.CS + R.SLIP, R.LAST
E, B, _, pr, days, _ = S.ctx()
ON = pr > S.SPEC.params["gate"]
N1 = R.nxt(E)
OUTJ: dict = {}


def line(rows):
    """rows：[(事件列, 進場價, 報酬或 None)] → 筆數、每筆、勝率、t、兩段"""
    i = np.array([r[0] for r in rows], int)
    x = np.array([E["c"][a] / e * N1[a] - 1 - COST if v is None else v for a, e, v in rows], float)
    ok = np.isfinite(x)
    i, x = i[ok], x[ok]
    d = E["d"][i]
    f = lambda m: round(float(x[m].mean() * 100), 2) if m.sum() >= 10 else None  # noqa: E731
    return {"n": int(len(x)), "avg": f(np.ones(len(x), bool)), "win": round(float((x > 0).mean() * 100)) if len(x) else None,
            "t": round(float(R.stat(x, d)[1]), 1) if len(x) >= 30 else None, "is": f(d <= S.SPEC.is_end), "oos": f(d > S.SPEC.is_end)}


def put(q, k, v):
    OUTJ.setdefault(q, {})[k] = v
    print(f"{q}｜{k}：{v}")


def bins(q, val, edges, unit=""):
    for a, b in zip(edges[:-1], edges[1:]):
        put(q, f"{a}～{b}{unit}", line([r for r, v in zip(BASE, val) if a <= v < b]))


def feat(i, q):
    """觸發前看得到的東西：鎖住分鐘、打開次數、到觸發為止的量 ÷ 20 日均量、打開後到觸發的量占比"""
    b = B[i]
    lk = b[:q, 3] >= b[:, 2].max() * (1 - 1e-4)
    f = np.flatnonzero(lk)
    last = f[-1] + 1
    v = b[:q, 5]
    v20 = E["p_val20"][i] * 1e8 / (E["ref"][i] * 1000)
    return {"lock": int(lk.sum()), "opens": int(((lk[:-1]) & (~lk[1:])).sum()), "vr": float(v.sum() / v20), "openv": float(v[last:].sum() / max(v.sum(), 1)),
            "fall": int(q - last)}


TR = R.u_trades(E, {i: b for i, b in B.items() if ON[i]}, top=10 ** 6)
ORD, cnt = [], {}
for v in TR:
    a = E["d"][v[0]]
    cnt[a] = cnt.get(a, 0) + 1
    ORD.append(cnt[a])
ALL = list(zip(TR, ORD))
T10 = [v for v, o in ALL if o <= 10]
QI = {v[0]: int(np.searchsorted(B[v[0]][:, 0], v[1])) for v in TR}
BASE = [(v[0], v[2], None) for v in T10]
F = [feat(v[0], QI[v[0]]) for v in T10]


def main():
    idx = np.array([r[0] for r in BASE])
    put("基準", "現行規則", line(BASE))
    # 1 主力出貨
    vr = np.array([f["vr"] for f in F])
    bins("1 出貨", vr, [0, 1, 2, 4, 1e9], " 倍均量")
    ov = np.array([f["openv"] for f in F])
    m = np.median(ov)
    for k, w in (("打開後量占比低", ov < m), ("打開後量占比高", ov >= m)):
        put("1 出貨", k, line([r for r, z in zip(BASE, w) if z]))
    # 2 鎖多久（分段，不是累積）：這裡門檻放到 1 分鐘再切
    T1 = R.u_trades(E, {i: b for i, b in B.items() if ON[i]}, k=1, top=10 ** 6)
    L = [feat(v[0], int(np.searchsorted(B[v[0]][:, 0], v[1])))["lock"] for v in T1]
    for a, b in ((1, 5), (5, 15), (15, 30), (30, 60), (60, 120), (120, 999)):
        put("2 鎖多久", f"{a}～{b} 分", line([(v[0], v[2], None) for v, x in zip(T1, L) if a <= x < b]))
    # 3 等止跌再買
    for nm, up in (("從低點反彈 1% 才買", .01), ("從低點反彈 2% 才買", .02)):
        rows, same = [], []
        for (i, e, _) in BASE:
            b, q = B[i], QI[i]
            lo = np.minimum.accumulate(b[q - 1:, 3])
            h = np.flatnonzero((b[q - 1:, 3] >= lo * (1 + up)) & (b[q - 1:, 0] <= LAST)) + q - 1
            lim = b[:, 2].max() * (1 - 1e-4)
            if len(h) and h[0] + 1 < len(b) and b[h[0] + 1, 1] < lim:
                rows.append((i, b[h[0] + 1, 1], None))
                same.append((i, e, None))
        put("3 等止跌", nm, line(rows))
        put("3 等止跌", nm + "（同一批照原規則買）", line(same))
    got = {i for i, _, _ in rows}
    put("3 等止跌", "一直沒反彈 2% 的（原規則買到、等反彈買不到）", line([r for r in BASE if r[0] not in got]))
    rows = [(i, E["c"][i], None) for i, e, _ in BASE if E["c"][i] < E["lu"][i]]
    put("3 等止跌", "收盤沒鎖漲停才用收盤價買", line(rows))
    # 4 沒鎖回的收盤要不要砍
    lk = E["c"][idx] >= E["lu"][idx]
    ent = np.array([r[1] for r in BASE])
    for k, w in (("鎖回", lk), ("沒鎖回", ~lk)):
        c = E["c"][idx][w]
        put("4 沒鎖回", k, {"n": int(w.sum()), "進場到收盤": round(float((c / ent[w] - 1).mean() * 100), 2), "收盤到隔天賣": round(float((N1[idx][w] - 1).mean() * 100), 2),
                          "比例": round(float(w.mean() * 100))})
    # 5 被迫賣的是不是當沖客
    dt = E["p_dtr"][idx]
    q = np.nanquantile(dt, [0, 1 / 3, 2 / 3, 1])
    for a, b, k in zip(q[:-1], q[1:], ("低", "中", "高")):
        put("5 當沖客", f"前一天當沖比{k}（{a * 100:.0f}～{b * 100:.0f}%）", line([r for r, x in zip(BASE, dt) if a <= x <= b]))
    mi = np.array([v[1] for v in T10])
    for a, b, k in ((0, 90, "9:00～10:30"), (90, 150, "10:30～11:30"), (150, 210, "11:30～12:30"), (210, 265, "12:30～13:24")):
        put("5 當沖客", k, line([r for r, x in zip(BASE, mi) if a <= x < b]))
    # 6 開關落後
    P = R.premium()
    cal = [d for d in sorted(P) if d >= S.SPEC.start]
    on = np.array([P[d] > S.SPEC.params["gate"] for d in cal])
    age, a = {}, 0
    for d, z in zip(cal, on):
        a = a + 1 if z else 0
        age[d] = a
    ag = np.array([age[str(d)] for d in E["d"][idx]])
    for a, b in ((1, 6), (6, 21), (21, 61), (61, 999)):
        put("6 開關落後", f"打開後第 {a}～{b - 1} 天", line([r for r, x in zip(BASE, ag) if a <= x < b]))
    put("6 開關落後", "開關次數", {"打開幾次": int(((on[1:]) & (~on[:-1])).sum()), "開的天數%": round(float(on.mean() * 100))})
    tw = pd.Series(E["tw"], index=E["days"])
    up = (tw > tw.rolling(20).mean()).shift(1)
    A0 = R.u_trades(E, B)
    put("6 開關落後", "改用「加權前一天在月線上」當開關", line([(v[0], v[2], None) for v in A0 if up.get(E["d"][v[0]], False) is True or bool(up.get(E["d"][v[0]], False))]))
    # 7 是不是只是強勢股的隔夜行情
    if (R.D / "ev_oos.npz").exists():
        G = R.load_all()
        o7 = R.nxt(G) - 1
        h = ~G["disp"] & (G["p_pct20"] >= .8) & (G["c"] < G["lu"]) & np.isfinite(o7)
        g = pd.Series(o7[h]).groupby(pd.Series(G["d"][h].astype(str))).mean()
        h2 = h & (G["c"] >= 1.05)
        g2 = pd.Series(o7[h2]).groupby(pd.Series(G["d"][h2].astype(str))).mean()
        x = np.array([E["c"][i] / e * N1[i] - 1 for i, e, _ in BASE])
        for nm, s in (("同一晚強勢股收盤買隔天開盤賣", g), ("同一晚收盤漲 5% 以上、沒鎖漲停的強勢股", g2)):
            y = np.array([s.get(str(E["d"][i]), np.nan) for i, _, _ in BASE])
            k = np.isfinite(x) & np.isfinite(y)
            z = x[k] - y[k]
            put("7 只是行情", nm, {"n": int(k.sum()), "本策略毛": round(float(x[k].mean() * 100), 2), "對照毛": round(float(y[k].mean() * 100), 2),
                                 "多賺": round(float(z.mean() * 100), 2), "t": round(float(R.stat(z, E["d"][idx][k])[1]), 1),
                                 "is": round(float(z[E["d"][idx][k] <= S.SPEC.is_end].mean() * 100), 2), "oos": round(float(z[E["d"][idx][k] > S.SPEC.is_end].mean() * 100), 2)})
    # 8 先觸發先買是不是買到最弱的
    for a, b in ((1, 2), (2, 4), (4, 7), (7, 11), (11, 999)):
        put("8 先觸發先買", f"當天第 {a}～{b - 1} 檔", line([(v[0], v[2], None) for v, o in ALL if a <= o < b]))
        z = [v for v, o in ALL if a <= o < b]
        g = pd.Series([v[3] for v in z]).groupby([str(E["d"][v[0]]) for v in z]).agg(["sum", "count"]).sort_values("sum")
        rest = g.iloc[:-3]
        put("8 先觸發先買", f"第 {a}～{b - 1} 檔分布在幾天", {"天數": len(g), "拿掉最好 3 天後每筆": round(float(rest["sum"].sum() / max(rest["count"].sum(), 1) * 100), 2), "最好 3 天": list(g.index[-3:])})
    # 6、8 的兩個條件放進組合（看過答案的，只當待驗假設）
    ORDER = {v[0]: o for v, o in ALL}
    AGE = lambda v: age[str(E["d"][v[0]])]  # noqa: E731
    for nm, w in (("現行", lambda v: ORDER[v[0]] <= 10), ("開關打開滿 5 天才做", lambda v: ORDER[v[0]] <= 10 and AGE(v) > 5),
                  ("當天第 4 檔起才買（最多 10 檔）", lambda v: 4 <= ORDER[v[0]] <= 13), ("兩個一起", lambda v: 4 <= ORDER[v[0]] <= 13 and AGE(v) > 5)):
        T = [v for v in TR if w(v)]
        r = S.to_result(T)
        y = np.array([r.pnl[d] for d in days]) / r.capital
        e = np.cumsum(y)
        put("組合", nm, {"n": len(T), "每筆": round(float(np.mean([v[3] for v in T]) * 100), 2), "夏普": round(float(y.mean() / y.std(ddof=1) * 245 ** .5), 2),
                        "年化": round(float(y.mean() * 24500), 1), "回撤": round(float((e - np.maximum.accumulate(np.r_[0, e])[1:]).min() * 100), 1), "本金單位": r.capital,
                        "進場天數": len({str(E["d"][v[0]]) for v in T})})
    # 9 反覆打開
    op = np.array([f["opens"] for f in F])
    bins("9 爛板", op, [1, 2, 4, 8, 999], " 次")
    fl = np.array([f["fall"] for f in F])
    bins("9 急跌", fl, [0, 3, 10, 30, 999], " 分鐘跌到 −2%")
    # 10 隔天開盤賣會不會太早
    no, nc, nh = E["no"][idx], E["nc"][idx], E["nh"][idx]
    for a, b, k in ((-1, -.03, "開低 3% 以上"), (-.03, 0, "開低 0～3%"), (0, .03, "開高 0～3%"), (.03, .06, "開高 3～6%"), (.06, 1, "開高 6% 以上")):
        w = (no - 1 >= a) & (no - 1 < b) & np.isfinite(nc)
        y = nc[w] / no[w] - 1
        put("10 太早賣", k, {"n": int(w.sum()), "開盤到收盤": round(float(y.mean() * 100), 2), "收盤比開盤高的比例": round(float((y > 0).mean() * 100)),
                          "盤中最高比開盤多": round(float((nh[w] / no[w] - 1).mean() * 100), 2), "t": round(float(R.stat(y, E["d"][idx][w])[1]), 1) if w.sum() >= 30 else None})
    (R.D / "qa.json").write_text(json.dumps(OUTJ, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
