#!/usr/bin/env python3
"""股性黑K 重做，本機段 4：分點籌碼（現行前 10 檔訊號，T 日買超／賣超前 15 名分點）→ 隔天 09:05 空單報酬。研究用
  → data/research/blackk3/chips.json"""
from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
import pandas as pd

from research_blackk3_model import CST, IS_END, OUTD, ROOT, cur, days, jz, score, sh

STAR = {"富邦-新店": "富邦新店", "永豐金-內湖": "永豐內湖", "康和": "康和總公司", "元大-松江": "元大松江", "凱基-信義": "凱基信義", "凱基-松山": "凱基松山", "凱基-三多": "凱基三多",
        "兆豐-中壢": "兆豐中壢", "兆豐-大安": "兆豐大安", "台新-五權西": "台新五權西", "台新-西松": "台新西松"}


def ictest(u, f, y="S"):
    a = u[["d", f, y]].dropna()
    g = a.groupby("d")
    a = a.assign(x=g[f].rank(), z=g[y].rank())
    out = []
    for lo, hi in (("2021", IS_END), (IS_END, "2099")):
        w = a[(a.d > lo) & (a.d <= hi)]
        c = pd.Series({d: np.corrcoef(q.x, q.z)[0, 1] for d, q in w.groupby("d") if len(q) >= 6 and q.x.nunique() > 1 and q.z.nunique() > 1}).dropna()
        out.append([round(float(c.mean()), 3), round(float(c.mean() / c.std() * len(c) ** .5), 1), len(c)] if len(c) > 5 else None)
    return out


def line(v):
    r = (v.S - CST) * 100
    day = r.groupby(v.d).mean()
    return {"n": len(v), "每筆": round(float(r.mean()), 3), "t": round(float(day.mean() / day.std() * len(day) ** .5), 1) if len(day) > 5 else None,
            "收黑%": round(float((v.cl < 0).mean() * 100), 1), "勝率": round(float((r > 0).mean() * 100), 1)}


def two(v):
    return {"內": line(v[v.d <= IS_END]), "外": line(v[v.d > IS_END])}


