#!/usr/bin/env python3
"""
隔夜強日內弱、人氣王收紅、當沖比暴增：合成一個還是留一個（2026-12-30 使用者）；只研究、不下單、不改線上規則
事前登記 docs/research/trio789/prereg.md；全部本機跑（先跑 research_dtentry.py cache、sim，並放好 corescore 的 panel.npz）
  bars    所有有 1 分 K 的股票日 → 各種進出場的毛報酬 → /tmp/trio_bars.pkl
  trio    三個現行策略逐筆＋每檔的條件、進場分數 → /tmp/trio_X.pkl
  study   比較、攻防、優化點 → data/research/trio789/result.json、逐筆 csv
  fig     圖；report  docs/research/trio789.md
"""
from __future__ import annotations

import glob
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_corescore as K  # noqa: E402
import research_dtentry as T  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUTD, BARS = ROOT / "data" / "research" / "trio789", Path("/tmp/trio_bars.pkl")
MARK = (5, 15, 30, 60, 90, 120, 180, 240)                  # 從 09:01 起，跌了多少（看在哪個時段賺）
OPT = {"13:20 出場": {"exit_m": 260}, "11:30 出場": {"exit_m": 150}, "10:30 出場": {"exit_m": 90}, "停損進場價+3%": {"entry_stop": .03}, "停損進場價+5%": {"entry_stop": .05}, "停損昨收+9%": {"stop": .09}, "停損補最高價": {"high": True}}
_W: dict = {}


def _month(f):
    import research_blackk_overlap as OV
    o = []
    for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
        i = _W["key"].get(k)
        if i is None or not v or not v[1] or v[1][0][0] > 5:
            continue
        q, b = _W["q"], np.array(v[1], np.int32)
        R = float(q.REF[i])
        r = {"REF": R, "O": R * (1 + q.O[i] / 1e4), "H": 0, "L": 0, "C": R * (1 + q.C[i] / 1e4), "ks": "H"}
        x = T.one(r, b)
        if x is None:
            continue
        e = {"i": i, **{c: x.get(c, np.nan) for c in ("m0", "m1", "m2", "m3", "m5", "m7", "m10", "m20", "m30", "ev45", "ev45_s", "ev90", "t_ev45", "lo45", "vw", "e_m1", "e_m5", "e_ev45", "s_m1", "s_m5", "s_ev45", "z_m1")}}
        a = b.astype(float)
        px = 1 + a[:, 1:5] / 1e4
        j1 = int(np.searchsorted(a[:, 0], 1))
        if j1 < len(a):
            for t in MARK:
                z = max(j1, int(np.searchsorted(a[:, 0], t)) - 1)
                e[f"p{t}"] = 1 - px[z, 3] / px[j1, 0]
            for ent in (1, 5):
                for n, kw in OPT.items():
                    y = OV.short_at(r, a, ent, **kw)
                    e[f"{ent}|{n}"] = np.nan if y is None else y
        o.append(e)
    return o


def bars():
    from multiprocessing import get_context
    q = K.load()
    d = q.days[q.t]
    ok = np.flatnonzero((d >= "2020-06-01") & (d <= K.END) & q.red.astype(bool) & (q.O >= 0) & (q.O <= 500))
    _W["q"], _W["key"] = q, {f"{d[i]}|{q.codes[q.j[i]]}": int(i) for i in ok}
    fs = [f for f in sorted(glob.glob(str(ROOT / "data/research/intraday_1m/*.gz"))) if Path(f).name >= "2020-06"]
    with get_context("fork").Pool(3) as p:
        r = [x for m in p.imap_unordered(_month, fs) for x in m]
    B = pd.DataFrame(r).set_index("i").sort_index()
    B.to_pickle(BARS)
    print("昨天收紅、今天開高 0～5% 且能先賣的股票日", len(ok), "有 1 分 K", len(B), flush=True)



def trio():
    """三個現行策略的逐筆（和 dtentry 報告同一批）＋整個股票池的條件、進場分數（類股條件缺的當中間值）"""
    q, D = K.load(), pd.read_pickle(T.SIM)
    D = D[(D.d >= "2020-06-01") & (D.d <= K.END)]
    SC, CO = T.scores()
    cut = CO["s1_切點"][30]
    D = D.merge(SC, on=["d", "c"], how="left")
    key = {(str(q.days[a]), str(q.codes[b])): i for i, (a, b) in enumerate(zip(q.t, q.j))}
    D.index = [key.get(x, -1) for x in zip(D.d, D.c)]
    D = D[D.index >= 0]
    D["隔夜"] = np.where(D.ks.str.contains("H") & (D.s1 >= cut), D.m1, np.nan) - COST
    D["人氣"] = np.where(D.ks.str.contains("T"), D.m5, np.nan) - COST
    D["當沖"] = np.where(D.ks.str.contains("V"), D.ev45, np.nan) - COST
    pool = T.pool()
    tr = pool[pool.m1.notna() & (pool.d <= T.IS[1])]
    win = (q.days >= "2020-06-01") & (q.days <= K.END)
    row = np.flatnonzero(win[q.t] & q.red.astype(bool) & ~q.lu.astype(bool) & (q.O >= 0) & (q.O <= 500))
    P = T._W["D"].drop_duplicates("d").set_index("d")[T.G_PRE + T.G_OPEN].reindex(q.days[q.t[row]]).reset_index(drop=True)
    P["今開跳空"] = q.O[row] / 1e4
    for c in T.OPENF:
        if c not in P:
            P[c] = np.nan
    Z = T.ranks(P, T.OPENF, tr)
    b = np.array(list(CO["s1"].values()))
    s1 = pd.Series(b[0] + Z @ b[1:], index=row)
    U = D[~D.index.duplicated()]
    j = U.index[U.s1.notna()].intersection(row)
    chk = {"相關": float(np.corrcoef(s1[j], U.s1[j])[0, 1]), "過不過關一致": float(((s1[j] >= cut) == (U.s1[j] >= cut)).mean()), "用原分數的比例": len(j) / len(row)}
    s1[j] = U.s1[j]
    X = pd.DataFrame({"t": q.t[row], "d": q.days[q.t[row]], "c": q.codes[q.j[row]], "習慣": q.X[row, 7], "擁擠": q.X[row, 5], "金額": q.X[row, 3], "暴增": q.X[row, 6], "漲": q.r1[row], "當沖比": q.dtr[row], "億": q.val[row],
                      "波動": q.vol[row], "開高": q.O[row] / 1e4, "收": q.C[row] / 1e4, "開盤價": q.R[row] - COST, "s1": s1.values, "ks": U.ks.reindex(row).fillna("").values}, index=row).join(pd.read_pickle(BARS))
    X = X.join(U[["隔夜", "人氣", "當沖"]])
    dn = np.r_[False, False, q.tw[1:-1] < q.tw[:-2]][:q.nd]
    X["前日跌"] = dn[q.t[row]]
    X.attrs = {"cut": float(cut), "chk": chk}
    X.to_pickle("/tmp/trio_X.pkl")
    print(chk, cut)


COST, TOP, HOTV, HOTD = K.COST + K.SLIP, 10, 20, .6            # 合成版第二個入口：昨天成交 ≥ 20 億、當沖比 ≥ 60%
PER = {"2020-06～2021": ("2020", "2022"), "2022～2023": ("2022", "2024"), "2024 起": ("2024", "2027"), "2022 起": ("2022", "2027")}


