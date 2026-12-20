#!/usr/bin/env python3
"""
贏勢股第三輪：照《隱市致富地圖》完整的「隱者模式」重做（2026-12-20 使用者：「目前的回測結果沒達到我要的目的…換個方式再試試看」）
  基本面選股（第 125 頁財務條件）→ 好球帶（第 66、189～194 頁：目標價、投資期望值、依期望值配比重）
  → 技術面找價位（第 72～79 頁：盤整區、爆量、跳空回補、均線支撐壓力）→ 書的停損（第 172～178 頁：量化＋質性）

規則在看結果之前寫死（下面就是 Spec）：
  股池：市值 ≥ 50 億（書：市值大）、不含金融、收盤 ≥ 10 元、有月營收與近 8 季財報
  基本面（每月底算；書要「預估數字」，沒有歷史 → 用最即時的公開數字代替，報告標明）
    c1 未來營收成長 > 10% 且高於產業 → 近 3 個月營收年增 > 10%、近 12 個月營收年增 > 10% 且高於產業 12 個月年增
    c2 未來淨利成長 > 15% 且高於產業 → 近四季淨利年增 > 15% 且高於產業（產業內公司加總）
    c3 毛利率連續上升 → 最近 2 季毛利率都高於去年同季
    c4 淨利率連續上升 → 最近 2 季淨利率都高於去年同季
    「概念純」（趨勢產品占營收 50% 以上）沒辦法量化 → 不納入
    預設 4 條全過（need=4）；另測 ≥ 3 條
  好球帶
    目標價＝預估 EPS × 同業本益比（第 66 頁）；預估 EPS＝近四季 EPS ×（1＋近 3 個月營收年增，限 −30%～+60%）（近四季 EPS ≤ 0 不算）
    同業本益比＝股池內同產業（≥ 3 家、EPS > 0）本益比中位數，限 8～40 倍；不到 3 家用整個股池中位數
    報酬率 R＝目標價 ÷ 股價 − 1；虧損率 L＝停損幅度（預設 R ÷ 3，限 5%～30%，第 175 頁）
    投資期望值 EV＝R × 勝率 − L ×（1 − 勝率）（第 190 頁）；勝率預設 50%（書：經驗不足先設 50%）
      另測：勝率＝樣本內（2015～2020）歷史命中率，依 R 分 3 組（先碰到目標價＝贏、先碰到停損＝輸、一年都沒碰到看一年後漲跌）
    EV ≤ 0 刪掉；依 EV 由高到低留前 N 檔（預設 10），比重＝EV ÷ 前 N 檔 EV 總和（第 190、194 頁），單一檔上限 20%（超過的部分分給其他檔）
      另測：單一檔上限 10%（第 176 頁資產配比）、等權
  技術面買點（名單出來後的那個月內，收盤出現任一買訊 → 隔天開盤買到目標比重；開盤漲停買不到，隔天再看）
    b1 盤整區間下緣量縮不跌：近 60 天高低區間 ≤ 35%、收盤在區間下 1/4、5 日均量 < 60 日均量 6 成、沒破 60 天低點、收盤 ≥ 昨收
    b2 向下跳空缺口回補：近 10 天有向下跳空（最高 < 前一天最低），今天收盤回到缺口上緣以上（昨天還沒回到）
    b3 跌到均線支撐爆量跌不破：5 天前在 20 日或 60 日線上，今天最低碰到均線 1% 內、收盤在線上、量 ≥ 20 日均量 2 倍
    爆量門檻：預設 2 倍；書寫「超過月均量 5 倍」另測
    另測：不用技術面（月初開盤直接買）→ 看技術面有沒有加分
  出場（都是收盤判斷、隔天開盤賣；開盤跌停賣不掉隔天再賣）
    量化停損：滾動停損，持有後最高收盤價回落 L 就賣（第 175 頁：用目前股價往上調）
      另測：波動度調整（第 175 頁 beta 版）：L＝10% × 個股 200 天波動度 ÷ 台積電 200 天波動度（限 5%～30%）；固定進場價 −10%；不停損
    知足：收盤 ≥ 目標價（每月更新）就賣
    質性 1 找到更好的標的：月底這檔掉出 EV 前 N 名
    質性 2 原先買進理由消失：月底基本面條件不再符合
    質性 3 技術賣訊：盤整上緣爆量沒創高、向上跳空缺口回補、反彈到 60 日線爆量過不去
    質性 4 籌碼賣訊：只有融資資料能回測 → 另測「融資 20 天增加 > 30% 且跌破 20 日線」就賣、也不買
  第 124 頁「同族群一起創新高」另測：同產業股池內 ≥ 30% 的股票在 52 週高點 10% 內
  做不到（沒有歷史資料）：法說會／券商預估、券商分點（只有約 110 天）、內部人申報（2026-07 起）、前 10 大股東、庫藏股、三大法人 10 年明細

用法：python scripts/research_winner3.py → 8 步驗證、docs/research/sw_winner_v3.md、data/research/winner/v3.json、v3_holdings.json
"""
from __future__ import annotations

import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import research_winner as W   # noqa: E402

IS_END = "2020-12-31"
BASE = {"N": 10, "need": 4, "cap": 0.20, "wt": "ev", "win": "50", "tech": 1, "vx": 2.0, "stop": "r3", "tsell": 1,
        "tp": 1, "swap": 1, "grp": 0, "mg": 0}


# ---------------- 基本面＋好球帶（每月底） ----------------

_FT: dict = {}


