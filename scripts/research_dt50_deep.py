#!/usr/bin/env python3
"""
當沖 7 個策略的「專屬攻防」（2026-12-25 使用者要求：十輪通用攻防之外，每個策略再加 10 題只針對它的）
  daily   Actions：日線口徑的變體（開盤空、收盤補，扣 0.33%）＋每個訊號的特徵 → data/research/dt50/deep_daily.json、deep_feat.json.gz
  m1      本機：逐月讀 1 分 K，算 09:05 空、等力竭才空、分段報酬 → /tmp/dt50_m1x.json.gz（中間檔）
  write   本機：把 10 題寫進 docs/research/dt50_<代號>.md 第 11 節、總報告附錄（題目在 research_dt50_deep_texts.py；數字全部當場算）
          research_dt50_final.py sop 會重寫報告，之後要再跑一次 write
  deep_feat.json.gz 約 12 MB，不進 repo，放 /mnt/project-files/research/dt50/data/，或重跑 daily
注意：2020 年以後的資料這批策略已經看過，這裡找到的改良版都不是樣本外證據；只有樣本內（2014～2019）和 2020 年後方向一致的才值得往下驗證
"""
from __future__ import annotations

import glob
import gzip
import json
import os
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



# ------------------------------------------------------------------ 本機：1 分 K
M1X = Path("/tmp/dt50_m1x.json.gz")
_SG: dict = {}


def _short(a, i, ref, c1):
    """第 i 根開盤空：昨收 +7.5% 停損、收盤補 → [毛報酬, 停損否]；進場前已碰停損＝None"""
    e, sp = a[i, 1], ref * 1.075
    if e >= sp or (i and a[:i, 2].max() >= sp):
        return None
    q = np.flatnonzero(a[i:, 2] >= sp)
    if len(q):
        z = i + int(q[0])
        return [-((max(sp, a[z, 1]) if z > i else sp) / e - 1), 1]
    return [-(c1 / e - 1), 0]


def _exh(a, ref, last=45):
    """現行早盤力竭的進場：開盤後拉高 ≥ 2%、最高 +3%～+9%，第一根 5 分 K 收盤跌破前一根最低 → 下一分鐘開盤空"""
    o, pl, pk = a[0, 1], None, 0.0
    for s in range(0, last, 5):
        w = a[(a[:, 0] >= s) & (a[:, 0] < s + 5)]
        if not len(w):
            continue
        if pl is not None and pk - o >= .02 * ref and .03 <= pk / ref - 1 <= .09 and w[-1, 4] < pl:
            i = int(np.searchsorted(a[:, 0], s + 5))
            return i if i < len(a) else None
        pk, pl = max(pk, w[:, 2].max()), w[:, 3].min()
    return None


def _brk(a, last=60):
    """拉高 ≥ 1% 後 1 分 K 收盤跌破開盤價 → 下一分鐘開盤空（09:05～10:00）"""
    o, pk = a[0, 1], 0.0
    for i in range(len(a) - 1):
        if a[i, 0] >= last:
            return None
        if pk >= o * 1.01 and a[i, 4] < o and a[i, 0] >= 4:
            return i + 1
        pk = max(pk, a[i, 2])
    return None


def _month(f):
    M, ym, out = json.loads(gzip.decompress(Path(f).read_bytes())), os.path.basename(f)[:7], {}
    for k in KS:
        for r in _SG[k]:
            key = f"{r[0]}|{r[1]}"
            v = M.get(key) if r[0][:7] == ym and key not in out else None
            if not v or not v[1] or v[1][0][0] != 0:
                continue
            a = np.array(v[1], float)
            a[:, 1:5] = r[3] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
            i, d = int(np.searchsorted(a[:, 0], 5)), {}
            if i < len(a) and a[i, 0] <= 7:
                d["b"] = _short(a, i, r[2], r[6])
            for n, j in (("ex", _exh(a, r[2])), ("brk", _brk(a))):
                if j is not None:
                    d[n] = _short(a, j, r[2], r[6])
            d["p"] = [r[3]] + [float(a[min(int(np.searchsorted(a[:, 0], m)), len(a) - 1), 1]) for m in (5, 30, 60, 120, 180, 240)] + [r[6]]
            out[key] = d
    return out