def study():
    X = pd.read_pickle("/tmp/trio_X.pkl")
    cut, q = X.attrs["cut"], K.load()
    days = pd.Index(q.days[(q.days >= "2020-06-01") & (q.days <= K.END)])
    out, R = {"res": {}, "chk": X.attrs["chk"], "cut": cut}, {}

    def day(d, r, n=TOP, w=None):
        g = pd.DataFrame({"d": d, "r": r, "w": 1.0 if w is None else w}).dropna()
        a = g.assign(p=g.r * g.w).groupby("d")
        return (a.p.sum() / np.maximum(a.w.sum(), n)).reindex(days).fillna(0), g

    def rec(lab, p, g, say=True):
        o = {}
        for n, (lo, hi) in PER.items():
            o[n] = {a: round(float(b), 3) for a, b in K.met(p[lo:hi].to_numpy(), g.r[(g.d >= lo) & (g.d < hi)].to_numpy()).items()} if ((g.d >= lo) & (g.d < hi)).any() else {}
        out["res"][lab], R[lab] = o, p
        if say:
            print(f"{lab:<30}" + " | ".join(n + " " + "/".join(f"{o[n].get(a, float('nan')):.2f}" for a in ("夏普", "年化", "DD", "每筆", "勝率", "筆")) for n in PER), flush=True)

    def go(lab, E, r, **k):
        rec(lab, *day(E.d, r, **k))
    N3 = ("隔夜", "人氣", "當沖")
    for k in N3:
        E = X[X[k].notna()]
        go(k, E, E[k])
    cat = lambda ks: pd.concat([pd.DataFrame({"d": X.d, "r": X[k]}).dropna() for k in ks])  # noqa: E731
    rec("並排｜三個", sum(R[k] for k in N3) / 3, cat(N3))
    for a, b in (("隔夜", "人氣"), ("隔夜", "當沖"), ("人氣", "當沖")):
        rec(f"並排｜{a}+{b}", (R[a] + R[b]) / 2, cat((a, b)))
    for ks in (N3, ("隔夜", "人氣"), ("隔夜", "當沖"), ("人氣", "當沖")):
        r = X[ks[0]]
        for k in ks[1:]:
            r = r.fillna(X[k])
        E = X[r.notna()]
        go("十格｜" + "+".join(ks), E, r[E.index])
    # 舊四種合成（事前登記）
    h = X[X["隔夜"].notna()]
    ret = (X["擁擠"] + X["金額"]) / 2
    med = ret[h.index][h.d < "2022"].median()
    go("合成二｜習慣名單裡散戶多的一半", h[ret[h.index] >= med], h["隔夜"][ret[h.index] >= med])
    go("合成二對照｜散戶少的一半", h[ret[h.index] < med], h["隔夜"][ret[h.index] < med])
    go("合成四｜重複的放兩倍", h, h["隔夜"], w=1.0 + (h["人氣"].notna() | h["當沖"].notna()))

    def cand(m, s, n=TOP):
        return X[m].assign(s=s[m]).sort_values(["t", "s"], ascending=[True, False], kind="stable").groupby("t").head(n)
    for lab, s in (("習慣、散戶各半", X["習慣"] + ret), ("只看習慣", X["習慣"]), ("只看散戶", ret)):
        E = cand(X.t >= 0, s)
        E = E[E.s1 >= cut]
        out.setdefault("cov", {})[lab] = float(E.m1.notna().mean())
        go(f"合成三｜{lab}", E, E.m1 - COST)
        go(f"合成三｜{lab}｜開盤價全樣本", E, E["開盤價"])
    # 重建後：入口二＝昨天人擠人的熱門股；合成版＝入口一（習慣）或入口二
    rk = X["金額"] + X["擁擠"]

    def hot(v=HOTV, d=HOTD, n=TOP):
        return cand((X["億"] >= v) & (X["當沖比"] >= d), rk, n)
    HL = X[X.ks.str.contains("H")]                        # 習慣名單（還沒看進場分數）

    def both(v=HOTV, d=HOTD, n=TOP, c=None):
        c = cut if c is None else c
        i = HL.index.union(hot(v, d, n).index)
        E = X.loc[i]
        return E[E.s1 >= c]
    Y0 = hot()
    out["cov"]["熱門股"] = float(Y0.m1.notna().mean())
    Y = Y0[Y0.s1 >= cut]
    go("熱門股", Y, Y.m1 - COST)
    go("熱門股｜不看進場分數", Y0, Y0.m1 - COST)
    go("熱門股｜09:05", Y, Y.m5 - COST)
    go("熱門股｜等力竭", Y, Y.ev45 - COST)
    Z = both()
    Z = Z[Z.m1.notna()]
    Z["入口"] = np.where(~Z.index.isin(Y.index), "習慣", np.where(Z.index.isin(HL.index), "兩個都有", "熱門股"))
    go("合成版", Z, Z.m1 - COST)
    rec("並排｜隔夜＋熱門股", (R["隔夜"] + R["熱門股"]) / 2, pd.concat([pd.DataFrame({"d": E.d, "r": E.m1 - COST}).dropna() for E in (h, Y)]))
    for k in ("習慣", "熱門股", "兩個都有"):
        go(f"合成版裡｜{k}", Z[Z["入口"] == k], Z.m1[Z["入口"] == k] - COST)
    n = Z.groupby("d").size().reindex(days).fillna(0)["2022":]
    out["use"] = {"有做的天數比例": float((n > 0).mean()), "平均檔數": float(n.mean()), "有做的日子中位檔數": float(n[n > 0].median()), "最多": int(n.max()), "超過十檔的天數比例": float((n > 10).mean()), "平均資金使用": float(np.minimum(n, 10).mean() / 10)}
    n7 = h.groupby("d").size().reindex(days).fillna(0)["2022":]
    out["use7"] = {"平均資金使用": float(np.minimum(n7, 10).mean() / 10), "有做的天數比例": float((n7 > 0).mean())}

    def t2(a, b, lo="2022", eq=False):
        x, y = R[a][lo:], R[b][lo:]
        x, y = (x / x.std(), y / y.std()) if eq else (x, y)
        e = x - y
        return round(float(e.mean() / e.std() * len(e) ** .5), 2)
    out["t"] = {f"{a}－{b}": {"同資金 2022 起": t2(a, b), "同資金 2024 起": t2(a, b, "2024"), "同風險 2022 起": t2(a, b, eq=True), "同風險 2024 起": t2(a, b, "2024", True)}
                for a, b in (("合成版", "隔夜"), ("合成版", "十格｜隔夜+人氣+當沖"), ("合成版", "並排｜三個"), ("熱門股", "隔夜"), ("十格｜隔夜+人氣+當沖", "隔夜"))}
    print(json.dumps(out["t"], ensure_ascii=False, indent=0))
    # 多付滑價
    for lab, E, r in (("隔夜", h, h["隔夜"]), ("熱門股", Y, Y.m1 - COST), ("合成版", Z, Z.m1 - COST)):
        for s in (.001, .002):
            go(f"{lab}｜再扣 {s * 100:.1f}%", E, r - s)
    x = cat(N3)
    for s in (.001, .002):
        ps = [day(X.d[X[k].notna()], X[k].dropna() - s)[0] for k in N3]
        rec(f"並排｜三個｜再扣 {s * 100:.1f}%", sum(ps) / 3, x.assign(r=x.r - s))
    # 重疊、相關、時段
    S = {k: set(X.index[X[k].notna() & (X.d >= "2022")]) for k in N3}
    S["熱門股"] = set(Y.index[(Y.d >= "2022") & Y.m1.notna()])
    out["overlap"] = {f"{a}&{b}": [len(S[a] & S[b]), len(S[a]), len(S[b])] for a, b in (("隔夜", "人氣"), ("隔夜", "當沖"), ("人氣", "當沖"), ("隔夜", "熱門股"), ("人氣", "熱門股"), ("當沖", "熱門股"))}
    out["corr"] = {f"{a}&{b}": round(float(R[a]["2022":].corr(R[b]["2022":])), 2) for a, b in (("隔夜", "人氣"), ("隔夜", "當沖"), ("人氣", "當沖"), ("隔夜", "熱門股"), ("人氣", "熱門股"), ("當沖", "熱門股"))}
    out["profile"] = {k: [round(float(X.loc[sorted(S[k]), f"p{t}"].mean() * 100), 2) for t in MARK] + [round(float(X.loc[sorted(S[k]), "m1"].mean() * 100), 2)] for k in S}
    out["med"] = {k: {c: round(float(X.loc[sorted(S[k]), c].median()), 4) for c in ("億", "當沖比", "漲", "波動", "開高", "習慣", "擁擠")} for k in S}

    def cell(m, r="m1", c=COST):
        o = {}
        for n_, (lo, hi) in PER.items():
            v = (X[r][m & (X.d >= lo) & (X.d < hi)] - c).dropna()
            o[n_] = [round(float(v.mean() * 100), 2), round(float((v > 0).mean() * 100)), len(v)]
        return o
    big, crowd = X["億"] >= HOTV, X["當沖比"] >= HOTD
    T_, V_, H_ = X.ks.str.contains("T"), X.ks.str.contains("V"), X["隔夜"].notna()
    out["cell"] = {"成交 ≥ 20 億、當沖比 ≥ 60%": cell(big & crowd), "成交 ≥ 20 億、當沖比 40～60%": cell(big & ~crowd & (X["當沖比"] >= .4)), "成交 ≥ 20 億、當沖比 < 40%": cell(big & (X["當沖比"] < .4)),
                   "成交 < 20 億、當沖比 ≥ 60%": cell(~big & crowd), "成交 < 20 億、當沖比 < 60%": cell(~big & ~crowd),
                   "當沖比暴增（等力竭）｜成交 ≥ 20 億": cell(V_ & big, "ev45"), "當沖比暴增（等力竭）｜成交 < 20 億": cell(V_ & ~big, "ev45"),
                   "當沖比暴增（等力竭）｜當沖比 ≥ 60%": cell(V_ & crowd, "ev45"), "當沖比暴增（等力竭）｜當沖比 < 60%": cell(V_ & ~crowd, "ev45"),
                   "人氣王（09:05）｜習慣在前一半": cell(T_ & (X["習慣"] >= 0), "m5"), "人氣王（09:05）｜習慣在後一半": cell(T_ & (X["習慣"] < 0), "m5"),
                   "人氣王（09:05）｜也在當沖比暴增": cell(T_ & X["當沖"].notna(), "m5"), "人氣王（09:01）": cell(T_), "人氣王（09:01）｜在熱門股": cell(T_ & big & crowd), "人氣王（09:01）｜不在熱門股": cell(T_ & ~(big & crowd)),
                   "隔夜強日內弱｜當沖比 ≥ 60%": cell(H_ & crowd), "隔夜強日內弱｜當沖比 < 60%": cell(H_ & ~crowd)}
    y = pd.Series(X.index.isin(Y0.index), X.index)
    out["cell"].update({"熱門股｜當沖比也暴增": cell(y & (X["暴增"] >= .4)), "熱門股｜當沖比沒暴增": cell(y & (X["暴增"] < .4)), "熱門股｜昨天漲 ≥ 3%": cell(y & (X["漲"] >= .03)), "熱門股｜昨天漲 0～3%": cell(y & (X["漲"] >= 0) & (X["漲"] < .03)),
                        "熱門股｜昨天跌（但收紅K）": cell(y & (X["漲"] < 0)), "熱門股｜習慣在前一半": cell(y & (X["習慣"] >= 0)), "熱門股｜習慣在後一半": cell(y & (X["習慣"] < 0)),
                        "熱門股｜過進場分數": cell(y & (X.s1 >= cut)), "熱門股｜沒過進場分數": cell(y & (X.s1 < cut))})
    zz = pd.Series(X.index.isin(Z.index), X.index)
    out["cell"].update({"合成版｜前一天加權收跌": cell(zz & X["前日跌"]), "合成版｜前一天加權收漲": cell(zz & ~X["前日跌"])})
    # 門檻高原
    out["grid"] = {}
    for v in (10, 20, 30, 50):
        for d in (.5, .6, .7):
            E = hot(v, d)
            E = E[E.s1 >= cut]
            go(f"格｜熱門股 {v} 億 {d:.0%}", E, E.m1 - COST)
            E = both(v, d)
            go(f"格｜合成版 {v} 億 {d:.0%}", E, E.m1 - COST)
    # 2014～2020-05：定義沒看過的年份，只有開盤價
    r = np.flatnonzero(q.red.astype(bool) & ~q.lu.astype(bool) & (q.O >= 0) & (q.O <= 500) & (q.days[q.t] <= K.END))
    o = pd.DataFrame({"d": q.days[q.t[r]], "t": q.t[r], "v": q.val[r], "x": q.dtr[r], "R": q.R[r] - COST, "s": q.X[r, 3] + q.X[r, 5]}).sort_values(["t", "s"], ascending=[True, False])
    yr = lambda w: {k: [round(float(e.R.mean() * 100), 2), len(e)] for k, e in w.groupby(w.d.str[:4])}  # noqa: E731
    w = o[(o.v >= HOTV) & (o.x >= HOTD)].groupby("t").head(TOP)
    out["open"] = {"熱門股": yr(w), "成交 ≥ 20 億、當沖比不到 60%": yr(o[(o.v >= HOTV) & (o.x < HOTD)]), "所有收紅開高 0～5%": yr(o)}
    u = w[w.d < "2020-06"]
    g = u.groupby("d").R.mean()
    out["pre"] = {"每筆": float(u.R.mean() * 100), "筆": len(u), "勝率": float((u.R > 0).mean() * 100), "日 t": float(g.mean() / g.std() * len(g) ** .5)}
    print("2020-06 以前", out["pre"])
    # 優化點（合成版）
    A = both(c=-9)
    for m, l in (("m0", "09:00 開盤"), ("m2", "09:02"), ("m3", "09:03"), ("m5", "09:05"), ("m10", "09:10"), ("m20", "09:20"), ("ev45", "等力竭（09:45 前）")):
        go("優｜進場 " + l, Z, Z[m] - COST)
    for l in OPT:
        go("優｜" + l, Z, Z["1|" + l] - COST)
    s = np.sort(T.pool().merge(T.scores()[0], on=["d", "c"]).query("d<='2023-12-31'").s1)
    for p in (0, 20, 50):
        E = A[A.s1 >= (np.quantile(s, p / 100) if p else -9)]
        go(f"優｜進場分數砍最差 {p}%", E, E.m1 - COST)
    for a, b in ((0, .01), (.01, .03), (.03, .0501)):
        E = Z[(Z["開高"] >= a) & (Z["開高"] < b)]
        go(f"優｜只做開高 {a:.0%}～{b:.0%}", E, E.m1 - COST)
    E = Z[Z["前日跌"]]
    go("優｜前一天加權收跌才做", E, E.m1 - COST)
    for n_ in (5, 8):
        E = Z.assign(k=Z.s1).sort_values(["t", "k"], ascending=[True, False]).groupby("t").head(n_)
        go(f"優｜一天最多 {n_} 檔（進場分數高的先）", E, E.m1 - COST, n=n_)
    go("優｜每檔固定 1/20、不均分", Z, Z.m1 - COST, n=20)
    go("優｜兩個入口都有的放兩倍", Z, Z.m1 - COST, w=1.0 + (Z["入口"] == "兩個都有"))
    go("優｜波動大的少放", Z, Z.m1 - COST, w=np.clip(Z["波動"].median() / Z["波動"], .3, 2))
    E = Z[Z["漲"] < .07]
    go("優｜排除昨天漲 ≥ 7%", E, E.m1 - COST)
    # 實務攻防
    v, rng = (Z.m1 - COST), np.random.default_rng(5)
    sh = [K.met(day(Z.d[g], v[g])[0]["2022":].to_numpy())["夏普"] for g in (rng.random(len(Z)) < .8 for _ in range(200))]
    z2 = Z[Z.d >= "2022"]
    v2 = v[z2.index]
    lock = z2["收"] >= .0945
    byc, p2 = v2.groupby(z2.c).sum().sort_values(ascending=False), R["合成版"]["2022":]
    st = lambda E: float(E.s_m1.mean() * 100)  # noqa: E731
    out["fight"] = {"隨機漏做兩成夏普 5%～95%": [round(float(np.quantile(sh, a)), 2) for a in (.05, .5, .95)], "停損比例": st(z2), "收盤鎖漲停筆數": int(lock.sum()), "收盤鎖漲停比例": float(lock.mean() * 100),
                    "前一天成交億 5%/25%/中位": [round(float(z2["億"].quantile(a)), 2) for a in (.05, .25, .5)], "股票數": int(z2.c.nunique()), "賺最多十檔占總獲利": float(byc[:10].sum() / v2.sum() * 100),
                    "拿掉最賺十天": round(K.met(p2.drop(p2.nlargest(10).index).to_numpy())["夏普"], 2), "最慘五天": {d: round(float(x * 100), 2) for d, x in p2.nsmallest(5).items()}, "最賺五天": {d: round(float(x * 100), 2) for d, x in p2.nlargest(5).items()}}
    w2 = Z.m1 - COST
    lim = (Z.s_m1 == 1) & (Z["收"] >= .0945)                # 停損後收盤還鎖漲停的：假設停損沒補到、補在漲停價
    go("攻｜停損後鎖漲停的改補在漲停價", Z, w2.where(~lim, -(1.1 / (1 + Z.e_m1) - 1) - COST))
    out["fight"]["停損後收盤鎖漲停比例"] = float(lim[z2.index].mean() * 100)
    for m_, l_ in (("m2", "09:02"), ("m3", "09:03"), ("m5", "09:05")):
        go(f"晚進場｜隔夜 {l_}", h, h[m_] - COST)
        go(f"晚進場｜熱門股 {l_}", Y, Y[m_] - COST)
        rec(f"晚進場｜並排三個（隔夜 {l_}）", (day(h.d, h[m_] - COST)[0] + R["人氣"] + R["當沖"]) / 3, pd.concat([cat(("人氣", "當沖")), pd.DataFrame({"d": h.d, "r": h[m_] - COST}).dropna()]))
    e = p2.cumsum()
    dd = e - np.maximum.accumulate(np.r_[0, e])[1:]
    f = (dd < 0).to_numpy()
    best = run = 0
    for a in f:
        run = run + 1 if a else 0
        best = max(best, run)
    out["ddlen"], out["yearly"] = best, {k: {y_: round(float(x * 100), 1) for y_, x in R[k].groupby(R[k].index.str[:4]).sum().items()} for k in ("隔夜", "人氣", "當沖", "並排｜三個", "熱門股", "合成版")}
    # 和其他當沖空策略
    tr = pd.read_csv(K.TRADES, encoding="utf-8-sig", dtype={"代號": str})
    oth = {}
    for k in ("漲停隔日黑K", "85g", "股性黑K", "族群弱勢", "早盤力竭"):
        g = tr[tr["策略"] == k].copy()
        g["r"] = g["新版淨損益%" if k in K.NEW else "現行淨損益%"] / 100
        if k == "股性黑K" and K.BK3.exists():
            z_ = pd.read_csv(K.BK3, encoding="utf-8-sig", dtype={"代號": str})
            g = z_[z_["新名次"] <= 10].rename(columns={"交易日": "日期"}).assign(r=lambda a: a["淨報酬"])
        g = g[g.r.notna()]
        oth[k] = day(g["日期"], g.r)[0]
        ks, zs = set(g["日期"] + g["代號"]), z2.d + z2.c
        out.setdefault("other", {})[k] = {"合成版有幾成也在它名單": round(float(zs.isin(ks).mean() * 100), 1), "損益相關": round(float(oth[k]["2022":].corr(R["合成版"]["2022":])), 2), "熱門股也在": round(float((Y.d + Y.c)[Y.d >= "2022"].isin(ks).mean() * 100), 1)}
    five = list(oth.values())
    for lab, l in (("五個（不含這三個）", []), ("五個＋隔夜", ["隔夜"]), ("五個＋現行三個", list(N3)), ("五個＋合成版", ["合成版"]), ("五個＋隔夜＋熱門股", ["隔夜", "熱門股"])):
        p = sum(five + [R[a] for a in l]) / (5 + len(l))
        R["組｜" + lab] = p
        out["res"]["組｜" + lab] = {n_: {a: round(float(b), 3) for a, b in K.met(p[lo:hi].to_numpy()).items()} for n_, (lo, hi) in PER.items()}
        print("組", lab, {n_: list(x.values()) for n_, x in out["res"]["組｜" + lab].items()})
    out["pnl"] = {"days": list(days), **{k: [round(float(a), 6) for a in R[k]] for k in ("合成版", "隔夜", "並排｜三個")}}
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / "result.json").write_text(json.dumps(out, ensure_ascii=False))
    nm = json.loads((ROOT / "data/strategy/shares.json").read_text()).get("names", {})
    nm = nm or dict(tr.drop_duplicates("代號")[["代號", "名稱"]].to_numpy())
    pd.DataFrame({"日期": Z.d, "代號": Z.c, "名稱": Z.c.map(nm), "怎麼選到": Z["入口"], "昨天成交(億)": Z["億"].round(1), "昨天當沖比%": (Z["當沖比"] * 100).round(1), "昨天漲跌%": (Z["漲"] * 100).round(2), "今天開高%": (Z["開高"] * 100).round(2),
                  "09:01 進場(比昨收%)": (Z.e_m1 * 100).round(2), "出場": np.where(Z.s_m1 == 1, "停損", "收盤"), "淨損益%": (v * 100).round(2)}).sort_values(["日期", "代號"]).to_csv(OUTD / "trades.csv", index=False, encoding="utf-8-sig")