def fund3():
    """{t: {j: {...}}}：月底股池每檔的條件、目標價、報酬率；只用當時已公布的資料"""
    if _FT:
        return _FT
    import research_newstrat_lib as N_
    G = N_.G
    F = N_.feats()
    REV, INC, CUM, IND, NAME, _ = W._fund()
    days = G["days"]
    ci = {c: j for j, c in enumerate(G["codes"])}
    me = [t for t in range(len(days) - 1) if days[t][:7] != days[t + 1][:7]]
    for t in me:
        d = days[t]
        if d < "2014-12-01":
            continue
        M = W._mi(d) - 1
        LQ = W.last_quarter(d)
        qs = [W._qprev(*LQ, k) for k in range(8)]
        rows = {}
        for c, j in ci.items():
            k = IND.get(c)
            if not k or c.startswith("28") or "金融" in k:
                continue
            cl = G["C"][t, j]
            if not np.isfinite(cl) or cl < 10 or G["BAD"][t, j]:
                continue
            r, inc = REV.get(c), INC.get(c)
            if not r or not inc or not all(q in inc for q in qs):
                continue
            rev12 = W._s([r.get(m) for m in range(M - 11, M + 1)])
            rev12p = W._s([r.get(m) for m in range(M - 23, M - 11)])
            r3 = W._s([r.get(m) for m in range(M - 2, M + 1)])
            r3p = W._s([r.get(m) for m in range(M - 14, M - 11)])
            if not rev12 or not rev12p or rev12p <= 0 or not r3p or r3p <= 0 or r3 is None:
                continue
            t4 = [inc[q] for q in qs[:4]]
            p4 = [inc[q] for q in qs[4:]]
            ni4, ni4p = W._s([x[3] for x in t4]), W._s([x[3] for x in p4])
            eps4 = W._s([x[4] for x in t4])
            if ni4 is None or ni4p is None or eps4 is None:
                continue
            sh = None
            for q in qs:
                cq = CUM.get(c, {}).get(q)
                if cq and cq[3] is not None and cq[4] is not None and abs(cq[4]) >= 0.05:
                    sh = cq[3] * 1000 / cq[4]
                    break
            if not sh or sh <= 0 or cl * sh < 5e9:
                continue

            def ratio(x, i):
                return x[i] / x[0] if x and x[0] and x[0] > 0 and x[i] is not None else np.nan
            gm = [ratio(inc[q], 1) for q in qs[:6]]
            nm = [ratio(inc[q], 3) for q in qs[:6]]
            rows[j] = {"c": c, "ind": k, "px": float(cl), "rg": rev12 / rev12p - 1, "r3": r3 / r3p - 1,
                       "ni4": ni4, "ni4p": ni4p, "nig": (ni4 - ni4p) / abs(ni4p) if ni4p else np.nan,
                       "gm_up": bool(np.isfinite(gm[0]) and np.isfinite(gm[4]) and np.isfinite(gm[1]) and np.isfinite(gm[5])
                                     and gm[0] > gm[4] and gm[1] > gm[5]),
                       "nm_up": bool(np.isfinite(nm[0]) and np.isfinite(nm[4]) and np.isfinite(nm[1]) and np.isfinite(nm[5])
                                     and nm[0] > nm[4] and nm[1] > nm[5]),
                       "eps4": eps4, "hi": bool(np.isfinite(F["hi250"][t, j]) and G["A"][t, j] >= 0.9 * F["hi250"][t, j])}
        if len(rows) < 30:
            continue
        # 產業：營收 12 個月年增、近四季淨利年增（股池內加總）、本益比中位數、創新高比例
        agg = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
        for c, r in REV.items():
            k = IND.get(c)
            if not k or "金融" in k:
                continue
            a = W._s([r.get(m) for m in range(M - 11, M + 1)])
            b = W._s([r.get(m) for m in range(M - 23, M - 11)])
            if a is not None and b is not None and b > 0:
                agg[k][0] += a
                agg[k][1] += b
        pe_ind, hi_ind = defaultdict(list), defaultdict(list)
        for j, x in rows.items():
            agg[x["ind"]][2] += x["ni4"]
            agg[x["ind"]][3] += x["ni4p"]
            if x["eps4"] > 0:
                pe_ind[x["ind"]].append(x["px"] / x["eps4"])
            hi_ind[x["ind"]].append(x["hi"])
        allpe = [v for vs in pe_ind.values() for v in vs]
        pe_all = float(np.median(allpe)) if allpe else 15.0
        out = {}
        for j, x in rows.items():
            a = agg[x["ind"]]
            ig = a[0] / a[1] - 1 if a[1] > 0 else np.nan
            ing = (a[2] - a[3]) / abs(a[3]) if a[3] else np.nan
            c1 = x["r3"] > 0.10 and x["rg"] > 0.10 and (not np.isfinite(ig) or x["rg"] > ig)
            c2 = np.isfinite(x["nig"]) and x["ni4p"] > 0 and x["nig"] > 0.15 and (not np.isfinite(ing) or x["nig"] > ing)
            pes = pe_ind[x["ind"]]
            pe = float(np.median(pes)) if len(pes) >= 3 else pe_all
            pe = min(40.0, max(8.0, pe))
            R = np.nan
            if x["eps4"] > 0:
                feps = x["eps4"] * (1 + min(0.6, max(-0.3, x["r3"])))
                R = feps * pe / x["px"] - 1
            out[j] = {"c": x["c"], "ind": x["ind"], "n": int(c1) + int(c2) + int(x["gm_up"]) + int(x["nm_up"]),
                      "c1": bool(c1), "c2": bool(c2), "c3": x["gm_up"], "c4": x["nm_up"], "R": float(R), "pe": pe,
                      "tgt": float(x["px"] * (1 + R)) if np.isfinite(R) else np.nan, "rg": x["rg"], "r3": x["r3"], "nig": x["nig"],
                      "grp": float(np.mean(hi_ind[x["ind"]]))}
        _FT[t] = out
    return _FT


