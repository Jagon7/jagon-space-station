#!/usr/bin/env python3
"""
類股一起轉強的跌深反彈（sw_grouprb；2026-12-23 使用者要求，例：所羅門、啟碁、昇達科；只研究，不改上線設定）

定義（看結果前寫死；除了今天的價、量，其他條件都用昨天收盤以前的資料，前一晚就能列觀察名單）：
  跌深    到昨天為止 20 天內，收盤離 250 日最高收盤最遠時 ≤ −dd；今天收盤離 250 日高仍 ≥ 10%（和量價齊揚的一年新高分開）
  自己轉強 今天收漲、收盤 ≥ 前 20 天最低收盤 ×(1＋up)；bo=20 時還要過前 20 天最高收盤；今天量 ≥ m × 前 20 日均量
  類股轉強 昨天收盤：同類股票裡「站上 20 日線而且 10 天漲」的比例 ≥ br、同類 10 天平均漲幅 − 全市場等權 ≥ gx、
          過去 20 天內這個比例曾經 ≤ 30%（原本是弱的，才叫轉強）
  同類股票 peer＝每月初用「過去 120 天扣掉大盤後的日報酬相關」找最像的 10 檔（只用當時資料，沒有後見之明）← 主版本
          mdj＝MoneyDJ 概念股（現在的名單，有後見偏差，只當對照）；off＝官方產業別（現在的分類）
進出場：收盤買（收漲停買不到）；出場條件收盤判斷、隔天開盤賣（使用者原則：買收盤、賣早盤）
子命令（輸出在 data/research/groupreb/）：
  scan    ① 事件統計、拆條件、同型態失敗比例 ② 樣本內（≤ 2019）選參數
  layer   第二輪：17 層條件單層＋兩兩交叉，找哪一種跌深反彈會續漲
  round3  第三輪：類股轉強時，買跌深的還是離一年高近的
  round4  第四輪：把第二輪最壞的三個條件反過來當濾網，整套驗證
  round5  第五輪：只在大盤離一年高 10% 以上時做，並拆出多少是大盤反彈
  report  採用版跑八步驗證、10 個優化點、十輪攻防數字 → docs/research/sw_grouprb.md
用法：python scripts/research_rebound_group.py scan（yahoo_adj 只有 Actions 有：research.yml job=study）
"""
from __future__ import annotations

import itertools
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import theme_groups as tg  # noqa: E402
from bt import Result, costs  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
P_ = N.P
OUTD = P_.DATA / "research" / "groupreb"
IS_END, START = "2019-12-31", "2012-06-01"
DAYS = np.array(G["days"])
T, S = G["A"].shape
CI = {c: j for j, c in enumerate(G["codes"])}
BASE = {"kind": "peer", "dd": 0.3, "up": 0.15, "bo": 20, "m": 1.5, "br": 0.6, "gx": 0.03, "fresh": 1, "far": 0.1,
        "exit": "ma20", "H": 60, "stop": 0.0, "N": 10, "rank": "val", "entry": "close", "vmin": 5e7, "gate": 0}
CASES = {"2359": "所羅門", "6285": "啟碁", "3491": "昇達科"}
_C: dict = {}


def b(x):
    return np.nan_to_num(x, nan=False).astype(bool)


def sh(x, k=1):
    y = np.full(x.shape, np.nan)
    y[k:] = x[:-k]
    return y


def feats():
    """自己這檔的欄位（_y＝到昨天為止）"""
    if "hi250_y" in _C:
        return _C
    F, A = N.feats(), G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        hi = P_.rmax(A, 250, 200)                                  # 到昨天為止 250 日最高收盤
        hin = np.fmax(hi, A)
        dd = A / hin - 1
        dlow = P_.rmin(dd, 20, 15)                                 # 到昨天為止 20 天內最深的跌幅
        lo20 = P_.rmin(A, 20, 15)
        r10 = A / sh(A, 10) - 1
        liq = b(F["val20"] >= 2e7) & ~G["BAD"]
        mk10 = np.nanmean(np.where(liq, r10, np.nan), axis=1)      # 全市場等權 10 天
        up = np.where(np.isfinite(r10) & np.isfinite(F["ma20"]), (A > F["ma20"]) & (r10 > 0), np.nan).astype(float)
    _C.update(hi250_y=hi, dd=dd, dlow=dlow, lo20=lo20, r10=r10, mk10=mk10, up=up, liq=liq)
    return _C


def peers(K=10, win=120, cmin=0.2):
    """每月第一個交易日重算：過去 win 天（到前一天）扣掉全市場等權後的日報酬相關，取最像的 K 檔（相關 ≥ cmin、至少 5 檔）
    回傳 {月初 t: (S, K) 代號索引，沒有＝−1}"""
    key = ("peers", K, win)
    if key in _C:
        return _C[key]
    X = feats()
    F, A = N.feats(), G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = A / sh(A) - 1
    r = np.where(G["BAD"] | (np.abs(r) > 0.105), np.nan, r)
    r = r - np.nanmean(np.where(X["liq"], r, np.nan), axis=1)[:, None]
    out = {}
    for t in range(win + 21, T):
        if DAYS[t][:7] == DAYS[t - 1][:7]:
            continue
        w = r[t - win:t]
        ok = np.flatnonzero((np.isfinite(w).sum(0) >= win * 0.85) & (F["val20"][t - 1] >= 2e7))
        z = np.nan_to_num(w[:, ok] - np.nanmean(w[:, ok], 0))
        z /= np.sqrt((z ** 2).sum(0)) + 1e-12
        cm = z.T @ z
        np.fill_diagonal(cm, -9)
        o = np.argsort(-cm, axis=1)[:, :K]
        v = np.take_along_axis(cm, o, 1)
        idx = np.full((S, K), -1)
        idx[ok] = np.where(v >= cmin, ok[o], -1)
        idx[(idx >= 0).sum(1) < 5] = -1
        out[t] = idx
    _C[key] = out
    return out


def members(kind):
    if kind == "mdj":
        g = tg.groups(clean=True)
    else:
        g = {}
        for c, n in tg._official(P_.DATA).items():
            g.setdefault(n, []).append(c)
    r = {}
    for n, cs in g.items():
        js = [CI[c] for c in cs if c in CI]
        if len(js) >= 5:
            r[n] = np.array(js)
    return r


def gfeat(kind):
    """每檔股票的同類狀態（當天收盤）：br 轉強比例、gx 同類 10 天平均 − 全市場、gd 同類離一年高的中位數；清單類的一檔屬於很多族群 → 回傳族群矩陣"""
    if ("g", kind) in _C:
        return _C["g", kind]
    X = feats()
    up, r10, dd = X["up"], X["r10"], X["dd"]
    if kind.startswith("peer") or kind.startswith("shuf"):
        K = int(kind[4:] or 10) if kind.startswith("peer") else 10
        PR = peers(K)
        br, gx, gd = (np.full((T, S), np.nan) for _ in range(3))
        ts = sorted(PR)
        rng = np.random.default_rng(7)
        for a, z in zip(ts, ts[1:] + [T]):
            idx = PR[a]
            ok = np.flatnonzero((idx >= 0).any(1))
            q = idx[ok]
            if kind.startswith("shuf"):                             # 安慰劑：同樣條件，但「同類」換成隨機股票
                q = np.where(q >= 0, rng.permutation(ok)[rng.integers(0, len(ok), q.shape)], -1)
            for t in range(a, z):
                with np.errstate(invalid="ignore"):
                    br[t, ok] = np.nanmean(np.where(q >= 0, up[t][q], np.nan), 1)
                    gx[t, ok] = np.nanmean(np.where(q >= 0, r10[t][q], np.nan), 1) - X["mk10"][t]
                    gd[t, ok] = np.nanmedian(np.where(q >= 0, dd[t][q], np.nan), 1)
        _C["g", kind] = (None, br, gx, gd)
    else:
        M = members(kind)
        nm = sorted(M)
        br, gx, gd = (np.full((T, len(nm)), np.nan) for _ in range(3))
        for i, n in enumerate(nm):
            js = M[n]
            w = np.where(X["liq"][:, js], 1.0, np.nan)              # 有成交量的成員才算
            k = np.nansum(w, 1) >= 4
            br[k, i] = np.nanmean((up[:, js] * w)[k], 1)
            gx[k, i] = np.nanmean((r10[:, js] * w)[k], 1) - X["mk10"][k]
            gd[k, i] = np.nanmedian((dd[:, js] * w)[k], 1)
        _C["g", kind] = ([M[n] for n in nm], br, gx, gd)
    return _C["g", kind]