def main():
    x = cur()
    x["kt"] = x.t0 + "|" + x.c
    B = {}
    for p in sorted(OUTD.glob("brokers_*.json.gz")):
        B.update(jz(p))
    u = x[x.kt.isin(set(B))].copy()
    print("分點資料", len(B), "查無", sum("none" in v for v in B.values()), "接上訊號", len(u))
    u = u[[("none" not in B[k]) for k in u.kt]].copy()
    bs, ss = [B[k]["b"] for k in u.kt], [B[k]["s"] for k in u.kt]
    u["買方集中"] = [sum(q[3] for q in b) for b in bs]
    u["賣方集中"] = [sum(q[3] for q in s) for s in ss]
    u["集中差"] = u["買方集中"] - u["賣方集中"]
    u["第一大買方占比"] = [b[0][3] if b else np.nan for b in bs]
    u["前三買方占比"] = [sum(q[3] for q in b[:3]) for b in bs]
    u["買方當沖比"] = [np.sum([min(q[1], q[2]) for q in b]) / max(np.sum([q[1] for q in b]), 1) for b in bs]
    u["高手買占比"] = [sum(q[3] for q in b if q[0] in STAR) for b in bs]
    u["高手賣占比"] = [sum(q[3] for q in s if q[0] in STAR) for s in ss]
    u["高手淨占比"] = u["高手買占比"] - u["高手賣占比"]
    # 不用後見之明的高手：每個分點「過去買超前 15 名之後，隔天開→收」的平均（只用 T 日以前已收盤的），收縮 n/(n+30)
    H, sc = defaultdict(list), {}
    u = u.assign(i=range(len(u))).sort_values("d")
    for d, g in u.groupby("d"):
        for i in g.i:
            v = [np.sum(H[q[0]][-200:]) / (len(H[q[0]][-200:]) + 30) for q in bs[i] if len(H[q[0]]) >= 20]
            sc[i] = float(np.mean(v)) if len(v) >= 5 else np.nan
        m = g.oc.mean()
        for i, oc in zip(g.i, g.oc):
            for q in bs[i]:
                H[q[0]].append(oc - m)
    u["過去會漲的分點"] = [sc[i] for i in u.i]
    R = {"筆數": len(u), "起迄": [u.d.min(), u.d.max()], "全部": two(u.dropna(subset=["S"]))}
    v = u.dropna(subset=["S"])
    print("全部", R["全部"])
    for f in ("買方集中", "賣方集中", "集中差", "第一大買方占比", "前三買方占比", "買方當沖比", "高手買占比", "高手賣占比", "高手淨占比", "過去會漲的分點"):
        q = np.ceil(v.groupby("d")[f].rank(pct=True) * 3).clip(1, 3) if "高手" not in f else None
        R[f] = {"排名相關": ictest(v, f)}
        if q is not None:
            R[f]["三組"] = {n: two(v[q == i]) for i, n in ((1, "低"), (2, "中"), (3, "高"))}
            print(f, R[f]["排名相關"], [(n, z["內"]["每筆"], z["外"]["每筆"], z["外"]["收黑%"]) for n, z in R[f]["三組"].items()])
        else:
            print(f, R[f]["排名相關"])
    # 拿來過濾現行前 10 檔：買超分點過去戰績最好的三分之一不空；和偏黑分數一起看
    z = v.copy()
    z["r"] = z.groupby("d")["過去會漲的分點"].rank(pct=True)
    z["star"] = [any(q[0] in ("台新-西松", "台新-五權西") for q in bs[i]) for i in z.i]
    x["s"], _ = score(x)
    z = z.merge(x[["k", "s"]], on="k")
    dy = [d for d in days() if d >= z.dropna(subset=["r"]).d.min()]

    def pf(w):
        a = ((w.S - CST).groupby(w.d).sum() / 10).reindex(dy).fillna(0)
        w = w[w.d >= dy[0]]
        return {"夏普": round(sh(a), 2), "內": round(sh(a[a.index <= IS_END]), 2), "外": round(sh(a[a.index > IS_END]), 2), "每筆": round(float((w.S - CST).mean() * 100), 3), "n": len(w)}
    R["過濾"] = {"現行前10（有分點資料）": pf(z), "排除戰績最好三分之一": pf(z[~(z.r > 2 / 3)]), "只做戰績最好三分之一": pf(z[z.r > 2 / 3]),
               "台新西松或台新五權西有買": pf(z[z.star]), "其他": pf(z[~z.star])}
    z["sr"] = z.groupby("d").s.rank(pct=True)
    R["過濾"]["分數較低一半不做"] = pf(z[z.sr > .5])
    R["過濾"]["分數較低一半不做＋排除戰績最好三分之一"] = pf(z[(z.sr > .5) & ~(z.r > 2 / 3)])
    for k, w in R["過濾"].items():
        print(k, w)
    R["高手分組"] = {}
    for n, m in (("沒有高手買", v["高手買占比"] == 0), ("有高手買", v["高手買占比"] > 0), ("高手買 ≥2%", v["高手買占比"] >= 2), ("高手買 ≥5%", v["高手買占比"] >= 5), ("有高手賣", v["高手賣占比"] > 0), ("高手賣 ≥2%", v["高手賣占比"] >= 2)):
        R["高手分組"][n] = two(v[m])
        print(n, R["高手分組"][n])
    R["各分點"] = {}
    for s, nm in STAR.items():
        m = np.array([any(q[0] == s for q in bs[i]) for i in v.i])
        R["各分點"][nm] = two(v[m])
        print(nm, R["各分點"][nm])
    # 2026-07-13 起的每天買賣超（只有約 115 天）：全部現行股池都能對
    P = {}
    for p in sorted((ROOT / "data/broker").glob("2026-*.json")):
        z = json.loads(p.read_text(encoding="utf-8"))
        for b, rows in (z.get("branches") or {}).items():
            for r in rows:
                if r[4] is not None and r[5] is not None:
                    P.setdefault(f"{p.stem}|{r[0]}", []).append([b, r[4] - r[5]])
    w = x[(x.t0 >= "2026-07-13") & x.S.notna()].copy()
    w["net"] = [sum(q[1] for q in P.get(k, [])) for k in w.kt]
    w["share"] = w.net / (w["昨量"] / 1000)
    R["近115天"] = {n: line(w[m]) for n, m in (("高手合計買超 ≥1%", w.share >= .01), ("高手合計賣超 ≥1%", w.share <= -.01), ("其他", w.share.abs() < .01))}
    print("近115天", R["近115天"])
    (OUTD / "chips.json").write_text(json.dumps(R, ensure_ascii=False, indent=0), encoding="utf-8")


if __name__ == "__main__":
    main()