# ---------------- 技術訊號（全部股票一次算好） ----------------

_TS: dict = {}


def tech(vx: float):
    if vx in _TS:
        return _TS[vx]
    import research_newstrat_lib as N_
    import research_px as P
    G = N_.G
    F = N_.feats()
    A, K, V = G["A"], G["K"], G["V"]
    with np.errstate(invalid="ignore", divide="ignore"):
        Ha, La = G["H"] * K, G["L"] * K
        hi60, lo60 = P.rmax(Ha, 60), P.rmin(La, 60)
        v5, v60 = P.rmean(V, 5), P.rmean(V, 60, 40)
        v20p = F["v20p"]
        boom = V >= vx * v20p
        prevA = np.vstack([np.full((1, A.shape[1]), np.nan), A[:-1]])
        width = hi60 / lo60 - 1
        b1 = (width <= 0.35) & (A <= lo60 + 0.25 * (hi60 - lo60)) & (v5 < 0.6 * v60) & (La >= lo60) & (A >= prevA)
        b2 = np.zeros_like(b1)
        s2 = np.zeros_like(b1)
        T = A.shape[0]
        for k in range(1, 11):
            # 第 t−k 天跳空：向下＝當天最高 < 前一天最低；向上＝當天最低 > 前一天最高
            gd = np.zeros_like(b1)
            gu = np.zeros_like(b1)
            ref_lo = np.full_like(A, np.nan)
            ref_hi = np.full_like(A, np.nan)
            gd[k + 1:] = Ha[1:T - k] < La[:T - k - 1]
            gu[k + 1:] = La[1:T - k] > Ha[:T - k - 1]
            ref_lo[k + 1:] = La[:T - k - 1]
            ref_hi[k + 1:] = Ha[:T - k - 1]
            b2 |= gd & (A >= ref_lo) & (prevA < ref_lo)
            s2 |= gu & (A < ref_hi) & (prevA >= ref_hi)
        b3 = np.zeros_like(b1)
        s3 = np.zeros_like(b1)
        for n in (20, 60):
            ma = F[f"ma{n}"]
            ma5 = np.vstack([np.full((5, A.shape[1]), np.nan), ma[:-5]])
            A5 = np.vstack([np.full((5, A.shape[1]), np.nan), A[:-5]])
            b3 |= (A5 > ma5) & (La <= ma * 1.01) & (A >= ma) & boom
            if n == 60:
                s3 |= (A5 < ma5) & (Ha >= ma) & (A < ma) & boom
        s1 = (Ha >= 0.97 * hi60) & (Ha <= hi60) & boom & (width <= 0.35)
        buy = b1 | b2 | b3
        # 200 天波動度（波動度調整停損用）
        r = np.vstack([np.full((1, A.shape[1]), np.nan), A[1:] / A[:-1] - 1])
        vol200 = P.rmean(r * r, 200, 150) ** 0.5
    _TS[vx] = {"buy": buy, "b1": b1, "b2": b2, "b3": b3, "s1": s1, "s2": s2, "s3": s3, "vol": vol200}
    return _TS[vx]


_MG: list = []