def m1(_=()):
    from multiprocessing import get_context
    _SG.update(json.loads(gzip.decompress((OUTD / "signals.json.gz").read_bytes())))
    fs, out = [f for f in sorted(glob.glob(str(ROOT / "data" / "research" / "intraday_1m" / "*.json.gz"))) if os.path.basename(f) >= "2020-06"], {}
    with get_context("fork").Pool(2, maxtasksperchild=2) as p:
        for x in p.imap_unordered(_month, fs):
            out.update(x)
    M1X.write_bytes(gzip.compress(json.dumps(out).encode(), 5))
    print("股票日", len(out))


# ------------------------------------------------------------------ 本機：拆解
class D:
    """rows[k]＝每筆 dict：特徵、r（09:05 版淨報酬 %）、o（開盤價口徑淨 %）、ex（扣掉同日同類股票 %）、st（停損）"""

    def __init__(self):
        J = lambda p: json.loads(gzip.decompress(Path(p).read_bytes()))  # noqa: E731
        fp = next(p for p in (OUTD / "deep_feat.json.gz", Path("/tmp/deep_feat.json.gz"), Path("/mnt/project-files/research/dt50/data/deep_feat.json.gz")) if p.exists())
        F, self.E, self.day = J(fp), J(M1X), json.loads((OUTD / "deep_daily.json").read_text(encoding="utf-8"))
        peers, mk = F.pop("_peers"), {c: m for m, c, _ in J(ROOT / "data" / "research" / "swing50" / "notice.json.gz")}
        self.rows = {}
        for k, v in F.items():
            L = []
            for key, e in v.items():
                d, c = key.split("|")
                m = self.E.get(key, {})
                x = m.get("b")
                L.append({**e, **(peers.get(key, {}) if k == "X7+" else {}), "key": key, "d": d, "c": c, "mk": mk.get(c), "m1": m, "r": (x[0] - COST) * 100 if x else None, "st": x[1] if x else None,
                          "o": (e["開空毛"] - COST) * 100, "ex": (e["開空毛"] - e["對照"]) * 100 if e["對照"] is not None else None})
            self.rows[k] = L
        self.days = sorted({r["d"] for v in self.rows.values() for r in v if r["d"] >= "2020-06-01"})

    def sel(self, k, f=None, lo=-9e9, hi=9e9, a="2020-06-01", z="2099"):
        g = (lambda x: 0) if f is None else (lambda x: x.get(f)) if isinstance(f, str) else f
        return [x for x in self.rows[k] if a <= x["d"] < z and g(x) is not None and lo <= g(x) < hi]

    def port(self, pairs):
        """[(日期, %)] → 夏普、DD、年損益（每筆 1/10 本金）"""
        p = dict.fromkeys(self.days, 0.0)
        for d, v in pairs:
            p[d] += v / TOP
        a = np.array([p[d] for d in self.days])
        c = np.cumsum(a)
        return float(a.mean() / a.std(ddof=1) * 245 ** .5), float((c - np.maximum.accumulate(np.maximum(c, 0))).min()), float(a.mean() * 245)

    def s(self, k, f=None, lo=-9e9, hi=9e9, a="2020-06-01", z="2099", sharpe=True):
        """09:05 版"""
        L = [x for x in self.sel(k, f, lo, hi, a, z) if x["r"] is not None]
        if len(L) < 10:
            return f"只有 {len(L)} 筆"
        return f"每筆 {np.mean([x['r'] for x in L]):+.2f}%（{len(L):,} 筆" + (f"、夏普 {self.port([(x['d'], x['r']) for x in L])[0]:.2f}" if sharpe else "") + f"、停損 {np.mean([x['st'] for x in L]) * 100:.0f}%）"

    def i(self, k, f, lo=-9e9, hi=9e9):
        """同一個條件在 2014～2019（開盤價口徑）"""
        L = [x["o"] for x in self.sel(k, f, lo, hi, "2014", "2020")]
        return f"{np.mean(L):+.2f}%" if len(L) >= 20 else "筆數太少"

    def v(self, st, lab):
        """日線變體：樣本內／2020 起"""
        o = self.day[st][lab]
        f = lambda x: f"{x['avg']:+.2f}%（夏普 {x['sharpe']:.2f}、超額 t {x['t']:.1f}）" if "avg" in x and x["t"] is not None else f"{x['avg']:+.2f}%（夏普 {x['sharpe']:.2f}）" if "avg" in x else f"只有 {x['n']} 筆"  # noqa: E731
        return f"2014～19 {f(o['內'])}、2020 起 {f(o['後'])}"

    def e(self, k, n, f=None, lo=-9e9, hi=9e9):
        """其他進場方式：ex＝力竭、brk＝拉高後跌破開盤；same＝同一批股票照樣 09:05 空"""
        L = [x for x in self.sel(k, f, lo, hi) if n in x["m1"]]
        P = [(x["d"], (x["m1"][n][0] - COST) * 100) for x in L if x["m1"][n]]
        q, B = self.port(P), [x["r"] for x in L if x["r"] is not None]
        return f"每筆 {np.mean([v for _, v in P]):+.2f}%（{len(P):,} 筆、夏普 {q[0]:.2f}、回撤 {q[1]:.0f}%、每年 {q[2]:+.0f}%）；同一批股票 09:05 直接空 {np.mean(B):+.2f}%"

    def seg(self, k):
        """空方分段毛報酬 %：開→05、05→30、30→10、10→11、11→12、12→13、13→收"""
        q = np.array([x["m1"]["p"] for x in self.rows[k] if x["m1"].get("b")])
        return -(q[:, 1:] / q[:, :-1] - 1).mean(0) * 100

    def m(self, k, f, a="2020", z="2099"):
        return float(np.mean([x[f] for x in self.sel(k, f, a=a, z=z)]))

    def hedge(self, k, entry=20, out=284):
        """09:05 同時買等額台指期、13:30 平倉（期貨來回成本＋滑價算 0.03%）→ 不避險、避險的 (夏普, DD, 年)"""
        if not hasattr(self, "tx"):
            self.tx = {}
            for f in sorted((ROOT / "data" / "futures" / "day").glob("20*.json")):
                for d, v in json.loads(f.read_text(encoding="utf-8")).items():
                    b = {x[0]: x for x in v.get("bars") or []}
                    if entry in b and out in b:
                        self.tx[d] = (b[out][4] / b[entry][1] - 1) * 100
        L = [(x["d"], x["r"]) for x in self.rows[k] if x["r"] is not None and x["d"] in self.tx]
        return self.port(L), self.port([(d, r + self.tx[d] - .03) for d, r in L]), len({x["d"] for x in self.rows[k] if x["r"] is not None} - set(self.tx))


def write(only=()):
    import research_dt50_deep_texts as TX
    d = D()
    allq = TX.questions(d)
    for k in only or KS:
        q = allq[k]
        assert len(q) == 10, (k, len(q))
        b = k.rstrip("+").lower()
        p = DOCD / f"dt50_{b}.md"
        s = p.read_text(encoding="utf-8").split("\n## 11. ")[0].rstrip()
        s += "\n\n## 11. 十題專屬攻防（只針對這個策略）\n\n" + TX.HEAD + "\n\n| 題 | 質疑 | 實測 | 結論 |\n|---|---|---|---|\n" + "\n".join(f"| {i} | {a} | {c} | {w} |" for i, (a, c, w) in enumerate(q, 1))
        s += "\n\n**這 10 題改變了什麼**：" + TX.CHANGE[k] + "\n"
        p.write_text(s, encoding="utf-8")
        print("\n#", k)
        for i, (a, c, w) in enumerate(q, 1):
            print(i, a, "\n   ", c, "\n    →", w)


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    {"daily": daily, "m1": m1, "write": write}[c](a)
