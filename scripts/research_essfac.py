#!/usr/bin/env python3
"""
兩個從「策略本質」推出的因子（事前登記 docs/research/essfac/prereg.md）；只研究、不改線上規則
  dump   在 Actions 跑（要 yahoo_adj）：訊號、之後 21 天的價格路徑、同日隨機對照 → data/research/round7/essfac_{a,b}.npz（暫存，合併前刪掉）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "data" / "research" / "round7"
PATH, BACK, NR = 22, 26, 10


def dump():
    import research_newstrat_lib as N
    import research_volsurge_focus as VF
    G, F = N.G, N.feats()
    f = VF.feats()
    T, S = G["C"].shape
    days = np.array(G["days"])
    rng = np.random.default_rng(1)
    Oa, La = G["O"] * G["K"], G["L"] * G["K"]
    print("days", days[0], days[-1], T, S, flush=True)

    # A 出量做多：放量Z ≥ 1 的全部訊號（2012-06 起）
    sig = VF.signal({"zmin": 1})
    t0 = int(np.searchsorted(days, "2012-06-01"))
    sig[:t0] = False
    sig[T - 1:] = False
    pool = ~G["BAD"] & (F["val20"] >= 5e7) & (G["C"] >= 10)
    ev = [(t, j, 0) for t, j in zip(*np.nonzero(sig))]
    for t in range(t0, T - 1):
        p = np.flatnonzero(pool[t])
        if len(p) >= NR:
            ev += [(t, j, 1) for j in rng.choice(p, NR, replace=False)]
    t, j, rnd = (np.array(x) for x in zip(*ev))
    tt = t[:, None] + np.arange(PATH)
    ok = tt < T
    tc = np.minimum(tt, T - 1)
    get = lambda X: np.where(ok, X[tc, j[:, None]], np.nan)  # noqa: E731
    base = G["A"][t, j][:, None]
    lk = t[:, None] - np.arange(BACK, 0, -1)
    with np.errstate(invalid="ignore"):
        ld_open = G["O"] <= F["ld"] + 1e-9
        ld_close = G["C"] <= F["ld"] + 1e-9
        # 同日股池平均：T 收盤買、T+10 開盤賣（毛報酬）
        pm = np.full(T, np.nan)
        for d in range(t0, T - 10):
            q = np.flatnonzero(pool[d] & (G["C"][d] < F["lu"][d]))
            pm[d] = np.nanmean(Oa[d + 10, q] / G["A"][d, q] - 1)
    np.savez_compressed(
        OUT / "essfac_a.npz", days=days, codes=np.array(G["codes"]), t=t.astype(np.int16), j=j.astype(np.int16), rnd=rnd.astype(np.int8),
        o=(get(Oa) / base).astype(np.float32), a=(get(G["A"]) / base).astype(np.float32), lo=(get(La) / base).astype(np.float32),
        bad=np.where(ok, G["BAD"][tc, j[:, None]], True), ldo=np.where(ok, ld_open[tc, j[:, None]], False), ldc=np.where(ok, ld_close[tc, j[:, None]], False),
        lu=G["C"][t, j] >= F["lu"][t, j] - 1e-9, px=G["C"][t, j].astype(np.float32), v=G["V"][lk, j[:, None]].astype(np.float32), c=G["C"][lk, j[:, None]].astype(np.float32),
        pm=pm, tw=G["TW"], ma60=F["tw_ma60"], val20=F["val20"][t, j].astype(np.float32),
        **{k: f[k][t, j].astype(np.float32) for k in ("zv", "tz", "mz", "cnt", "r5", "r20", "val1")})
    print("A", int((rnd == 0).sum()), int(rnd.sum()), flush=True)

    # B 連跌開低：3 日跌 ≥ 8%、開低 ≥ 2%（2013-06 起）；名次＝當天跌最多的排名（和開低無關）
    A = G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r3 = np.full_like(A, np.nan)
        r3[3:] = A[3:] / A[:-3] - 1
        r3p = N.prev(r3)
        gap = G["O"] / G["REF"] - 1
        cand = N.liquid(True) & (r3p <= -.08)
        r1p, r20p, rng20 = N.prev(F["r1"]), N.prev(F["r20"]), N.prev(N.P.rmean(np.abs(F["r1"]), 20))
        vr = N.prev(G["V"] / F["v20"])
        ldp = N.prev(ld_close.astype(float))
        ldp2 = N.prev(ldp)
        clv = N.prev((G["C"] - G["L"]) / (G["H"] - G["L"]))
        hi60 = N.prev(A / F["hi60"] - 1)
    t0 = int(np.searchsorted(days, "2013-06-03"))
    cand[:t0] = False
    cand[T - 1:] = False
    ev = []
    lp = N.liquid(True) & ~G["BAD"]
    for d in np.flatnonzero(cand.any(axis=1)):
        js = np.flatnonzero(cand[d])
        js = js[np.argsort(r3p[d, js], kind="stable")]
        hit = [(d, k, i, 0) for i, k in enumerate(js) if not G["BAD"][d, k] and gap[d, k] <= -.02]
        ev += hit
        if any(x[2] < 10 for x in hit):
            p = np.flatnonzero(lp[d])
            ev += [(d, k, i, 1) for i, k in enumerate(rng.choice(p, NR, replace=False))]
    t, j, rk, rnd = (np.array(x) for x in zip(*ev))
    K = G["K"]
    n1 = t + 1
    d = {k: X[t, j].astype(np.float32) for k, X in dict(o=G["O"], h=G["H"], l=G["L"], c=G["C"], ref=G["REF"], lim=G["LIM"], r3=r3p, r1p=r1p, r20=r20p, rng20=rng20, vr=vr,
                                                        ldp=ldp, ldp2=ldp2, clv=clv, hi60=hi60, val20=F["val20p"], v20=F["v20p"]).items()}
    v3 = np.stack([G["V"][t - k, j] for k in (1, 2, 3)], 1).sum(1)
    np.savez_compressed(OUT / "essfac_b.npz", days=days, codes=np.array(G["codes"]), t=t.astype(np.int16), j=j.astype(np.int16), rk=rk.astype(np.int16), rnd=rnd.astype(np.int8), **d,
                        v3=v3.astype(np.float32), lu_o=G["O"][t, j] >= F["lu"][t, j] - 1e-9, ld_c=ld_close[t, j], bad1=G["BAD"][n1, j],
                        no=(G["O"][n1, j] * K[n1, j] / K[t, j]).astype(np.float32), nc=(G["C"][n1, j] * K[n1, j] / K[t, j]).astype(np.float32),
                        tw=G["TW"], ma60=F["tw_ma60"], gds=N.gap_down_share(.02))
    print("B", int((rnd == 0).sum()), int(rnd.sum()), N.data_check_px(), flush=True)
    for p in OUT.glob("essfac_*.npz"):
        print(p.name, p.stat().st_size // 1024, "KB")


def dump_px():
    """全部普通股日線（2011 起）壓成 4 個檔，給本機一次測很多因子用；價格 ×100 存整數"""
    import research_newstrat_lib as N
    G = N.G
    ci = lambda x: np.nan_to_num(np.round(np.asarray(x, float) * 100), nan=0).astype(np.int32)
    OUT.mkdir(parents=True, exist_ok=True)
    head = {"days": np.array(G["days"]), "codes": np.array(G["codes"])}
    np.savez_compressed(OUT / "px_1.npz", **head, O=ci(G["O"]), K=np.asarray(G["K"], np.float32), BAD=np.asarray(G["BAD"], bool), tw=np.asarray(G["TW"], np.float64) if "TW" in G else np.zeros(1))
    np.savez_compressed(OUT / "px_2.npz", H=ci(G["H"]), L=ci(G["L"]))
    np.savez_compressed(OUT / "px_3.npz", C=ci(G["C"]), REF=ci(G["REF"]))
    np.savez_compressed(OUT / "px_4.npz", V=np.nan_to_num(np.asarray(G["V"], float)).astype(np.int64))
    print({k: getattr(v, "shape", type(v).__name__) for k, v in G.items()})
    for i in range(1, 5):
        print(i, (OUT / f"px_{i}.npz").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    {"dump": dump, "dump_px": dump_px}[sys.argv[1]]()