def margin():
    """融資餘額（張）T×J；沒資料 nan。2013～2021-11-12 用 margin_stock_hist，之後用 margin_stock_recent"""
    if _MG:
        return _MG[0]
    import research_newstrat_lib as N_
    G = N_.G
    di = {d: i for i, d in enumerate(G["days"])}
    ci = {c: j for j, c in enumerate(G["codes"])}
    M = np.full(G["A"].shape, np.nan)
    D = W._data_dir() / "research"
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        try:
            d = json.load(gzip.open(D / f))
        except OSError:
            continue
        idx = [di.get(x) for x in d["days"]]
        for c, rows in d["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for i, row in zip(idx, rows):
                if i is not None and row and row[0] is not None:
                    M[i, j] = row[0]
    _MG.append(M)
    return M


# ---------------- 勝率（樣本內歷史命中率，依 R 分 3 組） ----------------

_WIN: dict = {}


def hist_win(p: dict) -> dict:
    """樣本內每個月底通過基本面的股票：從隔天開盤起一年內，先碰到目標價＝贏、先碰到停損（R÷3）＝輸、都沒碰到看一年後漲跌。
    依 R 的樣本內三分位分組，回 {"cuts": [q1, q2], "p": [p0, p1, p2]}"""
    key = p["need"]
    if key in _WIN:
        return _WIN[key]
    import research_newstrat_lib as N_
    G = N_.G
    A, O, K = G["A"], G["O"], G["K"]
    FT = fund3()
    obs = []
    for t, rows in FT.items():
        if G["days"][t] > IS_END:
            continue
        for j, x in rows.items():
            if x["n"] < p["need"] or not np.isfinite(x["R"]) or x["R"] <= 0:
                continue
            if t + 1 >= len(G["days"]):
                continue
            e = O[t + 1, j] * K[t + 1, j]
            if not np.isfinite(e) or e <= 0:
                continue
            R = x["R"]
            L = min(0.30, max(0.05, R / 3))
            path = A[t + 1:min(len(A), t + 246), j]
            path = path[np.isfinite(path)]
            if len(path) < 20:
                continue
            up = np.flatnonzero(path >= e * (1 + R))
            dn = np.flatnonzero(path <= e * (1 - L))
            if len(up) and (not len(dn) or up[0] < dn[0]):
                w = 1
            elif len(dn):
                w = 0
            else:
                w = int(path[-1] > e)
            obs.append((R, w))
    if len(obs) < 30:
        _WIN[key] = {"cuts": [np.inf, np.inf], "p": [0.5, 0.5, 0.5], "n": len(obs)}
        return _WIN[key]
    Rs = np.array([o[0] for o in obs])
    ws = np.array([o[1] for o in obs])
    q1, q2 = np.quantile(Rs, [1 / 3, 2 / 3])
    grp = np.digitize(Rs, [q1, q2])
    _WIN[key] = {"cuts": [float(q1), float(q2)], "p": [float(ws[grp == g].mean()) for g in range(3)], "n": len(obs),
                 "all": float(ws.mean())}
    return _WIN[key]


def stop_of(p: dict, R: float, j: int, t: int) -> float | None:
    s = p["stop"]
    if s == "none":
        return None
    if s == "fix10":
        return 0.10
    if s == "vol":
        T = tech(p["vx"])
        import research_newstrat_lib as N_
        jt = N_.G["codes"].index("2330") if "2330" in N_.G["codes"] else None
        v, v0 = T["vol"][t, j], (T["vol"][t, jt] if jt is not None else np.nan)
        if np.isfinite(v) and np.isfinite(v0) and v0 > 0:
            return min(0.30, max(0.05, 0.10 * v / v0))
        return 0.10
    return min(0.30, max(0.05, R / 3))


def ev_of(p: dict, R: float, L: float | None) -> float:
    Ld = L if L is not None else 1.0   # 不停損：最壞情況虧光（只影響排序與權重）
    if p["win"] == "hist":
        h = hist_win(p)
        g = int(np.digitize([R], h["cuts"])[0])
        pw = h["p"][g]
    else:
        pw = 0.5
    return R * pw - Ld * (1 - pw)


# ---------------- 每日模擬 ----------------

def run(p: dict, cost_mult: float = 1.0, seed: int | None = None, start: str = "2015-01-01"):
    import research_newstrat_lib as N_
    from bt import Result, costs
    p = {**BASE, **p}
    G = N_.G
    F = N_.feats()
    O, A, K, BAD = G["O"], G["A"], G["K"], G["BAD"]
    with np.errstate(invalid="ignore"):
        Oa = O * K
    cst = costs.cost("stock_swing", cost_mult)
    FT = fund3()
    T_ = tech(p["vx"])
    MG = margin() if p["mg"] else None
    days = G["days"]
    names = W._fund()[4]
    t0 = next(i for i, d in enumerate(days) if d >= start)
    rng = np.random.default_rng(seed) if seed is not None else None
    cash, pos, eq, expo, trades = 1.0, {}, {}, {}, []
    plan: dict = {}          # 這個月的好球帶名單 {j: {"w", "R", "L", "tgt"}}
    pend_buy: set = set()
    pend_sell: dict = {}
    blocked: set = set()     # 本月賣掉的不再買回
    picks: dict = {}
    first_open = False

    def close_pos(j, t, px, why):
        nonlocal cash
        q = pos.pop(j)
        v = q["val"] * px / q["last"]
        cash += v * (1 - cst / 2)
        trades.append({"in": days[q["t"]], "out": days[t], "ret": float(v * (1 - cst / 2) / q["amt"] - 1),
                       "hold": t - q["t"] + 1, "code": G["codes"][j], "why": why})

    def mg_bad(t, j):
        if MG is None or t < 20:
            return False
        a, b = MG[t, j], MG[t - 20, j]
        return bool(np.isfinite(a) and np.isfinite(b) and b > 0 and a / b - 1 > 0.30 and A[t, j] < F["ma20"][t, j])

    for t in range(t0, len(days)):
        # 1 開盤：估值、先賣後買
        for j, q in pos.items():
            if np.isfinite(Oa[t, j]) and not BAD[t, j]:
                q["val"] *= Oa[t, j] / q["last"]
                q["last"] = Oa[t, j]
        for j, why in list(pend_sell.items()):
            if j not in pos:
                pend_sell.pop(j)
                continue
            if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] <= F["ld"][t, j] + 1e-9:
                continue   # 停牌／開盤跌停：明天再賣
            close_pos(j, t, Oa[t, j], why)
            pend_sell.pop(j)
            blocked.add(j)
        buys = set(pend_buy)
        if first_open or not p["tech"]:
            if not p["tech"] and first_open:
                buys |= set(plan)
        first_open = False
        pend_buy = set()
        nav = cash + sum(q["val"] for q in pos.values())
        for j in sorted(buys, key=lambda j: -plan.get(j, {}).get("w", 0)):
            if j in pos or j not in plan or j in blocked:
                continue
            if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] >= F["lu"][t, j] - 1e-9:
                if p["tech"]:
                    continue          # 漲停買不到：等下一個買訊
                pend_buy.add(j)       # 不用技術面：隔天再買
                continue
            amt = min(cash, nav * plan[j]["w"])
            if amt <= nav * 0.005:
                continue
            cash -= amt
            pl = plan[j]
            L = pl["L"]
            pos[j] = {"t": t, "amt": amt, "val": amt * (1 - cst / 2), "last": Oa[t, j], "px": Oa[t, j], "pk": Oa[t, j],
                      "L": L, "tgt": pl["tgt"], "R": pl["R"]}
        # 2 收盤：估值、出場訊號（隔天開盤賣）
        for j in list(pos):
            q = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]):
                continue
            q["val"] *= A[t, j] / q["last"]
            q["last"] = A[t, j]
            q["pk"] = max(q["pk"], A[t, j])
            if j in pend_sell:
                continue
            if q["L"] is not None:
                base = q["px"] if p["stop"] == "fix10" else q["pk"]
                if A[t, j] <= base * (1 - q["L"]):
                    pend_sell[j] = "滾動停損" if p["stop"] != "fix10" else "停損 −10%"
                    continue
            if p["tp"] and np.isfinite(q["tgt"]) and A[t, j] >= q["tgt"]:
                pend_sell[j] = "到目標價（知足）"
                continue
            if p["tsell"] and (T_["s1"][t, j] or T_["s2"][t, j] or T_["s3"][t, j]):
                pend_sell[j] = ("技術賣訊：盤整上緣爆量沒創高" if T_["s1"][t, j] else
                                "技術賣訊：向上跳空缺口回補" if T_["s2"][t, j] else "技術賣訊：均線壓力爆量過不去")
                continue
            if mg_bad(t, j):
                pend_sell[j] = "籌碼賣訊：融資暴增跌破 20 日線"
        nav = cash + sum(q["val"] for q in pos.values())
        eq[days[t]] = nav
        expo[days[t]] = (nav - cash) / nav if nav > 0 else 0.0
        # 3 月底：重算好球帶
        if t in FT and t + 1 < len(days):
            rows = FT[t]
            cand = []
            for j, x in rows.items():
                if x["n"] < p["need"] or not np.isfinite(x["R"]) or x["R"] <= 0:
                    continue
                if p["grp"] and x["grp"] < 0.30:
                    continue
                L = stop_of(p, x["R"], j, t)
                ev = ev_of(p, x["R"], L)
                if ev <= 0:
                    continue
                cand.append((ev, j, x, L))
            if rng is not None:
                # 隨機對照：同樣檔數，從股池（市值 ≥ 50 億）隨機挑，目標價和停損套用名單的中位數
                n_c = min(len(cand), p["N"])
                Rm = float(np.median([c[2]["R"] for c in cand])) if cand else 0.3
                pool = [j for j, x in rows.items()]
                pick = [int(x) for x in rng.permutation(pool)[:n_c]]
                Lm = min(0.30, max(0.05, Rm / 3))
                cand = [(ev_of(p, Rm, Lm), j, {**rows[j], "R": Rm, "tgt": G["A"][t, j] * (1 + Rm)}, Lm) for j in pick]
            cand.sort(key=lambda c: -c[0])
            top = cand[:p["N"]]
            tops = {c[1] for c in top}
            # 權重：EV ÷ 總和，單一檔上限 cap（超過的分給其他檔）；等權另測
            if top:
                if p["wt"] == "eq":
                    w = np.full(len(top), 1.0 / max(len(top), 1))
                else:
                    ev_ = np.array([c[0] for c in top])
                    w = ev_ / ev_.sum()
                cap = p["cap"]
                for _ in range(20):
                    over = w > cap + 1e-12
                    if not over.any():
                        break
                    ex = (w[over] - cap).sum()
                    w[over] = cap
                    rest = ~over & (w < cap)
                    if not rest.any():
                        break
                    w[rest] += ex * w[rest] / w[rest].sum()
                w = np.minimum(w, cap)
            plan = {c[1]: {"w": float(wi), "R": c[2]["R"], "L": c[3], "tgt": float(c[2]["tgt"]), "ev": c[0]} for c, wi in zip(top, w)} if top else {}
            picks[days[t]] = [[G["codes"][c[1]], round(float(wi), 4), round(c[2]["R"], 3), round(c[0], 3)] for c, wi in zip(top, w)] if top else []
            blocked = set()
            first_open = True
            # 持股的月底檢查：理由消失 → 找到更好的 → 更新目標價
            for j in list(pos):
                if j in pend_sell:
                    continue
                x = rows.get(j)
                if x is None or x["n"] < p["need"]:
                    pend_sell[j] = "理由消失（基本面條件不符）"
                    continue
                if p["tp"] and np.isfinite(x["R"]) and x["R"] <= 0:
                    pend_sell[j] = "到目標價（知足）"
                    continue
                if p["swap"] and j not in tops and len(top) >= p["N"]:
                    pend_sell[j] = "找到更好的標的（掉出期望值前 N 名）"
                    continue
                if np.isfinite(x["tgt"]):
                    pos[j]["tgt"] = x["tgt"]
        # 4 收盤買訊（名單內、沒持有）→ 隔天開盤買
        if p["tech"] and plan:
            for j in plan:
                if j in pos or j in blocked:
                    continue
                if T_["buy"][t, j] and not mg_bad(t, j):
                    pend_buy.add(j)
    tl = len(days) - 1
    nav = cash + sum(q["val"] for q in pos.values())
    open_ = [{"code": G["codes"][j], "name": names.get(G["codes"][j], ""), "in": days[q["t"]],
              "ret": float(q["val"] * (1 - cst / 2) / q["amt"] - 1), "w": float(q["val"] / nav) if nav > 0 else None,
              "tgt": q["tgt"], "stop": (q["pk"] * (1 - q["L"]) if q["L"] is not None else None)} for j, q in pos.items()]
    return Result(eq=eq, trades=trades, expo=expo, extra={"picks": picks, "open": open_, "curves": dict(W._BENCH), "last": days[tl],
                                                           "plan": {G["codes"][j]: v for j, v in plan.items()}})