def fig():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"], plt.rcParams["axes.unicode_minus"] = ["WenQuanYi Zen Hei"], False
    r = json.loads((OUTD / "result.json").read_text())
    days = np.array(r["pnl"]["days"])
    L = (("合成版", "合成一個（習慣開高走低，或昨天人擠人的熱門股）", "#257de0"), ("隔夜", "只留隔夜強日內弱", "#f47230"), ("並排｜三個", "現行三個各拿三分之一資金", "#00b894"))
    q = K.load()
    tw = q.tw.astype(float)[np.isin(q.days, days)]
    x, ys = np.arange(len(days)), sorted({d[:4] for d in days})
    tk = [int(np.argmax(np.char.startswith(days, y))) for y in ys]
    f, ax = plt.subplots(3, 1, figsize=(11, 12), gridspec_kw={"height_ratios": [3, 2, 2]})
    for k, l, c in L:
        e = np.cumsum(r["pnl"][k]) * 100
        ax[0].plot(x, e, c=c, lw=2, label=l)
        ax[1].plot(x, e - np.maximum.accumulate(np.r_[0, e])[1:], c=c, lw=1.5, label=l)
    ax[0].plot(x, (tw / tw[0] - 1) * 100, c="#888", lw=1.5, label="加權指數（不含息）")
    ax[0].set_title("累積損益（% 本金，不複利，已扣成本＋滑價 0.33%）", loc="left")
    ax[1].set_title("回撤（% 本金）", loc="left")
    for a in ax[:2]:
        a.axvline(int(np.argmax(days >= "2024")), c="#aaa", ls="--", lw=1)
        a.set_xticks(tk, ys)
    for n, (k, l, c) in enumerate(L):
        b = ax[2].bar(np.arange(len(ys)) + (n - 1) * .27, [np.array(r["pnl"][k])[np.char.startswith(days, y)].sum() * 100 for y in ys], .25, color=c, label=l)
        ax[2].bar_label(b, fmt="%.0f", fontsize=8, padding=2)
    ax[2].set_xticks(range(len(ys)), [y + ("（6 月起）" if y == "2020" else "") for y in ys])
    ax[2].set_title("逐年損益（% 本金）", loc="left")
    for a in ax:
        a.grid(axis="y", color="#e5e5e5", lw=.8)
        a.set_axisbelow(True)
        a.spines[["top", "right"]].set_visible(False)
        a.legend(frameon=False, fontsize=9)
    f.tight_layout()
    f.savefig(ROOT / "docs/research/img/trio789.png", dpi=130)


