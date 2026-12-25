#!/usr/bin/env python3
"""
當沖 7 個策略的「專屬攻防」（2026-12-25 使用者要求：十輪通用攻防之外，每個策略再加 10 題只針對它的）
  daily   Actions：日線口徑的變體（開盤空、收盤補，扣 0.33%）＋每個訊號的特徵 → data/research/dt50/deep_daily.json、deep_feat.json.gz
  m1      本機：09:05 版逐筆依特徵拆開、等力竭才空的比較 → deep_m1.json
  write   本機：把 10 題寫進 docs/research/dt50_<代號>.md 第 11 節（文字在 deep_texts.py 產的 deep_texts.json）
注意：2020 年以後的資料這批策略已經看過，這裡找到的改良版都不是樣本外證據；只有樣本內（2014～2019）和 2020 年後方向一致的才值得往下驗證
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUTD, DOCD = ROOT / "data" / "research" / "dt50", ROOT / "docs" / "research"
KS = ["H1+", "R2+", "S3", "V3", "X7+", "V1+", "H8+"]
COST, TOP = 0.0033, 10


# ------------------------------------------------------------------ 日線（只有 Actions 有）
def daily(_=()):
    import pandas as pd

    import research_dt50 as Q
    import research_dt50_ideas as I
    Q.setup()
    X, G, F, N, PH, B = I.X, Q.G, Q.F, Q.N, Q.PH, Q.B
    d, days, prev, zs, rm, cond, lag = PH.dt_ratio(), G["days"], N.prev, X["zs"], I.rm, I.cond, I.lag
    R, base = Q.gross()[0], Q.base_mask()
    RL = Q.gross()[1]
    red, black, islu, on = X["red"], X["black"], X["islu"], X["on"]
    C1 = Q.control(-1, "r1")
    A = G["A"]
    out: dict = {}
    sh = lambda x, k: np.vstack([np.full((k, x.shape[1]), np.nan), x[:-k]]) if k else x  # noqa: E731
    ret = lambda n: A / sh(A, n) - 1  # noqa: E731
    b = B.b

    def ev(st, lab, sig, reb=True, gap=None, side=-1):
        m, sc = sig
        with np.errstate(invalid="ignore"):
            if reb:
                m = m & (on >= 0) & ~prev(islu)
            if gap:
                m = m & (on >= gap[0]) & (on < gap[1])
        RR = R if side < 0 else RL
        m = m & base & np.isfinite(RR) & np.isfinite(sc)
        rows = []
        for t in np.flatnonzero(m.any(1)):
            js = np.flatnonzero(m[t])
            if len(js) > TOP:
                js = js[np.argsort(-sc[t, js], kind="stable")[:TOP]]
            rows += [(t, RR[t, j], C1[t, j] if side < 0 else np.nan, G["H"][t, j] >= G["REF"][t, j] * 1.075) for j in js]
        df = pd.DataFrame(rows, columns=["t", "g", "c", "s"])
        o = {}
        for nm, a, z in (("內", Q.START, Q.IS_END), ("後", "2020-01-01", "2099")):
            w = df[[a <= days[int(t)] <= z for t in df["t"]]]
            if len(w) < 30:
                o[nm] = {"n": len(w)}
                continue
            nd = sum(a <= x <= z for x in days)
            p = (w["g"] - COST).groupby(w["t"]).sum() / TOP
            v = np.zeros(nd)
            v[:len(p)] = p.to_numpy()
            ex = (w["g"] - w["c"]).groupby(w["t"]).mean().dropna()
            o[nm] = {"n": len(w), "avg": round(float(w["g"].mean() - COST) * 100, 3), "sharpe": round(float(v.mean() / v.std(ddof=1) * 245 ** .5), 2), "ex": round(float(ex.mean()) * 100, 3) if len(ex) else None,
                     "t": round(Q.tstat(ex), 1) if len(ex) else None, "stop": round(float(w["s"].mean()) * 100, 1)}
        out.setdefault(st, {})[lab] = o
        print(st, lab, o, flush=True)

    with np.errstate(invalid="ignore", divide="ignore"):
        # H1
        f_on, f_in = rm(on, 60), rm(X["intr"], 60)
        z1 = zs(f_on - f_in)
        ev("H1", "正式", lag(cond(z1 > 1, red), z1))
        for lab, f in (("只看日內弱", -f_in), ("只看隔夜強", f_on), ("20 日", rm(on, 20) - rm(X["intr"], 20)), ("120 日", rm(on, 120) - rm(X["intr"], 120)),
                       ("用中位數", pd.DataFrame(on - X["intr"]).rolling(60, min_periods=54).median().to_numpy()), ("只算 T−5 以前", sh(f_on - f_in, 5))):
            z = zs(f)
            ev("H1", lab, lag(cond(z > 1, red), z))
        ev("H1", "T 日收黑K", lag(cond(z1 > 1, black), z1))
        ev("H1", "開低 0～−2%", lag(cond(z1 > 1, red), z1), False, (-.02, 0))
        ev("H1", "鏡像做多：隔夜弱日內強", lag(cond(z1 < -1, black), -z1), False, None, 1)
        am = B.amp("abs", 60)
        ev("H1", "只看波動大", lag(cond(zs(am) > 1, red), zs(am)))
        ev("H1", "波動不大（Z < 1）裡面選", lag(cond(z1 > 1, red, zs(am) < 1), z1))
        pers = {}
        for nm, y in (("隔天隔夜", on), ("隔天日內", X["intr"])):
            v = {"內": [], "後": []}
            for t in range(200, len(days) - 1, 3):
                u = X["pool"][t - 1] & np.isfinite(z1[t - 1]) & np.isfinite(y[t])
                if u.sum() > 100 and days[t] >= Q.START:
                    r = np.corrcoef(np.argsort(np.argsort(z1[t - 1][u])), np.argsort(np.argsort(y[t][u])))[0, 1]
                    v["內" if days[t] <= Q.IS_END else "後"].append(r)
            pers[nm] = {k: [round(float(np.mean(x)), 3), round(Q.tstat(x), 1)] for k, x in v.items()}
        out["H1"]["_延續性（排名相關、t）"] = pers
        print(pers, flush=True)
        # R2
        n = X["notice"]()
        old = b(prev(rm(n.astype(float), 10)) > 0)
        s2 = cond(n, ~old, red)
        r5 = np.nan_to_num(F["r5"])
        ev("R2", "正式", lag(s2, r5))
        ev("R2", "T 日收黑K", lag(cond(n, ~old, black), r5))
        ev("R2", "開低 0～−5%", lag(s2, r5), False, (-.05, 0))
        ev("R2", "不管以前有沒有被注意", lag(cond(n, red), r5))
        for k in (1, 2, 4):
            ev("R2", f"公布後第 {k + 1} 天才空", lag(b(sh(s2.astype(float), k) > 0), sh(r5, k)))
        # 同樣漲多、沒被注意的
        ev("R2", "沒被注意但 5 日漲 ≥ 20% 收紅", lag(cond(F["r5"] >= .2, ~n, ~old, red), r5))
        ev("R2", "被注意而且 5 日漲 ≥ 20%", lag(cond(s2, F["r5"] >= .2), r5))
        ev("R2", "被注意但 5 日漲 < 20%", lag(cond(s2, F["r5"] < .2), r5))
        # S3
        for a, z in ((.4, .5), (.5, .6), (.6, .7), (.7, .8), (.8, 1.01)):
            ev("S3", f"當沖比 {a:.0%}～{min(z, 1):.0%}", lag(cond(d >= a, d < z, red), d))
        ev("S3", "正式", lag(cond(d >= .6, red), d))
        ev("S3", "T 日收黑K", lag(cond(d >= .6, black), d))
        ev("S3", "任何當沖比、波動一樣大（Z > 1）收紅", lag(cond(zs(am) > 1, red), zs(am)))
        ev("S3", "開低 0～−2%", lag(cond(d >= .6, red), d), False, (-.02, 0))
        # V3
        q5 = Q.P.rmean(G["V"], 5, 5) / F["v20"]
        for w in (3, 5, 10, 20):
            for mag in (0, .03, .05, .08, .1, .15, .2):
                r = ret(w)
                ev("V3", f"{w} 日漲 ≥ {mag:.0%}", lag(cond(r >= mag, q5 < .7, red), r), False)
        for lab, q in (("3 日均量", Q.P.rmean(G["V"], 3, 3) / F["v20"]), ("5 日均量", q5), ("10 日均量", Q.P.rmean(G["V"], 10, 10) / Q.P.rmean(G["V"], 60, 54))):
            for th in (.5, .6, .7, .8):
                ev("V3", f"{lab} ÷ 長均量 < {th}", lag(cond(F["r5"] >= .05, q < th, red), F["r5"]), False)
        for a, z in ((.7, 1), (1, 1.5), (1.5, 99)):
            ev("V3", f"漲 ≥ 5% 但量是 {a}～{z} 倍", lag(cond(F["r5"] >= .05, q5 >= a, q5 < z, red), F["r5"]), False)
        ev("V3", "量縮但 5 日漲跌 ±2%", lag(cond(np.abs(F["r5"]) < .02, q5 < .7, red), -q5), False)
        ev("V3", "量縮又跌 ≥ 5%", lag(cond(F["r5"] <= -.05, q5 < .7, red), -F["r5"]), False)
        dis = np.zeros(R.shape, bool)
        nxt, lst = np.full(R.shape, 999.0), np.full(R.shape, 999.0)
        for j, _, i0, i1, _, _ in PH._disposals():
            dis[i0:i1 + 1, j] = True
            for k in range(0, 21):
                if i0 - k >= 0:
                    nxt[i0 - k, j] = min(nxt[i0 - k, j], k)
                if i1 + k < len(R):
                    lst[i1 + k, j] = min(lst[i1 + k, j], k)
        rdis = pd.DataFrame(dis.astype(float)).rolling(20, min_periods=1).sum().to_numpy()
        ev("V3", "近 20 天有處置過", lag(cond(F["r5"] >= .05, q5 < .7, red, rdis > 0), F["r5"]), False)
        ev("V3", "近 20 天沒處置過", lag(cond(F["r5"] >= .05, q5 < .7, red, rdis == 0), F["r5"]), False)
        # X7
        zp = I._peer()
        for a, z in ((1, 1.5), (1.5, 2), (2, 3), (3, 99)):
            ev("X7", f"Z {a}～{z}", lag(cond(zp > a, zp <= z, red, ~islu), zp))
        ev("X7", "正式", lag(cond(zp > 2, red, ~islu), zp))
        ev("X7", "只看自己漲很多（Z > 2，不管同類）", lag(cond(zs(X["r1"]) > 2, red, ~islu), zs(X["r1"])))
        ev("X7", "自己漲很多、但同類也漲（同類差 Z < 2）", lag(cond(zs(X["r1"]) > 2, zp < 2, red, ~islu), zs(X["r1"])))
        for k in (1, 2):
            ev("X7", f"隔 {k + 1} 天才空", lag(b(sh(cond(zp > 2, red, ~islu).astype(float), k) > 0), sh(zp, k)))
        ev("X7", "鏡像做多：比同類少漲 Z < −2（收黑）", lag(cond(zp < -2, black), -zp), False, None, 1)
        # V1
        x1 = d - prev(rm(d, 20, 10))
        for a, z in ((.05, .1), (.1, .15), (.15, .25), (.25, 9)):
            ev("V1", f"多 {a:.0%}～{z:.0%}", lag(cond(x1 >= a, x1 < z, red), x1))
        ev("V1", "正式", lag(cond(x1 >= .15, red), x1))
        ev("V1", "T 日收黑K", lag(cond(x1 >= .15, black), x1))
        ev("V1", "突然減少 15 點以上", lag(cond(x1 <= -.15, red), -x1))
        ev("V1", "隔 2 天才空", lag(b(sh(cond(x1 >= .15, red).astype(float), 1) > 0), sh(x1, 1)))
        # H8
        mx = lambda w: pd.DataFrame(X["r1"]).rolling(w, min_periods=int(w * .75)).max().to_numpy()  # noqa: E731
        z8 = zs(mx(20))
        ev("H8", "正式", lag(cond(z8 > 1, red), z8))
        for w in (5, 10, 60):
            ev("H8", f"近 {w} 日最大漲幅", lag(cond(zs(mx(w)) > 1, red), zs(mx(w))))
        t5 = np.sort(np.stack([sh(np.nan_to_num(X["r1"]), i) for i in range(20)]).astype("f4"), axis=0)[-5:].mean(0)
        ev("H8", "最大 5 天的平均（不會被漲停卡住）", lag(cond(zs(t5) > 1, red), zs(t5)))
        ev("H8", "20 日內有漲 ≥ 9.5%", lag(cond(mx(20) >= .095, red), mx(20)))
        ev("H8", "最大漲幅不含 T 日", lag(cond(zs(sh(mx(20), 1)) > 1, red), z8))
        ev("H8", "扣掉波動（Z 最大漲幅 − Z 波動 > 1）", lag(cond(z8 - zs(am) > 1, red), z8 - zs(am)))
        ev("H8", "波動大但沒有暴漲過", lag(cond(zs(am) > 1, z8 < 1, red), zs(am)))
        ev("H8", "T 日收黑K", lag(cond(z8 > 1, black), z8))
        # 特徵（全部是 T 日收盤知道的；名字有「隔天」的是事後資料，只用來解釋）
        amz, mb = zs(am), PH.margin_bal()
        ins = X["insti"]()
        hi250 = pd.DataFrame(A).rolling(250, min_periods=120).max().to_numpy()
        pk = {k: Q.picks(k)[0] for k in KS}
        ntc20 = rm(n.astype(float), 20, 1) * 20
        lu20 = rm(islu.astype(float), 20, 1) * 20
        lu5 = rm(islu.astype(float), 5, 1) * 5
        shares = I._shares()
        q5v = X["vr20"]
        # 同類股
        r = X["r1"] - np.nanmean(np.where(X["pool"], X["r1"], np.nan), axis=1, keepdims=True)
        want = {}
        for t, j, _ in pk["X7+"]:
            want.setdefault(t - 1, []).append(j)
        pool_oc = np.array([np.nanmean(np.where(prev(X["pool"])[t] > 0, X["intr"][t], np.nan)) if t else np.nan for t in range(len(days))])
        peers = {}
        for s in range(140, X["T"], 20):
            ts = [t for t in range(s, min(s + 20, X["T"])) if t in want]
            if not ts:
                continue
            js = np.flatnonzero(X["pool"][s - 1] & (np.isfinite(r[s - 120:s]).sum(0) >= 110))
            if len(js) < 100:
                continue
            c = np.corrcoef(np.nan_to_num(r[s - 120:s, js]).T)
            np.fill_diagonal(c, -9)
            ix = {j: i for i, j in enumerate(js)}
            for t in ts:
                for j in want[t]:
                    if j not in ix:
                        continue
                    o = np.argsort(-c[ix[j]])[:10]
                    pj = js[o]
                    lag_ = pj[np.argmin(np.where(np.isfinite(X["r1"][t, pj]), X["r1"][t, pj], 9))]
                    u = t + 1
                    f = lambda x: None if not np.isfinite(x) else round(float(x), 5)  # noqa: E731
                    cc = lambda jj, k: np.nanmean(A[min(t + k, len(A) - 1), jj] / A[t, jj] - 1)  # noqa: E731
                    pc = lambda k: np.nanmean(np.where(X["pool"][t], A[min(t + k, len(A) - 1)] / A[t] - 1, np.nan))  # noqa: E731
                    gl = RL[u, pj]
                    peers[f"{days[u]}|{G['codes'][j]}"] = {"同類T漲": f(np.nanmean(X["r1"][t, pj])), "相關": f(c[ix[j]][o].mean()), "成交排名": int((G["VAL"][t, pj] > G["VAL"][t, j]).sum()),
                                                          "自己開收": f(X["intr"][u, j]), "同類開收": f(np.nanmean(X["intr"][u, pj])), "股池開收": f(pool_oc[u]), "多同類毛": f(np.nanmean(gl)), "多落後股毛": f(RL[u, lag_]),
                                                          "自己空毛": f(R[u, j]), **{f"自己{k}日": f(A[min(t + k, len(A) - 1), j] / A[t, j] - 1) for k in (1, 3, 5)}, **{f"同類{k}日": f(cc(pj, k)) for k in (1, 3, 5)}, **{f"股池{k}日": f(pc(k)) for k in (1, 3, 5)},
                                                          "5日差": f(F["r5"][t, j] - np.nanmean(F["r5"][t, pj]))}
        # 同波動股票的停損率（控制組）
        stp = b(G["H"] >= G["REF"] * 1.075)
        sc = np.full(len(days), np.nan)
        amr = prev(amz)
        for t in range(1, len(days)):
            u = base[t] & (amr[t] > 1) & np.isfinite(R[t]) & (on[t] >= 0)
            if u.sum() >= 10:
                sc[t] = stp[t][u].mean()
        r60, r20 = ret(60), F["r20"]
        i5 = rm(on, 5) - rm(X["intr"], 5)
        tw = pd.Series(G["TW"])
        twma = (tw / tw.rolling(60).mean() - 1).to_numpy()
        tw20 = (tw / tw.shift(20) - 1).to_numpy()
        same = {k: {(t, j) for t, j, _ in v} for k, v in pk.items()}
        FT = {"隔夜均": f_on, "日內均": f_in, "近5日習慣": i5, "波動Z": amz, "r1": X["r1"], "r5": F["r5"], "r20": r20, "r60": r60, "離高": A / hi250 - 1, "當沖比": d, "前20日當沖比": prev(rm(d, 20, 10)), "前一天當沖比": prev(d),
              "量比": q5v, "量5比20": q5, "融資5日": mb / sh(mb, 5) - 1, "融資占股本": mb * 1000 / shares, "投信占量": ins[1] / G["V"], "外資占量": ins[0] / G["V"], "注意20日": ntc20, "漲停20日": lu20, "漲停5日": lu5,
              "近20日處置天數": rdis, "幾天前出關": lst, "市值億": shares * G["C"] / 1e8, "股價": G["C"], "成交億": G["VAL"] / 1e8, "周轉率": G["V"] / shares, "收盤位置": (G["C"] - G["L"]) / (G["H"] - G["L"]), "最大漲幅": mx(20)}
        res = {}
        for k, v in pk.items():
            rows = {}
            for t, j, s in v:
                if days[t] < "2014-07-01":
                    continue
                p = t - 1
                f = lambda x: None if not np.isfinite(x) else round(float(x), 5)  # noqa: E731
                e = {a: f(M[p, j]) for a, M in FT.items()}
                e.update({"分數": f(s), "開盤": f(on[t, j]), "開空毛": f(R[t, j]), "對照": f(C1[t, j]), "市場T": f(X["mkt"][p]), "大盤60日": f(twma[p]), "大盤20日": f(tw20[p]), "連續": sum((t - i, j) in same[k] for i in range(1, 6)), "上市": int(G["mk"][j] == "tw") if "mk" in G else None,
                          "幾天後處置": f(nxt[p, j]), "隔天當沖比": f(d[t, j]), "隔天收漲停": int(islu[t, j]), "隔天碰停損": int(stp[t, j]), "同波動停損率": f(sc[t]), "隔天量比": f(G["V"][t, j] / G["V"][p, j])})
                rows[f"{days[t]}|{G['codes'][j]}"] = e
            res[k] = rows
        res["_peers"] = peers
    (OUTD / "deep_daily.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (OUTD / "deep_feat.json.gz").write_bytes(gzip.compress(json.dumps(res, ensure_ascii=False, separators=(",", ":"), default=float).encode(), 9, mtime=0))
    print("特徵", {k: len(v) for k, v in res.items()}, flush=True)


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    {"daily": daily}[c](a)