# ---------------- 報告 ----------------

def _px(x):
    return "—" if x is None or not np.isfinite(x) else f"{x:.1f}"


VARIANTS = [
    ("原版", "照書（基本面 4 條全過＋好球帶前 10 檔＋技術買點＋滾動停損＋知足＋質性停損）", {}),
    ("技術面", "不用技術面（月初開盤直接買）", {"tech": 0}),
    ("技術面", "爆量門檻改書上的 5 倍", {"vx": 5.0}),
    ("技術面", "不用技術賣訊", {"tsell": 0}),
    ("好球帶", "勝率改用樣本內歷史命中率", {"win": "hist"}),
    ("好球帶", "單一檔上限 10%（資產配比）", {"cap": 0.10}),
    ("好球帶", "等權（不依期望值）", {"wt": "eq"}),
    ("好球帶", "持股 5 檔", {"N": 5}),
    ("好球帶", "持股 20 檔", {"N": 20}),
    ("停損", "波動度調整停損（對台積電）", {"stop": "vol"}),
    ("停損", "固定停損 −10%", {"stop": "fix10"}),
    ("停損", "不停損", {"stop": "none"}),
    ("停損", "不用知足（到目標價不賣）", {"tp": 0}),
    ("停損", "不換更好的標的", {"swap": 0}),
    ("基本面", "條件放寬：4 條過 3 條", {"need": 3}),
    ("基本面", "加上同族群一起創新高（第 124 頁）", {"grp": 1}),
    ("籌碼", "融資暴增跌破 20 日線不買、要賣", {"mg": 1}),
]


