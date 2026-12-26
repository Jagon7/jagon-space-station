#!/usr/bin/env python3
"""當沖第二輪「專屬攻防」：BA24 全市場人氣王收紅、BA27 和大盤脫鉤的故事股（研究用、只算不下單）
  daily  Actions：日線口徑變體（開盤空、收盤補，扣 0.33%）＋每個訊號的特徵 → second/deep_daily.json、deep_feat.json.gz
  m1     本機：1 分 K 的 09:05 空、等力竭才空（8 個進過樣本外的都算）→ /tmp/dt50b_m1x.json.gz
  write  本機：把 10 題寫進 docs/research/dt50b_<代號>.md 第 11 節
2020 年以後的資料已經看過，這裡找到的改良版都不是樣本外證據"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

ARGV = sys.argv[1:]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_deep as P  # noqa: E402

P.OUTD = P.ROOT / "data" / "research" / "dt50" / "second"
P.M1X = Path("/tmp/dt50b_m1x.json.gz")
OUTD, COST, TOP = P.OUTD, P.COST, P.TOP
KS = ["BA24", "BA27"]                                                # 日線變體兩個都做；報告只寫過關的 BA24


def daily(_=()):
    import pandas as pd
    import research_dt50b as W
    Q, I, S = W.Q, W.I, W.S
    Q.setup()
    X, G, F, N, PH, B = I.X, Q.G, Q.F, Q.N, Q.PH, Q.B
    days, prev, zs, rm, cond, lag, red, black, on = G["days"], N.prev, X["zs"], I.rm, I.cond, I.lag, X["red"], X["black"], X["on"]
    R, base, C1, A = Q.gross()[0], Q.base_mask(), Q.control(-1, "r1"), G["A"]
    out: dict = {}
    sh = lambda x, k: np.vstack([np.full((k, x.shape[1]), np.nan), x[:-k]])  # noqa: E731

    def ev(st, lab, sig, gap=(0, 9), lu=False, keep=None):
        m, sc = sig
        with np.errstate(invalid="ignore"):
            m = m & (on >= gap[0]) & (on < gap[1]) & base & np.isfinite(R) & np.isfinite(sc)
            if not lu:
                m = m & ~prev(X["islu"])
        rows = []
        for t in np.flatnonzero(m.any(1)):
            js = np.flatnonzero(m[t])
            if len(js) > TOP:
                js = js[np.argsort(-sc[t, js], kind="stable")[:TOP]]
            rows += [(t, R[t, j], C1[t, j], G["H"][t, j] >= G["REF"][t, j] * 1.075) for j in js]
        df, o = pd.DataFrame(rows, columns=["t", "g", "c", "s"]), {}
        for nm, a, z in (("內", Q.START, Q.IS_END), ("後", "2020-01-01", "2099")):
            w = df[[a <= days[int(t)] <= z for t in df["t"]]]
            if len(w) < 30:
                o[nm] = {"n": len(w)}
                continue
            p = (w["g"] - COST).groupby(w["t"]).sum() / TOP
            v = np.zeros(sum(a <= x <= z for x in days))
            v[:len(p)] = p.to_numpy()
            ex = (w["g"] - w["c"]).groupby(w["t"]).mean().dropna()
            o[nm] = {"n": len(w), "avg": round(float(w["g"].mean() - COST) * 100, 3), "sharpe": round(float(v.mean() / v.std(ddof=1) * 245 ** .5), 2), "ex": round(float(ex.mean()) * 100, 3) if len(ex) else None,
                     "t": round(Q.tstat(ex), 1) if len(ex) else None, "stop": round(float(w["s"].mean()) * 100, 1)}
        out.setdefault(st, {})[lab] = o
        print(st, lab, o, flush=True)

    with np.errstate(all="ignore"):
        V, r1 = G["VAL"], X["r1"]
        rank = lambda x: pd.DataFrame(np.where(np.isfinite(x), -x, np.nan)).rank(axis=1).to_numpy()  # noqa: E731
        rk, sha = rank(V), I._shares()
        vm, turn, am = V / F["val20p"], G["V"] / sha, zs(B.amp("abs", 60))
        T = lambda *q: lag(cond(*q), V)  # noqa: E731
        ev("BA24", "正式", T(rk <= 10, r1 >= .03, red))
        for a, z in ((1, 3), (4, 10), (11, 20), (21, 50), (51, 100), (101, 300)):
            ev("BA24", f"成交值第 {a}～{z} 名", T(rk >= a, rk <= z, r1 >= .03, red))
        for a, z in ((0, .015), (.015, .03), (.03, .05), (.05, .07), (.07, .11)):
            ev("BA24", f"漲 {a:.1%}～{z:.1%}", T(rk <= 10, r1 >= a, r1 < z, red))
        ev("BA24", "收黑K", T(rk <= 10, black))
        ev("BA24", "收黑K但漲 ≥ 3%", T(rk <= 10, r1 >= .03, black))
        ev("BA24", "開低 0～−3%", T(rk <= 10, r1 >= .03, red), (-.03, 0))
        for a, z in ((0, .01), (.01, .02), (.02, .05)):
            ev("BA24", f"開高 {a:.0%}～{z:.0%}", T(rk <= 10, r1 >= .03, red), (a, z))
        for a, z in ((0, 1.2), (1.2, 2), (2, 99)):
            ev("BA24", f"成交值是平常的 {a}～{z} 倍", T(rk <= 10, r1 >= .03, red, vm >= a, vm < z))
        tk = I.X["b"](rk <= 10).astype(float)
        c5 = prev(rm(tk, 5, 1) * 5)
        ev("BA24", "前 5 天沒上過榜", T(rk <= 10, r1 >= .03, red, c5 == 0))
        ev("BA24", "前 5 天上榜 1～4 天", T(rk <= 10, r1 >= .03, red, c5 >= 1, c5 < 5))
        ev("BA24", "前 5 天天天上榜", T(rk <= 10, r1 >= .03, red, c5 >= 5))
        ev("BA24", "週轉率 ≥ 5%", T(rk <= 10, r1 >= .03, red, turn >= .05))
        ev("BA24", "週轉率 < 5%", T(rk <= 10, r1 >= .03, red, turn < .05))
        ev("BA24", "量大但不是榜上的股票，波動一樣大（Z > 1）", T(rk > 10, rk <= 100, r1 >= .03, red, am > 1))
        ev("BA24", "隔 2 天才空", lag(X["b"](sh(cond(rk <= 10, r1 >= .03, red).astype(float), 1) > 0), sh(V, 1)))
        ev("BA24", "用週轉率前 10 名代替成交值", lag(cond(rank(np.where(X["pool"], turn, np.nan)) <= 10, r1 >= .03, red), turn))
        # BA27
        c60, b60 = S.corr_mkt(60)
        z = zs(c60)
        U = lambda *q: lag(cond(*q), r1)  # noqa: E731
        ev("BA27", "正式", U(z < -1, r1 >= .03, red))
        for a, q in ((-9, -2), (-2, -1.5), (-1.5, -1), (-1, -.5), (-.5, 0), (0, 1), (1, 9)):
            ev("BA27", f"相關 Z {a}～{q}", U(z >= a, z < q, r1 >= .03, red))
        for w in (20, 40, 120):
            ev("BA27", f"{w} 日相關", U(zs(S.corr_mkt(w)[0]) < -1, r1 >= .03, red))
        eq = np.nanmean(np.where(X["pool"], r1, np.nan), axis=1)
        m0 = X["mkt"]
        X["mkt"] = eq
        ev("BA27", "改用全部股票等權平均算相關", U(zs(S.corr_mkt(60)[0]) < -1, r1 >= .03, red))
        X["mkt"] = m0
        ev("BA27", "用 beta 低代替相關低", U(zs(b60) < -1, r1 >= .03, red))
        for a, q in ((0, .015), (.015, .03), (.03, .05), (.05, .07), (.07, .11)):
            ev("BA27", f"漲 {a:.1%}～{q:.1%}", U(z < -1, r1 >= a, r1 < q, red))
        ev("BA27", "跌 ≥ 3% 收黑", lag(cond(z < -1, r1 <= -.03, black), -r1))
        ev("BA27", "開低 0～−3%", U(z < -1, r1 >= .03, red), (-.03, 0))
        for a, q in ((-9, 0), (0, 1), (1, 9)):
            ev("BA27", f"波動 Z {a}～{q}", U(z < -1, r1 >= .03, red, am >= a, am < q))
        ev("BA27", "波動大（Z > 1）但和大盤同步（相關 Z > 0）", U(z > 0, am > 1, r1 >= .03, red))
        dis, lst = np.zeros(R.shape, bool), None
        for j, _, i0, i1, _, _ in PH._disposals():
            dis[i0:i1 + 1, j] = True
        rd = pd.DataFrame(dis.astype(float)).rolling(60, min_periods=1).sum().to_numpy()
        ev("BA27", "近 60 天處置過", U(z < -1, r1 >= .03, red, rd > 0))
        ev("BA27", "近 60 天沒處置過", U(z < -1, r1 >= .03, red, rd == 0))
        mm = np.broadcast_to(m0[:, None], R.shape)
        ev("BA27", "T 日加權跌", U(z < -1, r1 >= .03, red, mm < 0))
        ev("BA27", "T 日加權漲", U(z < -1, r1 >= .03, red, mm >= 0))
        ev("BA27", "隔 2 天才空", lag(X["b"](sh(cond(z < -1, r1 >= .03, red).astype(float), 1) > 0), sh(r1, 1)))
        # 特徵（T 日收盤知道的；「隔天」開頭是事後資料）
        d, mb = PH.dt_ratio(), PH.margin_bal()
        hi = pd.DataFrame(A).rolling(250, min_periods=120).max().to_numpy()
        tw = pd.Series(G["TW"])
        tw60, tw20 = (tw / tw.rolling(60).mean() - 1).to_numpy(), (tw / tw.shift(20) - 1).to_numpy()
        lu20 = rm(X["islu"].astype(float), 20, 1) * 20
        stp = X["b"](G["H"] >= G["REF"] * 1.075)
        amr = prev(am)
        FT = {"成交排名": rk, "漲幅": r1, "r5": F["r5"], "r20": F["r20"], "r60": A / sh(A, 60) - 1, "離高": A / hi - 1, "量倍": vm, "週轉率": turn, "市值億": sha * G["C"] / 1e8, "股價": G["C"], "成交億": V / 1e8, "當沖比": d, "波動Z": am, "相關Z": z, "相關": c60,
              "beta": b60, "上榜天數": c5, "處置60日": rd, "漲停20日": lu20, "融資5日": mb / sh(mb, 5) - 1, "收盤位置": (G["C"] - G["L"]) / (G["H"] - G["L"])}
        res = {}
        for k in KS:
            pk = Q.picks(k)[0]
            same, rows = {(t, j) for t, j, _ in pk}, {}
            for t, j, s in pk:
                if days[t] < Q.START:
                    continue
                f = lambda x: None if not np.isfinite(x) else round(float(x), 5)  # noqa: E731
                e = {a: f(M[t - 1, j]) for a, M in FT.items()}
                u = base[t] & (amr[t] > 1) & np.isfinite(R[t]) & (on[t] >= 0)
                e.update({"分數": f(s), "開盤": f(on[t, j]), "開空毛": f(R[t, j]), "對照": f(C1[t, j]), "市場T": f(m0[t - 1]), "大盤60日": f(tw60[t - 1]), "大盤20日": f(tw20[t - 1]), "隔天大盤": f(m0[t]), "連續": sum((t - i, j) in same for i in range(1, 6)),
                          "隔天碰停損": int(stp[t, j]), "同波動停損率": f(stp[t][u].mean()) if u.sum() >= 10 else None, "隔天收漲停": int(X["islu"][t, j])})
                rows[f"{days[t]}|{G['codes'][j]}"] = e
            res[k] = rows
        res["_peers"] = {}
    (OUTD / "deep_daily.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (OUTD / "deep_feat.json.gz").write_bytes(gzip.compress(json.dumps(res, ensure_ascii=False, separators=(",", ":"), default=float).encode(), 9, mtime=0))
    print("特徵", {k: len(v) for k, v in res.items()}, flush=True)


def m1(_=()):
    P.KS = ["BA7", "BA10", "BA11", "BA15", "BA23", "BA24", "BA27", "BA29"]
    P.m1()


def write(only=()):
    import research_dt50b_deep_texts as TX
    d = P.D()
    A = TX.questions(d)
    for k in only or A:
        q = A[k]
        assert len(q) == 10, (k, len(q))
        p = P.DOCD / f"dt50b_{k[1:].lower()}.md"
        s = p.read_text(encoding="utf-8").split("\n## 11. ")[0].rstrip() if p.exists() else ""
        s += "\n\n## 11. 十題專屬攻防（只針對這個策略）\n\n" + TX.HEAD + "\n\n| 題 | 質疑 | 實測 | 結論 |\n|---|---|---|---|\n" + "\n".join(f"| {i} | {a} | {c} | {w} |" for i, (a, c, w) in enumerate(q, 1))
        s += "\n\n**這 10 題改變了什麼**：" + TX.CHANGE[k] + "\n"
        if k == "BA24":
            import research_dt50b_report as RP
            s += "\n## 12. 加條件比較：週轉率、市值\n\n" + "\n".join(RP.vtab()) + "\n"
        if p.exists():
            p.write_text(s, encoding="utf-8")
        for i, (a, c, w) in enumerate(q, 1):
            print(k, i, a, "\n   ", c, "\n    →", w)


if __name__ == "__main__":
    c, *a = ARGV
    {"daily": daily, "m1": m1, "write": write}[c](a)