def gcond(p):
    """類股轉強（用昨天收盤）→ (T, S) 布林；類股強度分數（排序用）"""
    key = ("gc", p["kind"], p["br"], p["gx"], p["fresh"])
    if key in _C:
        return _C[key]
    M, br, gx, _ = gfeat(p["kind"])
    with np.errstate(invalid="ignore"):
        c = (br >= p["br"]) & (gx >= p["gx"])
        if p["fresh"]:
            c &= P_.rmin(br, 20, 10) <= 0.3
    if M is not None:
        z, sc = np.zeros((T, S), bool), np.full((T, S), np.nan)
        for i, js in enumerate(M):
            z[:, js] |= c[:, [i]]
            sc[:, js] = np.fmax(sc[:, js], np.where(c[:, [i]], gx[:, [i]], np.nan))
        c, gx = z, sc
    c = np.vstack([np.zeros((1, S), bool), c[:-1]])
    _C[key] = (c, sh(gx))
    return _C[key]


def deep(p):
    X = feats()
    with np.errstate(invalid="ignore"):
        return b((X["dlow"] <= -p["dd"]) & (G["A"] <= X["hi250_y"] * (1 - p["far"])) & (G["VAL"] >= p["vmin"]) & (G["C"] >= 10)) & ~G["BAD"]


def own(p):
    """自己轉強（今天的價、量）"""
    X, F = feats(), N.feats()
    with np.errstate(invalid="ignore"):
        s = (F["r1"] > 0) & (G["A"] >= X["lo20"] * (1 + p["up"]))
        if p["bo"]:
            s &= G["A"] > F["hi20"]
        if p["m"]:
            s &= G["V"] >= p["m"] * F["v20p"]
    return b(s)


def raw(p, use=("own", "grp")):
    s = deep(p)
    if "own" in use:
        s = s & own(p)
    if "grp" in use:
        s = s & gcond(p)[0]
    return s


def first(s, k=1):
    o = s.copy()
    for i in range(1, k + 1):
        o[i:] &= ~s[:-i]
    return o


def score(p):
    X, F, n = feats(), N.feats(), p["rank"]
    if n.startswith("rand"):
        return np.random.default_rng(int(n[4:])).random((T, S))
    with np.errstate(invalid="ignore", divide="ignore"):
        s = {"val": lambda: G["VAL"], "small": lambda: -F["val20"], "vr": lambda: G["V"] / F["v20p"], "deep": lambda: -X["dlow"],
             "strong": lambda: G["A"] / X["lo20"], "weak": lambda: -G["A"] / X["lo20"], "grp": lambda: gcond(p)[1]}[n]()
    return np.nan_to_num(s, nan=-1e18)


def xout(p):
    """收盤判斷的出場條件（隔天開盤賣）"""
    F, X = N.feats(), feats()
    e = p["exit"]
    with np.errstate(invalid="ignore"):
        if e.startswith("ma"):
            return b(G["A"] < F[e])
        if e == "grp":                                              # 同類轉弱比例掉到 40% 以下
            _, br, _, _ = gfeat(p["kind"])
            return b(br <= 0.4)
        if e == "hi":                                               # 回到一年高附近（反彈完成）或跌破 20 日線
            return b((G["A"] < F["ma20"]) | (G["A"] >= X["hi250_y"] * 0.98))
    return np.zeros((T, S), bool)


def gate_mask():
    g = b(G["TW"] > N.feats()["tw_ma60"])
    return np.r_[False, g[:-1]]                                     # 收盤前下單，只能用昨天的大盤


def sim(p, cost_mult=1.0, seed=None, start=START, sig=None, slip=0.0, sc=None, pool=None, px=None):
    """N 格等權複利。entry close：t 收盤買（收漲停買不到）；open：t+1 開盤買（開盤漲停買不到）；lag：t 收盤算出訊號、t+1 收盤才買
    出場：收盤判斷 → 隔天開盤賣；抱滿 H 天隔天開盤賣；stop：進場價 −x 盤中觸價（跳空用開盤價）；跌停順延
    px={(t,j): 還原買價}：指定買價（1 分 K 驗證用）"""
    O, Lw, C, A, K, BAD, F = G["O"], G["L"], G["C"], G["A"], G["K"], G["BAD"], N.feats()
    sig = first(raw(p)) if sig is None else sig
    sc = score(p) if sc is None else sc
    xo = xout(p)
    gt = gate_mask() if p["gate"] else None
    cst = costs.cost("stock_swing", cost_mult) + 2 * slip
    t0 = int(np.searchsorted(DAYS, start))
    rng = np.random.default_rng(seed) if seed is not None else None
    pool = N.liquid(False) if pool is None else pool
    cash, pos, eq, expo, tr, pend, miss = 1.0, {}, {}, {}, [], [], Counter()

    def buy(j, t, e):
        nonlocal cash
        tot = cash + sum(q["val"] for q in pos.values())
        amt = min(cash, tot / p["N"])
        if amt <= tot * 0.005:
            return
        cash -= amt
        pos[j] = {"t": t, "px": e, "amt": amt, "val": amt * (1 - cst / 2) * A[t, j] / e, "last": A[t, j], "out": None}

    def room(j):
        if len(pos) >= p["N"]:
            miss["格子滿了"] += 1
            return False
        return j not in pos

    for t in range(t0, T):
        for j in list(pos):                                         # 先處理賣出（開盤），空出來的格子當天收盤可用
            q = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]):
                continue
            oa, la, a = O[t, j] * K[t, j], Lw[t, j] * K[t, j], A[t, j]
            ex = why = None
            if q["out"] and O[t, j] > F["ld"][t, j] + 1e-9:
                ex, why = oa, q["out"]
            sp = q["px"] * (1 - p["stop"]) if p["stop"] else None
            if ex is None and sp and la <= sp:
                ex, why = (oa, "停損（跳空）") if oa <= sp else (sp, "停損")
                if C[t, j] <= F["ld"][t, j] + 1e-9 and ex <= F["ld"][t, j] * K[t, j]:
                    ex, q["out"] = None, "停損（跌停順延）"
            if ex is not None:
                v = q["val"] * ex / q["last"] * (1 - cst / 2)
                cash += v
                tr.append({"in": G["days"][q["t"]], "out": G["days"][t], "ret": float(v / q["amt"] - 1), "hold": int(t - q["t"]), "code": G["codes"][j], "why": why})
                del pos[j]
                continue
            q["val"] *= a / q["last"]
            q["last"] = a
            if not q["out"]:
                if xo[t, j]:
                    q["out"] = {"ma10": "跌破 10 日線", "ma20": "跌破 20 日線", "ma60": "跌破 60 日線", "grp": "類股轉弱"}.get(p["exit"], "出場條件")
                elif t - q["t"] >= p["H"] - 1:
                    q["out"] = f"抱滿 {p['H']} 天"
        for j in pend:                                              # 前一天的訊號
            if BAD[t, j] or not np.isfinite(A[t, j]) or not room(j):
                continue
            e, lim = (O[t, j], F["lu"][t, j]) if p["entry"] == "open" else (C[t, j], F["lu"][t, j])
            if e >= lim - 1e-9:
                miss["漲停買不到"] += 1
                continue
            buy(j, t, e * K[t, j])
        pend = []
        if gt is None or gt[t]:
            js = np.flatnonzero(sig[t] & ~BAD[t])
            if rng is not None and len(js):
                z = np.flatnonzero(pool[t])
                js = rng.choice(z, size=min(len(js), len(z)), replace=False) if len(z) else js[:0]
            else:
                js = js[np.argsort(-sc[t, js], kind="stable")]
            if p["entry"] in ("open", "lag"):
                pend = [int(j) for j in js]
            else:
                for j in map(int, js):
                    if px is None and C[t, j] >= F["lu"][t, j] - 1e-9:
                        miss["漲停買不到"] += 1
                        continue
                    if room(j):
                        buy(j, t, A[t, j] if px is None else px[t, j])
        nav = cash + sum(q["val"] for q in pos.values())
        eq[G["days"][t]] = nav
        expo[G["days"][t]] = 1 - cash / nav
    op = [{"code": G["codes"][j], "in": G["days"][q["t"]], "ret": float(q["val"] / q["amt"] - 1)} for j, q in pos.items()]
    return Result(eq=eq, trades=tr, expo=expo, extra={"open": op, "miss": dict(miss)})