def main():
    import research_newstrat_lib as N_
    from bt import Spec
    from bt import validate as V
    REV, INC, CUM, IND, NAME, qfiles = W._fund()
    FT = fund3()
    print(f"月底數 {len(FT)}；季報 {qfiles[0] if qfiles else '—'}～{qfiles[-1] if qfiles else '—'}", flush=True)
    npass = [sum(1 for x in r.values() if x["n"] >= 4 and np.isfinite(x["R"]) and x["R"] > 0) for r in FT.values()]
    print(f"每月通過 4 條＋R>0：中位 {np.median(npass):.0f} 檔、最少 {min(npass)}、最多 {max(npass)}", flush=True)
    bc = W.bench_curves("2015-01-01")
    b50 = bc.get("0050（還原含息）")
    if b50:
        W._BENCH["0050（還原含息）"] = b50
    rows, res = [], {}
    f1 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    for g, nm, o in VARIANTS:
        r = run(o)
        res[nm] = r
        m, a, b = V.metrics(r) or {}, V.metrics(r, None, IS_END) or {}, V.metrics(r, "2021-01-01") or {}
        t = m.get("trades") or {}
        ex = np.mean(list(r.expo.values())) if r.expo else None
        rows.append({"g": g, "name": nm, "p": o, "sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"),
                     "avg": t.get("avg"), "med": t.get("med"), "win": t.get("win"), "n": t.get("n"), "hold": t.get("holdAvg"),
                     "is": a.get("sharpe"), "oos": b.get("sharpe"), "oosAnn": V.annual(b), "expo": ex})
        print(f"{nm:44s} 夏普 {f1(m.get('sharpe'))} 年化 {f1(V.annual(m), 1)}% DD {f1(m.get('mdd'), 1)}% 筆 {t.get('n')} "
              f"每筆 {f1(t.get('avg'))}% 資金使用 {f1((ex or 0) * 100, 0)}% 樣本內 {f1(a.get('sharpe'))} 樣本外 {f1(b.get('sharpe'))}", flush=True)
    base = res[VARIANTS[0][1]]
    hw = hist_win(BASE)
    # 出場原因統計
    why = defaultdict(list)
    for x in base.trades:
        why[x["why"]].append(x["ret"])
    why_md = "\n".join(f"| {k} | {len(v)} | {np.mean(v) * 100:+.2f}% | {np.mean(np.array(v) > 0) * 100:.0f}% |"
                       for k, v in sorted(why.items(), key=lambda kv: -len(kv[1])))
    curves = {"照書（原版）": base.eq, "不用技術面": res["不用技術面（月初開盤直接買）"].eq, **({"0050（還原含息）": b50} if b50 else {}),
              "加權指數（不含息）": bc.get("加權指數（不含息）")}
    if b50:
        curves["0050 70%＋照書 30%"] = W._blend(base.eq, b50, 0.3)
    st = {k: {"all": W._stats(v), "is": W._stats(v, None, IS_END), "oos": W._stats(v, "2021-01-01")} for k, v in curves.items() if v}
    tbl = "\n".join(f"| {r['g']} | {r['name']} | {f1(r['sharpe'])} | {f1(r['ann'], 1)}% | {f1(r['mdd'], 1)}% | {f1(r['avg'])}%（中位 {f1(r['med'])}%）／{f1(r['win'], 0)}% | "
                    f"{r['n']} | {f1(r['hold'], 0)} | {f1((r['expo'] or 0) * 100, 0)}% | {f1(r['is'])} | {f1(r['oos'])}（年化 {f1(r['oosAnn'], 1)}%） |" for r in rows)
    btbl = "\n".join(f"| {k} | {v['all']['cum']:+.0f}% | {v['all']['ann']:+.1f}% | {v['all']['sharpe'] or 0:.2f} | {v['all']['mdd']:.1f}% | "
                     f"{(v['is'] or {}).get('ann', float('nan')):+.1f}%／{(v['is'] or {}).get('sharpe') or 0:.2f} | {(v['oos'] or {}).get('ann', float('nan')):+.1f}%／{(v['oos'] or {}).get('sharpe') or 0:.2f} |"
                     for k, v in st.items() if v["all"])
    # 逐年
    yr = {}
    for k, v in curves.items():
        if not v:
            continue
        ds = sorted(v)
        yy = {}
        for d in ds:
            yy.setdefault(d[:4], [v[d], v[d]])[1] = v[d]
        prev, oy = None, {}
        for y in sorted(yy):
            a0 = prev if prev is not None else yy[y][0]
            oy[y] = (yy[y][1] / a0 - 1) * 100
            prev = yy[y][1]
        yr[k] = oy
    ytbl = "| 年 | " + " | ".join(yr) + " |\n|---|" + "---|" * len(yr) + "\n" + "\n".join(
        f"| {y} | " + " | ".join(f"{yr[k].get(y, float('nan')):+.0f}%" for k in yr) + " |" for y in sorted(yr["照書（原版）"]))
    # 比較圖
    cmp_md = ""
    from bt import report as RP
    plt = RP.plt_setup()
    if plt is not None:
        import datetime as _dt
        fig, ax = plt.subplots(2, 1, figsize=(10, 7.5), gridspec_kw={"height_ratios": [3, 1.4]})
        for k, v in curves.items():
            if not v:
                continue
            xs = sorted(v)
            y = np.array([v[d] / v[xs[0]] for d in xs])
            X = [_dt.date.fromisoformat(d) for d in xs]
            lw = 2.0 if k in ("照書（原版）", "0050（還原含息）") else 1.1
            ax[0].plot(X, y, lw=lw, label=k)
            ax[1].plot(X, (y / np.maximum.accumulate(y) - 1) * 100, lw=lw, label=k)
        ax[0].set_yscale("log")
        RP.logfmt(ax[0])
        ax[0].set_title("贏勢股第三輪（照書隱者模式）vs 0050 含息（起點＝1，對數刻度）")
        ax[0].legend(fontsize=8, loc="upper left")
        ax[1].set_title("回撤（%）")
        for a_ in ax:
            a_.grid(alpha=0.3)
            a_.axvline(_dt.date.fromisoformat(IS_END), color="#d29922", ls="--", lw=1)
        fig.tight_layout()
        (RP.DOCS / "img").mkdir(parents=True, exist_ok=True)
        fig.savefig(RP.DOCS / "img" / "sw_winner_v3_compare.png", dpi=110)
        plt.close(fig)
        cmp_md = "\n\n![照書、不用技術面、0050 含息、核心＋衛星](img/sw_winner_v3_compare.png)"
    op = base.extra["open"]
    hold_md = ("\n\n## 目前持股（" + base.extra["last"] + " 收盤）\n\n| 代號 | 名稱 | 進場日 | 未實現（扣成本） | 占資金 | 目標價 | 停損價 |\n|---|---|---|---|---|---|---|\n"
               + "\n".join(f"| {o['code']} | {o['name']} | {o['in']} | {o['ret'] * 100:+.1f}% | {(o['w'] or 0) * 100:.1f}% | "
                           f"{o['tgt']:.1f} | {_px(o['stop'])} |"
                           for o in sorted(op, key=lambda o: -(o['w'] or 0)))) if op else "\n\n## 目前持股\n\n（空手）"
    plan = base.extra.get("plan") or {}
    plan_md = ("\n\n## 本月好球帶名單（等技術買點）\n\n| 代號 | 名稱 | 報酬率 R | 停損 L | 期望值 | 目標比重 | 目標價（還原價） |\n|---|---|---|---|---|---|---|\n"
               + "\n".join(f"| {c} | {NAME.get(c, '')} | {v['R'] * 100:+.0f}% | {(v['L'] or 0) * 100:.0f}% | {v['ev'] * 100:+.1f}% | {v['w'] * 100:.1f}% | {v['tgt']:.1f} |"
                           for c, v in sorted(plan.items(), key=lambda kv: -kv[1]["w"]))) if plan else ""
    W.WDIR().mkdir(parents=True, exist_ok=True)
    (W.WDIR() / "v3_holdings.json").write_text(json.dumps({"picks": base.extra["picks"], "open": op, "plan": plan, "asof": base.extra["last"]},
                                                          ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    (W.WDIR() / "v3.json").write_text(json.dumps({"rows": rows, "curves_stats": st, "yearly": yr, "hist_win": hw,
                                                  "npass": {"median": float(np.median(npass)), "min": min(npass), "max": max(npass)},
                                                  "why": {k: [len(v), float(np.mean(v))] for k, v in why.items()}},
                                                 ensure_ascii=False, default=float, indent=1), encoding="utf-8")
    # 歷史案例
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {NAME.get(x['code'], '')} {x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%（{x['hold']} 天）" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {NAME.get(x['code'], '')} {x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%（{x['hold']} 天）" for x in tr[:5]]
    cnt = Counter(x["code"] for x in base.trades)
    cases.append("最常買：" + "、".join(f"{c} {NAME.get(c, '')}（{n} 次）" for c, n in cnt.most_common(12)))
    o50 = (st.get("0050（還原含息）") or {}).get("all") or {}
    ob = st["照書（原版）"]["all"]
    beat = ob["ann"] > o50.get("ann", 99) or (ob["sharpe"] or 0) > (o50.get("sharpe") or 9)
    concl = (f"照書做的隱者模式全期年化 {ob['ann']:+.1f}%、夏普 {ob['sharpe'] or 0:.2f}、最大回撤 {ob['mdd']:.1f}%；"
             f"0050 含息 {o50.get('ann', float('nan')):+.1f}%、{o50.get('sharpe') or 0:.2f}、{o50.get('mdd', float('nan')):.1f}%。"
             + ("報酬或夏普贏 0050，門檻判定看第 5 節。" if beat else "仍然輸 0050，不建議取代 0050。"))
    SPEC = Spec(
        id="sw_winner_v3", name="贏勢股第三輪：照書隱者模式（基本面選股＋好球帶期望值＋技術買點＋書的停損）", kind="swing",
        idea="照《隱市致富地圖》完整流程：每月底用財務條件（營收、淨利成長高於產業，毛利率、淨利率連續上升，市值 ≥ 50 億）找贏勢股，"
             "用「預估 EPS × 同業本益比」算目標價，期望值＝報酬率×勝率−虧損率×敗率，留期望值前 10 檔、依期望值配比重；"
             "名單出來後等技術買點（盤整下緣量縮、跳空回補、均線支撐爆量）才買；滾動停損（期望報酬 ÷ 3）、到目標價知足賣、"
             "理由消失／技術賣訊／找到更好的就換。",
        economics="誰虧錢給你：對基本面改善反應慢、又在技術面恐慌點賣出的人；為什麼沒被套利掉：基本面要等月營收和季報、"
                  "目標價需要估值判斷，大型法人換股慢；什麼情況會失效：用歷史數字當預估（景氣循環高點的成長和本益比都最好看）、"
                  "月營收動能擁擠、技術訊號被做出來。",
        hypothesis="照書三面合一（基本面選股、技術面找價位、停損）比前兩輪的月底排名更好，並贏 0050 含息",
        universe="上市櫃普通股（不含金融）、市值 ≥ 50 億（收盤 × 股本，股本＝累計淨利÷EPS）、收盤 ≥ 10 元、有月營收和近 8 季財報",
        entry="月底收盤算好球帶名單（期望值 > 0 前 10 檔）；那個月內收盤出現技術買點 → 隔天開盤買到目標比重（開盤漲停買不到）",
        exit="收盤判斷、隔天開盤賣：滾動停損、到目標價、技術賣訊；月底：基本面條件不符、掉出期望值前 10 名",
        stop="滾動停損：持有後最高收盤回落「報酬率 ÷ 3」（5%～30%）；另測波動度調整、固定 −10%、不停損",
        sizing="比重＝期望值 ÷ 前 10 檔期望值總和，單一檔 ≤ 20%；買進後不再平衡；沒買到的比重放現金",
        execution="月營收只用到上個月（10 日前公布）、季報只用法定期限已過的季；技術訊號收盤算、隔天開盤成交（決策延遲 1 天）",
        data=["data/research/winner/income（2013Q1～2023Q2）＋data/fund/income（2023Q3 起）",
              "data/research/revenue_hist.json＋data/fund/revenue（月營收 2011 起）",
              "data/research/yahoo_adj（還原日線、量）；融資：margin_stock_hist（2013～2021-11）＋margin_stock_recent（2021-11 起）"],
        start="2015-01-01", is_end=IS_END, params=dict(BASE),
        grid={"N": [5, 10, 20], "cap": [0.10, 0.20, 0.30]},
        cost="stock_swing", capital_note="最多 10 檔、單一檔 ≤ 20%；100 萬本金每檔約 5～20 萬", script="scripts/research_winner3.py",
        oos_clean=False,
        notes=["規則照書、在跑結果前寫死；但作者看過前兩輪全期結果 → 樣本外不算乾淨",
               "預估數字用歷史代理（近 3 個月營收年增、近四季 EPS），不是書要的法說會／券商預估",
               "勝率預設 50%（書）；歷史命中率版只用樣本內估計"])
    texts = {"conclusion": concl,
             "opt": [(r["name"] + "（已測）", f"夏普 {f1(r['sharpe'])}、年化 {f1(r['ann'], 1)}%、DD {f1(r['mdd'], 1)}%、樣本內 {f1(r['is'])}／樣本外 {f1(r['oos'])}")
                     for r in rows[1:]]
                    + [("法說會／券商預估（書要的未來數字）", "未測：沒有歷史資料（券商共識要付費）"),
                       ("券商分點買賣超（找最會抓時機的分點）", "未測：只有約 110 天資料"),
                       ("內部人申報、庫藏股、前 10 大股東", "未測：沒有可回測的歷史檔"),
                       ("三大法人「不曾持股卻開始大買」", "未測：要補抓 10 年 T86（約 2.5 小時）")],
             "app": "研究，沒上線、沒推播。",
             "cases": cases,
             "extra_md": "## 每條規則拿掉或換掉的結果（其他規則不變）\n\n"
                         "| 群組 | 變體 | 夏普 | 年化 | DD | 每筆／勝率 | 筆數 | 平均持有 | 資金使用 | 樣本內夏普 | 樣本外夏普 |\n|---|---|---|---|---|---|---|---|---|---|---|\n" + tbl
                         + f"\n\n每月通過基本面 4 條且 R > 0 的檔數：中位 {np.median(npass):.0f}、最少 {min(npass)}、最多 {max(npass)}。"
                         + f"\n\n樣本內歷史命中率（{hw.get('n')} 筆）：R 三分位切點 {', '.join(f'{c * 100:.0f}%' for c in hw['cuts'])}，"
                           f"勝率依序 {', '.join(f'{x * 100:.0f}%' for x in hw['p'])}（整體 {hw.get('all', float('nan')) * 100:.0f}%）"
                         + "\n\n## 出場原因（照書原版）\n\n| 原因 | 筆數 | 平均報酬 | 勝率 |\n|---|---|---|---|\n" + why_md
                         + "\n\n## 和 0050 比較\n\n| 組合 | 全期累積 | 年化 | 夏普 | DD | 樣本內 年化／夏普 | 樣本外 年化／夏普 |\n|---|---|---|---|---|---|---|\n" + btbl
                         + "\n\n逐年報酬：\n\n" + ytbl + cmp_md + hold_md + plan_md
                         + "\n\n每月名單：`data/research/winner/v3_holdings.json`；逐筆進出：`data/research/reports/sw_winner_v3_trades.csv`"}
    N_.main_for(SPEC, run, texts, N_.data_check_px,
                "只有現在還掛牌的股票（存活者偏差，康友這種下市股不在資料裡 → 實際會比回測差）；產業別用現在的分類；"
                "股本用累計淨利÷EPS 估；季報用當時申報數字", walk=True)


if __name__ == "__main__":
    main()
