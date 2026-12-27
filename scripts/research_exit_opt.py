#!/usr/bin/env python3
"""
出場方式優化：live_newhigh（創新高動能）、sw_nh_lowdt（大型低當沖比創 60 日新高）
現行都是「抱滿 N 天」；這裡測「動能轉弱才出場」類的出場，和現行比夏普、每筆、DD、樣本內外、逐年。

出場規則（收盤判斷 → 隔天開盤賣；除了停損、停利是盤中價）：
  base        現行（newhigh：訊號日 +12 個交易日開盤賣；nh_lowdt：第 20 天收盤賣）
  maN/mK      收盤跌破 N 日線（還原收盤）→ 隔天開盤賣；mK＝至少抱 K 天才看；cap＝最長持有天數
  trailX      收盤比持有期間最高收盤回落 ≥ X%
  chandK      收盤 < 持有期間最高價 − K × ATR(14)
  fake        收盤跌破進場前的前高（假突破）→ 提早出、其他照現行
  black2      連 2 天收黑、而且收盤 < 進場價 → 提早出、其他照現行
  runN        先抱滿現行天數，之後只要沒跌破 N 日線就續抱（cap 天上限）
  tpX+maN     盤中漲到進場價 +X% 先賣一半，剩下的跌破 N 日線才賣
用法：python scripts/research_exit_opt.py newhigh|lowdt|all
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
OUT = Path(__file__).resolve().parents[1] / "data" / "research" / "exit_opt.json"

CASES = {"8358", "6182"}   # 使用者在意的實例：金居、合晶

# (名稱, 規則)；kind: base/ma/trail/chand/fake/black2/run/tp
RULES = [
    ("現行（抱滿）", {"kind": "base"}),
    ("跌破 5 日線", {"kind": "ma", "n": 5, "min": 0, "cap": 60}),
    ("跌破 5 日線（至少 3 天）", {"kind": "ma", "n": 5, "min": 3, "cap": 60}),
    ("跌破 10 日線", {"kind": "ma", "n": 10, "min": 0, "cap": 60}),
    ("跌破 10 日線（至少 3 天）", {"kind": "ma", "n": 10, "min": 3, "cap": 60}),
    ("跌破 10 日線（最長 40 天）", {"kind": "ma", "n": 10, "min": 3, "cap": 40}),
    ("跌破 20 日線", {"kind": "ma", "n": 20, "min": 0, "cap": 60}),
    ("跌破 20 日線（至少 3 天）", {"kind": "ma", "n": 20, "min": 3, "cap": 60}),
    ("移動停損 8%", {"kind": "trail", "x": 0.08, "cap": 60}),
    ("移動停損 10%", {"kind": "trail", "x": 0.10, "cap": 60}),
    ("移動停損 15%", {"kind": "trail", "x": 0.15, "cap": 60}),
    ("吊燈 2×ATR", {"kind": "chand", "k": 2, "cap": 60}),
    ("吊燈 3×ATR", {"kind": "chand", "k": 3, "cap": 60}),
    ("跌破前高（假突破）提早出", {"kind": "fake"}),
    ("連 2 黑且低於進場價 提早出", {"kind": "black2"}),
    ("抱滿後未破 10 日線續抱（最長 40）", {"kind": "run", "n": 10, "cap": 40}),
    ("抱滿後未破 10 日線續抱（最長 60）", {"kind": "run", "n": 10, "cap": 60}),
    ("抱滿後未破 20 日線續抱（最長 60）", {"kind": "run", "n": 20, "cap": 60}),
    ("固定 6 天", {"kind": "fixed", "cap": 6, "lowdt": False}),
    ("固定 10 天", {"kind": "fixed", "cap": 10, "newhigh": False}),
    ("固定 20 天", {"kind": "fixed", "cap": 20, "lowdt": False}),
    ("固定 40 天", {"kind": "fixed", "cap": 40}),
    ("固定 60 天", {"kind": "fixed", "cap": 60}),
    ("移動停損 15%（最長 120）", {"kind": "trail", "x": 0.15, "cap": 120}),
    ("移動停損 20%（最長 120）", {"kind": "trail", "x": 0.20, "cap": 120}),
    ("超額移動停損 10%（最長 120）", {"kind": "xtrail", "x": 0.10, "cap": 120}),
    ("超額移動停損 15%（最長 120）", {"kind": "xtrail", "x": 0.15, "cap": 120}),
    ("超額移動停損 20%（最長 120）", {"kind": "xtrail", "x": 0.20, "cap": 120}),
    ("超額跌破 10 日線（至少 3 天，最長 120）", {"kind": "xma", "n": 10, "min": 3, "cap": 120}),
    ("超額跌破 20 日線（至少 3 天，最長 120）", {"kind": "xma", "n": 20, "min": 3, "cap": 120}),
    ("到期還是候選就續抱（到期當天有訊號）", {"kind": "roll", "look": 1, "newhigh": False}),
    ("到期還是候選就續抱（近 5 天有訊號）", {"kind": "roll", "look": 5, "newhigh": False}),
    ("到期還是候選就續抱（持有期間有訊號）", {"kind": "roll", "look": 20, "newhigh": False}),
    ("部分出場：1/2＋扣大盤移動停損 20%", {"kind": "split", "w": 0.5, "sub": {"kind": "xtrail", "x": 0.20}, "cap": 120}),
    ("部分出場：1/2＋扣大盤移動停損 15%", {"kind": "split", "w": 0.5, "sub": {"kind": "xtrail", "x": 0.15}, "cap": 120}),
    ("部分出場：1/2＋移動停損 15%", {"kind": "split", "w": 0.5, "sub": {"kind": "trail", "x": 0.15}, "cap": 120}),
    ("部分出場：1/2＋破 10 日線", {"kind": "split", "w": 0.5, "sub": {"kind": "ma", "n": 10}, "cap": 120}),
    ("部分出場：1/3＋扣大盤移動停損 20%", {"kind": "split", "w": 1 / 3, "sub": {"kind": "xtrail", "x": 0.20}, "cap": 120}),
    ("部分出場：2/3＋扣大盤移動停損 20%", {"kind": "split", "w": 2 / 3, "sub": {"kind": "xtrail", "x": 0.20}, "cap": 120}),
    ("+20% 先賣一半＋破 10 日線", {"kind": "tp", "x": 0.20, "n": 10, "cap": 60}),
    ("+30% 先賣一半＋破 10 日線", {"kind": "tp", "x": 0.30, "n": 10, "cap": 60}),
]


def weak(r: dict, k: int, base_n: int, c, o, c1, o1, E, ma, mc, mh, atr, prior, rel=None, relmax=None, relma=None) -> bool:
    """第 k 天（進場後第 k 個交易日）收盤：要不要隔天開盤賣（不含時間上限）"""
    kd = r["kind"]
    if kd == "ma" or kd == "tp":
        return k >= r.get("min", 0) and ma is not None and c < ma
    if kd == "run":
        return k >= base_n and ma is not None and c < ma
    if kd == "trail":
        return c <= mc * (1 - r["x"])
    if kd == "chand":
        return atr is not None and c < mh - r["k"] * atr
    if kd == "fake":
        return prior is not None and c < prior
    if kd == "xtrail":   # 扣大盤：相對加權的比值從持有期間最高回落 x
        return rel is not None and relmax is not None and rel <= relmax * (1 - r["x"])
    if kd == "xma":      # 扣大盤：相對加權的比值跌破 n 日均
        return k >= r.get("min", 0) and rel is not None and relma is not None and rel < relma
    if kd == "black2":
        return k >= 2 and c < o and c1 < o1 and c < E
    return False


def ma_n(x, i, n):
    if i < n - 1:
        return None
    w = x[i - n + 1:i + 1]
    return sum(w) / n if all(v == v for v in w) else None


# ───────── live_newhigh：逐筆（總表 swing_report 同一套口徑） ─────────
def newhigh(rules=RULES, verbose=True):
    import research_scorecard as SC
    base_tr = SC.newhigh_trades(meta=True)
    BASE = 12   # 訊號日 +12 個交易日開盤賣＝進場後第 12 天開盤
    COST = 0.47
    atr_cache = {}

    def atr_of(f, i):
        key = id(f)
        if key not in atr_cache:
            h, l, c = f["h"], f["l"], f["c"]
            tr = [h[0] - l[0]] + [max(h[j] - l[j], abs(h[j] - c[j - 1]), abs(l[j] - c[j - 1])) for j in range(1, len(c))]
            atr_cache[key] = tr
        return ma_n(atr_cache[key], i, 14)

    tw = SC._twii()
    rel_cache = {}

    def rel_of(f):
        if id(f) not in rel_cache:
            rel_cache[id(f)] = [c_ / tw[d_] if tw.get(d_) else float("nan") for d_, c_ in zip(f["d"], f["c"])]
        return rel_cache[id(f)]

    def twr(d0, d1):
        return (tw[d1] / tw[d0] - 1) * 100 if tw.get(d0) and tw.get(d1) else None

    res = {}
    for name, r in rules:
        if r.get("newhigh") is False:
            continue
        trades = []
        for t in base_tr:
            f, b, prior = t["f"], t["b"], t["prior"]
            d, o, h, cl = f["d"], f["o"], f["h"], f["c"]
            E = cl[b]
            cap = BASE if r["kind"] in ("base", "fake", "black2", "roll") else r["cap"]
            path, mc, mh, half, sold = [(d[b], 0.0)], E, E, None, False
            w = r.get("w", 0.5)
            rr = r.get("sub", r)
            rl = rel_of(f)
            rmax = rl[b]
            for j in range(b + 1, len(d)):
                k = j - b
                if k >= cap or (path[-1] == "SELL"):
                    break
                # 停利一半（盤中）
                if r["kind"] == "tp" and half is None and h[j] >= E * (1 + r["x"]):
                    half = (max(o[j], E * (1 + r["x"])) / E - 1) * 100
                if r["kind"] == "split" and half is None and k == BASE:   # 現行出場那天開盤先賣 w
                    half = (o[j] / E - 1) * 100
                mc, mh = max(mc, cl[j]), max(mh, h[j])
                if rl[j] == rl[j]:
                    rmax = max(rmax, rl[j]) if rmax == rmax else rl[j]
                cur = (cl[j] / E - 1) * 100
                path.append((d[j], cur if half is None else w * half + (1 - w) * cur))
                n = rr.get("n", 10)
                if (r["kind"] != "split" or k >= BASE) and weak(rr, k, BASE, cl[j], o[j], cl[j - 1], o[j - 1], E, ma_n(cl, j, n), mc, mh, atr_of(f, j), prior,
                        rl[j] if rl[j] == rl[j] else None, rmax if rmax == rmax else None, ma_n(rl, j, n)):
                    sold = j + 1
                    break
            else:
                j = len(d)
            # 出場：觸發的隔天開盤，或到時間上限那天開盤
            x = sold if sold else b + cap
            if x < len(d):
                v = (o[x] / E - 1) * 100
                path.append((d[x], (v if half is None else w * half + (1 - w) * v) - COST))
            else:
                path[-1] = (path[-1][0], path[-1][1] - COST)   # 資料到底還沒出場：用最後收盤估
            trades.append({"code": t["code"], "path": path})
        rep = SC.swing_report(trades, name)
        res[name] = slim(rep)
        xs = [x["path"][-1][1] - twr(x["path"][0][0], x["path"][-1][0]) for x in trades if twr(x["path"][0][0], x["path"][-1][0]) is not None]
        res[name]["xavg"] = round(float(np.mean(xs)), 2) if xs else None
        res[name]["cases"] = [{"code": x["code"], "in": x["path"][0][0], "out": x["path"][-1][0], "ret": round(x["path"][-1][1], 2)}
                              for x in trades if x["code"] in CASES]
        if verbose:
            show(name, res[name])
    return res


def slim(rep):
    t = rep.get("trades") or {}
    return {"sharpe": rep.get("sharpe"), "avg": t.get("avg"), "win": t.get("win"), "n": t.get("n"), "mdd": rep.get("mdd"),
            "hold": t.get("hold") or t.get("holdAvg"), "parts": {k: v.get("sharpe") for k, v in (rep.get("parts") or {}).items()},
            "yearly": rep.get("yearly"), "ann": rep.get("ann") or rep.get("annual"),
            "worst": rep.get("worst"), "best": rep.get("best")}


def show(name, m):
    p = m.get("parts") or {}
    print(f"{name:26s} 夏普 {m['sharpe'] or 0:5.2f} 每筆 {m['avg'] or 0:+6.2f}% 勝 {m['win'] or 0:4.0f}% DD {m['mdd'] or 0:6.1f}% "
          f"n {m['n'] or 0:4d} 持有 {m['hold'] or 0} | " + " ".join(f"{k} {v:.2f}" for k, v in p.items() if v is not None), flush=True)


# ───────── sw_nh_lowdt：10 格複利（sw_sim 同一套） ─────────
def lowdt(rules=RULES, stop=0.12, verbose=True):
    import pandas as pd
    import research_newstrat_lib as N
    import research_nh_lowdt as L
    from bt import costs, validate as V
    G = N.G
    F = N.feats()
    O, Hh, Lw, A, K, BAD, C = G["O"], G["H"], G["L"], G["A"], G["K"], G["BAD"], G["C"]
    with np.errstate(invalid="ignore"):
        Oa, Ha, La = O * K, Hh * K, Lw * K
    dfA = pd.DataFrame(A)
    MA = {n: dfA.rolling(n).mean().to_numpy() for n in (5, 10, 20)}
    prevA = np.vstack([np.full((1, A.shape[1]), np.nan), A[:-1]])
    TR = np.fmax(Ha - La, np.fmax(np.abs(Ha - prevA), np.abs(La - prevA)))
    ATR = pd.DataFrame(TR).rolling(14).mean().to_numpy()
    TW = np.asarray(G["TW"], dtype=float)
    with np.errstate(invalid="ignore", divide="ignore"):
        REL = A / TW[:, None]
    RELMA = {n: pd.DataFrame(REL).rolling(n).mean().to_numpy() for n in (10, 20)}
    PRIOR = dfA.shift(1).rolling(60, min_periods=40).max().to_numpy()   # 訊號日之前 60 天最高（不含訊號日）
    p0 = L.SPEC.params
    sig, score = L.signal(p0)
    days = G["days"]
    BASE = p0["H"]

    def sim(r, cost_mult=1.0, start=L.SPEC.start, seed=None, N_=10):
        cst = costs.cost("stock_swing", cost_mult)
        t0 = next(i for i, d in enumerate(days) if d >= start)
        cash, pos, eq, trades, expo, pend = 1.0, {}, {}, [], {}, []
        rng = np.random.default_rng(seed) if seed is not None else None
        cap = BASE if r["kind"] in ("base", "fake", "black2", "roll") else r["cap"]
        for t in range(t0, len(days)):
            # 1 前一天收盤觸發 → 今天開盤先賣
            for j in [j for j, p in pos.items() if p.get("go")]:
                p = pos[j]
                if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] <= F["ld"][t, j] + 1e-9:
                    continue   # 開盤跌停：賣不掉，明天再試
                v = p["val"] * Oa[t, j] / p["last"]
                cash += v * (1 - cst / 2)
                p["proc"] += v * (1 - cst / 2)
                trades.append({"in": days[p["t"]], "out": days[t], "ret": float(p["proc"] / p["amt"] - 1), "hold": t - p["t"] + 1,
                               "code": G["codes"][j], "why": p["go"]})
                del pos[j]
            # 2 開盤買
            free = N_ - len(pos)
            if pend and free > 0:
                tot = cash + sum(p["val"] for p in pos.values())
                for j in pend:
                    if free <= 0:
                        break
                    if j in pos or BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] >= F["lu"][t, j] - 1e-9:
                        continue
                    amt = min(cash, tot / N_)
                    if amt <= tot * 0.005:
                        break
                    cash -= amt
                    pos[j] = {"t": t, "px": Oa[t, j], "amt": amt, "val": amt * (1 - cst / 2), "last": Oa[t, j], "proc": 0.0,
                              "mc": Oa[t, j], "mh": Oa[t, j], "rmax": REL[t - 1, j], "half": False, "go": None, "prior": PRIOR[t - 1, j]}
                    free -= 1
            # 3 盤中停損／停利一半、收盤判斷
            for j in list(pos):
                p = pos[j]
                a = A[t, j]
                if not np.isfinite(a) or BAD[t, j] or p["go"]:
                    if np.isfinite(a) and not BAD[t, j]:
                        p["val"] *= a / p["last"]
                        p["last"] = a
                    continue
                k = t - p["t"] + 1
                exitp, why = None, None
                if stop is not None:
                    sp = p["px"] * (1 - stop)
                    if t > p["t"] and Oa[t, j] <= sp:
                        exitp, why = Oa[t, j], "停損（跳空）"
                    elif La[t, j] <= sp:
                        exitp, why = sp, "停損"
                    if exitp is not None and C[t, j] <= F["ld"][t, j] + 1e-9 and exitp <= F["ld"][t, j] * K[t, j] + 1e-9:
                        exitp, why = None, None
                if exitp is None and r["kind"] == "tp" and not p["half"] and Ha[t, j] >= p["px"] * (1 + r["x"]):
                    tpx = max(Oa[t, j], p["px"] * (1 + r["x"])) if t > p["t"] else p["px"] * (1 + r["x"])
                    v = p["val"] * tpx / p["last"]
                    cash += v / 2 * (1 - cst / 2)
                    p["proc"] += v / 2 * (1 - cst / 2)
                    p["val"], p["last"], p["half"] = v / 2, tpx, True
                if exitp is None and r["kind"] == "split" and not p["half"] and k >= BASE and C[t, j] > F["ld"][t, j] + 1e-9:
                    v = p["val"] * a / p["last"]   # 現行出場那天收盤先賣 w
                    cash += v * r["w"] * (1 - cst / 2)
                    p["proc"] += v * r["w"] * (1 - cst / 2)
                    p["val"], p["last"], p["half"] = v * (1 - r["w"]), a, True
                if r["kind"] == "roll" and t - p.get("rt", p["t"]) + 1 >= cap and sig[max(0, t - r["look"] + 1):t + 1, j].any():
                    p["rt"] = t + 1   # 到期前又出訊號（還是候選）→ 不賣，從明天起再抱一輪
                    p["rolls"] = p.get("rolls", 0) + 1
                if exitp is None and t - p.get("rt", p["t"]) + 1 >= cap and C[t, j] > F["ld"][t, j] + 1e-9:
                    exitp, why = a, f"持有 {cap} 天"
                if exitp is not None:
                    v = p["val"] * exitp / p["last"]
                    cash += v * (1 - cst / 2)
                    p["proc"] += v * (1 - cst / 2)
                    trades.append({"in": days[p["t"]], "out": days[t], "ret": float(p["proc"] / p["amt"] - 1), "hold": k,
                                   "code": G["codes"][j], "why": why})
                    del pos[j]
                    continue
                p["val"] *= a / p["last"]
                p["last"] = a
                p["mc"], p["mh"] = max(p["mc"], a), max(p["mh"], Ha[t, j] if np.isfinite(Ha[t, j]) else a)
                if np.isfinite(REL[t, j]):
                    p["rmax"] = REL[t, j] if not np.isfinite(p["rmax"]) else max(p["rmax"], REL[t, j])
                rr = r.get("sub", r)
                n = rr.get("n", 10)
                ma = MA[n][t, j]
                rma = RELMA[n][t, j] if n in RELMA else np.nan
                pa = A[t - 1, j]
                if (r["kind"] != "split" or k >= BASE) and weak(rr, k, BASE, a, Oa[t, j], pa, Oa[t - 1, j], p["px"], ma if np.isfinite(ma) else None, p["mc"], p["mh"],
                        ATR[t, j] if np.isfinite(ATR[t, j]) else None, p["prior"] if np.isfinite(p["prior"]) else None,
                        REL[t, j] if np.isfinite(REL[t, j]) else None, p["rmax"] if np.isfinite(p["rmax"]) else None,
                        rma if np.isfinite(rma) else None):
                    p["go"] = "轉弱"
            nav = cash + sum(p["val"] for p in pos.values())
            eq[days[t]] = nav
            expo[days[t]] = (nav - cash) / nav if nav > 0 else 0
            pend = []
            if t + 1 < len(days):
                js = np.flatnonzero(sig[t] & ~BAD[t])
                if rng is not None and len(js):
                    pool = np.flatnonzero(~BAD[t] & (F["val20"][t] >= 5e7) & (C[t] >= 10))
                    js = rng.choice(pool, size=min(len(js), len(pool)), replace=False)
                else:
                    js = js[np.argsort(-score[t, js], kind="stable")]
                pend = [int(j) for j in js[:N_ * 2]]
        return N.Result(eq=eq, trades=trades, expo=expo, extra={})

    di = {d: i for i, d in enumerate(days)}
    res = {}
    for name, r in rules:
        if r.get("lowdt") is False:
            continue
        out = sim(r)
        m = V.metrics(out) or {}
        a = V.metrics(out, None, "2019-12-31") or {}
        b = V.metrics(out, "2020-01-01") or {}
        t = m.get("trades") or {}
        hold = float(np.mean([x["hold"] for x in out.trades])) if out.trades else None
        xs = [x["ret"] * 100 - (TW[di[x["out"]]] / TW[di[x["in"]] - 1] - 1) * 100 for x in out.trades
              if np.isfinite(TW[di[x["out"]]]) and np.isfinite(TW[di[x["in"]] - 1])]
        res[name] = {"sharpe": m.get("sharpe"), "avg": t.get("avg"), "win": t.get("win"), "n": t.get("n"), "mdd": m.get("mdd"),
                     "hold": round(hold, 1) if hold else None, "parts": {"≤2019": a.get("sharpe"), "2020+": b.get("sharpe")},
                     "yearly": m.get("yearly"), "ann": V.annual(m), "xavg": round(float(np.mean(xs)), 2) if xs else None,
                     "cases": [{"code": x["code"], "in": x["in"], "out": x["out"], "ret": round(x["ret"] * 100, 2), "why": x["why"]}
                               for x in out.trades if x["code"] in CASES],
                     "worst": sorted(({"in": x["in"], "code": x["code"], "ret": x["ret"]} for x in out.trades), key=lambda x: x["ret"])[:3]}
        if verbose:
            show(name, res[name])
    return res, sim


# ───────── 補充 1：live_newhigh 進場方式（2026-12-27） ─────────
def entry(verbose=True):
    import research_scorecard as SC
    res = {}
    runs = {m: SC.newhigh_trades(mode=m) for m in ("pullback", "breakout", "day3", "combo")}
    names = {"pullback": "現行（突破後 1～3 天回檔才買）", "breakout": "突破當天收盤買", "day3": "沒回檔、第 3 天收盤買（被現行錯過的那批）",
             "combo": "現行＋沒回檔第 3 天補買"}
    for m, tr in runs.items():
        res[names[m]] = slim(SC.swing_report(tr, names[m]))
        if verbose:
            show(names[m], res[names[m]])
    tags = {"pull": "突破當天買｜之後有回檔（現行會買的）", "none": "突破當天買｜之後 3 天都沒回檔", "fell": "突破當天買｜之後跌破前高"}
    for tg, nm in tags.items():
        sub = [t for t in runs["breakout"] if t.get("tag") == tg]
        if len(sub) >= 30:
            res[nm] = slim(SC.swing_report(sub, nm))
            if verbose:
                show(nm, res[nm])
    return res


# ───────── 補充 2：族群點火（live_theme）出場（2026-12-27） ─────────
THEME_RULES = [
    ("現行（每檔固定 120 天）", {"ma": None, "cap": 120}),
    ("跌破 40 日線", {"ma": 40}),
    ("跌破 60 日線", {"ma": 60}),
    ("跌破 120 日線", {"ma": 120}),
    ("跌破 60 日線（最長 120 天）", {"ma": 60, "cap": 120}),
    ("跌破 60 日線＋創一年新高買回（點火後 250 天內）", {"ma": 60, "rb": 250}),
    ("跌破 60 日線＋創一年新高買回（點火後 750 天內）", {"ma": 60, "rb": 750}),
    ("跌破 60 日線＋買回最多 1 次（750 天內）", {"ma": 60, "rb": 750, "rbmax": 1}),
    ("跌破 60 日線＋買回最多 3 次（750 天內）", {"ma": 60, "rb": 750, "rbmax": 3}),
    ("跌破 40 日線＋創一年新高買回（750 天內）", {"ma": 40, "rb": 750}),
    ("跌破 120 日線＋創一年新高買回（750 天內）", {"ma": 120, "rb": 750}),
]
THEME_CASES = {"8046", "3189", "3037"}   # 使用者的實例：IC 載板 2025-08-27 點火（南電、景碩、欣興）


def theme(verbose=True, rules=None, slots=None):
    import research_scorecard as SC
    from research_scorecard import DATA
    COST = 0.47
    base = [t for t in SC.theme_trades() if t.get("picks")]
    px = {}

    def load(c):
        if c not in px:
            f = DATA / "research" / "yahoo_adj" / f"{c}.json"
            rows = [r for r in json.loads(f.read_text(encoding="utf-8"))["d"] if all(r[1:5]) and r[6]] if f.exists() else []
            d = [r[0] for r in rows]
            px[c] = {"d": d, "o": [r[1] * r[6] / r[4] for r in rows], "c": [r[6] for r in rows],
                     "lim": [0.065 if x < "2015-06-01" else 0.095 for x in d], "ix": {x: i for i, x in enumerate(d)}}
        return px[c]

    res = {}
    grp = {"現行（族群等權，總表口徑）": slim(SC.swing_report(base, "族群點火現行"))}
    if verbose:
        show("現行（族群等權，總表口徑）", grp["現行（族群等權，總表口徑）"])
    for name, r in (rules or THEME_RULES):
        legs, cases = [], []
        for t in base:
            e_day = t["path"][0][0]
            for c in t["picks"]:
                P = load(c)
                e = P["ix"].get(e_day)
                if e is None:
                    continue
                s0 = P["ix"].get(t["sig"], e - 1)
                cl, op, d = P["c"], P["o"], P["d"]
                n_rb, chain = 0, []
                while e is not None:
                    E = cl[e]
                    path, sold = [(d[e], 0.0)], None
                    for j in range(e + 1, len(d)):
                        k = j - e
                        if r.get("cap") and k >= r["cap"]:
                            sold = j
                            break
                        path.append((d[j], (cl[j] / E - 1) * 100))
                        if r["ma"] and j >= r["ma"] and cl[j] < sum(cl[j - r["ma"] + 1:j + 1]) / r["ma"]:
                            sold = j + 1
                            break
                    if sold is not None and sold < len(d):
                        path.append((d[sold], (op[sold] / E - 1) * 100 - COST))
                    else:
                        path[-1] = (path[-1][0], path[-1][1] - COST)
                    legs.append({"code": c, "path": path})
                    chain.append({"code": c, "in": d[e], "out": path[-1][0], "ret": round(path[-1][1], 1), "rb": len(chain) > 0})
                    e = None
                    if not r.get("rb") or sold is None or sold >= len(d) or (r.get("rbmax") is not None and n_rb >= r["rbmax"]):
                        break
                    for j in range(sold, min(len(d), s0 + r["rb"] + 1)):   # 賣出後：收盤創一年新高（收盤漲停買不到）→ 當天收盤買回
                        if j >= 250 and cl[j] >= max(cl[j - 249:j + 1]) and cl[j] / cl[j - 1] - 1 < P["lim"][j]:
                            e, n_rb = j, n_rb + 1
                            break
                if c in THEME_CASES and t["sig"] >= "2025-08-01":
                    cases += chain
        if slots:   # 點火先後、同一次點火照 60 天漲幅（挑檔順序）
            legs = SC.cap_slots(legs, slots)
        rep = SC.swing_report(legs, name)
        res[name] = slim(rep)
        res[name]["cases"] = cases
        if verbose:
            show(name, res[name])
            for x in cases:
                print("   ", x)
    return {**grp, **res}


# ───────── 續抱：持有中同一檔又出訊號 → 不另外買一筆，延長原本那筆（2026-12-27） ─────────
def roll_newhigh(verbose=True):
    import research_scorecard as SC
    COST = 0.47
    tr = SC.newhigh_trades(meta=True)
    res = {"現行（各筆獨立，重疊時部位疊加）": slim(SC.swing_report(tr, "現行"))}
    by = {}
    for t in tr:
        by.setdefault(t["code"], []).append(t)
    for look, nm in ((12, "持有中又出訊號就延長（不另外買）"), (3, "到期前 3 天內又出訊號才延長")):
        out, n_roll, saved = [], 0, 0
        for c, ts in by.items():
            ts.sort(key=lambda x: x["b"])
            k = 0
            while k < len(ts):
                t0 = ts[k]
                f, b = t0["f"], t0["b"]
                end = b + 12
                k += 1
                while k < len(ts) and ts[k]["b"] <= end - 1 and ts[k]["b"] >= end - look:
                    end = ts[k]["b"] + 12
                    k += 1
                    n_roll += 1
                while k < len(ts) and ts[k]["b"] < end:   # 持有中但不在延長窗內的訊號：照現行另買一筆
                    out.append(ts[k])
                    k += 1
                d, o, cl = f["d"], f["o"], f["c"]
                E = cl[b]
                end = min(end, len(d) - 1)
                path = [(d[b], 0.0)] + [(d[j], (cl[j] / E - 1) * 100) for j in range(b + 1, end)]
                path.append((d[end], (o[end] / E - 1) * 100 - COST))
                out.append({"code": c, "path": path})
        rep = slim(SC.swing_report(out, nm))
        rep["rolls"] = n_roll
        res[nm] = rep
        if verbose:
            show(nm, rep)
            print("    延長次數", n_roll)
    return res


# ───────── 整批換股（2026-12-27 使用者規定）：持有期間不加買；到期前一天看新名單，重疊的續抱，只換不一樣的 ─────────
def _metrics(eq, trades, expo):
    import research_newstrat_lib as N
    from bt import validate as V
    res = N.Result(eq=eq, trades=trades, expo=expo, extra={})
    m = V.metrics(res) or {}
    a = V.metrics(res, None, "2019-12-31") or {}
    b = V.metrics(res, "2020-01-01") or {}
    t = m.get("trades") or {}
    hold = float(np.mean([x["hold"] for x in trades])) if trades else None
    return {"sharpe": m.get("sharpe"), "avg": t.get("avg"), "win": t.get("win"), "n": t.get("n"), "mdd": m.get("mdd"),
            "hold": round(hold, 1) if hold else None, "parts": {"≤2019": a.get("sharpe"), "2020+": b.get("sharpe")},
            "yearly": m.get("yearly"), "ann": V.annual(m), "expo": round(float(np.mean(list(expo.values()))) * 100, 1) if expo else None}


def batch_newhigh(verbose=True):
    """新高法：T 收盤買名單（最多 N 檔、每檔 1/N）→ T+11 13:15 看新名單：重疊的續抱、新的當天收盤買、其他 T+12 開盤賣；
    對照：同樣 N 格、有空格就補（每筆抱到 +12 天開盤）。名單超過 N 檔時先買近 20 天漲最多的"""
    import research_scorecard as SC
    COST = 0.47 / 100
    tr = SC.newhigh_trades(meta=True)
    tw = SC._twii()
    days = sorted(d for d in tw if d >= "2012-01-01")
    di = {d: i for i, d in enumerate(days)}
    px = {}
    sig = {}
    for t in tr:
        f, b = t["f"], t["b"]
        c = t["code"]
        if c not in px:
            px[c] = {d_: (f["o"][j], f["c"][j]) for j, d_ in enumerate(f["d"])}
        mom = f["c"][b] / f["c"][b - 20] if b >= 20 else 1
        if f["d"][b] in di:
            sig.setdefault(di[f["d"][b]], []).append((mom, c))
    for k in sig:
        sig[k] = [c for _, c in sorted(sig[k], reverse=True)]

    def run(Nn, mode):
        cash, pos, eq, expo, trades = 1.0, {}, {}, {}, []
        bt0, sells = None, set()
        for t, d in enumerate(days):
            # 開盤：賣掉昨天決定要換掉的（或固定持有到期的）
            for c in list(pos):
                p = pos[c]
                due = (c in sells) or (mode == "slot" and t - p["t"] >= 12)
                q = px[c].get(d)
                if due and q:
                    v = p["val"] * q[0] / p["last"]
                    cash += v * (1 - COST / 2)
                    trades.append({"in": days[p["t"]], "out": d, "ret": float(v * (1 - COST / 2) / p["amt"] - 1), "hold": t - p["t"], "code": c})
                    del pos[c]
            sells = {c for c in sells if c in pos}
            # 收盤估值
            for c, p in pos.items():
                q = px[c].get(d)
                if q:
                    p["val"] *= q[1] / p["last"]
                    p["last"] = q[1]
            nav = cash + sum(p["val"] for p in pos.values())
            lst = sig.get(t, [])

            def buy(cs):
                nonlocal cash
                for c in cs:
                    q = px[c].get(d)
                    if not q or c in pos:
                        continue
                    amt = nav / Nn
                    cash -= amt
                    pos[c] = {"t": t, "amt": amt, "val": amt * (1 - COST / 2), "last": q[1]}
            if mode == "slot":
                free = Nn - len(pos)
                if free > 0 and lst:
                    buy([c for c in lst if c not in pos][:free])
            else:
                if bt0 is not None and t - bt0 >= 11:          # T+11：看新名單
                    new = lst[:Nn]
                    sells = {c for c in pos if c not in new}    # 不在新名單的：明天開盤賣
                    buy([c for c in new if c not in pos][:Nn - (len(pos) - len(sells))])
                    bt0 = t if any(c not in sells for c in pos) else None
                elif bt0 is None and not (pos.keys() - sells) and lst:   # 沒有持股：有名單就開新的一批
                    buy(lst[:Nn])
                    bt0 = t
            nav = cash + sum(p["val"] for p in pos.values())
            eq[d] = nav
            expo[d] = min(1.0, max(0.0, sum(p["val"] for p in pos.values() if p is not None) / nav)) if nav > 0 else 0
        return _metrics(eq, trades, expo)

    res = {"現行（沒有格子上限，總表口徑）": slim(SC.swing_report(tr, "現行"))}
    for Nn in (5, 10):
        res[f"{Nn} 格、有空格就補（每筆抱 12 天）"] = run(Nn, "slot")
        res[f"{Nn} 格、整批換股（T+11 看名單、重疊續抱）"] = run(Nn, "batch")
    if verbose:
        for k, m in res.items():
            show(k, m)
    return res


def batch_lowdt(verbose=True, stop=0.12):
    """大型低當沖比新高：10 格；第 19 天收盤看當天名單 → 第 20 天開盤：重疊的續抱、其他賣、新的買；停損 −12% 的格子留現金到下次換股"""
    import research_newstrat_lib as N
    import research_nh_lowdt as L
    from bt import costs
    G = N.G
    F = N.feats()
    O, Lw, A, K, BAD, C = G["O"], G["L"], G["A"], G["K"], G["BAD"], G["C"]
    with np.errstate(invalid="ignore"):
        Oa, La = O * K, Lw * K
    p0 = L.SPEC.params
    sig, score = L.signal(p0)
    days = G["days"]
    H = p0["H"]
    cst = costs.cost("stock_swing")

    def run(Nn=10):
        t0 = next(i for i, d in enumerate(days) if d >= L.SPEC.start)
        cash, pos, eq, expo, trades = 1.0, {}, {}, {}, []
        be, plan = None, None   # be：這一批的進場日；plan：(要買的, 要賣的) 明天開盤做
        for t in range(t0, len(days)):
            if plan is not None:
                buys, sells = plan
                for j in list(pos):
                    if j in sells:
                        if BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] <= F["ld"][t, j] + 1e-9:
                            continue   # 開盤跌停賣不掉：留著，下次換股再賣
                        p = pos.pop(j)
                        v = p["val"] * Oa[t, j] / p["last"]
                        cash += v * (1 - cst / 2)
                        trades.append({"in": days[p["t"]], "out": days[t], "ret": float(v * (1 - cst / 2) / p["amt"] - 1), "hold": t - p["t"] + 1, "code": G["codes"][j]})
                nav = cash + sum(p["val"] * (Oa[t, j] / p["last"] if np.isfinite(Oa[t, j]) else 1) for j, p in pos.items())
                for j in buys:
                    if len(pos) >= Nn:
                        break
                    if j in pos or BAD[t, j] or not np.isfinite(Oa[t, j]) or O[t, j] >= F["lu"][t, j] - 1e-9:
                        continue
                    amt = min(cash, nav / Nn)
                    if amt <= nav * 0.005:
                        break
                    cash -= amt
                    pos[j] = {"t": t, "px": Oa[t, j], "amt": amt, "val": amt * (1 - cst / 2), "last": Oa[t, j]}
                be = t if pos else None
                plan = None
            for j in list(pos):
                p = pos[j]
                a = A[t, j]
                if not np.isfinite(a) or BAD[t, j]:
                    continue
                sp = p["px"] * (1 - stop)
                ex = None
                if t > p["t"] and Oa[t, j] <= sp:
                    ex = Oa[t, j]
                elif La[t, j] <= sp:
                    ex = sp
                if ex is not None and not (C[t, j] <= F["ld"][t, j] + 1e-9 and ex <= F["ld"][t, j] * K[t, j] + 1e-9):
                    v = p["val"] * ex / p["last"]
                    cash += v * (1 - cst / 2)
                    trades.append({"in": days[p["t"]], "out": days[t], "ret": float(v * (1 - cst / 2) / p["amt"] - 1), "hold": t - p["t"] + 1, "code": G["codes"][j]})
                    del pos[j]
                    continue
                p["val"] *= a / p["last"]
                p["last"] = a
            nav = cash + sum(p["val"] for p in pos.values())
            eq[days[t]] = nav
            expo[days[t]] = (nav - cash) / nav if nav > 0 else 0
            if t + 1 >= len(days):
                break
            js = np.flatnonzero(sig[t] & ~BAD[t])
            js = [int(j) for j in js[np.argsort(-score[t, js], kind="stable")]][:Nn]
            if be is not None and t - be + 1 >= H - 1:          # 第 19 天收盤：看新名單
                keep = [j for j in pos if j in js]
                plan = ([j for j in js if j not in keep], {j for j in pos if j not in keep})
            elif be is None and js:                              # 沒有持股：有名單就開新的一批
                plan = (js, set(pos))
        return _metrics(eq, trades, expo)

    res = {"10 格、整批換股（第 19 天看名單、重疊續抱）": run(10)}
    if verbose:
        for k, m in res.items():
            show(k, m)
    return res


# ───────── 格子上限（2026-12-27 使用者決定波段改最多 10 格） ─────────
def slots(verbose=True):
    import research_scorecard as SC
    res = {"新高法：不限格（舊）": slim(SC.swing_report(SC.newhigh_trades(), "不限"))}
    for n in (5, 10, 15):
        res[f"新高法：最多 {n} 格"] = slim(SC.swing_report(SC.newhigh_trades(slots=n), f"{n} 格"))
    th = theme(verbose=False, rules=THEME_RULES[:1])
    res["族群點火：族群等權（現行總表）"] = th["現行（族群等權，總表口徑）"]
    res["族群點火：每檔分開、不限格"] = th["現行（每檔固定 120 天）"]
    th10 = theme(verbose=False, rules=THEME_RULES[:1], slots=10)
    res["族群點火：每檔分開、最多 10 格"] = th10["現行（每檔固定 120 天）"]
    if verbose:
        for k, m in res.items():
            show(k, m)
    return res


def main():
    want = sys.argv[1] if len(sys.argv) > 1 else "all"
    out = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if want in ("newhigh", "all"):
        print("== live_newhigh（逐筆、總表口徑）==")
        out["live_newhigh"] = newhigh()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if want in ("lowdt", "all"):
        print("== sw_nh_lowdt（10 格複利、停損 −12%）==")
        out["sw_nh_lowdt"], _ = lowdt()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if want == "entry":
        print("== live_newhigh 進場方式 ==")
        out["newhigh_entry"] = entry()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if want == "roll":
        print("== live_newhigh 續抱 ==")
        out["newhigh_roll"] = roll_newhigh()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        print("== sw_nh_lowdt 續抱 ==")
        res, _ = lowdt([x for x in RULES if x[1]["kind"] in ("base", "roll")])
        out.setdefault("sw_nh_lowdt", {}).update(res)
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if want == "batch":
        print("== 整批換股 ==")
        out["newhigh_batch"] = batch_newhigh()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        r = batch_lowdt()
        out.setdefault("sw_nh_lowdt", {}).update(r)
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if want == "slots":
        print("== 格子上限 ==")
        out["slots"] = slots()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if want == "theme":
        print("== live_theme 出場 ==")
        out["live_theme"] = theme()
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    write_md(out)


CONCLUSION = [
    "## 結論（2026-12-27 更新：加扣大盤移動停損、最長 120 天、固定天數鄰近值、部分出場、新高法進場、族群點火出場、續抱、整批換股）", "",
    "- **live_newhigh：維持現行（訊號日 +12 天開盤賣）。** 34 種出場沒有一種夏普超過現行 1.24。",
    "- **固定天數不是挑到尖峰（有數據支持）**：live_newhigh 固定 6／12／20 天夏普 1.10／1.24／1.06，是平緩的高原；40、60 天降到 0.84、0.71。",
    "- **抱久賺比較多，但多出來的大多是大盤（有數據支持）**：live_newhigh 每筆從 +2.76%（12 天）升到 +6.52%（60 天），扣大盤後只從 +2.02% 升到 +2.57%；"
    "換算每天的超額，12 天約 0.16%／天、60 天約 0.04%／天 → 這個訊號的優勢集中在前兩週，之後抱著主要是在賺大盤。",
    "- **扣大盤移動停損**：live_newhigh 20% 版每筆扣大盤 +4.11%（最高），但平均抱 67 天、夏普 0.85；2019-22 只有 0.47。大行情吃得到，代價是資金被綁住、波動變大。",
    "- **sw_nh_lowdt：可以考慮改長，但差距都在雜訊範圍。** 這個訊號比較慢（固定 10 天夏普只有 0.74）。"
    "「抱滿 20 天後沒破 10 日線續抱（最長 60）」夏普 1.04、「扣大盤移動停損 20%（最長 120）」0.98（每筆扣大盤 +3.97%，現行 +1.47%），"
    "兩段都略好於現行 0.95（0.47／1.22）；一次測 30 多種，差 0.03～0.09 可能是運氣（推測）。要改要使用者決定。",
    "- **部分出場（2026-12-27 加測）：兩個策略都沒有比現行好。** 現行出場那天先賣 1/3、1/2、2/3，剩下的用扣大盤移動停損 15%／20%、移動停損 15%、破 10 日線續抱（最長 120 天）。"
    "live_newhigh 最好的是「1/2＋破 10 日線」夏普 1.17（現行 1.24）；扣大盤移動停損版 0.98～1.06。sw_nh_lowdt 最好的是「1/2＋破 10 日線」1.02（現行 0.95，和全部續抱的 1.04 差不多），其他 0.73～0.94。",
    "- 注意：live_newhigh 的 DD 是除以「同時持有第 90 百分位筆數」的本金，抱越久本金越大，所以長抱版 DD 看起來較小（−12%～−16%）不能直接和現行 −25.7% 比，要看夏普；"
    "部分出場的「扣大盤每筆」是用整段持有期間的大盤報酬去扣，先賣掉的那部分也被扣到，會低估（不準）。",
    "- **live_newhigh 進場方式（2026-12-27 加測）：維持現行。** 突破當天收盤買夏普 0.88（現行 1.24）；現行＋沒回檔第 3 天補買 1.18。"
    "**被現行錯過的那批（突破後 3 天都沒回檔、第 3 天收盤買）只有 108 筆、每筆 +0.80%、夏普 0.13、DD −51.7%**。"
    "同一批如果在突破當天就買，每筆 +12.73%（64 筆），但那是事後才知道「3 天都沒回檔」，漲幅就是那 3 天漲的，買不到（有數據支持）。",
    "- **族群點火出場（2026-12-27 加測）：維持現行（點火後 120 天）。** 使用者提的「跌破 60 日線賣、再創一年新高買回」全樣本夏普 1.01，"
    "比現行每檔固定 120 天的 1.09、族群等權總表口徑的 1.14 都低；只用 60 日線不買回 0.86、DD −61.5%。"
    "唯一比現行高的是「40 日線＋買回」1.17，但 2019-22 只有 0.95（現行 1.14），60／120 日線版本都比現行差 → 不穩、不建議。",
    "- 族群點火實例重現：IC 載板 2025-08-27 點火（挑到景碩、欣興；南電不在前 3 檔），60 日線＋買回：景碩 +17.4% → 2026-01-05 買回 +287.1% → 之後兩次買回 −12.4%、−14.2%；"
    "欣興 +463.8% → 之後兩次買回 −19.2%、−3.8%。現行固定 120 天：景碩 +171.1%、欣興 +213.3%。這條規則是看這個案例想出來的，全樣本沒有贏（有數據支持）。",
    "- **整批換股（2026-12-27 使用者提議：持有期間不加買，到期前一天看新名單，重疊的續抱、只換不一樣的）：兩個策略都明顯變差，不建議。**"
    "live_newhigh 10 格整批換股夏普 0.58、年化 +3.2%、平均資金使用率 9.5%、全期 287 筆；同樣 10 格「有空格就補」夏普 1.27、年化 +20.6%、使用率 36.9%、1,120 筆、DD −22.0%。"
    "sw_nh_lowdt 10 格整批換股夏普 0.64、年化 +4.7%、使用率 14.7%；現行 0.95、年化 +16.7%。"
    "原因（有數據支持）：這兩個是事件型訊號，每天的名單通常只有 0～2 檔，到期那天的名單幾乎是空的，整批換股會讓大部分資金閒置；整批換股適合「每天都有完整排名」的策略（例如動能輪動前 N 名）。",
    "- 舊做法的續抱（持有中又出訊號就延長、到期還是候選就續抱）也沒有改善：live_newhigh 夏普 1.24 → 1.24；sw_nh_lowdt 0.95 → 0.89～0.93。",
    "- **資金有限時建議用「最多 N 格、有空格就補」**：live_newhigh 10 格夏普 1.27（≤2019 1.09／2020+ 1.45）、5 格 1.03（年化 +23.9%、使用率 52.6%）。",
    "- **格子上限（2026-12-27 使用者決定波段改最多 10 格）**：live_newhigh 最多 10 格夏普 1.31、每筆 +2.86%、1,241 筆、DD −29.8%（不限格 1.24、+2.76%、1,410 筆、−25.7%）；"
    "5 格 1.06、15 格 1.29。三段 1.10／1.29／1.63 都不比不限格差 → 已改成 10 格。"
    "族群點火每檔分開算、最多 10 格只有 0.54（不限格 1.09）：一次抱 120 天，10 格很快被占滿、擋掉後面的點火 → 族群點火不改。",
    "- 使用者舉的金居 8358 2025-07-22、合晶 6182 2026-07-13 兩筆不在目前 live_newhigh 回測的交易裡，原因不知道。", ""]


def write_md(out):
    L = ["# 出場方式優化（live_newhigh、sw_nh_lowdt）", "",
         "> 程式：`scripts/research_exit_opt.py`；結果：`data/research/exit_opt.json`。收盤判斷、隔天開盤賣；成本 0.47%（波段）。",
         "> live_newhigh 用總表同一套逐筆口徑（swing_report，本金＝同時持有第 90 百分位筆數）；sw_nh_lowdt 用 10 格複利（sw_sim 口徑、停損 −12%）。", ""] + CONCLUSION
    for sid, title in (("live_newhigh", "創新高動能"), ("sw_nh_lowdt", "大型低當沖比創 60 日新高"),
                       ("newhigh_entry", "創新高動能｜進場方式"), ("newhigh_roll", "創新高動能｜續抱"), ("newhigh_batch", "創新高動能｜整批換股"), ("live_theme", "族群點火｜出場"), ("slots", "格子上限")):
        res = out.get(sid)
        if not res:
            continue
        keys = list(next(iter(res.values()))["parts"].keys())
        L += [f"## {sid}（{title}）", "", "| 出場 | 夏普 | 每筆 | 扣大盤每筆 | 勝率 | DD | 筆數 | 平均持有 | " + " | ".join(f"夏普 {k}" for k in keys) + " |",
              "|---|---|---|---|---|---|---|---|" + "---|" * len(keys)]
        for name, m in res.items():
            pp = " | ".join(f"{(m['parts'].get(k) or 0):.2f}" for k in keys)
            L.append(f"| {name} | {m['sharpe'] or 0:.2f} | {m['avg'] or 0:+.2f}% | {m.get('xavg') if m.get('xavg') is not None else '不知道'}% | {m['win'] or 0:.0f}% | {m['mdd'] or 0:.1f}% | {m['n']} | {m['hold']} | {pp} |")
        L += ["", "逐年（%）：", ""]
        for name, m in res.items():
            y = m.get("yearly") or {}
            L.append(f"- {name}：" + "、".join(f"{k} {v:+.0f}" for k, v in y.items()))
        L += ["", "實例（金居 8358、合晶 6182；每筆含成本 %）：", ""]
        for name, m in res.items():
            cs = [c for c in m.get("cases") or [] if c["in"] >= "2025-01-01"]
            L.append(f"- {name}：" + ("、".join(f"{c['code']} {c['in']}→{c['out']} {c['ret']:+.1f}" for c in cs) or "沒有"))
        L.append("")
    Path(__file__).resolve().parents[1].joinpath("docs/research/exit_opt.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