def report():
    r = json.loads((OUTD / "result.json").read_text())
    R, C, N, F, O = r["res"], r["cell"], "2022 起", r["fight"], r["other"]
    sh = lambda k, p=N: f"{R[k][p]['夏普']:.2f}"  # noqa: E731
    av = lambda k, p=N: f"{R[k][p]['每筆']:+.2f}%"  # noqa: E731
    an = lambda k, p=N: f"{R[k][p]['年化']:.1f}%"  # noqa: E731
    dd = lambda k, p=N: f"{R[k][p]['DD']:.1f}%"  # noqa: E731
    wi = lambda k, p=N: f"{R[k][p]['勝率']:.1f}%"  # noqa: E731
    nn = lambda k, p=N: f"{int(R[k][p]['筆']):,}"  # noqa: E731
    ce = lambda k, p=N: f"{C[k][p][0]:+.2f}%（{C[k][p][2]:,} 筆）"  # noqa: E731
    c3 = lambda k: "／".join(f"{C[k][p][0]:+.2f}%" for p in ("2020-06～2021", "2022～2023", "2024 起"))  # noqa: E731
    tb = lambda h, rows: "\n".join(["| " + " | ".join(h) + " |", "|" + " --- |" * len(h)] + ["| " + " | ".join(map(str, x)) + " |" for x in rows])  # noqa: E731
    A, B, P3, M = "合成版", "隔夜", "並排｜三個", "熱門股"
    P = ("2020-06～2021", "2022～2023", "2024 起")
    row = lambda lab, k: [lab, *(sh(k, p) for p in P), f"**{sh(k)}**", an(k), av(k), wi(k), dd(k), nn(k)]  # noqa: E731
    ov, co, t, u = r["overlap"], r["corr"], r["t"], r["use"]
    tr = pd.read_csv(OUTD / "trades.csv", encoding="utf-8-sig", dtype={"代號": str})
    y = tr[tr["日期"] >= "2022"]
    case = lambda e: [[a["日期"], f"{a['代號']} {a['名稱']}", a["怎麼選到"], f"{a['昨天成交(億)']} 億／{'不知道' if np.isnan(a['昨天當沖比%']) else format(a['昨天當沖比%'], '.0f') + '%'}", f"{a['09:01 進場(比昨收%)']:+.2f}%", a["出場"], f"{a['淨損益%']:+.2f}%"] for a in e.to_dict("records")]  # noqa: E731
    last = tr[tr["日期"] == tr["日期"].max()]
    opt = lambda k: f"夏普 {sh('優｜' + k)}、每筆 {av('優｜' + k)}、回撤 {dd('優｜' + k)}；2024 起夏普 {sh('優｜' + k, '2024 起')}"  # noqa: E731
    g = lambda v, d, k="合成版": sh(f"格｜{k} {v} 億 {d}%")  # noqa: E731
    pf = r["profile"]
    T_ = f"""# 隔夜強日內弱、人氣王收紅、當沖比暴增：合成一個，還是留一個？（2026-12-30）

## 1. 結論

- **可以合成一個，但不能用平均分數合。** 做法是：符合「習慣開高走低」或「昨天人擠人的熱門股」其中一種就進名單，09:01 一起放空。2022 年起夏普 {sh(A)}，現行三個各做各的 {sh(P3)}，只留隔夜強日內弱 {sh(B)}。
- **三個裡面其實是兩種錢。** 隔夜強日內弱賺「慢習慣」；人氣王收紅和當沖比暴增賺的是同一種「昨天散戶擠爆」，後兩個應該先併成一個。
- **併好的「昨天人擠人的熱門股」比原來兩個都好**：夏普 {sh(M)}、每筆 {av(M)}；人氣王收紅 {sh('人氣')}、當沖比暴增 {sh('當沖')}。
- **如果只想留一個現行策略：留隔夜強日內弱。** 單獨做人氣王或當沖比暴增都輸它。
- **但 2024 年起，夏普沒有贏過並排**：合成版 {sh(A, '2024 起')}，並排三個 {sh(P3, '2024 起')}，一樣。好處是三個變一個、不用等力竭、同一筆錢賺得比較多；代價是最大回撤 {dd(A)}，並排只有 {dd(P3)}。
- 判定：**小量試行（候選，未上線）**。熱門股的兩個門檻是看過 2020 年後資料才定的。線上規則、推播、模擬單都沒有動。

## 2. 關鍵數值（2022-01～2026-12-18，已扣成本 0.23%＋滑價 0.10%）

{tb(["", "合成一個（建議）", "只留隔夜強日內弱", "現行三個並排"], [
    ["夏普", sh(A), sh(B), sh(P3)], ["平均損益率（每筆）", av(A), av(B), av(P3)], ["勝率", wi(A), wi(B), wi(P3)], ["最大回撤", dd(A), dd(B), dd(P3)],
    ["年化（% 本金，不複利）", an(A), an(B), an(P3)], ["總筆數", nn(A), nn(B), nn(P3)],
    ["滑價改成 0.20%（09:01 實測水準）後的夏普", sh(A + "｜再扣 0.1%"), sh(B + "｜再扣 0.1%"), sh(P3 + "｜再扣 0.1%")],
    ["滑價改成 0.30% 後的夏普", sh(A + "｜再扣 0.2%"), sh(B + "｜再扣 0.2%"), sh(P3 + "｜再扣 0.2%")],
    ["預計使用資金", f"每檔 1/10 本金，超過 10 檔就均分；平均用到 {u['平均資金使用']:.0%}", f"同左；平均用到 {r['use7']['平均資金使用']:.0%}", "每個策略三分之一本金，每檔再分 1/10"],
    ["預計持倉", "當天", "當天", "當天"], ["停損", "昨收 +7.5%", "昨收 +7.5%", "昨收 +7.5%"]])}

- 合成版最長回撤 {r['ddlen']} 個交易日。{u['有做的天數比例']:.0%} 的交易日有做，有做的日子中位 {u['有做的日子中位檔數']:.0f} 檔、最多 {u['最多']} 檔；停損比例 {F['停損比例']:.1f}%。
- 合成版和只留隔夜強日內弱比，調成同樣風險後差距的 t 是 {t['合成版－隔夜']['同風險 2022 起']}（2 以上才算明顯）；2024 年起 {t['合成版－隔夜']['同風險 2024 起']}，還不夠明顯。和並排三個比，t 是 {t['合成版－並排｜三個']['同風險 2022 起']}、2024 年起 {abs(t['合成版－並排｜三個']['同風險 2024 起'])}。

![累積損益、回撤、逐年](img/trio789.png)

（虛線右邊是 2024 年起，進場分數沒看過的期間。）

逐年損益（% 本金）：

{tb(["", *r['yearly'][A]], [[l, *(f"{v:+.1f}%" for v in r['yearly'][k].values())] for l, k in (("合成一個", A), ("只留隔夜強日內弱", B), ("昨天人擠人的熱門股", M), ("人氣王收紅", "人氣"), ("當沖比暴增", "當沖"), ("現行三個並排", P3))])}

## 3. 本質：三個各賺誰的錢

{tb(["", "隔夜強日內弱", "人氣王收紅", "當沖比暴增"], [
    ["誰虧給你（推測）", "天天固定在開盤前搶買的人", "看到昨天大漲上第一頁才追的散戶", "昨天突然擠進來的短線客"],
    ["賭什麼", "個股的慢習慣會延續", "注意力只有一天", "短線客早上拉完就跑"],
    *[[l, *(fm(r["med"][k][c]) for k in ("隔夜", "人氣", "當沖"))] for l, c, fm in (("昨天成交金額（中位）", "億", lambda v: f"{v:.1f} 億"), ("昨天當沖比（中位）", "當沖比", lambda v: f"{v:.0%}"), ("昨天漲幅（中位）", "漲", lambda v: f"{v:+.1%}"))]])}

- **隔夜強日內弱選到的不是熱門股**：成交金額中位只有 {r['med']['隔夜']['億']:.1f} 億，人氣王是 {r['med']['人氣']['億']:.0f} 億（有數據支持）。所以它靠的主要是「習慣」；散戶多會加分（見第 6 節第二輪），但不是必要條件。
- **人氣王和當沖比暴增選到的長得很像**：都是大成交、高當沖比；當沖比暴增只有成交大的才賺，見第 4 節（有數據支持）。

**合成版的本質、要點、風險**（照你的格式）

- **策略本質**：賺散戶早盤追價、白天沒人接的回落。
- **策略要點**：過去傾向開高走低的股票，或昨天散戶擠爆的熱門股（成交大＋當沖比高）；今天有開高；大盤前一天偏弱。
- **風險**：習慣改變；熱門股續強、鎖漲停（{F['停損後收盤鎖漲停比例']:.1f}% 的單）；熱門股集中，同一天一起被軋（例：2026-12-17）；晚進場一分鐘就少賺一截。

名單重疊和損益相關（2022 年起）：

{tb(["兩個策略", "同一天選到同一檔", "占比較短那份名單", "每日損益相關"], [[f"{a}、{b}", ov[k][0], f"{ov[k][0] / min(ov[k][1:]):.0%}", co[k]] for a, b, k in (("隔夜強日內弱", "人氣王收紅", "隔夜&人氣"), ("隔夜強日內弱", "當沖比暴增", "隔夜&當沖"), ("人氣王收紅", "當沖比暴增", "人氣&當沖"), ("隔夜強日內弱", "昨天人擠人的熱門股", "隔夜&熱門股"), ("人氣王收紅", "昨天人擠人的熱門股", "人氣&熱門股"))])}

看起來像，實際上名單幾乎不重疊，損益也只有小幅同向。所以只留一個會少賺。

## 4. 進場因子與看它的原因（合成版）

共同條件：

- **昨天收紅K、沒收漲停** → 有人追才有得吐；漲停股隔天常續強。【沒拆測】沿用三個策略原本的條件。
- **今天開高 0～5%** → 有溢價才有得吐。【沒差】0～1% 夏普 {sh('優｜只做開高 0%～1%')}、1～3% {sh('優｜只做開高 1%～3%')}、3～5% {sh('優｜只做開高 3%～5%')}；三段都賺。
- **進場分數不在最差三成**（前一天大盤越弱、今天開越高，分數越高）→ 沒有大盤撐腰的開高才會吐。【有幫助】不看分數夏普 {sh('優｜進場分數砍最差 0%')} → {sh(A)}；熱門股沒過分數的每筆只有 {ce('熱門股｜沒過進場分數')}。
- **09:01 就空** → 開盤第一分鐘的追價最貴。【有幫助】晚到 09:02 夏普剩 {sh('優｜進場 09:02')}。

再加上，兩個入口符合一個就好：

- **入口一：近 60 天「晚上漲、白天跌」比其他股票明顯** → 開盤前搶買、開盤後沒人接，是習慣。【有幫助】只靠這條的每筆 {av('合成版裡｜習慣')}。
- **入口二：昨天成交 ≥ 20 億，而且當沖比 ≥ 60%** → 大家都看得到，而且大多是不留倉的短線客。【有幫助，但門檻是看過結果才定的】只靠這條的每筆 {av('合成版裡｜熱門股')}。兩個條件缺一不可：

{tb(["昨天的狀況（都是收紅、開高 0～5%，09:01 空）", "2020-06～2021", "2022～2023", "2024 起"], [[k, *(f"{C[k][p][0]:+.2f}%" for p in P)] for k in ("成交 ≥ 20 億、當沖比 ≥ 60%", "成交 ≥ 20 億、當沖比 40～60%", "成交 ≥ 20 億、當沖比 < 40%", "成交 < 20 億、當沖比 ≥ 60%", "成交 < 20 億、當沖比 < 60%")])}

（最後一列只有約一半的股票有 1 分 K，只當參考；有沒有過進場分數都算在內。）

拿掉的條件：「昨天漲 ≥ 3%」「成交前 10 名」「週轉率 ≥ 10%」「當沖比比自己平均高 15 個百分點」「等早盤力竭」。拿掉的理由見第 7 節第 3～5 題。

## 5. 所有版本比較（同期間、同資金、同成本）

{tb(["版本", *P, "2022 起夏普", "年化", "每筆", "勝率", "最大回撤", "筆數"], [
    row("**只留一個**：隔夜強日內弱", B), row("只留一個：人氣王收紅", "人氣"), row("只留一個：當沖比暴增", "當沖"),
    row("**並排**：三個", P3), row("並排：隔夜＋人氣王", "並排｜隔夜+人氣"), row("並排：隔夜＋當沖比暴增", "並排｜隔夜+當沖"), row("並排：人氣王＋當沖比暴增", "並排｜人氣+當沖"),
    row("**合成**：三份名單直接合併、共用十格", "十格｜隔夜+人氣+當沖"), row("合成：習慣名單裡只做散戶多的一半", "合成二｜習慣名單裡散戶多的一半"), row("合成：習慣、散戶分數平均，全市場挑 10 檔", "合成三｜習慣、散戶各半"), row("合成：重複選到的放兩倍", "合成四｜重複的放兩倍"),
    row("**重建後**：昨天人擠人的熱門股（併人氣王和當沖比暴增）", M), row("重建後：隔夜＋熱門股並排", "並排｜隔夜＋熱門股"), row("**重建後：合成一個（建議）**", A)])}

- 照事先寫死的標準：合成版在 2022～2023 和 2024 起的夏普都不輸「只留隔夜強日內弱」和「並排」，多扣 0.1% 滑價後也不輸（2024 起 {sh(A + '｜再扣 0.1%', '2024 起')}，並排 {sh(P3 + '｜再扣 0.1%', '2024 起')}），過關；但和並排比，近三年沒有明顯較好。最後一組是看到第一輪結果後才重建的，不是事先登記的版本。
- 事先寫的「多餘」標準是拿掉後夏普降不到 0.1、獲利也沒少 5%：當沖比暴增拿掉後夏普只少 {R[P3][N]['夏普'] - R['並排｜隔夜+人氣'][N]['夏普']:.2f}，共用十格的年化由 {an('十格｜隔夜+人氣+當沖')} 變 {an('十格｜隔夜+人氣')}（少 {(1 - R['十格｜隔夜+人氣'][N]['年化'] / R['十格｜隔夜+人氣+當沖'][N]['年化']) * 100:.1f}%），剛好在邊界；人氣王拿掉後夏普少 {R[P3][N]['夏普'] - R['並排｜隔夜+當沖'][N]['夏普']:.2f}，差不多。

**和 12-29 的結論一樣嗎？一樣，而且補上了原因。** 12-29 把 9 個核心平均成一個分數，樣本外失敗。這次把「習慣」和「散戶多」平均成一個分數，夏普 {sh('合成三｜習慣、散戶各半')}，還是輸只看習慣的 {sh('合成三｜只看習慣')}。平均會選到兩邊都普通的股票；「符合一種就進名單」才保留各自最強的那一群。

## 6. 破壞與重建三輪

**第一輪**
- 概念：三個都是散戶早上追、白天沒人接，留一個就好。
- 攻破：名單重疊只有 {ov['隔夜&人氣'][0] / ov['隔夜&人氣'][2]:.0%}～{ov['人氣&當沖'][0] / ov['人氣&當沖'][1]:.0%}，每日損益相關 {co['隔夜&人氣']}～{co['隔夜&當沖']}。同一種人虧錢，但發生在不同股票、不同日子。
- 重建：不是誰取代誰，要合起來。

**第二輪**
- 概念：照「散戶多＋習慣開高走低」兩個條件一起要求，會更準。
- 攻破：隔夜強日內弱名單裡，散戶多的一半每筆 {av('合成二｜習慣名單裡散戶多的一半')}、散戶少的一半 {av('合成二對照｜散戶少的一半')}，確實較好；但筆數少一半，夏普 {sh(B)} → {sh('合成二｜習慣名單裡散戶多的一半')}。平均分數也輸。
- 重建：兩個條件不要「同時」，改成「任一」。

**第三輪**
- 概念：人氣王、當沖比暴增照原條件放進去就好。
- 攻破：當沖比暴增只有成交 ≥ 20 億的有賺（{ce('當沖比暴增（等力竭）｜成交 ≥ 20 億')}），小的 {ce('當沖比暴增（等力竭）｜成交 < 20 億')}。人氣王和當沖比暴增同時選到的每筆 {ce('人氣王（09:05）｜也在當沖比暴增')}，兩個合在一起才是重點。
- 重建：核心是「大家都看得到，而且大多是短線客」。用成交 ≥ 20 億、當沖比 ≥ 60% 兩條取代原本兩個策略的七條。

**核心**：散戶早盤追價後白天沒人接。會發生在兩種股票：天生習慣這樣的，和昨天剛被擠爆的。

## 7. 只針對這個策略的十題攻防

1. **質疑：為什麼不要求兩個條件同時符合？** 實測：兩個都有的 2022 年起只有 {nn('合成版裡｜兩個都有')} 筆，每筆 {av('合成版裡｜兩個都有')}、夏普 {sh('合成版裡｜兩個都有')}。結論：品質好但太少，一年約 {R['合成版裡｜兩個都有'][N]['筆'] / 4.96:.0f} 筆，不能只靠它。
2. **質疑：用分數平均不是更細嗎？** 實測：{sh('合成三｜習慣、散戶各半')}，輸合成版 {sh(A)}。結論：不用平均。
3. **質疑：人氣王的「漲 ≥ 3%、前 10 名、週轉率 ≥ 10%」丟掉可惜嗎？** 實測：熱門股裡昨天漲 ≥ 3% 每筆 {ce('熱門股｜昨天漲 ≥ 3%')}、漲 0～3% {ce('熱門股｜昨天漲 0～3%')}，都賺。但被丟掉的人氣王有 {C['人氣王（09:01）｜不在熱門股'][N][2]} 筆，每筆 {C['人氣王（09:01）｜不在熱門股'][N][0]:+.2f}%，**也很好**。結論：這是合成版的代價，2022 年起少做 {C['人氣王（09:01）｜不在熱門股'][N][2]} 筆。
4. **質疑：當沖比「暴增」真的不重要？** 實測：熱門股裡有暴增 {c3('熱門股｜當沖比也暴增')}，沒暴增 {c3('熱門股｜當沖比沒暴增')}（三段期間）。結論：前兩段看不出差別，2024 年起暴增較好；證據不一致，先不加。
5. **質疑：不等力竭不會被軋嗎？** 實測：熱門股等力竭夏普 {sh('熱門股｜等力竭')}、回撤 {dd('熱門股｜等力竭')}；09:01 直接空 {sh(M)}、{dd(M)}。結論：等力竭會漏掉一路跌的，09:01 較好。原本當沖比暴增要等，是因為名單混了很多小成交的股票（推測）。
6. **質疑：20 億、60% 是挑出來的？** 實測：成交 10／20／30／50 億配當沖比 50／60／70%，12 組合成版夏普 {min(R[k][N]['夏普'] for k in R if k.startswith('格｜合成版')):.2f}～{max(R[k][N]['夏普'] for k in R if k.startswith('格｜合成版')):.2f}。再用定門檻時沒看的 2017～2020-05（只有開盤價）檢查：{r['pre']['筆']} 筆、每筆 {r['pre']['每筆']:+.2f}%、勝率 {r['pre']['勝率']:.0f}%、t {r['pre']['日 t']:.1f}。結論：不是剛好挑到一個點。但「當沖比高」這個方向，以前別的研究用過 2014 年後的資料，不能算完全沒看過。
7. **質疑：只是熱門股隔天都會跌？** 實測：一樣成交 ≥ 20 億，當沖比 < 40% 的每筆 {ce('成交 ≥ 20 億、當沖比 < 40%')}。結論：不是，關鍵是短線客比例。
8. **質疑：這不就是已取消的「高當沖比反轉」？** 實測：當沖比 ≥ 60% 但成交不到 20 億的每筆只有 {ce('成交 < 20 億、當沖比 ≥ 60%')}。舊策略成交 1 億就做，而且要收黑K；這次要大成交、收紅K。結論：家族一樣，賺錢的部分不一樣。
9. **質疑：和股性黑K、85g、早盤力竭重複？** 實測：合成版名單有 {O['股性黑K']['合成版有幾成也在它名單']}% 也在股性黑K，損益相關 {O['股性黑K']['損益相關']}；85g {O['85g']['合成版有幾成也在它名單']}%／{O['85g']['損益相關']}；早盤力竭 {O['早盤力竭']['合成版有幾成也在它名單']}%／{O['早盤力竭']['損益相關']}。和另外五個當沖空策略各拿一份錢：配現行三個夏普 {sh('組｜五個＋現行三個')}，配合成版 {sh('組｜五個＋合成版')}。結論：和股性黑K 有一部分是同一種錢，同一天會一起賠。
10. **質疑：習慣會不會失效？** 實測：隔夜強日內弱 2025 年只賺 {r['yearly'][B]['2025']:+.1f}%、2026 年 {r['yearly'][B]['2026']:+.1f}%；熱門股 {r['yearly'][M]['2025']:+.1f}%、{r['yearly'][M]['2026']:+.1f}%。結論：習慣這條近兩年明顯變弱，熱門股撐得較好，這也是要合成的理由。

## 8. 十輪交易實務攻防

{tb(["輪", "質疑", "實測", "怎麼辦"], [
    [1, "滑價", f"原本只算 0.10%。626 個股票日實測 09:01 平均 0.20%；照這個算夏普 {sh(A + '｜再扣 0.1%')}、每筆 {av(A + '｜再扣 0.1%')}；0.30% 剩 {sh(A + '｜再扣 0.2%')}", "實際滑價平均超過 0.3% 就停"],
    [2, "流動性、容量", f"前一天成交金額：最小 5% 的股票只有 {F['前一天成交億 5%/25%/中位'][0]} 億，中位 {F['前一天成交億 5%/25%/中位'][1 + 1]} 億；熱門股每檔都 ≥ 20 億。09:01 買賣價差中位：熱門股 0.28%、習慣 0.38%（抽樣 93、86 筆）", "單檔不超過前一天成交 1%"],
    [3, "漲跌停", f"{F['停損後收盤鎖漲停比例']:.1f}% 的單停損後收盤還鎖漲停。假設這些全部補在漲停價，夏普 {sh('攻｜停損後鎖漲停的改補在漲停價')}、回撤 {dd('攻｜停損後鎖漲停的改補在漲停價')}。完全補不到、拖到隔天的損失：不知道", "碰到停損馬上補，不等"],
    [4, "資料延遲", f"晚到 09:02 夏普 {sh('優｜進場 09:02')}、09:03 {sh('優｜進場 09:03')}、09:05 {sh('優｜進場 09:05')}。隔夜強日內弱單獨做晚到 09:05 剩 {sh('晚進場｜隔夜 09:05')}、熱門股 {sh('晚進場｜熱門股 09:05')}", "超過 09:03 不追"],
    [5, "成本", "手續費＋當沖稅 0.23%。當沖稅減半到 2027-12-31，到期沒延長要重算", "到期前重測"],
    [6, "跳空停損", f"停損改補在那一分鐘最高價，夏普 {sh('優｜停損補最高價')}；最差一筆 {y['淨損益%'].min():.2f}%", "單檔風險用 10% 估"],
    [7, "集中度", f"{F['股票數']} 檔股票做過，賺最多的 10 檔占總獲利 {F['賺最多十檔占總獲利']:.0f}%；拿掉最賺的 10 天夏普 {F['拿掉最賺十天']}", "可以"],
    [8, "存活者偏差、還原價", "股池以現在還掛牌的為主，下市股缺多少不知道；除權息用還原價，除息前後不能先賣的日子已排除", "放空少算下市股，方向偏保守（推測）"],
    [9, "市場狀態", f"前一天加權收跌每筆 {C['合成版｜前一天加權收跌'][N][0]:+.2f}%，收漲 {C['合成版｜前一天加權收漲'][N][0]:+.2f}%。最慘一天 {list(F['最慘五天'])[0]}：本金 {list(F['最慘五天'].values())[0]}%", "已放進進場分數"],
    [10, "執行紀律", f"隨機漏做兩成，夏普多半落在 {F['隨機漏做兩成夏普 5%～95%'][0]}～{F['隨機漏做兩成夏普 5%～95%'][2]}。券源有沒有借到：不知道", "名單要全做，不挑"]])}

**操作 SOP**

1. 前一晚（當沖比約 20:30～22:00 公布後）：算入口一、入口二名單，排除漲停、隔天不能先賣的。
2. 09:00:45：看開盤價，只留開高 0～5%，而且進場分數不在最差三成的。
3. 09:01 放空，每檔 1/10 本金，超過 10 檔就均分；超過 09:03 不追；進場前碰過昨收 +7.5% 不做。
4. 停損：昨收 +7.5%，碰到就補。
5. 收盤前全部回補，不留倉。

## 9. 十個優化點（全部實測；對照：合成版夏普 {sh(A)}、每筆 {av(A)}、回撤 {dd(A)}、2024 起 {sh(A, '2024 起')}）

1. 進場時間：09:00 {sh('優｜進場 09:00 開盤')}、09:02 {sh('優｜進場 09:02')}、09:05 {sh('優｜進場 09:05')}、09:10 {sh('優｜進場 09:10')}、09:20 {sh('優｜進場 09:20')} → 09:01 最好，但比前後一分鐘高很多，實際要用 2.2～2.3 估。
2. 等力竭才空：{opt('進場 等力竭（09:45 前）')} → 不要。
3. 停損改進場價 +3%：{opt('停損進場價+3%')} → 回撤較小、每筆較少，可以考慮，不急。
4. 停損改昨收 +9%：{opt('停損昨收+9%')} → 沒差，也超出你規定的 7.5%。
5. 提早出場：13:20 {sh('優｜13:20 出場')}、11:30 {sh('優｜11:30 出場')}、10:30 {sh('優｜10:30 出場')} → 抱到收盤前；13:20 補一樣好。
6. 進場分數砍更多：砍一半 {opt('進場分數砍最差 50%')} → 有小幅幫助，先留三成。
7. 門檻：熱門股 30 億、當沖比 50% 時合成版 {g(30, 50)}，現在 {g(20, 60)} → 差不多，不調。
8. 前一天加權收跌才做：{opt('前一天加權收跌才做')} → 每筆較高，但少做一半；分數已含大盤，不重複加。
9. 一天最多 8 檔、分數高的先：{opt('一天最多 8 檔（進場分數高的先）')} → 資金不夠時可用。
10. 放大縮小：兩個入口都有的放兩倍 {sh('優｜兩個入口都有的放兩倍')}、波動大的少放 {sh('優｜波動大的少放')}、排除昨天漲 ≥ 7% {sh('優｜排除昨天漲 ≥ 7%')} → 都沒差，維持每檔一樣多。

## 10. 回測框架與資料檢核

- 期間 2020-06～2026-12-18；進場分數只用 2023 年以前的資料訓練，所以 2024 年起比較乾淨。比較方法先寫死再跑：[事前登記](trio789/prereg.md)。**不乾淨的地方**：三個策略以前都看過 2020 年後的成績，熱門股的門檻也是。
- 成交假設：09:01 那一分鐘 1 分 K 的開盤價放空，收盤價補；停損碰到昨收 +7.5% 用停損價，跳過就用那一分鐘開盤價。
- 資料：日線、當沖比（證交所、櫃買、Yahoo 還原價）；1 分 K（永豐，既有檔案，這次沒有抓新資料）。熱門股名單 1 分 K 涵蓋 {r['cov']['熱門股']:.1%}；隔夜強日內弱名單約 92%。
- 核對：三個現行策略的逐筆和先前報告 8,123、659、1,229 筆全部對得上，最大差 0.005 個百分點（四捨五入）。
- 進場分數裡的類股條件，有些熱門股沒有算過，當成中間值；和原分數相關 {r['chk']['相關']:.2f}，過不過關 {r['chk']['過不過關一致']:.0%} 一致。
- 「習慣、散戶平均」那幾版 1 分 K 只涵蓋約 {min(r['cov']['習慣、散戶各半'], r['cov']['只看習慣']):.0%}～{r['cov']['只看散戶']:.0%}；改用開盤價全樣本，結論一樣（{sh('合成三｜習慣、散戶各半｜開盤價全樣本')} 輸 {sh('合成三｜只看習慣｜開盤價全樣本')}）。
- 券源能不能借到、停損鎖死後隔天的損失、下市股缺多少：不知道。

## 11. 歷史案例與持股明細

{tb(["日期", "股票", "怎麼選到", "昨天成交／當沖比", "09:01 進場（比昨收）", "出場", "淨損益"], case(y[y["怎麼選到"] == "兩個都有"].nlargest(2, "淨損益%")) + case(y[y["怎麼選到"] == "熱門股"].nlargest(1, "淨損益%")) + case(y.nsmallest(3, "淨損益%")))}

2026-12-17 是典型會賠的日子：熱門股 10 檔平均 {tr[(tr['日期'] == '2026-12-17') & (tr['怎麼選到'] == '熱門股')]['淨損益%'].mean():.2f}%，{int(((tr["日期"] == "2026-12-17") & (tr["怎麼選到"] == "熱門股") & (tr["出場"] == "停損")).sum())} 檔停損。最近一天 {tr['日期'].max()}：

{tb(["日期", "股票", "怎麼選到", "昨天成交／當沖比", "09:01 進場（比昨收）", "出場", "淨損益"], case(last))}

- 全部 {len(tr):,} 筆：`data/research/trio789/trades.csv`。當沖，目前沒有持股。

## 12. 接下來

- 使用者 2026-12-30 選「先並排記錄 60 個交易日」：2026-12-31～2027-04-08，只記錄；規格、判斷標準見 [trio789_live.md](trio789_live.md)。
- 之後若要換：把隔夜強日內弱的名單加上「昨天人擠人的熱門股」，停掉人氣王收紅和當沖比暴增的推播。
"""
    (ROOT / "docs/research/trio789.md").write_text(T_, encoding="utf-8")


if __name__ == "__main__":
    globals()[sys.argv[1]]()