def stats(r, a=None, z=None):
    m = V.metrics(r, a, z) or {}
    t = m.get("trades") or {}
    return {"ann": V.annual(m), "sharpe": m.get("sharpe"), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "med": t.get("med"),
            "win": t.get("win"), "hold": t.get("holdAvg"), "expo": m.get("expo")}


def tri(r):
    return {"all": stats(r), "IS": stats(r, START, IS_END), "OOS": stats(r, "2020-01-01")}


# ------------------------------------------------------------------ 事件統計
def fwd():
    if "fwd" in _C:
        return _C["fwd"]
    A, Oa, R = G["A"], G["O"] * G["K"], {}
    with np.errstate(invalid="ignore", divide="ignore"):
        for h in (1, 5, 10, 20, 40):
            x = np.full_like(A, np.nan)
            x[:-h] = A[h:] / A[:-h] - 1
            R[f"c{h}"] = x
        gap = np.full_like(A, np.nan)
        gap[:-1] = Oa[1:] / A[:-1] - 1
        R["隔天跳空"] = gap
        x = np.full_like(A, np.nan)
        x[:-20] = A[20:] / Oa[1:T - 19] - 1
        R["o20"] = x
        hi, lo = np.full_like(A, np.nan), np.full_like(A, np.nan)
        for h in range(1, 41):
            hi[:-h] = np.fmax(hi[:-h], A[h:])
            lo[:-h] = np.fmin(lo[:-h], A[h:])
        hi[-40:] = lo[-40:] = np.nan
        R["hi"], R["lo"] = hi / A - 1, lo / A - 1
        R["back"] = np.where(np.isfinite(hi), hi >= np.fmax(feats()["hi250_y"], A), np.nan)     # 40 天內回到一年高
    _C["fwd"] = R
    return R


def ev(sig, dp=None):
    """事件後報酬 %（收漲停買不到的不算）；ex＝減同日全市場股池平均、exd＝減同日「跌深」股票平均；t 值每天先平均、再用「月」分群（同月一起漲跌）
    大漲＝40 天內收盤最高 ≥ +30%；失敗＝40 天內收盤最低 ≤ −10% 且最高 < +10%"""
    R, F = fwd(), N.feats()
    U = N.liquid(False)
    D = deep(dp or BASE)
    ok = ~b(G["C"] >= F["lu"])
    out = {}
    for nm, per in (("IS", (DAYS >= START) & (DAYS <= IS_END)), ("OOS", DAYS > IS_END)):
        m = sig & per[:, None]
        row = {"n": int(m.sum()), "天數": int(m.any(1).sum()), "收漲停%": float((m & ~ok).sum() / max(1, m.sum()) * 100)}
        for k in ("隔天跳空", "c5", "c10", "c20", "c40", "o20"):
            x = R[k]
            q = m & ok & np.isfinite(x)
            if q.sum() < 20:
                continue
            d = np.flatnonzero(q.any(1))
            res = {"raw": float(x[q].mean() * 100), "med": float(np.median(x[q]) * 100), "win": float((x[q] > 0).mean() * 100)}
            for lab, u in (("ex", U), ("exd", D)):
                with np.errstate(invalid="ignore"):
                    base = np.array([np.nanmean(x[t, u[t]]) if u[t].any() else np.nan for t in d])
                y = np.array([x[t, q[t]].mean() for t in d]) - base
                g = np.isfinite(y)
                mon = np.array([DAYS[t][:7] for t in d])[g]
                mm = np.array([y[g][mon == u_].mean() for u_ in np.unique(mon)]) * 100
                res[lab] = float(np.nanmean(y) * 100)
                res[lab + "_t"] = float(mm.mean() / mm.std(ddof=1) * len(mm) ** 0.5) if len(mm) > 5 else None
            row[k] = res
        q = m & np.isfinite(R["hi"])
        if q.sum():
            row["大漲%"] = float((R["hi"][q] >= 0.3).mean() * 100)
            row["失敗%"] = float(((R["lo"][q] <= -0.1) & (R["hi"][q] < 0.1)).mean() * 100)
            row["回到一年高%"] = float(np.nanmean(R["back"][q]) * 100)
        out[nm] = row
    return out


def names():
    try:
        f = sorted((P_.DATA / "fund" / "revenue").glob("20*.json"))[-1]
        return {c: v[0] for c, v in json.loads(f.read_text(encoding="utf-8")).items() if isinstance(v, list)}
    except (IndexError, OSError, ValueError):
        return {}


def case(p, code, a="2026-10-15"):
    X, F = feats(), N.feats()
    j = CI.get(code)
    if j is None:
        return None
    s, o, g = raw(p), own(p), gcond(p)[0]
    _, br, gx, _ = gfeat("peer")
    t = T - 1
    PR = peers()
    pr = [G["codes"][i] for i in PR[max(PR)][j] if i >= 0]
    nm = names()
    return {"同類": [f"{c} {nm.get(c, '')}" for c in pr],
            "日": [[G["days"][t], round(float(G["C"][t, j]), 2), round(float(F["r1"][t, j] * 100), 1), round(float(X["dd"][t, j] * 100), 1),
                   round(float(G["A"][t, j] / X["lo20"][t, j] * 100 - 100), 1), round(float(G["V"][t, j] / F["v20p"][t, j]), 2),
                   None if np.isnan(br[t - 1, j]) else round(float(br[t - 1, j]), 2), None if np.isnan(gx[t - 1, j]) else round(float(gx[t - 1, j] * 100), 1),
                   bool(o[t, j]), bool(g[t, j]), bool(s[t, j])] for t in range(T) if DAYS[t] >= a and np.isfinite(G["C"][t, j])]}


def recent(p, n=15):
    s, nm = first(raw(p)), names()
    lu = b(G["C"] >= N.feats()["lu"])
    return [[G["days"][t], G["codes"][j], nm.get(G["codes"][j], ""), round(float(G["C"][t, j]), 2), bool(lu[t, j]), round(float(G["A"][T - 1, j] / G["A"][t, j] * 100 - 100), 1)]
            for t in range(T - n, T) for j in np.flatnonzero(s[t])]


GRID = {"dd": (0.25, 0.35), "up": (0.1, 0.2), "bo": (0, 20), "m": (0, 1.5), "br": (0.6, 0.8), "gx": (0.0, 0.05), "exit": ("ma10", "ma20", "none20")}


def fix(p):
    return {**p, "exit": "none", "H": int(p["exit"][4:])} if p["exit"].startswith("none") and p["exit"] != "none" else p


def scan():
    OUTD.mkdir(parents=True, exist_ok=True)
    res = {"asOf": G["days"][-1], "n股": S, "base": BASE}
    p = BASE
    # ① 拆條件：每拿掉一塊差多少；同類的三種定義＋安慰劑（隨機同類）
    E = {"跌深（基準）": ev(deep(p)), "跌深＋自己轉強": ev(first(raw(p, ("own",)))), "跌深＋類股轉強": ev(first(raw(p, ("grp",))))}
    noturn = raw(p, ("own",)) & ~gcond(p)[0]
    E["跌深＋自己轉強、類股沒轉強"] = ev(first(noturn))
    for k, lab in (("peer", "同類＝走勢最像 10 檔"), ("mdj", "同類＝MoneyDJ 概念股（現在名單）"), ("off", "同類＝官方產業別"), ("shuf", "安慰劑：隨機同類")):
        E[f"全部條件・{lab}"] = ev(first(raw({**p, "kind": k})))
        print(lab, json.dumps(E[f"全部條件・{lab}"], ensure_ascii=False)[:900], flush=True)
    res["ev"] = E
    # ② 所羅門型：20 天已漲 ≥ 45%、離一年高還有 ≥ 20% → 這時候才看到，後來怎麼樣
    F, X = N.feats(), feats()
    with np.errstate(invalid="ignore"):
        for th in (0.3, 0.45, 0.6):
            s = b((F["r20"] >= th) & (X["dd"] <= -0.2) & (G["VAL"] >= p["vmin"]) & (G["C"] >= 10)) & ~G["BAD"]
            res.setdefault("已大漲才看到", {})[f"20天漲≥{th:.0%}"] = ev(first(s, 10))
            ts, js = np.nonzero(first(s, 10))
            sg = raw(p)
            hit = [sg[max(0, t - 20):t, j].any() for t, j in zip(ts, js) if DAYS[t] >= START]
            res.setdefault("大漲前有訊號%", {})[f"20天漲≥{th:.0%}"] = [len(hit), float(np.mean(hit) * 100)]
    res["case"] = {c: case(p, c) for c in CASES}
    # ③ 樣本內挑參數：看每個參數值的「平均」夏普，不挑單一最高的一組
    rows = []
    for v in itertools.product(*GRID.values()):
        q = fix({**p, **dict(zip(GRID, v))})
        r = sim(q)
        rows.append({"v": dict(zip(GRID, v)), **tri(r)})
    res["grid"] = rows
    ch = {}
    for k, vs in GRID.items():
        res.setdefault("marg", {})[k] = {str(x): [float(np.nanmean([r[s]["sharpe"] or 0 for r in rows if r["v"][k] == x])) for s in ("IS", "OOS")] for x in vs}
        ch[k] = max(vs, key=lambda x: res["marg"][k][str(x)][0])
    res["chosen"] = ch
    Q = fix({**p, **ch})
    res["final"] = {"p": Q}
    for nm, c in (("收盤買", {}), ("隔天開盤買", {"entry": "open"}), ("晚一天收盤買", {"entry": "lag"}), ("同類=MoneyDJ", {"kind": "mdj"}), ("同類=官方", {"kind": "off"}), ("安慰劑同類", {"kind": "shuf"}),
                  ("大盤60日線上", {"gate": 1}), ("20檔", {"N": 20}), ("5檔", {"N": 5}), ("停損10%", {"stop": 0.1}), ("ma60", {"exit": "ma60"}), ("類股轉弱出", {"exit": "grp"}),
                  ("排序小型", {"rank": "small"}), ("排序類股強", {"rank": "grp"}), ("排序跌深", {"rank": "deep"}), ("排序最強", {"rank": "strong"}), ("排序最弱", {"rank": "weak"})):
        r = sim({**Q, **c})
        res["final"][nm] = {**tri(r), "miss": r.extra["miss"]}
        print(nm, {s: {k: round(res["final"][nm][s][k] or 0, 2) for k in ("ann", "sharpe", "mdd", "avg", "n")} for s in ("IS", "OOS")}, flush=True)
    sg = first(raw(Q, ("own",)))
    res["final"]["不看類股"] = tri(sim(Q, sig=sg))
    res["final"]["類股沒轉強的"] = tri(sim(Q, sig=first(raw(Q, ("own",)) & ~gcond(Q)[0])))
    res["final"]["ev"] = ev(first(raw(Q)), Q)
    res["final"]["ev不看類股"] = ev(sg, Q)
    res["final"]["case"] = {c: case(Q, c) for c in CASES}
    res["final"]["recent"] = recent(Q)
    res["rand"] = {"全市場": [tri(sim(Q, seed=i)) for i in range(5)], "同日跌深": [tri(sim(Q, seed=i, pool=deep(Q))) for i in range(5)],
                   "同日跌深且自己轉強": [tri(sim(Q, seed=i, pool=raw(Q, ("own",)))) for i in range(5)]}
    res["luck"] = [tri(sim({**Q, "rank": f"rand{i}"})) for i in range(20)]
    (OUTD / "scan.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    print("選定", ch, json.dumps(res["marg"], ensure_ascii=False), flush=True)


# ------------------------------------------------------------------ 第二輪：哪一種跌深反彈才續漲（分層只看樣本內挑，樣本外只驗證）
def revenue():
    """(T, S) 最新已知月營收年增率 %（截止日之後才算知道，當天收盤成交用 decide_close=False）"""
    import research_big_move as BM
    import research_revtime as RT
    rev = BM.load()[2]
    dl = RT.deadlines(G["days"])
    out, tab = np.full((T, S), np.nan), {}
    for t, d in enumerate(G["days"]):
        m = RT.latest_known(d, dl, decide_close=False)
        if m not in tab:
            r = np.full(S, np.nan)
            for c, v in (rev.get(m) or {}).items():
                if c in CI and v and len(v) > 1 and v[0] and v[1] and v[1] > 0:
                    r[CI[c]] = (v[0] / v[1] - 1) * 100
            tab[m] = r
        out[t] = tab[m]
    return out


def layers():
    """{層: {格: (T, S) 布林}}；除了「今天漲幅、量比」外都用昨天以前或今天收盤價"""
    if "lay" in _C:
        return _C["lay"]
    F, X, A = N.feats(), feats(), G["A"]
    ma250 = P_.rmean(A, 250, 200)
    lo250 = P_.rmin(A, 250, 200)
    _, br, gx, gd = gfeat("peer")
    br, gx, gd = sh(br), sh(gx), sh(gd)
    tw = G["TW"]
    twdd = tw / np.array([np.nanmax(tw[max(0, i - 249):i + 1]) for i in range(T)]) - 1
    twdd = np.r_[np.nan, twdd[:-1]][:, None] * np.ones((1, S))
    g60 = gate_mask()[:, None] & np.ones((T, S), bool)
    rv = revenue()
    dl = X["dlow"]
    with np.errstate(invalid="ignore", divide="ignore"):
        reb, r250 = A / X["lo20"] - 1, A / sh(A, 250) - 1
        bull = X["hi250_y"] / lo250 - 1                             # 一年最高 ÷ 一年最低：之前是不是大漲過的熱門股
        rel = X["r10"] - gx - X["mk10"][:, None]                    # 自己 10 天漲幅 − 同類 10 天漲幅
        rk = np.full((T, S), np.nan)
        for t in range(T):
            q = np.isfinite(gx[t]) & X["liq"][t]
            if q.sum() > 50:
                rk[t, q] = np.argsort(np.argsort(gx[t, q])) / q.sum()
        # 低點到現在幾天
        since = np.full((T, S), np.nan)
        lo = np.where(np.isfinite(A), A, np.inf)
        W = np.stack([np.vstack([np.full((k, S), np.inf), lo[:-k]]) if k else lo for k in range(21)])
        since = np.argmin(W, 0).astype(float)
        del W
        vr = G["V"] / F["v20p"]
        L = {
            "跌深程度": {"25～35%": (dl <= -.25) & (dl > -.35), "35～50%": (dl <= -.35) & (dl > -.5), "≥50%": dl <= -.5},
            "離低點已漲": {"<10%": reb < .1, "10～20%": (reb >= .1) & (reb < .2), "20～35%": (reb >= .2) & (reb < .35), "≥35%": reb >= .35},
            "低點到現在": {"≤5 天": since <= 5, "6～12 天": (since > 5) & (since <= 12), "≥13 天": since > 12},
            "一年報酬": {"<0": r250 < 0, "0～50%": (r250 >= 0) & (r250 < .5), "≥50%": r250 >= .5},
            "年線": {"年線上": A > ma250, "年線下": A <= ma250},
            "之前大漲過": {"一年高低差<1倍": bull < 1, "1～2 倍": (bull >= 1) & (bull < 2), "≥2 倍": bull >= 2},
            "類股轉強比例": {"<30%": br < .3, "30～60%": (br >= .3) & (br < .6), "60～80%": (br >= .6) & (br < .8), "≥80%": br >= .8},
            "類股超額10天": {"<0": gx < 0, "0～5%": (gx >= 0) & (gx < .05), "5～10%": (gx >= .05) & (gx < .1), "≥10%": gx >= .1},
            "類股排名": {"前 5%": rk >= .95, "前 5～20%": (rk >= .8) & (rk < .95), "其他": rk < .8},
            "類股也跌深": {"同類離高中位≤-20%": gd <= -.2, "同類>-20%": gd > -.2},
            "和同類比": {"落後同類": rel < 0, "領先 0～10%": (rel >= 0) & (rel < .1), "領先≥10%": rel >= .1},
            "成交值": {"≥10億": F["val20"] >= 1e9, "3～10億": (F["val20"] >= 3e8) & (F["val20"] < 1e9), "<3億": F["val20"] < 3e8},
            "大盤": {"60日線上": g60, "60日線下": ~g60},
            "大盤離一年高": {"≤-10%": twdd <= -.1, "-3～-10%": (twdd > -.1) & (twdd <= -.03), ">-3%": twdd > -.03},
            "今天漲幅": {"跌": F["r1"] <= 0, "0～5%": (F["r1"] > 0) & (F["r1"] < .05), "≥5%": F["r1"] >= .05},
            "今天量比": {"<1": vr < 1, "1～2": (vr >= 1) & (vr < 2), "≥2": vr >= 2},
            "營收年增": {"<0": rv < 0, "0～20%": (rv >= 0) & (rv < 20), "20～50%": (rv >= 20) & (rv < 50), "≥50%": rv >= 50},
        }
    _C["lay"] = {g: {k: b(v) for k, v in c.items()} for g, c in L.items()}
    return _C["lay"]


def daily_ex(h="c20"):
    """每檔每天的超額報酬（減同日股池平均），收漲停買不到的不算"""
    x = fwd()[h]
    U = N.liquid(False)
    ok = ~b(G["C"] >= N.feats()["lu"]) & np.isfinite(x)
    with np.errstate(invalid="ignore"):
        return np.where(ok, x - np.nanmean(np.where(U, x, np.nan), 1)[:, None], np.nan) * 100


def cell(E, m):
    """樣本內前後半、全段、樣本外的平均超額與 t（同一個月先平均）"""
    out = {}
    for nm, a, z in (("IS1", START, "2016-03-31"), ("IS2", "2016-04-01", IS_END), ("IS", START, IS_END), ("OOS", "2020-01-01", "9999")):
        t0, t1 = np.searchsorted(DAYS, a), np.searchsorted(DAYS, z, "right")
        q = m[t0:t1] & np.isfinite(E[t0:t1])
        ti, ji = np.nonzero(q)
        if len(ti) < 30:
            out[nm] = [len(ti), None, None]
            continue
        v, mo = E[t0:t1][ti, ji], np.array([x[:7] for x in DAYS[t0:t1]])[ti]
        _, k = np.unique(mo, return_inverse=True)
        mm = np.bincount(k, v) / np.bincount(k)
        out[nm] = [len(ti), float(v.mean()), float(mm.mean() / mm.std(ddof=1) * len(mm) ** .5) if len(mm) > 5 else None]
    return out


def layer():
    p = {**BASE, "dd": 0.25, "m": 0, "up": 0.1}
    E = daily_ex()
    L = layers()
    D = deep(p)
    gc = gcond({**p, "br": 0.6, "gx": 0.03})[0]
    sets = {"跌深＋自己轉強": first(D & own(p)), "跌深＋類股剛轉強（不管自己）": first(D & gc), "跌深＋類股＋自己": first(D & gc & own(p)), "跌深全部": D}
    res = {"asOf": G["days"][-1], "n": {k: int(v.sum()) for k, v in sets.items()}}
    cells = [(g, k) for g in L for k in L[g]]
    nt = 0
    for nm, s in sets.items():
        one = {f"{g}：{k}": cell(E, s & L[g][k]) for g, k in cells}
        nt += len(one)
        two = {}
        for i, (g, k) in enumerate(cells):
            a = s & L[g][k]
            for g2, k2 in cells[i + 1:]:
                if g2 != g:
                    c = cell(E, a & L[g2][k2])
                    nt += 1
                    z = [c["IS1"][1], c["IS2"][1]]
                    if c["IS"][0] >= 100 and None not in z and min(z) > 0 and (c["IS"][2] or 0) >= 1.5 and c["IS"][1] >= 1:
                        two[f"{g}：{k}＋{g2}：{k2}"] = c
        res[nm] = {"全部": cell(E, s), "單層": one, "兩層（樣本內前後半都正、t≥1.5、超額≥1%）": two}
        print(nm, len(two), flush=True)
    res["掃了幾格"] = nt
    (OUTD / "layer.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


# ------------------------------------------------------------------ 第三輪：類股轉強有沒有用？該買同類裡跌最深的，還是離高點最近的？
BANDS = {"離高≤5%": (-0.05, 9), "離高5～15%": (-0.15, -0.05), "離高15～25%": (-0.25, -0.15), "離高25～35%": (-0.35, -0.25), "離高>35%": (-9, -0.35)}


def band(lo, hi, vmin=5e7):
    d = G["A"] / feats()["hi250_y"] - 1
    with np.errstate(invalid="ignore"):
        return b((d > lo) & (d <= hi) & (G["VAL"] >= vmin) & (G["C"] >= 10)) & ~G["BAD"]


def turn(p):
    """類股剛轉強：gcond 成立的第一天（前 5 天都沒成立）"""
    return first(gcond(p)[0], 5)


def round3():
    F, X = N.feats(), feats()
    res = {"asOf": G["days"][-1]}
    p = {**BASE, "br": 0.6, "gx": 0.03}
    ev3 = {}
    for h in ("c10", "c20", "c40"):
        E = daily_ex(h)
        for kd in ("peer", "mdj", "off", "shuf"):
            tu, st = turn({**p, "kind": kd}), gcond({**p, "kind": kd, "fresh": 0})[0]
            for bn, bd in BANDS.items():
                m = band(*bd)
                ev3[f"{h}｜{kd}｜{bn}｜剛轉強第一天"] = cell(E, m & tu)
                if h == "c20":
                    ev3[f"{h}｜{kd}｜{bn}｜類股強（不限剛轉）"] = cell(E, m & st)
                    ev3[f"{h}｜{kd}｜{bn}｜類股不強"] = cell(E, m & ~st)
    res["ev"] = ev3
    # 近年熱門大型跌深股：逐年看，避免只看樣本外就下結論
    E, D = daily_ex(), deep({**BASE, "dd": 0.25})
    yr = {}
    for nm, s in (("跌深＋類股轉強＋20日均成交≥10億", D & gcond(p)[0] & b(F["val20"] >= 1e9)), ("跌深＋類股轉強＋自己轉強", D & gcond(p)[0] & own({**BASE, "m": 0, "up": 0.1}))):
        s = first(s)
        yr[nm] = {}
        for y in range(2012, 2027):
            q = s & np.isfinite(E) & np.array([d[:4] == str(y) for d in DAYS])[:, None]
            yr[nm][y] = [int(q.sum()), float(E[q].mean()) if q.sum() else None, float(np.median(E[q])) if q.sum() else None]
    res["逐年"] = yr
    rows = []
    for bn, own_, br, fr, ex in itertools.product(((-0.05, 9), (-0.15, 9), (-0.25, -0.1)), (0, 1), (0.6, 0.8), (0, 1), ("ma20", "none20", "none40")):
        q = fix({**p, "br": br, "fresh": fr, "exit": ex, "rank": "near"})
        m = band(*bn) & gcond(q)[0]
        if own_:
            m &= own({**q, "m": 1.5, "up": 0, "bo": 20})
        r = sim(q, sig=first(m), sc=np.nan_to_num(G["A"] / X["hi250_y"], nan=-1e18))
        rows.append({"v": {"band": list(bn), "own": own_, "br": br, "fresh": fr, "exit": ex}, **tri(r)})
    # 對照：同樣離高點位置、同樣自己轉強，但不看類股
    ctl = []
    for bn, own_, ex in itertools.product(((-0.05, 9), (-0.15, 9), (-0.25, -0.1)), (0, 1), ("ma20", "none20", "none40")):
        q = fix({**p, "exit": ex})
        m = band(*bn) & (own({**q, "m": 1.5, "up": 0, "bo": 20}) if own_ else True)
        r = sim(q, sig=first(m), sc=np.random.default_rng(1).random((T, S)))
        ctl.append({"v": {"band": list(bn), "own": own_, "exit": ex}, **tri(r)})
    res["grid"], res["不看類股"] = rows, ctl
    (OUTD / "round3.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


# ------------------------------------------------------------------ 報告：使用者要的版本（第一輪樣本內選定）跑完整 SOP
FINAL = {**BASE, "dd": 0.25, "up": 0.1, "bo": 20, "m": 0, "br": 0.8, "gx": 0.05, "exit": "none", "H": 20}
_R: dict = {}


def flt(p):
    """優化點用的濾網（p["f"]）：全部收盤前或昨晚就知道"""
    F, X = N.feats(), feats()
    out = np.ones((T, S), bool)
    if p.get("mk"):                                                 # 昨天收盤：加權離 250 日最高 ≥ mk
        out &= mkdd()[:, None] <= -p["mk"]
    for k in p.get("f", ()):
        with np.errstate(invalid="ignore", divide="ignore"):
            if k == "營收年增≥0":
                if "rev" not in _R:
                    _R["rev"] = revenue()
                out &= b(_R["rev"] >= 0)
            elif k == "不追大漲爆量":
                out &= b((F["r1"] < 0.05) & (G["V"] < 2 * F["v20p"]))
            elif k == "成交≥10億":
                out &= b(F["val20"] >= 1e9)
            elif k == "大盤離高≤-10%":
                tw = G["TW"]
                d = np.r_[np.nan, (tw / P_.pd.Series(tw).rolling(250, 100).max().to_numpy() - 1)[:-1]]
                out &= b(d <= -0.1)[:, None]
            elif k == "年線上":
                out &= b(G["A"] > P_.rmean(G["A"], 250, 200))
    return out


def mkdd():
    tw = G["TW"]
    return np.nan_to_num(np.r_[np.nan, (tw / P_.pd.Series(tw).rolling(250, 100).max().to_numpy() - 1)[:-1]], nan=0.0)


def sig_of(p):
    if p.get("near"):                                               # 對照：同樣類股轉強，改買離一年高 15% 內、自己也過 20 日高的
        return first(band(-0.15, 9) & gcond(p)[0] & own(p))
    if p.get("pull"):                                               # 訊號後 5 天內第一次收跌才買
        z = first(raw(p))
        r = np.zeros_like(z)
        dn = b(N.feats()["r1"] < 0) & ~G["BAD"]
        for t, j in zip(*np.nonzero(z)):
            q = np.flatnonzero(dn[t + 1:t + 6, j])
            if len(q):
                r[t + 1 + q[0], j] = True
        return r
    use = ("own",) if p.get("nogrp") else ("own", "grp")
    return first(raw(p, use) & flt(p))


def run(p, cost_mult=1.0, seed=None):
    r = sim(p, cost_mult=cost_mult, seed=seed, sig=sig_of(p))
    r.extra["curves"] = dict(_R.get("bench", {}))
    return r


def check1315(p):
    """2020-03 起已經有 1 分 K 的候選日：13:15 就判斷，和收盤判斷差多少（沒有另外抓分 K，涵蓋的多半是成交量大的股票）"""
    import gzip
    X, F, K = feats(), N.feats(), G["K"]
    with np.errstate(invalid="ignore", divide="ignore"):
        pre = gcond(p)[0] & b(X["dlow"] <= -p["dd"]) & ~G["BAD"]
        pre[1:] &= ~raw(p)[:-1]
        lv = np.fmax(np.fmax(X["lo20"] * (1 + p["up"]), F["hi20"]) / K, G["REF"])
        top = X["hi250_y"] * (1 - p["far"]) / K
    fin, lu = raw(p), b(G["C"] >= F["lu"])
    c, both, only13, onlyc = Counter(), [], [], []
    R = fwd()["c20"]
    for f in sorted((P_.DATA / "research" / "intraday_1m").glob("*.json.gz")):
        for key, v in json.loads(gzip.decompress(f.read_bytes())).items():
            d, code = key.split("|")
            t, j = G["di"].get(d), CI.get(code)
            if t is None or j is None or not v or not v[1] or not pre[t, j]:
                continue
            B = np.array(v[1], float)
            px = v[0] * (1 + B[:, 4] / 1e4) * (G["O"][t, j] / (v[0] * (1 + B[0, 1] / 1e4)))
            k = int(np.searchsorted(B[:, 0], 255, "right")) - 1
            if k < 0 or not np.isfinite(lv[t, j]) or abs(px[-1] / G["C"][t, j] - 1) > 0.03:
                c["對不上"] += 1
                continue
            c["有分 K 的候選日"] += 1
            ok = lv[t, j] < px[k] <= top[t, j] and (B[:k + 1, 5] * 1000 * px[:k + 1]).sum() >= p["vmin"] and px[k] >= 10
            a = bool(fin[t, j])
            r = R[t, j]
            (both if ok and a else only13 if ok else onlyc if a else []).append((r, bool(lu[t, j]), float(G["C"][t, j] / px[k] - 1)))
    g = lambda z: {"n": len(z), "20天%": float(np.nanmean([x[0] for x in z]) * 100) if z else None, "13:15→收盤%": float(np.mean([x[2] for x in z]) * 100) if z else None,  # noqa: E731
                   "收漲停": sum(x[1] for x in z)}
    return {**c, "13:15 和收盤都成立": g(both), "13:15 成立、收盤不成立": g(only13), "收盤成立、13:15 還沒": g(onlyc), "收盤訊號總數(2020-03起)": int(first(fin)[np.searchsorted(DAYS, "2020-03-02"):].sum())}


def report():
    import research_climb as CL
    from bt import Spec
    P = dict(FINAL)
    OUTD.mkdir(parents=True, exist_ok=True)
    _R["bench"] = {k: v for k, v in CL.bench().items() if "0050" in k}
    F, X = N.feats(), feats()
    _R["bench"]["加濾網版（第四輪）"] = run(V2).eq
    base = run(P)
    res = {"asOf": G["days"][-1], "P": P, "base": tri(base), "miss": base.extra["miss"], "bench": {k: tri(Result(eq=v, trades=[])) for k, v in _R["bench"].items()}}
    opt = {}
    for nm, ch in [("1 進場：隔天開盤買", {"entry": "open"}), ("1 進場：晚一天收盤買", {"entry": "lag"}), ("1 進場：訊號後 5 天內第一次收跌才買", {"pull": 1}),
                   ("2 大盤 60 日線上才買", {"gate": 1}), ("2 大盤離一年高 10% 以上才買", {"f": ["大盤離高≤-10%"]}),
                   ("3 停損 −8%", {"stop": 0.08}), ("3 停損 −12%", {"stop": 0.12}), ("4 檔數 5", {"N": 5}), ("4 檔數 20", {"N": 20}),
                   ("5 排序：類股最強", {"rank": "grp"}), ("5 排序：離低點漲最少", {"rank": "weak"}), ("5 排序：小型優先", {"rank": "small"}),
                   ("6 出場：跌破 20 日線", {"exit": "ma20", "H": 60}), ("6 出場：類股轉弱", {"exit": "grp", "H": 60}), ("6 出場：抱 40 天", {"H": 40}), ("6 出場：回到一年高或跌破 20 日線", {"exit": "hi", "H": 60}),
                   ("7 跌深 ≥ 35%", {"dd": 0.35}), ("7 跌深 ≥ 50%", {"dd": 0.5}), ("7 還站在年線上", {"f": ["年線上"]}),
                   ("8 今天漲 < 5% 且量 < 2 倍", {"f": ["不追大漲爆量"]}), ("9 月營收年增 ≥ 0", {"f": ["營收年增≥0"]}), ("9 營收年增 ≥ 0＋不追大漲爆量", {"f": ["營收年增≥0", "不追大漲爆量"]}),
                   ("10 20 日均成交 ≥ 10 億", {"f": ["成交≥10億"]}), ("10 同類＝MoneyDJ 現在名單", {"kind": "mdj"}), ("10 同類＝最像 20 檔", {"kind": "peer20"}),
                   ("對照 不看類股", {"nogrp": 1}), ("對照 隨機同類（安慰劑）", {"kind": "shuf"}), ("對照 類股轉強改買離高 15% 內", {"near": 1}), ("對照 同上、抱 40 天", {"near": 1, "H": 40})]:
        r = run({**P, **ch})
        opt[nm] = tri(r)
        print(nm, {a: round(opt[nm][a]["sharpe"] or 0, 2) for a in ("all", "IS", "OOS")}, flush=True)
    res["opt"] = opt
    res["slip"] = {f"{x:.1%}": tri(sim(P, slip=x)) for x in (0.001, 0.003, 0.005)}
    z = [tri(sim({**P, "rank": f"rand{i}"})) for i in range(20)]
    res["luck"] = {a: {q: [float(np.percentile([y[a][q] for y in z], c)) for c in (0, 50, 100)] for q in ("sharpe", "ann", "mdd")} for a in ("all", "IS", "OOS")}
    res["ev"] = ev(first(raw(P)), P)
    res["1315"] = check1315(P)
    # 十輪攻防數字
    tr = base.trades
    ti = np.array([G["di"][x["in"]] for x in tr])
    to = np.array([G["di"][x["out"]] for x in tr])
    ji = np.array([CI[x["code"]] for x in tr])
    rt = np.array([x["ret"] for x in tr])
    q = lambda x: [round(float(np.nanpercentile(x, k)), 2) for k in (10, 50, 90)]  # noqa: E731
    off = tg._official(P_.DATA)
    held: dict = {}
    for x, a, z_ in zip(tr, ti, to):
        for t in range(a, z_):
            held.setdefault(t, []).append(off.get(x["code"], x["code"]))
    conc = [max(Counter(v).values()) / len(v) for v in held.values() if len(v) >= 5]
    gd = gate_mask()[ti]
    pct = lambda m: [int(m.sum()), round(float(rt[m].mean() * 100), 2)] if m.any() else [0, None]  # noqa: E731
    so = np.sort(rt)
    MA = np.array([np.nanmin(G["L"][a + 1:b_ + 1, j] * G["K"][a + 1:b_ + 1, j]) / G["A"][a, j] - 1 if b_ > a else 0 for a, b_, j in zip(ti, to, ji)])
    op = np.array([G["O"][b_, j] * G["K"][b_, j] / G["A"][b_ - 1, j] - 1 for b_, j in zip(to, ji)])
    res["debate"] = {"20日均成交億": q(F["val20"][ti, ji] / 1e8), "進場日成交億": q(G["VAL"][ti, ji] / 1e8), "出場日成交億": q(G["VAL"][to, ji] / 1e8),
                     "why": dict(Counter(x["why"] for x in tr)), "抱超過20天（跌停或停牌順延）": int((to - ti > 21).sum()), "出場隔夜跳空%": q(op * 100), "持有中最深%": q(MA * 100),
                     "產業集中_平均": float(np.mean(conc)) if conc else None, "產業集中_最高": float(np.max(conc)) if conc else None, "≥5檔的天數": len(conc),
                     "大盤60日線上": pct(gd), "大盤60日線下": pct(~gd), "≥+30%": float((rt >= .3).mean() * 100), "≤-10%": float((rt <= -.1).mean() * 100), "≤-20%": float((rt <= -.2).mean() * 100),
                     "去掉最好5%": float(so[:int(len(so) * .95)].mean() * 100), "逐年每筆": {str(y): pct(np.array([x["in"][:4] == str(y) for x in tr])) for y in range(2012, 2027)}}
    # 使用者的三檔、最近 60 天訊號到目前為止的結果、每月訊號最多的月份
    s = first(raw(P))
    nm = names()
    rec = [(G["days"][t], G["codes"][j], nm.get(G["codes"][j], ""), bool(G["C"][t, j] >= F["lu"][t, j]), float(G["A"][T - 1, j] / G["A"][t, j] * 100 - 100)) for t in range(T - 60, T - 1) for j in np.flatnonzero(s[t])]
    v = np.array([x[4] for x in rec if not x[3]])
    res["近60天"] = {"訊號": rec, "買得到": len(v), "平均": float(v.mean()) if len(v) else None, "中位": float(np.median(v)) if len(v) else None, "賺": float((v > 0).mean() * 100) if len(v) else None,
                  "加權": float(G["TW"][T - 1] / G["TW"][T - 60] * 100 - 100)}
    res["case"] = {c: case(P, c, "2026-09-01") for c in CASES}
    mdj = {c: [] for c in CASES}
    pm = {**P, "kind": "mdj"}
    gm, om = raw(pm), own(P)
    for c in CASES:
        mdj[c] = [G["days"][t] for t in range(T - 60, T) if gm[t, CI[c]]] if c in CI else []
    res["case_mdj"] = mdj
    res["own_only"] = {c: [G["days"][t] for t in range(T - 60, T) if om[t, CI[c]] and deep(P)[t, CI[c]]] for c in CASES if c in CI}
    (OUTD / "final.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    tp = OUTD / "texts.json"
    TX = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    s2 = sorted(tr, key=lambda x: x["ret"])
    fm = lambda lab, x: f"{lab}：{x['code']} {nm.get(x['code'], '')} {x['in']} 收盤買、{x['out']} 開盤賣，{x['ret'] * 100:+.1f}%"  # noqa: E731
    cases = [fm("最好", x) for x in s2[-5:][::-1]] + [fm("最差", x) for x in s2[:5]] + [fm("使用者舉例", x) for x in tr if x["code"] in CASES][-6:]
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    L = ["## 實測明細", "", "| 版本 | 段 | 年化 | 夏普 | DD | 筆數 | 每筆 | 勝率 |", "|---|---|---|---|---|---|---|---|"]
    for k, v in [("採用版", res["base"]), *opt.items(), *[(f"進出場各多付 {k}", v) for k, v in res["slip"].items()], *res["bench"].items()]:
        for sg, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            y = v[sg]
            L.append(f"| {k} | {sl} | {f2(y['ann'], 1)}% | {f2(y['sharpe'])} | {f2(y['mdd'], 1)}% | {y['n'] or '—'} | {f2(y['avg'])}% | {'—' if y['win'] is None else format(y['win'], '.0f') + '%'} |")
    spec = Spec(
        id="sw_grouprb", name="類股一起轉強的跌深反彈", kind="swing",
        idea="同一類股票本來都很弱，10 天內一起站上 20 日線、漲贏大盤；其中跌深的那幾檔自己也過 20 日高，就收盤買進，抱 20 天，隔天開盤賣。例：所羅門、啟碁、昇達科。",
        economics="假設誰虧錢給你：下跌途中停損、融資追繳的人賣得太低（推測）。實測不成立：跌深股上面有大量套牢的人，反彈就賣（推測），所以之後 20 天平均輸給同一天的其他股票（有數據支持）。"
                  "會失效：沒有新資金的反彈、營收還在衰退。",
        hypothesis="類股一起轉強代表資金回流，跌深的成員會補漲（實測不成立）",
        universe="普通股、當天成交 ≥ 5000 萬、收盤 ≥ 10 元；20 天內曾離 250 日最高收盤 ≥ 25%、今天仍離 ≥ 10%",
        entry="昨天收盤：走勢最像的 10 檔（每月用過去 120 天重算）有 ≥ 80% 站上 20 日線且 10 天上漲、平均贏全市場 ≥ 5%、20 天內曾 ≤ 30%；今天收漲、過前 20 天最高收盤、離 20 天低點 ≥ 10% → 今天收盤買（收漲停買不到）",
        exit="抱 20 個交易日，隔天開盤賣；跌停順延", stop="不設固定停損（−8%、−12% 實測都沒有比較好，見第 6 節）" if not TX.get("stop") else TX["stop"],
        sizing="10 格等權、複利；格子滿了不買，成交金額大的優先", execution="訊號日收盤價買（回測用收盤資料判斷，13:15 能不能判斷另外驗證）；出場隔天開盤價賣",
        data=["data/research/yahoo_adj（還原日線 2011 起）", "data/research/revenue_hist.json＋data/fund/revenue（月營收，優化點用）", "data/research/intraday_1m（13:15 驗證）"],
        start=START, is_end=IS_END, params=P, grid={"dd": [0.25, 0.35], "up": [0.1, 0.2], "br": [0.6, 0.8], "H": [10, 20, 40]}, cost="stock_swing",
        capital_note="10 格等權（每格＝本金 ÷ 10）", script="scripts/research_rebound_group.py", oos_clean=False,
        notes=["例子是 2026 年事後挑的贏家，規則不是全新的樣本外"])
    texts = {"conclusion": TX.get("conclusion", "（待補）"), "opt": [tuple(x) for x in TX.get("opt", [["見「實測明細」表", ""]])], "app": TX.get("app", "（待補）"), "cases": cases,
             "extra_md": TX.get("extra_md", "") + "\n\n" + "\n".join(L)}
    N.main_for(spec, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 跌深後下市的不在裡面，做多會偏樂觀；同類股票用當時的走勢算，沒有用現在的概念股名單", walk=True, live_check="沒有實盤紀錄")


# ------------------------------------------------------------------ 第四輪：加上第二輪「樣本內最明顯的三個壞條件」反過來當濾網
V2 = {**FINAL, "f": ["營收年增≥0", "不追大漲爆量"]}


def round4():
    """第二輪樣本內 t 值最負的三層：營收年減、今天量 ≥ 2 倍、今天漲 ≥ 5% → 全部排除；整套驗證＋類股轉強到底有沒有貢獻"""
    from bt import Spec
    from bt.validate import run_pipeline
    sp = Spec(id="sw_grouprb_v2", name="跌深反彈・加濾網版", kind="swing", hypothesis="", universe="", entry="", exit="", stop="", sizing="", execution="", data=[], start=START, is_end=IS_END,
              params=dict(V2), grid={"dd": [0.25, 0.35], "up": [0.1, 0.2], "br": [0.6, 0.8], "H": [10, 20, 40]}, cost="stock_swing", oos_clean=False)
    out = run_pipeline(sp, run, n_random=5, walk_forward=True)
    st = out["steps"]
    res = {"gate": out["gate"], **{k: st[k] for k in ("full", "is", "oos", "parts", "cost2", "grid", "random", "walk")}}
    base = run(V2)
    res["base"], res["open"] = tri(base), base.extra["open"]
    c = {}
    for nm, ch in [("不看類股", {"nogrp": 1}), ("隨機同類", {"kind": "shuf"}), ("MoneyDJ 同類", {"kind": "mdj"}), ("官方產業", {"kind": "off"}), ("類股門檻放寬到 6 成、超額 3%", {"br": 0.6, "gx": 0.03}),
                   ("隔天開盤買", {"entry": "open"}), ("晚一天收盤買", {"entry": "lag"}), ("20 檔", {"N": 20}), ("只排除大漲爆量", {"f": ["不追大漲爆量"]}), ("只排除營收年減", {"f": ["營收年增≥0"]}),
                   ("再加大盤離高 10% 以上", {"f": V2["f"] + ["大盤離高≤-10%"]}), ("再加成交 10 億以上", {"f": V2["f"] + ["成交≥10億"]})]:
        c[nm] = tri(run({**V2, **ch}))
        print(nm, {a: round(c[nm][a]["sharpe"] or 0, 2) for a in ("all", "IS", "OOS")}, flush=True)
    res["對照"] = c
    z = [tri(sim({**V2, "rank": f"rand{i}"}, sig=sig_of(V2))) for i in range(20)]
    res["luck"] = {a: {q: [float(np.percentile([y[a][q] for y in z], k)) for k in (0, 50, 100)] for q in ("sharpe", "ann", "mdd")} for a in ("all", "IS", "OOS")}
    res["ev"], res["ev不看類股"] = ev(sig_of(V2), V2), ev(sig_of({**V2, "nogrp": 1}), V2)
    s = sig_of(V2)
    res["近60天"] = [(G["days"][t], G["codes"][j], float(G["A"][T - 1, j] / G["A"][t, j] * 100 - 100)) for t in range(T - 60, T - 1) for j in np.flatnonzero(s[t])]
    (OUTD / "round4.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


# ------------------------------------------------------------------ 第五輪：大盤大跌後才做（第二輪樣本內就看到：大盤離高 ≥ 10% 時跌深股不再輸大盤）
V3 = {**V2, "mk": 0.10}


def same_window(tr):
    """同一段期間（收盤買、隔天開盤賣）改買加權指數或同日跌深股平均，賺多少 → 分出多少是大盤反彈"""
    A, Oa, D = G["A"], G["O"] * G["K"], deep(FINAL) & ~b(G["C"] >= N.feats()["lu"])
    rows = []
    for x in tr:
        a, z = G["di"][x["in"]], G["di"][x["out"]]
        with np.errstate(invalid="ignore"):
            pool = Oa[z][D[a]] / A[a][D[a]] - 1
        rows.append((x["in"][:7], x["ret"] * 100, (G["TW"][z - 1] / G["TW"][a] - 1) * 100, float(np.nanmean(pool)) * 100))
    m = np.array([r[1:] for r in rows])
    mon = np.array([r[0] for r in rows])
    pm = {u: [int((mon == u).sum()), *[round(float(v), 1) for v in m[mon == u].mean(0)]] for u in np.unique(mon)}
    d = np.array([v[1] - v[2] for v in pm.values()])
    e = np.array([v[1] - v[3] for v in pm.values()])
    tt = lambda y: float(y.mean() / y.std(ddof=1) * len(y) ** .5) if len(y) > 5 else None  # noqa: E731
    return {"每筆": float(m[:, 0].mean()), "同期加權": float(m[:, 1].mean()), "同日跌深股平均": float(m[:, 2].mean()), "月數": len(pm), "贏加權的月 t": tt(d), "贏跌深股的月 t": tt(e), "逐月[筆數,策略,加權,跌深股]": pm}


def round5():
    from bt import Spec
    from bt.validate import run_pipeline
    sp = Spec(id="sw_grouprb_v3", name="x", kind="swing", hypothesis="", universe="", entry="", exit="", stop="", sizing="", execution="", data=[], start=START, is_end=IS_END,
              params=dict(V3), grid={"mk": [0.05, 0.075, 0.1, 0.125, 0.15], "up": [0.1, 0.2], "br": [0.6, 0.8], "H": [10, 20, 40]}, cost="stock_swing", oos_clean=False)
    out = run_pipeline(sp, run, n_random=10, walk_forward=True)
    st = out["steps"]
    res = {"gate": out["gate"], **{k: st[k] for k in ("full", "is", "oos", "parts", "cost2", "grid", "random", "walk")}}
    base = run(V3)
    res["base"], res["open"], res["miss"] = tri(base), base.extra["open"], base.extra["miss"]
    res["同期"] = {a: same_window([x for x in base.trades if (x["in"] <= IS_END) == (a == "IS")]) for a in ("IS", "OOS")}
    c = {}
    for nm, ch in [("不看類股", {"nogrp": 1}), ("隨機同類", {"kind": "shuf"}), ("MoneyDJ 同類", {"kind": "mdj"}), ("官方產業", {"kind": "off"}), ("不加兩個濾網", {"f": []}), ("只排除大漲爆量", {"f": ["不追大漲爆量"]}), ("只排除營收年減", {"f": ["營收年增≥0"]}),
                   ("隔天開盤買", {"entry": "open"}), ("晚一天收盤買", {"entry": "lag"}), ("5 檔", {"N": 5}), ("20 檔", {"N": 20}), ("類股超額不限", {"gx": 0.0}), ("不看類股、20 檔", {"nogrp": 1, "N": 20}), ("改買離高 15% 內", {"near": 1})]:
        r = run({**V3, **ch})
        c[nm] = {**tri(r), "同期": {k: v for k, v in same_window(r.trades).items() if k[0] != "逐"}}
        print(nm, {a: round(c[nm][a]["sharpe"] or 0, 2) for a in ("all", "IS", "OOS")}, flush=True)
    res["對照"] = c
    res["同日跌深隨機"] = [tri(sim(V3, seed=i, sig=sig_of(V3), pool=deep(V3))) for i in range(10)]
    s = sig_of(V3)
    res["ev"] = ev(s, V3)
    res["近60天"] = [(G["days"][t], G["codes"][j], float(G["A"][T - 1, j] / G["A"][t, j] * 100 - 100)) for t in range(T - 60, T) for j in np.flatnonzero(s[t])]
    res["大盤離高"] = float(G["TW"][-1] / np.nanmax(G["TW"][-250:]) - 1)
    res["大盤離高≥10%的天數%"] = float((mkdd()[np.searchsorted(DAYS, START):] <= -0.1).mean() * 100)
    (OUTD / "round5.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


if __name__ == "__main__":
    {"scan": scan, "layer": layer, "round3": round3, "round4": round4, "round5": round5, "report": report}[sys.argv[1] if len(sys.argv) > 1 else "scan"]()
