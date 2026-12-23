#!/usr/bin/env python3
"""
量價階梯：漲幅與成交量逐日陸續放大的起漲股（sw_climb；2026-12-22 使用者以同亨 5490 為例提出；只研究，不改上線設定）

定義（第 t 天收盤後才知道；看結果前寫死）：
  階梯長度 L＝連續幾天「收漲而且量比前一天大」；基期＝階梯開始前 20 天平均量
  訊號＝L ≥ k、今天量 ≥ m × 基期、還原收盤創 bo 日新高、階梯開始前 20 天漲幅 ≤ pre（還沒漲過，才叫起漲）、
        今天成交 ≥ 5000 萬、收盤 ≥ 10 元、價格可信；只取條件第一次成立的那天
子命令：
  scan      ① 階梯每多走一天的期望值 ② 真飆股被抓到的比例與時間（召回）、訊號後變飆股／失敗的比例（精確），對照出量做多、60 日新高＋量 2 倍、首次漲停
            ③ 樣本內（≤ 2019）選參數 → data/research/climb/scan.json
  scan2     拆開量價階梯與突破位置（消融）、樣本內挑最終版、產生盤中 1 分 K 清單
  intraday  累積量超過昨天全天而且價格過高點的那一刻就買 vs 同一批股票收盤買、隔天開盤買 → data/research/climb/intraday.json
  report    八步驗證、10 個優化點、十輪攻防數字 → docs/research/sw_climb.md
用法：python scripts/research_climb.py scan｜intraday｜report（yahoo_adj 只有 Actions 有：research.yml job=study）
"""
from __future__ import annotations

import gzip
import itertools
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, costs  # noqa: E402
from bt import validate as V  # noqa: E402

G = N.G
OUTD = N.P.DATA / "research" / "climb"
NEED = N.P.DATA / "research" / "intraday_need_climb.json"
IS_END = "2019-12-31"
DAYS = np.array(G["days"])
START = "2012-06-01"
BASE = {"k": 2, "m": 3, "bo": 20, "pre": 0.2, "exit": "ma10", "stop": 0.0, "N": 10, "rank": "val", "gate": 0,
        "entry": "open", "vmin": 5e7, "acc": 0, "r1max": 0.0}
# 第二輪（scan2）126 組裡，使用者要的「量價階梯」型態樣本內夏普最高的一組（1.21；全部最高是 5 日均量 ≥ 2 倍＋60 日線出場 1.36，
# 但它拿掉「起漲前漲幅 ≤ 20%」後樣本外從 1.30 掉到 0.66，不穩，不採用）
FINAL = {**BASE, "trig": "ladder", "k": 2, "m": 3, "bo": 250, "pre": 0, "exit": "ma20"}
_C: dict = {}


def b(x):
    return np.nan_to_num(x, nan=False).astype(bool)


def shift(x, k=1):
    y = np.full(x.shape, np.nan)
    y[k:] = x[:-k]
    return y


def feats():
    """L 階梯長度、vr 今天量÷基期、pre 階梯開始前 20 天漲幅、run 階梯累積漲幅"""
    if _C:
        return _C
    F = N.feats()
    Vv, A = G["V"], G["A"]
    v1 = shift(Vv)
    with np.errstate(invalid="ignore"):
        step = b((F["r1"] > 0) & (Vv > v1)) & ~G["BAD"]
    T, S = A.shape
    L = np.zeros((T, S), np.int32)
    for t in range(1, T):
        L[t] = np.where(step[t], L[t - 1] + 1, 0)
    ti, ji = np.arange(T)[:, None], np.arange(S)[None, :]
    s0 = ti - L                                       # 階梯開始前最後一天
    ok = s0 >= 21
    s0c = np.maximum(s0, 0)
    base = np.where(ok, F["v20"][s0c, ji], np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        a0, a20 = A[s0c, ji], A[np.maximum(s0c - 20, 0), ji]
        _C.update(L=L, base=base, vr=Vv / base, pre=np.where(ok, a0 / a20 - 1, np.nan), run=A / a0 - 1,
                  acc=b(F["r1"] > shift(F["r1"])))
    return _C


def raw_signal(p):
    """條件成立（還沒取第一天）"""
    F, X = N.feats(), feats()
    trig = p.get("trig", "ladder")
    for n in (120,):
        if f"hi{n}" not in F:
            F[f"hi{n}"] = N.P.rmax(G["A"], n)
    with np.errstate(invalid="ignore"):
        if trig == "ladder":                          # 連續 k 天價漲量增、量 ≥ m 倍基期
            s = (X["L"] >= p["k"]) & (X["vr"] >= p["m"])
        elif trig == "spike":                         # 只看當天：收漲、量 ≥ m 倍前 20 日均量
            s = (F["r1"] > 0) & (G["V"] >= p["m"] * F["v20p"])
        elif trig == "ramp":                          # 5 日均量 ≥ m 倍「再往前 20 日均量」、5 天漲：允許中間有一天量縮
            v5 = N.P.rmean(G["V"], 5)
            s = (v5 >= p["m"] * shift(F["v20"], 5)) & (F["r5"] > 0) & (F["r1"] > 0)
        else:                                         # none：只看新高，不看量
            s = F["r1"] > 0
        s = s & (G["VAL"] >= p["vmin"]) & (G["C"] >= 10) & ~G["BAD"]
        if p["bo"]:
            s &= G["A"] > F[f"hi{p['bo']}"]
        if p.get("near"):                             # 離一年高點在 near 以內（0.1＝還差 10% 以內）
            s &= G["A"] >= (1 - p["near"]) * F["hi250"]
        if p["pre"]:
            s &= X["pre"] <= p["pre"]
        if p["acc"]:
            s &= X["acc"]                             # 今天漲幅也比昨天大（嚴格版「漲幅陸續放大」）
        if p["r1max"]:
            s &= F["r1"] <= p["r1max"]
    return b(s)


def signal(p):
    s = raw_signal(p)
    first = s.copy()
    first[1:] &= ~s[:-1]
    return first


def score(name):
    F, X = N.feats(), feats()
    if name.startswith("rand"):                       # 同一天的訊號隨機挑（檢查成績是不是剛好挑對）
        return np.random.default_rng(int(name[4:])).random(G["A"].shape)
    return np.nan_to_num({"val": G["VAL"], "vr": X["vr"], "run": X["run"], "small": -F["val20"]}[name], nan=-1e18)


def market_gate():
    """T-1 收盤的加權在 60 日線上（收盤進場時 T 收盤還沒定，一律用 T-1）"""
    g = b(G["TW"] > N.feats()["tw_ma60"])
    return np.r_[False, g[:-1]]


def sim(p, cost_mult=1.0, seed=None, start=START, sig=None, px=None, slip=0.0, sc=None, add=None):
    """N 格等權複利。entry=open：t+1 開盤買（開盤漲停買不到）；close：t 收盤買（收漲停買不到）；px={(t,j): 盤中還原價} 時用該價
    exit：'H10' 抱到第 10 天收盤；'ma10' 收盤跌破 10 日線 → 隔天開盤賣（最多抱 60 天）；stop：進場價 −x 盤中觸價，跳空用開盤價
    跌停賣不掉就順延。slip：進出場各多付的滑價
    add：遮罩（收盤過一年新高）；給了就分兩次買：進場時還沒過一年高只買半份，之後某天收盤過了 → 隔天開盤補另一半；
    給 (每天收盤, 進場當下) 兩張遮罩時，進場當天用第二張（盤中追價只知道買價，不知道收盤）"""
    add, addE = add if isinstance(add, tuple) else (add, add)
    O, Lw, C, A, K, BAD = G["O"], G["L"], G["C"], G["A"], G["K"], G["BAD"]
    F = N.feats()
    sig = signal(p) if sig is None else sig
    sc = score(p["rank"]) if sc is None else sc
    gate = market_gate() if p["gate"] else None
    cst = costs.cost("stock_swing", cost_mult) + 2 * slip
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= start)
    T = len(days)
    rng = np.random.default_rng(seed) if seed is not None else None
    ma = F[p["exit"]] if p["exit"].startswith("ma") else None
    H = int(p["exit"][1:]) if p["exit"][0] == "H" else 60
    cash, pos, eq, expo, trades, pend = 1.0, {}, {}, {}, [], []
    miss = Counter()
    U = N.liquid(False)

    def buy(j, t, px_, tin):
        nonlocal cash
        tot = cash + sum(q["val"] for q in pos.values())
        full = add is None or bool(addE[t, j] if p["entry"] != "open" else add[t - 1, j])
        amt = min(cash, tot / p["N"] * (1 if full else 0.5))
        if amt <= tot * 0.005:
            return
        cash -= amt
        pos[j] = {"t": tin, "px": px_, "amt": amt, "val": amt * (1 - cst / 2), "last": px_, "out": None, "full": full}

    for t in range(t0, T):
        for j in pend:                                 # 昨天收盤的訊號 → 今天開盤買
            if len(pos) >= p["N"]:
                miss["格子滿了"] += 1
                continue
            if j in pos or BAD[t, j]:
                continue
            if O[t, j] >= F["lu"][t, j] - 1e-9:
                miss["開盤漲停買不到"] += 1
                continue
            buy(j, t, O[t, j] * K[t, j], t)
        pend = []
        for j in list(pos):
            q = pos[j]
            if BAD[t, j] or not np.isfinite(A[t, j]):
                continue
            oa, la, a = O[t, j] * K[t, j], Lw[t, j] * K[t, j], A[t, j]
            if not q["full"] and not q["out"] and t > q["t"] and add[t - 1, j] and O[t, j] < F["lu"][t, j] - 1e-9:
                x = min(cash, (cash + sum(z["val"] for z in pos.values())) / p["N"] * 0.5)
                cash -= x
                q["amt"] += x
                q["val"] += x * (1 - cst / 2) * q["last"] / oa      # 換成昨收基準，跟原部位一起往前算
                q["full"] = True
            ex = why = None
            held = t - q["t"] + 1
            late = p["entry"] != "open"               # 收盤或盤中買 → 進場當天不判斷停損與出場
            if late and t == q["t"]:
                pass
            else:
                if q["out"] and O[t, j] > F["ld"][t, j] + 1e-9:
                    ex, why = oa, q["out"]
                sp = q["px"] * (1 - p["stop"]) if p["stop"] else None
                if ex is None and sp and la <= sp:
                    if oa <= sp and t > q["t"]:
                        ex, why = oa, "停損（跳空）"
                    else:
                        ex, why = sp, "停損"
                    if C[t, j] <= F["ld"][t, j] + 1e-9 and ex <= F["ld"][t, j] * K[t, j]:
                        ex, q["out"] = None, "停損（跌停順延）"
                if ex is None and not q["out"]:
                    if ma is not None and a < ma[t, j]:
                        q["out"] = f"跌破 {p['exit'][2:]} 日線"
                    elif held >= H:
                        if ma is None and C[t, j] > F["ld"][t, j] + 1e-9:
                            ex, why = a, f"持有 {H} 天"
                        else:
                            q["out"] = f"持有 {H} 天"
            if ex is not None:
                v = q["val"] * ex / q["last"] * (1 - cst / 2)
                cash += v
                trades.append({"in": days[q["t"]], "out": days[t], "ret": float(v / q["amt"] - 1), "hold": int(held), "code": G["codes"][j], "why": why})
                del pos[j]
            else:
                q["val"] *= a / q["last"]
                q["last"] = a
        if gate is None or gate[t]:
            js = np.flatnonzero(sig[t] & ~BAD[t])
            if rng is not None and len(js):
                js = rng.choice(np.flatnonzero(U[t]), size=len(js), replace=False)
            else:
                js = js[np.argsort(-sc[t, js], kind="stable")]
            if p["entry"] == "open":
                pend = [int(j) for j in js if j not in pos]
            else:
                for j in js:
                    j = int(j)
                    if j in pos:
                        continue
                    if len(pos) >= p["N"]:
                        miss["格子滿了"] += 1
                        continue
                    if px is not None:
                        e = px.get((t, j))
                        if e is None:
                            continue
                        buy(j, t, e, t)
                        q = pos.get(j)
                        if q:
                            q["val"] *= A[t, j] / e
                            q["last"] = A[t, j]
                        continue
                    if C[t, j] >= F["lu"][t, j] - 1e-9:
                        miss["收盤漲停買不到"] += 1
                        continue
                    buy(j, t, A[t, j], t)
        nav = cash + sum(q["val"] for q in pos.values())
        eq[days[t]] = nav
        expo[days[t]] = 1 - cash / nav if nav > 0 else 0
    op = [{"code": G["codes"][j], "in": days[q["t"]], "ret": float(q["val"] / q["amt"] - 1)} for j, q in pos.items()]
    return Result(eq=eq, trades=trades, expo=expo, extra={"open": op, "miss": dict(miss)})


def stats(r, a=None, z=None):
    m = V.metrics(r, a, z) or {}
    t = m.get("trades") or {}
    return {"ann": V.annual(m), "sharpe": m.get("sharpe"), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "med": t.get("med"),
            "win": t.get("win"), "hold": t.get("holdAvg"), "expo": m.get("expo")}


def tri(r):
    return {"all": stats(r), "IS": stats(r, START, IS_END), "OOS": stats(r, "2020-01-01")}


# ------------------------------------------------------------------ 事件統計
def fwd():
    """收盤買之後的報酬：1／5／10／20 天、隔天開盤買 10／20 天、未來 20 天收盤最高／最低"""
    if "fwd" in G:
        return G["fwd"]
    A = G["A"]
    T = len(A)
    Oa = G["O"] * G["K"]
    R = {}
    with np.errstate(invalid="ignore", divide="ignore"):
        for h in (1, 5, 10, 20):
            x = np.full_like(A, np.nan)
            x[:-h] = A[h:] / A[:-h] - 1
            R[f"c{h}"] = x
        for h in (10, 20):
            x = np.full_like(A, np.nan)
            x[:-h] = A[h:] / Oa[1:T - h + 1] - 1
            R[f"o{h}"] = x
        hi, lo = np.full_like(A, -np.inf), np.full_like(A, np.inf)
        for h in range(1, 21):
            hi[:-h] = np.fmax(hi[:-h], A[h:])
            lo[:-h] = np.fmin(lo[:-h], A[h:])
        hi[-20:] = lo[-20:] = np.nan
        R["hi"], R["lo"] = np.where(np.isfinite(hi), hi, np.nan) / A - 1, np.where(np.isfinite(lo), lo, np.nan) / A - 1
    G["fwd"] = R
    return R


def ev_stats(sig):
    """事件後報酬（%），超額＝減同日股池平均、每天先平均再算 t；pump＝20 天內收盤最高 ≥ +30%；fail＝20 天內收盤最低 ≤ −10% 且最高 < +10%"""
    R, F = fwd(), N.feats()
    U = N.liquid(False)
    nolock = ~b(G["C"] >= F["lu"])
    out = {}
    for nm, per in (("IS", (DAYS >= START) & (DAYS <= IS_END)), ("OOS", DAYS > IS_END)):
        m = sig & per[:, None]
        row = {"n": int(m.sum()), "收漲停": float((m & ~nolock).sum() / max(1, m.sum()) * 100)}
        for k, x in R.items():
            if k in ("hi", "lo"):
                continue
            q = m & np.isfinite(x) & (nolock if k[0] == "c" else True)
            if q.sum() < 20:
                continue
            u = np.nanmean(np.where(U, x, np.nan), axis=1)
            d = np.flatnonzero(q.any(1))
            ex = np.array([x[t, q[t]].mean() - u[t] for t in d]) * 100
            row[k] = {"raw": float(x[q].mean() * 100), "med": float(np.median(x[q]) * 100), "ex": float(ex.mean()),
                      "t": float(ex.mean() / ex.std(ddof=1) * len(ex) ** 0.5), "n": int(q.sum())}
        q = m & np.isfinite(R["hi"])
        if q.sum():
            row["pump"] = float((R["hi"][q] >= 0.3).mean() * 100)
            row["fail"] = float(((R["lo"][q] <= -0.1) & (R["hi"][q] < 0.1)).mean() * 100)
        out[nm] = row
    return out


def waves(th=0.6, win=40):
    """真飆股：40 個交易日內收盤最高漲 ≥ 60%，起點＝波段最低收盤；起漲後高點那天 20 日均成交 ≥ 5000 萬"""
    A, C, F = G["A"], G["C"], N.feats()
    T = len(A)
    i0 = next(i for i, d in enumerate(G["days"]) if d >= START)
    W = []
    for j in range(A.shape[1]):
        a = A[:, j]
        bad = np.isnan(a)
        if bad.all():
            continue
        x = np.where(bad, -np.inf, a)
        t = i0
        while t < T - 5:
            if bad[t] or C[t, j] < 10:
                t += 1
                continue
            seg = x[t:t + win + 1]
            pk = t + int(np.argmax(seg))
            if x[pk] / a[t] - 1 >= th:
                s = t + int(np.nanargmin(a[t:pk + 1]))
                if F["val20"][pk, j] >= 5e7 and not G["BAD"][s:pk + 1, j].any():
                    W.append((s, pk, j))
                t = pk + 1
            else:
                t += 1
    return W


def recall(sig, W, bought=None):
    """真飆股裡，起點到高點之間第一次出訊號：抓到幾 %、第幾天、已漲多少、離高點還有多少（收盤價算）"""
    A = G["A"]
    out = {}
    for nm in ("IS", "OOS"):
        w = [x for x in W if (G["days"][x[0]] <= IS_END) == (nm == "IS")]
        rows = []
        for s, pk, j in w:
            u = np.flatnonzero(sig[s:pk, j])
            if len(u):
                u = s + int(u[0])
                rows.append((u - s, A[u, j] / A[s, j] - 1, A[pk, j] / A[u, j] - 1))
        r = np.array(rows) if rows else np.zeros((0, 3))
        out[nm] = {"waves": len(w), "hit": len(rows), "pct": len(rows) / max(1, len(w)) * 100}
        if len(r):
            out[nm].update(day=float(np.median(r[:, 0])), gone=float(np.median(r[:, 1]) * 100), left=float(np.median(r[:, 2]) * 100))
    return out


def detectors(p):
    F = N.feats()
    lu = b(G["C"] >= F["lu"])
    U = N.liquid(False)
    d = {f"量價階梯（k={p['k']}）": signal(p)}
    for k in (1, 2, 3, 4):
        d[f"階梯 k={k}・量≥{p['m']}倍・{p['bo']}日高"] = signal({**p, "k": k})
    with np.errstate(invalid="ignore"):
        nh = b((G["A"] > F["hi60"]) & (G["V"] >= 2 * F["v20p"])) & U
    nh1 = nh.copy()
    nh1[1:] &= ~nh[:-1]
    d["60 日新高＋量 2 倍（第一天）"] = nh1
    lu1 = lu & U
    lu1[1:] &= ~lu[:-1]
    d["首次漲停"] = lu1
    try:
        import research_volsurge_focus as VF
        s = VF.signal({"zmin": 2})
        s1 = s.copy()
        s1[1:] &= ~s[:-1]
        d["出量做多試行（放量Z≥2，第一天）"] = s1
    except Exception as e:  # noqa: BLE001
        print("出量做多訊號算不出來", repr(e)[:200])
    return d


def case_table(code="5490", a="2026-11-01"):
    X, F = feats(), N.feats()
    if code not in G["codes"]:
        return []
    j = G["codes"].index(code)
    return [[G["days"][t], round(float(G["C"][t, j]), 2), round(float(F["r1"][t, j] * 100), 2), int(np.nan_to_num(G["V"][t, j]) / 1000),
             int(X["L"][t, j]), round(float(X["vr"][t, j]), 2), bool(G["A"][t, j] > F["hi20"][t, j]), bool(G["A"][t, j] > F["hi60"][t, j])]
            for t in range(len(DAYS)) if DAYS[t] >= a and np.isfinite(G["C"][t, j])]


def scan():
    OUTD.mkdir(parents=True, exist_ok=True)
    X = feats()
    F = N.feats()
    res = {"asOf": G["days"][-1], "case5490": case_table()}
    lad = {}
    for k in range(1, 7):                              # 階梯剛好第 k 天
        with np.errstate(invalid="ignore"):
            s = b((X["L"] == k) & (X["vr"] >= 3) & (G["A"] > F["hi20"]) & (X["pre"] <= 0.2) & (G["VAL"] >= 5e7) & (G["C"] >= 10)) & ~G["BAD"]
        lad[k] = ev_stats(s)
    res["ladder"] = lad
    with np.errstate(invalid="ignore"):
        res["pool"] = ev_stats(N.liquid(False))        # 股池基準
    W = waves()
    det = detectors(BASE)
    res["detect"] = {k: {"ev": ev_stats(s), "recall": recall(s, W)} for k, s in det.items()}
    print("飆股", len(W), flush=True)
    rows = []
    for k, m, bo, ex in itertools.product((2, 3), (2, 3, 5), (20, 60), ("H10", "H20", "ma10", "ma20")):
        p = {**BASE, "k": k, "m": m, "bo": bo, "exit": ex}
        r = sim(p)
        rows.append({"p": p, **tri(r)})
        print(k, m, bo, ex, {s: {q: round(rows[-1][s][q] or 0, 2) for q in ("ann", "sharpe", "mdd", "avg")} for s in ("IS", "OOS")}, flush=True)
    res["grid"] = rows
    best = max(rows, key=lambda x: x["IS"]["sharpe"] or -9)
    res["best"] = best
    P = best["p"]
    opt = {}
    for nm, ch in [("收盤買（不等隔天開盤）", {"entry": "close"}), ("大盤濾網", {"gate": 1}), ("停損 −8%", {"stop": 0.08}), ("停損 −12%", {"stop": 0.12}),
                   ("5 檔", {"N": 5}), ("20 檔", {"N": 20}), ("排序：量增倍數", {"rank": "vr"}), ("排序：階梯漲幅", {"rank": "run"}), ("排序：小型優先", {"rank": "small"}),
                   ("不限起漲前漲幅", {"pre": 0}), ("起漲前漲幅 ≤ 10%", {"pre": 0.1}), ("漲幅也要逐日變大", {"acc": 1}), ("成交 ≥ 1 億", {"vmin": 1e8}),
                   ("成交 ≥ 3 億", {"vmin": 3e8}), ("訊號日漲幅 ≤ 7%", {"r1max": 0.07}), ("一年新高", {"bo": 250}), ("不要求新高", {"bo": 0}),
                   ("收盤買＋大盤濾網", {"entry": "close", "gate": 1})]:
        opt[nm] = {"ch": ch, **tri(sim({**P, **ch}))}
        print(nm, {s: round(opt[nm][s]["sharpe"] or 0, 2) for s in ("all", "IS", "OOS")}, flush=True)
    res["opt"] = opt
    (OUTD / "scan.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


def need_mask(p=None):
    """盤中版的前提（只用昨天以前的資料）＋全天量、最高價有到門檻；回傳 (遮罩, 量門檻股數, 價格門檻＝還原 bo 日高與參考價較高者)
    累積量只會增加 → 全天量沒到門檻的，盤中一定不會觸發，所以盤中的假訊號（觸發後收盤不成立）都在清單裡"""
    p = p or FINAL
    X, F = feats(), N.feats()
    raw = raw_signal(p)
    T, S = raw.shape
    prev = np.vstack([np.zeros((1, S), bool), raw[:-1]])
    with np.errstate(invalid="ignore", divide="ignore"):
        lv = np.fmax(F[f"hi{p['bo']}"] / G["K"], G["REF"]) if p["bo"] else G["REF"]
        if p.get("near"):
            lv = np.fmax(lv, (1 - p["near"]) * F["hi250"] / G["K"])
        if p.get("trig", "ladder") == "ladder":
            L1 = np.vstack([np.zeros((1, S), int), X["L"][:-1]])
            s0 = np.maximum(np.arange(T)[:, None] - 1 - L1, 0)
            ji = np.arange(S)[None, :]
            thr = np.fmax(shift(G["V"]), p["m"] * F["v20"][s0, ji])
            pre = G["A"][s0, ji] / G["A"][np.maximum(s0 - 20, 0), ji] - 1
            ok = L1 >= p["k"] - 1
        else:
            thr = (p["m"] if p.get("trig") == "spike" else 0) * F["v20p"]
            pre = X["pre"]
            ok = np.ones((T, S), bool)
        if p["pre"]:
            ok = ok & (pre <= p["pre"])
        q = b(ok & (G["V"] > thr) & (G["H"] > lv) & (G["V"] * G["H"] >= p["vmin"]) & (G["REF"] >= 10)) & ~G["BAD"] & ~prev
    return q, thr, lv


def intraday_px(delay=1, last=260):
    """1 分 K：累積量 ≥ 門檻、價格過 20 日高、累積成交額 ≥ 5000 萬的第一分鐘 → 再等 delay 分鐘用那根的收盤價買（13:20 以後不算）
    回傳 {(t, j): {"m": 觸發分鐘, "px": 買價（還原）, "lock": 買的時候已漲停}}、檢核數字"""
    q, thr, lv = need_mask()
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    out, chk = {}, Counter()
    t0 = next(i for i, d in enumerate(G["days"]) if d >= "2020-03-02")
    want = {(int(t), int(j)) for t, j in zip(*np.nonzero(q)) if t >= t0}
    chk["清單"] = len(want)
    for f in sorted((N.P.DATA / "research" / "intraday_1m").glob("*.json.gz")):
        doc = json.loads(gzip.decompress(f.read_bytes()))
        for key, v in doc.items():
            d, c = key.split("|")
            t, j = G["di"].get(d), ci.get(c)
            if (t, j) not in want:
                continue
            if not v or not v[1]:
                chk["沒有 1 分 K"] += 1
                continue
            B = np.array(v[1], float)
            raw = lambda x: v[0] * (1 + x / 1e4)  # noqa: E731
            sc = G["O"][t, j] / raw(B[0, 1])                    # 日線有配股還原時，對齊當天開盤
            cv = np.cumsum(B[:, 5]) * 1000 / sc
            ratio = cv[-1] / G["V"][t, j]
            if not (0.5 <= ratio <= 1.2) or not (0.2 < sc < 5):
                chk["量或價對不上日線"] += 1
                continue
            chk["可用"] += 1
            cl = raw(B[:, 4]) * sc
            hit = np.flatnonzero((cv >= thr[t, j]) & (cl > lv[t, j]) & (np.cumsum(B[:, 5] * 1000 * raw(B[:, 4])) >= 5e7) & (B[:, 0] <= last))
            if not len(hit):
                chk["盤中沒觸發"] += 1
                continue
            m = B[hit[0], 0]
            k = min(int(np.searchsorted(B[:, 0], m + delay)), len(B) - 1)
            out[(t, j)] = {"m": int(m), "px": float(cl[k] * G["K"][t, j]), "lock": bool(cl[k] >= F["lu"][t, j] - 1e-9)}
    chk["1 分 K 還沒抓"] = chk["清單"] - chk["可用"] - chk["沒有 1 分 K"] - chk["量或價對不上日線"]
    return out, dict(chk)


def intraday():
    OUTD.mkdir(parents=True, exist_ok=True)
    A, Oa = G["A"], G["O"] * G["K"]
    F = N.feats()
    T = len(A)
    fin = raw_signal(FINAL)                                       # 收盤時條件也成立
    res = {}
    cst = costs.cost("stock_swing")
    for delay in (0, 1, 5):
        X, chk = intraday_px(delay)
        res[f"檢核_{delay}"] = chk
        rows = []
        for (t, j), e in X.items():
            if t + 10 >= T or e["lock"]:
                continue
            rows.append([e["m"], e["px"], A[t, j], Oa[t + 1, j], A[t + 10, j], fin[t, j], G["C"][t, j] >= F["lu"][t, j] - 1e-9, t, j])
        r = np.array(rows, float)
        if not len(r):
            continue
        m, p0, c, o1, x10, ok, lu = r[:, :7].T
        ok, lu = ok > 0, lu > 0
        f = lambda e, s: {"n": int((s & np.isfinite(x10 / e)).sum()), "avg": float(np.nanmean((x10 / e - 1 - cst)[s]) * 100),  # noqa: E731
                          "med": float(np.nanmedian((x10 / e - 1 - cst)[s]) * 100), "win": float(np.mean((x10 / e - 1 - cst)[s] > 0) * 100)}
        al = np.ones(len(r), bool)
        res[f"延遲{delay}分"] = {
            "觸發": len(X), "買的時候已漲停": sum(e["lock"] for e in X.values()), "觸發時間中位": float(np.median(m)), "10:00 前觸發%": float((m < 60).mean() * 100),
            "收盤也成立%": float(ok.mean() * 100), "收漲停%": float(lu.mean() * 100),
            "全部觸發：盤中買": f(p0, al), "收盤成立：盤中買": f(p0, ok), "收盤不成立：盤中買": f(p0, ~ok),
            "收盤成立且沒漲停：盤中買": f(p0, ok & ~lu), "收盤成立且沒漲停：收盤買": f(c, ok & ~lu), "收盤成立：隔天開盤買": f(o1, ok),
            "收漲停（收盤買不到）：盤中買": f(p0, lu),
            "盤中買比收盤便宜%（收盤成立）": float(np.mean((c / p0 - 1)[ok]) * 100), "盤中買比收盤便宜%（全部）": float(np.mean(c / p0 - 1) * 100),
            "逐時段": {nm: f(p0, (m >= a) & (m < z)) for nm, a, z in (("09:00-09:30", 0, 30), ("09:30-10:30", 30, 90), ("10:30-12:00", 90, 180), ("12:00-13:20", 180, 261))
                    if ((m >= a) & (m < z)).sum() > 20}}
    X, _ = intraday_px(1)
    ok = {k: e for k, e in X.items() if not e["lock"]}
    sg = np.zeros(A.shape, bool)
    for k in ok:
        sg[k] = True
    for ex in ("H20", "ma20", "ma60"):
        P = {**FINAL, "exit": ex}
        res[f"組合_{ex}"] = {
            "盤中買": stats(sim({**P, "entry": "intraday"}, sig=sg, px={k: e["px"] for k, e in ok.items()}, start="2020-03-02")),
            "收盤買": stats(sim({**P, "entry": "close"}, sig=sg & fin, start="2020-03-02")),
            "隔天開盤買": stats(sim(P, sig=sg & fin, start="2020-03-02"))}
    (OUTD / "intraday.json").write_text(json.dumps(res, ensure_ascii=False, default=float, indent=1), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, default=float, indent=1)[:9000])


def scan2():
    """第二輪：拆開「量價階梯」和「突破位置」，看報酬是誰帶來的；樣本內挑最終版 → scan2.json、盤中清單"""
    X, F = feats(), N.feats()
    raw_signal(BASE)
    res = {"asOf": G["days"][-1]}
    # A 事件層：同樣是新高，有沒有階梯差多少
    ev = {}
    for bo in (20, 60, 120, 250):
        for nm, ch in (("只看新高（不看量）", {"trig": "none"}), ("當天量≥3倍", {"trig": "spike"}), ("階梯2天＋量≥3倍", {"trig": "ladder"}),
                       ("5日均量≥2倍", {"trig": "ramp", "m": 2})):
            s = signal({**BASE, "bo": bo, "pre": 0, **ch})
            ev[f"{bo}日高・{nm}"] = ev_stats(s)
    nh = raw_signal({**BASE, "trig": "none", "bo": 250, "pre": 0})
    nh1 = signal({**BASE, "trig": "none", "bo": 250, "pre": 0})
    fresh = ~b(shift(np.nan_to_num(N.P.rmean(nh.astype(float), 60), nan=0.0)) > 0)      # 前 60 天沒創過一年新高
    ev["250日高・60 天內第一次"] = ev_stats(nh1 & fresh)
    ev["250日高・60 天內不是第一次"] = ev_stats(nh1 & ~fresh)
    ev["250日高・階梯＋60 天內第一次"] = ev_stats(signal({**BASE, "bo": 250, "pre": 0}) & fresh)
    ev["階梯但沒過一年高"] = ev_stats(signal({**BASE, "bo": 20, "pre": 0}) & ~b(G["A"] > F["hi250"]))
    res["ev"] = ev
    W = waves()
    res["recall250"] = {nm: recall(signal({**BASE, "bo": 250, "pre": 0, **ch}), W) for nm, ch in
                        (("階梯", {}), ("當天量≥3倍", {"trig": "spike"}), ("只看新高", {"trig": "none"}))}
    j = G["codes"].index("5490") if "5490" in G["codes"] else None
    if j is not None:
        res["case250"] = [[d, bool(G["A"][t, j] > F["hi250"][t, j]), bool(G["A"][t, j] > F["hi120"][t, j]), float(F["hi250"][t, j])]
                          for t, d in enumerate(G["days"]) if d >= "2026-11-30"]
    rows = []
    for (trig, m), bo, ex, pre in itertools.product((("ladder", 2), ("ladder", 3), ("ladder", 5), ("spike", 2), ("spike", 3), ("ramp", 2), ("none", 0)),
                                                    (60, 120, 250), ("H20", "ma20", "ma60"), (0, 0.2)):
        p = {**BASE, "trig": trig, "m": m, "bo": bo, "exit": ex, "pre": pre}
        r = sim(p)
        rows.append({"p": p, **tri(r)})
    res["grid"] = rows
    best = max(rows, key=lambda x: x["IS"]["sharpe"] or -9)
    bl = max((x for x in rows if x["p"]["trig"] == "ladder"), key=lambda x: x["IS"]["sharpe"] or -9)
    res["best"], res["bestLadder"] = best, bl
    # 隨機對照：同樣訊號日與檔數、同樣出場，隨機挑「同樣創一年新高」的股票（拆出階梯本身的貢獻）
    P = bl["p"]
    pool = raw_signal({**P, "trig": "none"})
    out = []
    sg = signal(P)
    for sd in range(10):
        rng = np.random.default_rng(sd)
        z = np.zeros_like(sg)
        for t in np.flatnonzero(sg.any(1)):
            c = np.flatnonzero(pool[t])
            if len(c):
                z[t, rng.choice(c, size=min(len(c), int(sg[t].sum())), replace=False)] = True
        out.append(tri(sim(P, sig=z)))
    res["randSameHigh"] = out
    # 盤中清單：階梯版（使用者要的型態），新到舊
    q, _, _ = need_mask(P)
    t0 = next(i for i, d in enumerate(G["days"]) if d >= "2020-03-02")
    need = sorted(([G["days"][t], G["codes"][k], round(float(G["REF"][t, k]), 4)] for t, k in zip(*np.nonzero(q)) if t >= t0), key=lambda x: x[0], reverse=True)
    NEED.write_text(json.dumps(need, separators=(",", ":")), encoding="utf-8")
    res["needN"] = len(need)
    (OUTD / "scan2.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    print(len(need), best["p"], bl["p"], flush=True)


XS = (0.05, 0.06, 0.07, 0.08, 0.085, 0.09)


CHECK = (240, 250, 255, 260)    # 收盤前確認的時點：13:00、13:10、13:15、13:20
LATE = (3, 5)    # 看到推播再手動下單的延遲（分鐘）


def hybrid_bars(last=260, volx=1.0, p=None):
    """每個候選日讀一次 1 分 K：{(t, j): {"trig": (觸發分鐘, 下一分鐘收盤價, 當時是否漲停), x: 觸發後第一次漲幅 ≥ x 的 (分鐘, 下一分鐘收盤, 下一分鐘最高, 是否已漲停)}}
    價格都是還原價。盤中不知道最後會不會漲停，所以只要碰到門檻就算一筆"""
    q, thr, lv = need_mask(p)
    thr = thr * volx                                  # 量門檻放大（檢查證交所與 Yahoo 成交量口徑不同的影響）
    F = N.feats()
    ci = {c: j for j, c in enumerate(G["codes"])}
    t0 = next(i for i, d in enumerate(G["days"]) if d >= "2020-03-02")
    want = {(int(t), int(j)) for t, j in zip(*np.nonzero(q)) if t >= t0}
    out = {}
    for f in sorted((N.P.DATA / "research" / "intraday_1m").glob("*.json.gz")):
        for key, v in json.loads(gzip.decompress(f.read_bytes())).items():
            d, c = key.split("|")
            t, j = G["di"].get(d), ci.get(c)
            if (t, j) not in want or not v or not v[1]:
                continue
            B = np.array(v[1], float)
            raw = lambda x: v[0] * (1 + x / 1e4)  # noqa: E731
            sc = G["O"][t, j] / raw(B[0, 1])
            cv = np.cumsum(B[:, 5]) * 1000 / sc
            if not (0.5 <= cv[-1] / G["V"][t, j] <= 1.2) or not (0.2 < sc < 5):
                continue
            cl, hi, mi, K, lu = raw(B[:, 4]) * sc, raw(B[:, 2]) * sc, B[:, 0], G["K"][t, j], F["lu"][t, j] - 1e-9
            e: dict = {}
            for m in CHECK:    # 收盤前 m 分鐘時看到的樣子：(條件成立, 已漲停)
                a = int(np.searchsorted(mi, m, "right")) - 1
                if a >= 0:
                    e["c", m] = (bool(cv[a] >= thr[t, j] and cl[a] > lv[t, j] and np.sum(B[:a + 1, 5] * 1000 * raw(B[:a + 1, 4])) >= 5e7), bool(cl[a] >= lu))
            hit = np.flatnonzero((cv >= thr[t, j]) & (cl > lv[t, j]) & (np.cumsum(B[:, 5] * 1000 * raw(B[:, 4])) >= 5e7) & (mi <= last))
            if len(hit):
                a = int(hit[0])
                k = min(a + 1, len(B) - 1)
                e["trig"] = (int(mi[a]), float(cl[k] * K), bool(cl[k] >= lu))
                for x in XS:
                    h = np.flatnonzero((np.arange(len(B)) >= a) & (cl >= G["REF"][t, j] * (1 + x)) & (mi <= last))
                    if len(h):
                        k = min(int(h[0]) + 1, len(B) - 1)
                        e[x] = (int(mi[h[0]]), float(cl[k] * K), float(hi[k] * K), bool(cl[k] >= lu))
                        for d in LATE:
                            k = min(int(h[0]) + d, len(B) - 1)
                            e[x, d] = (int(mi[k]), float(cl[k] * K), bool(cl[k] >= lu))
            out[(t, j)] = e
    return out


def exit_px():
    """最終版出場（進場隔天起收盤跌破 20 日線 → 再隔天開盤賣，最多 60 天）：每個 (t, j) 的賣價；所有進場方式用同一個賣價，差別只在買價"""
    A, Oa, ma = G["A"], G["O"] * G["K"], N.feats()["ma20"]
    T = len(A)

    def f(t, j):
        z = min(T - 1, t + 60)
        c = np.flatnonzero(A[t + 1:z + 1, j] < ma[t + 1:z + 1, j])
        u = t + 2 + int(c[0]) if len(c) else t + 61
        return Oa[u, j] if u < T else np.nan
    return f


def hybrid():
    """混合進場（2026-12-23 使用者提出）：觸發後先不買；漲幅到 x 就在漲停前追（下一分鐘成交，已鎖漲停買不到）；其他的收盤仍符合條件就收盤買
    對照：收盤買、隔天開盤買、一觸發就買；同一批有 1 分 K 的候選日"""
    X = hybrid_bars()
    F, A, C, Oa = N.feats(), G["A"], G["C"], G["O"] * G["K"]
    T, S = A.shape
    fin = raw_signal(FINAL)
    lu = b(C >= F["lu"])
    cst = costs.cost("stock_swing")
    ex = exit_px()
    res: dict = {"候選日": len(X), "有觸發": sum("trig" in e for e in X.values()), "收盤符合": sum(bool(fin[k]) for k in X),
                 "收盤符合且收漲停": sum(bool(fin[k] and lu[k]) for k in X)}
    exv = {k: ex(*k) for k in X if k[0] + 2 < T}

    def st(rows):
        r = np.array([(exv[k] / p - 1 - cst) * 100 for k, p in rows if k in exv and np.isfinite(exv[k])])
        y = np.array([G["days"][k[0]] < "2023-07-01" for k, p in rows if k in exv and np.isfinite(exv[k])], bool)
        if len(r) < 20:
            return {"n": len(r)}
        return {"n": len(r), "avg": float(r.mean()), "med": float(np.median(r)), "win": float((r > 0).mean() * 100), "sum": float(r.sum()),
                "前段": float(r[y].mean()), "後段": float(r[~y].mean())}

    def nxt(rows):
        r = np.array([(Oa[k[0] + 1, k[1]] / p - 1 - cst) * 100 for k, p in rows if k[0] + 1 < T and np.isfinite(Oa[k[0] + 1, k[1]])])
        return {"n": len(r), "avg": float(r.mean()), "med": float(np.median(r)), "win": float((r > 0).mean() * 100)} if len(r) else {"n": 0}

    # 進場表：{名稱: {(t, j): (買價, 排序分數)}}；盤中的依時間先到先買，收盤的依當天成交金額（收盤時才知道）
    ent: dict = {"收盤買": {}, "隔天開盤買": {}, "一觸發就買": {}}
    for k, e in X.items():
        t, j = k
        if fin[k] and not lu[k]:
            ent["收盤買"][k] = (A[k], G["VAL"][k])
        if fin[k] and t + 1 < T and not G["BAD"][t + 1, j] and G["O"][t + 1, j] < F["lu"][t + 1, j] - 1e-9:
            ent["隔天開盤買"][k] = (Oa[t + 1, j], G["VAL"][k])
        if "trig" in e and not e["trig"][2]:
            ent["一觸發就買"][k] = (e["trig"][1], 1e15 - e["trig"][0] * 1e9)
    legs = {}
    for x in XS:
        h, pes = {}, {}
        L: dict = {"追到": [], "追到後鎖漲停": [], "追到後沒鎖、收盤仍符合": [], "追到後收盤不符合": [], "收盤買": []}
        locked = 0
        for k, e in X.items():
            if x in e and not e[x][3]:
                p = e[x][1]
                h[k] = (p, 1e15 - e[x][0] * 1e9)
                pes[k] = (min(e[x][2], F["lu"][k] / 0.995 * G["K"][k]), h[k][1])
                L["追到"].append((k, p))
                L["追到後鎖漲停" if lu[k] else "追到後沒鎖、收盤仍符合" if fin[k] else "追到後收盤不符合"].append((k, p))
                continue
            locked += x in e
            if fin[k] and not lu[k]:
                h[k] = pes[k] = (A[k], G["VAL"][k])
                L["收盤買"].append((k, A[k]))
        nm = f"混合 +{x * 100:g}%"
        ent[nm] = h
        ent[nm + "（追價買在下一分鐘最高）"] = pes
        ch = L["追到"]
        legs[nm] = {**{a: st(r) for a, r in L.items()}, "碰到門檻但已鎖住": locked, "鎖漲停比例%": len(L["追到後鎖漲停"]) / max(1, len(ch)) * 100,
                    "追到後收盤不符合→隔天開盤就賣": nxt(L["追到後收盤不符合"]),
                    "同一批改收盤買（沒漲停且符合）": st([(k, A[k]) for k, _ in L["追到後沒鎖、收盤仍符合"]]),
                    "鎖漲停的改隔天開盤買": st([(k, ent["隔天開盤買"][k][0]) for k, _ in L["追到後鎖漲停"] if k in ent["隔天開盤買"]])}
        for d in LATE:    # 晚幾分鐘才買到；那時已鎖漲停就買不到，收盤沒漲停且符合再收盤買
            g = {}
            for k, e in X.items():
                if (x, d) in e and not e[x, d][2]:
                    g[k] = (e[x, d][1], 1e15 - e[x, d][0] * 1e9)
                elif fin[k] and not lu[k]:
                    g[k] = (A[k], G["VAL"][k])
            ent[f"{nm}（晚 {d} 分鐘）"] = g
    # 只在收漲停時改隔天開盤買、其他收盤買（不用盤中盯盤的替代做法）
    alt = dict(ent["收盤買"])
    res["替代_每筆"] = st([(k, v[0]) for k, v in alt.items()] + [(k, v[0]) for k, v in ent["隔天開盤買"].items() if lu[k]])
    res["每筆"] = {nm: st([(k, v[0]) for k, v in d.items()]) for nm, d in ent.items()}
    res["兩段"] = legs

    def port(nm, d, keep=None, slip=0.0):
        sg, px, sc = np.zeros((T, S), bool), {}, np.full((T, S), -1e18)
        for k, (p, z) in d.items():
            if keep is None or keep[k]:
                sg[k], px[k], sc[k] = True, p, z
        if nm == "隔天開盤買":
            return sim({**FINAL, "entry": "open"}, sig=sg, sc=sc, start="2020-03-02", slip=slip)
        return sim({**FINAL, "entry": "intraday"}, sig=sg, px=px, sc=sc, start="2020-03-02", slip=slip)

    main_ = [n for n in ent if "最高" not in n]
    res["組合"], res["組合_滑價0.3%"], res["組合_抽樣"] = {}, {}, {}
    masks = [np.random.default_rng(sd).random((T, S)) < 0.8 for sd in range(12)]    # 每次隨機拿掉 20% 訊號，各種進場用同一組遮罩
    for nm, d in ent.items():
        r = port(nm, d)
        res["組合"][nm] = {**stats(r), "前段夏普": stats(r, None, "2023-06-30")["sharpe"], "後段夏普": stats(r, "2023-07-01")["sharpe"]}
        if nm in main_:
            res["組合_滑價0.3%"][nm] = stats(port(nm, d, slip=0.003))
            z = [stats(port(nm, d, keep=m)) for m in masks]
            res["組合_抽樣"][nm] = {q: [float(np.percentile([y[q] for y in z], c)) for c in (0, 50, 100)] for q in ("sharpe", "ann", "mdd")}
            res["組合_抽樣"][nm]["sharpes"] = [y["sharpe"] for y in z]
        print(nm, {a: round(v or 0, 2) for a, v in res["組合"][nm].items()}, {a: round(v, 2) for a, v in res["每筆"][nm].items()}, flush=True)
    # 代表版（+8.5%）：權益曲線、回撤、逐年報酬、持股明細
    from bt import report as RP
    nm = "混合 +8.5%"
    r, o = port(nm, ent[nm]), port("隔天開盤買", ent["隔天開盤買"])
    cv = {"隔天開盤買（同一批股票）": o.eq, **{k: {d: x for d, x in c.items() if d >= "2020-03-02"} for k, c in bench().items() if "0050" in k}}
    yr = lambda e: {y: (e[max(d for d in e if d[:4] == y)] / e.get(max((d for d in e if d[:4] < y), default=""), e[min(e)]) - 1) * 100 for y in sorted({d[:4] for d in e})}  # noqa: E731
    late = [x["ret"] * 100 for x in r.trades if x["in"] >= "2026-06-01"]
    res["代表版"] = {"名稱": nm, "目前持股": r.extra["open"], "逐年": {"混合": yr(r.eq), **{k: yr(c) for k, c in cv.items()}},
                  "對照": {k: stats(Result(eq=c, trades=[])) for k, c in cv.items()}, "2026-06起": {"n": len(late), "avg": float(np.mean(late or [0])), "win": float(np.mean([x > 0 for x in late or [0]]) * 100)},
                  "最長持有": max(x["hold"] for x in r.trades)}
    V.LAST_CURVE["sw_climb_hybrid"] = {"rets": r.rets(), "trades": r.trades, "open": r.extra["open"], "extra_curves": cv}
    RP.charts({"spec": {"id": "sw_climb_hybrid", "name": "量價階梯・混合進場（+8.5% 追）", "is_end": "2023-06-30", "split_label": " 後段 →"}})
    (OUTD / "hybrid.json").write_text(json.dumps(res, ensure_ascii=False, default=float, indent=1), encoding="utf-8")


LIVE_M = 255    # 上線的收盤前確認時點（13:15）；13:20 成績差不多，選早 5 分鐘是為了留下單時間


def live_entries(X, x=0.085, m=LIVE_M, p=None):
    """上線版進場：觸發後漲幅到 x 且還沒鎖漲停 → 下一分鐘追；其他的在 m 分鐘（255＝13:15）時條件仍成立、還沒漲停 → 掛收盤價買。
    m=None：用收盤資料判斷（回測版）。收盤漲停＝沒買到。回傳 {(t, j): (還原買價, 排序分數)}、收盤前判斷的對錯筆數"""
    F, A, C = N.feats(), G["A"], G["C"]
    fin, lu = raw_signal(p or FINAL), b(C >= F["lu"])
    ent, chk = {}, {k: [] for k in ("兩邊都買", "13:20 判斷買、收盤其實不符合", "收盤符合、但 13:20 還不符合")}
    for k, e in X.items():
        if x in e and not e[x][3]:
            ent[k] = (e[x][1], 1e15 - e[x][0] * 1e9)
            continue
        ok, lk = (bool(fin[k]), False) if m is None else e.get(("c", m), (False, False))
        if ok and not lk and not lu[k]:
            ent[k] = (A[k], G["VAL"][k])
        if m is not None and not lu[k] and not lk and (ok or fin[k]):
            chk["兩邊都買" if ok and fin[k] else "13:20 判斷買、收盤其實不符合" if ok else "收盤符合、但 13:20 還不符合"].append(k)
    return ent, chk


def live_port(ent, keep=None, P=None, **kw):
    T, S = G["A"].shape
    sg, sc = np.zeros((T, S), bool), np.full((T, S), -1e18)
    for k, (_, z) in ent.items():
        if keep is None or keep[k]:
            sg[k], sc[k] = True, z
    return sim({**FINAL, **(P or {}), "entry": "intraday"}, sig=sg, px={k: v[0] for k, v in ent.items()}, sc=sc, start="2020-03-02", **kw)


def watch(t):
    """第 t 天的盤中觀察名單，只用 t−1 收盤以前的資料：昨天收漲且量比前一天大、昨天還沒成立過訊號、今天漲停以內碰得到一年新高
    回傳 [(代號, 參考價, 新高門檻價, 量門檻張, 漲停價)]；價格是當天的實際價格"""
    q, thr, lv = need_mask()
    L1 = feats()["L"][t - 1]
    up, _ = N.P.limits(G["REF"], G["LIM"])
    with np.errstate(invalid="ignore"):
        ok = (L1 >= FINAL["k"] - 1) & (G["REF"][t] >= 10) & ~G["BAD"][t - 1] & ~raw_signal(FINAL)[t - 1] & (lv[t] < up[t]) & np.isfinite(thr[t])
    return [(G["codes"][j], round(float(G["REF"][t, j]), 2), round(float(lv[t, j]), 2), int(thr[t, j] // 1000), round(float(up[t, j]), 2)) for j in np.flatnonzero(ok)]


def live():
    """上線規格檢查：收盤前就判斷和回測「收盤買」差多少、每天要盯幾檔、近 15 天對照答案（給營運核對程式）"""
    X = hybrid_bars()
    T, S = G["A"].shape
    ex, cst, res = exit_px(), costs.cost("stock_swing"), {}
    masks = [np.random.default_rng(sd).random((T, S)) < 0.8 for sd in range(12)]
    for nm, m in [("回測版：收盤才判斷", None), ("13:20 判斷", 260), ("13:15 判斷", 255), ("13:10 判斷", 250), ("13:00 判斷", 240)]:
        ent, chk = live_entries(X, m=m)
        z = [stats(live_port(ent, k)) for k in masks]
        res[nm] = {**stats(live_port(ent)), "抽樣中位": {q: float(np.median([y[q] for y in z])) for q in ("sharpe", "ann", "mdd")}, "抽樣最差DD": min(y["mdd"] for y in z)}
        for a, ks in chk.items():
            v = np.array([(ex(*k) / G["A"][k] - 1 - cst) * 100 for k in ks if k[0] + 2 < T])
            v = v[np.isfinite(v)]
            res[nm][a.replace("13:20", nm[:5])] = {"n": len(ks), "avg": float(v.mean()) if len(v) else None}
        print(nm, res[nm], flush=True)
    # 上線版（13:15 判斷）的圖、持股明細、逐年
    from bt import report as RP
    r = live_port(live_entries(X, m=LIVE_M)[0])
    y25 = stats(r, None, "2025-12-31")
    cv = {k: {d: x for d, x in c.items() if d >= "2020-03-02"} for k, c in bench().items() if "0050" in k}
    res["上線版"] = {"判斷時點": "13:15", **stats(r), "算到2025年底": {q: y25[q] for q in ("ann", "sharpe", "mdd")}, "後段夏普（2023-07 起）": stats(r, "2023-07-01")["sharpe"],
                  "回測目前持股": r.extra["open"], "最長持有": max(x["hold"] for x in r.trades)}
    V.LAST_CURVE["sw_climb_hybrid"] = {"rets": r.rets(), "trades": r.trades, "open": r.extra["open"], "extra_curves": cv}
    RP.charts({"spec": {"id": "sw_climb_hybrid", "name": "量價齊揚（上線版，13:15 確認）", "is_end": "2023-06-30", "split_label": " 後段 →"}})
    t0 = next(i for i, d in enumerate(G["days"]) if d >= "2025-12-01")
    n = [len(watch(t)) for t in range(t0, T, 5)]
    res["每天要盯幾檔（近一年抽樣）"] = {"中位": float(np.median(n)), "九成": float(np.percentile(n, 90)), "最多": max(n)}
    fin, lu = raw_signal(FINAL), b(G["C"] >= N.feats()["lu"])
    day = {}
    for t in range(T - 15, T):
        a = [k for k in X if k[0] == t]
        day[G["days"][t]] = {
            "觀察名單": watch(t), "有觸發": [[G["codes"][k[1]], X[k]["trig"][0]] for k in sorted(a) if "trig" in X[k]],
            "漲8.5%可追": [[G["codes"][k[1]], X[k][0.085][0]] for k in sorted(a) if 0.085 in X[k] and not X[k][0.085][3]],
            "收盤符合": [[G["codes"][j], bool(lu[t, j])] for j in np.flatnonzero(fin[t] & ~fin[t - 1])]}
    res["近15天對照"] = day
    (OUTD / "live_check.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


def volx():
    """上線用證交所日線的量算門檻，比 Yahoo 高（12-23 營運核對：中位 1.036 倍、九成 ≤ 1.15 倍）→ 門檻放大後成績差多少"""
    T, S = G["A"].shape
    masks = [np.random.default_rng(sd).random((T, S)) < 0.8 for sd in range(12)]
    res = {}
    for m in (1.0, 1.036, 1.15):
        ent, _ = live_entries(hybrid_bars(volx=m))
        z = [stats(live_port(ent, k)) for k in masks]
        res[str(m)] = {**stats(live_port(ent)), "可進場": len(ent), "抽樣中位": {q: float(np.median([y[q] for y in z])) for q in ("sharpe", "ann", "mdd")}}
        print(m, res[str(m)], flush=True)
    (OUTD / "volx.json").write_text(json.dumps(res, ensure_ascii=False, default=float, indent=1), encoding="utf-8")


THEMES = {"資安": "資安|資訊安全", "低軌衛星": "衛星(?!導航晶片)", "機器人": "^機器人|協作機器人|減速機|自動化設備", "網通": "網通設備|無線網路設備|區域網路|網路交換器|光通訊$"}


def why(days=60):
    """2026-12-23 使用者問：為什麼沒有資安、低軌衛星、機器人、網通。近 days 天逐檔看：創一年新高的日子卡在哪個條件、有沒有訊號
    再測量門檻放寬會不會比較好（隔天開盤買版，2012 起；同樣訊號隨機抽 80% 做 12 次）"""
    import re
    ind = json.loads((N.P.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    grp = {n: sorted({c for g in ind.values() for x in g["leaves"].values() if re.search(p, x["name"]) for c in x["codes"]}) for n, p in THEMES.items()}
    F, X, A, C, V = N.feats(), feats(), G["A"], G["C"], G["V"]
    T, S = A.shape
    fin, lu = raw_signal(FINAL), b(C >= F["lu"])
    first = signal(FINAL)
    nh = b(A > F["hi250"]) & ~G["BAD"]
    liq = b((G["VAL"] >= 5e7) & (C >= 10))
    t0 = T - days
    ci = {c: j for j, c in enumerate(G["codes"])}
    fl = lambda x, n=2: None if not np.isfinite(x) else round(float(x), n)  # noqa: E731
    st = {}
    for j, c in enumerate(G["codes"]):
        seg = A[t0 - 1:T, j]
        if not np.isfinite(seg).any() or not np.isfinite(A[T - 1, j]):
            continue
        ev = [[G["days"][t], fl(F["r1"][t, j] * 100), int(X["L"][t, j]), fl(V[t, j] / F["v20p"][t, j]), fl(X["vr"][t, j]), fl(G["VAL"][t, j] / 1e8), bool(first[t, j]), bool(lu[t, j])]
              for t in range(t0, T) if nh[t, j]]
        lo = int(np.nanargmin(seg))
        st[c] = {"r20": fl((A[T - 1, j] / A[T - 21, j] - 1) * 100, 1), "r60": fl((A[T - 1, j] / A[t0 - 1, j] - 1) * 100, 1),
                 "low2max": fl((np.nanmax(seg[lo:]) / seg[lo] - 1) * 100, 1), "離一年高": fl((A[T - 1, j] / np.nanmax(A[T - 250:T, j]) - 1) * 100, 1),
                 "val20": fl(F["val20"][T - 1, j] / 1e8), "新高日": ev, "觀察日": 0}
    for t in range(T - 20, T):
        for r in watch(t):
            if r[0] in st:
                st[r[0]]["觀察日"] += 1
    res = {"asOf": G["days"][-1], "from": G["days"][t0], "grp": grp, "stocks": st}
    # 各條件在「創一年新高而且成交 ≥ 5000 萬」的日子裡過關比例：四類股 vs 全市場，近期 vs 2020 起
    pas = {}
    for n, cs in {**grp, "全市場": G["codes"]}.items():
        m = np.zeros(S, bool)
        m[[ci[c] for c in cs if c in ci]] = True
        for lab, a in (("近60天", t0), ("2020起", next(i for i, d in enumerate(G["days"]) if d >= "2020-01-01"))):
            z = nh & liq & m
            z[:a] = False
            k = int(z.sum())
            w = lambda y: round(float((y & z).sum() / max(1, k) * 100), 1)  # noqa: E731
            pas[f"{n}・{lab}"] = {"檔數": int(m.sum()), "新高日": k, "收漲且量增": w(X["L"] >= 1), "連2天": w(X["L"] >= 2), "量≥1.5倍": w(X["vr"] >= 1.5), "量≥2倍": w(X["vr"] >= 2), "量≥3倍": w(X["vr"] >= 3),
                                "全過": w(fin), "訊號數": int((first & m[None, :])[a:].sum())}
    res["過關%"] = pas
    # 放寬量門檻的回測
    v60 = N.P.rmean(V, 60)
    s0 = np.maximum(np.arange(T)[:, None] - X["L"], 0)
    b60 = v60[s0, np.arange(S)[None, :]]
    core = b((X["L"] >= 2) & (G["VAL"] >= 5e7) & (C >= 10)) & nh
    with np.errstate(invalid="ignore", divide="ignore"):
        raws = {f"連2天＋量≥{m}倍": core & b(X["vr"] >= m) for m in (1, 1.5, 2, 2.5, 3, 4)}
        raws["連2天＋量≥2倍（60 日均量當基期）"] = core & b(V / b60 >= 2)
        raws["連2天＋量≥3倍（60 日均量當基期）"] = core & b(V / b60 >= 3)
    anyg = np.zeros(S, bool)
    anyg[[ci[c] for cs in grp.values() for c in cs if c in ci]] = True
    masks = [np.random.default_rng(sd).random((T, S)) < 0.8 for sd in range(12)]
    ex = exit_px()
    cst = costs.cost("stock_swing")
    Oa = G["O"] * G["K"]
    a20 = next(i for i, d in enumerate(G["days"]) if d >= "2020-01-01")
    fix = {}
    for nm, raw in raws.items():
        sg = raw.copy()
        sg[1:] &= ~raw[:-1]
        z = [stats(sim(FINAL, sig=sg & k)) for k in masks]
        only = raw & ~raws["連2天＋量≥3倍"]
        only[1:] &= ~raw[:-1]
        ev = {}
        for lab, q in (("全市場多出來的", only), ("四類股多出來的", only & anyg), ("四類股全部", sg & anyg)):
            for p, a, e in (("全期", 0, T), ("2020起", a20, T), ("近60天", t0, T)):
                r = np.array([(ex(t, j) / Oa[t + 1, j] - 1 - cst) * 100 for t, j in zip(*np.nonzero(q)) if a <= t < e - 2 and t >= 260 and G["O"][t + 1, j] < F["lu"][t + 1, j]])
                r = r[np.isfinite(r)]
                ev[f"{lab}・{p}"] = [len(r), fl(r.mean()) if len(r) else None, fl((r > 0).mean() * 100, 1) if len(r) else None]
        fix[nm] = {**tri(sim(FINAL, sig=sg)), "抽樣中位": {q: float(np.median([y[q] for y in z])) for q in ("sharpe", "ann", "mdd")}, "每筆": ev}
        print(nm, fix[nm], flush=True)
    res["放寬"] = fix
    (OUTD / "why.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


def short_variants():
    """2026-12-23 使用者問「一年新高會不會太嚴格、較短天期或長短結合會不會更即時」。先寫死的組合（只動突破位置，其他照上線版）"""
    v = {"A 一年新高（現行）": {}}
    for n in (20, 60, 120):
        v[f"A {n} 日新高"] = {"bo": n}
    for n in (20, 60, 120):
        for x in (0.05, 0.1, 0.2):
            v[f"B {n} 日新高＋離一年高 {x * 100:g}% 內"] = {"bo": n, "near": x}
    for n in (20, 60, 120):
        v[f"C {n} 日新高先買一半，過一年高補一半"] = {"bo": n, "staged": 1}
        v[f"C {n} 日新高＋離一年高 10% 內先買一半，過一年高補一半"] = {"bo": n, "near": 0.1, "staged": 1}
    for n in (60, 120):
        v[f"D {n} 日新高或一年新高，各算一次訊號"] = {"bo": n, "near": 0.1, "union": 1}
    for n in (60, 120):
        v[f"E {n} 日新高＋量≥5倍"] = {"bo": n, "m": 5}
    return v


def near_variants():
    """2026-12-23 使用者第二輪：「一季新高、一月新高、一年新高的 N%」。N%＝股價在一年高點 N% 以內就算，不要求短天期新高。先寫死 3 個"""
    return {f"F 離一年高 {x * 100:g}% 內（不要求新高）": {"bo": 0, "near": x} for x in (0.05, 0.1, 0.2)}


def all_variants():
    return {**short_variants(), **near_variants()}


def short_sig(ch):
    q = {k: x for k, x in ch.items() if k not in ("staged", "union")}
    sg = signal({**FINAL, **q})
    return sg | signal(FINAL) if ch.get("union") else sg


def early(sg, sb, win=60):
    """比一年新高訊號早多少：每個一年新高訊號 sb，往前 win 天內、最早的一次 sg（中間沒有收盤跌破 20 日線）→ (早幾天, 早買便宜幾 %)；另回傳 sg 之後 win 天內沒等到 sb 的比例"""
    A, Oa, ma = G["A"], G["O"] * G["K"], N.feats()["ma20"]
    T = len(A)
    d0 = DAYS >= START
    lead, sv, have = [], [], 0
    for t, j in zip(*np.nonzero(sb)):
        if not d0[t] or t + 1 >= T:
            continue
        have += 1
        k = t
        best = t if sg[t, j] else None
        while k > max(0, t - win) and A[k, j] >= ma[k, j]:
            if sg[k, j]:
                best = k
            k -= 1
        if best is not None:
            lead.append(t - best)
            sv.append((Oa[t + 1, j] / Oa[best + 1, j] - 1) * 100)
    n = miss = 0
    for t, j in zip(*np.nonzero(sg)):
        if d0[t] and t + win < T:
            n += 1
            miss += not sb[t:t + win + 1, j].any()
    L, Q = np.array(lead or [0]), np.array(sv or [0.0])
    e = L > 0
    return {"一年新高訊號": have, "有對到%": len(lead) / max(1, have) * 100, "提早的%": float(e.sum() / max(1, have) * 100), "提早的平均早幾天": float(L[e].mean()) if e.any() else 0,
            "全部平均早幾天": float(L.sum() / max(1, have)), "提早的平均便宜%": float(np.nanmean(Q[e])) if e.any() else 0, "60 天內沒等到一年新高%": miss / max(1, n) * 100}


def short(variants=None, out="short.json"):
    """日線版掃描（隔天開盤買）。挑選只看 2012-06～2019-12（12 次抽樣的夏普中位），2020 起只報告 → short.json"""
    F, X = N.feats(), feats()
    T, S = G["A"].shape
    raw_signal(FINAL)
    hi1y = b(G["A"] > F["hi250"])
    sb = signal(FINAL)
    masks = [np.random.default_rng(sd).random((T, S)) < 0.8 for sd in range(12)]
    ex, cst, Oa = exit_px(), costs.cost("stock_swing"), G["O"] * G["K"]
    ret = {}

    def tr(t, j):
        if (t, j) not in ret:
            ret[t, j] = (ex(t, j) / Oa[t + 1, j] - 1 - cst) * 100 if t + 2 < T and G["O"][t + 1, j] < F["lu"][t + 1, j] - 1e-9 and not G["BAD"][t + 1, j] else np.nan
        return ret[t, j]

    def per(sg):
        o = {}
        for lab, m in (("IS", (DAYS >= START) & (DAYS <= IS_END)), ("OOS", DAYS > IS_END), ("2026-06起", DAYS >= "2026-06-01")):
            x = np.array([tr(t, j) for t, j in zip(*np.nonzero(sg & m[:, None]))], float)
            x = x[np.isfinite(x)]
            o[lab] = {"n": len(x), "avg": float(x.mean()) if len(x) else None, "win": float((x > 0).mean() * 100) if len(x) else None}
        return o
    res = {"asOf": G["days"][-1], "rows": {}}
    # 先拆：20 日新高的訊號，依「離一年高還差多少」分組
    s20 = signal({**FINAL, "bo": 20})
    gap = 1 - G["A"] / F["hi250"]
    res["離一年高分組"] = {}
    for lab, a, z in (("已過一年高", -9, 0), ("差 0～5%", 0, .05), ("差 5～10%", .05, .1), ("差 10～20%", .1, .2), ("差 20～30%", .2, .3), ("差 30～50%", .3, .5), ("差 50% 以上", .5, 1)):
        m = s20 & b((gap >= a) & (gap < z))
        e = ev_stats(m)
        res["離一年高分組"][lab] = {"每筆": per(m), "超額20天": {k: [e[k].get("o20", {}).get("ex"), e[k].get("o20", {}).get("t")] for k in ("IS", "OOS")}, "20天內漲30%": {k: e[k].get("pump") for k in ("IS", "OOS")}}
    for nm, ch in (variants or short_variants()).items():
        sg = short_sig(ch)
        add = hi1y if ch.get("staged") else None
        z = [tri(sim(FINAL, sig=sg & k, add=add)) for k in masks]
        res["rows"][nm] = {"p": ch, "n": int(sg[DAYS >= START].sum()), "單次": tri(sim(FINAL, sig=sg, add=add)), "每筆": per(sg), "早": early(sg, sb),
                           "抽樣": {q: {k: [float(np.percentile([y[q][k] for y in z], c)) for c in (0, 50, 100)] for k in ("sharpe", "ann", "mdd")} for q in ("IS", "OOS")}}
        print(nm, res["rows"][nm]["n"], {q: [round(v, 2) for v in res["rows"][nm]["抽樣"][q]["sharpe"]] for q in ("IS", "OOS")}, flush=True)
    have = set()
    for f in (N.P.DATA / "research" / "intraday_1m").glob("*.json.gz"):
        have |= set(json.loads(gzip.decompress(f.read_bytes())))
    t0 = next(i for i, d in enumerate(G["days"]) if d >= "2020-03-02")
    res["缺1分K"] = {}
    for nm, ch in (variants or short_variants()).items():
        q, _, _ = need_mask({**FINAL, **{k: x for k, x in ch.items() if k not in ("staged", "union")}})
        ks = [(int(t), int(j)) for t, j in zip(*np.nonzero(q)) if t >= t0]
        res["缺1分K"][nm] = [len(ks), sum(f"{G['days'][t]}|{G['codes'][j]}" not in have for t, j in ks)]
    (OUTD / out).write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


# 只看 2012～2019 抽樣中位挑出來的（short.json）：B 類最高、C 類最高、D 類最高；另放 A 120 日新高直接回答「換短一點」
PICK = ("A 120 日新高", "B 60 日新高＋離一年高 5% 內", "C 60 日新高＋離一年高 10% 內先買一半，過一年高補一半", "D 60 日新高或一年新高，各算一次訊號")


# 第二輪：使用者點名的 5 個，全部跑、不挑
PICK2 = ("A 20 日新高", "A 60 日新高", *near_variants())


def _p(ch):
    return {**FINAL, **{k: x for k, x in ch.items() if k not in ("staged", "union")}}


def short_need(names=PICK):
    """入選組合還缺的 1 分 K 清單 → intraday_need_climb.json"""
    have, need = set(), {}
    for f in (N.P.DATA / "research" / "intraday_1m").glob("*.json.gz"):
        have |= set(json.loads(gzip.decompress(f.read_bytes())))
    for nm in names:
        q, _, _ = need_mask(_p(all_variants()[nm]))
        for t, j in zip(*np.nonzero(q)):
            d, c = G["days"][t], G["codes"][j]
            if d >= "2020-03-02" and f"{d}|{c}" not in have:
                need[d, c] = round(float(G["REF"][t, j]), 4)
    NEED.write_text(json.dumps(sorted(([d, c, v] for (d, c), v in need.items()), key=lambda x: x[0], reverse=True), separators=(",", ":")), encoding="utf-8")
    print("缺", len(need))


def lead(es, eb, win=60):
    """上線版進場比較：每一波（收盤沒跌破 20 日線）第一次一年新高進場 eb，往前找同一波最早的 es → 早幾天、早買便宜多少；
    另拆 es：win 天內有等到一年新高進場的 vs 沒等到的，各自每筆報酬"""
    A, ma, T = G["A"], N.feats()["ma20"], len(G["A"])
    ex, cst = exit_px(), costs.cost("stock_swing")
    by, bb = {}, {}
    for t, j in es:
        by.setdefault(j, []).append(t)
    for t, j in eb:
        bb.setdefault(j, []).append(t)
    ld, ch, n = [], [], 0
    for t, j in eb:
        k = t - 1
        while k > max(0, t - win) and A[k, j] >= ma[k, j]:
            k -= 1
        if any(k < u < t for u in bb[j]):
            continue                                   # 不是這一波第一次
        n += 1
        u = min((u for u in by.get(j, []) if k < u <= t), default=None)
        if u is not None:
            ld.append(t - u)
            ch.append((eb[t, j][0] / es[u, j][0] - 1) * 100)
    L, Q = np.array(ld), np.array(ch)
    e = L > 0
    o = {"一年新高的波數": n, "同一波有買到%": len(L) / max(1, n) * 100, "提早買到%": float(e.sum() / max(1, n) * 100), "提早的平均早幾天": float(L[e].mean()) if e.any() else 0,
         "全部平均早幾天": float(L.mean()) if len(L) else 0, "提早的平均便宜%": float(Q[e].mean()) if e.any() else 0}
    g = {"也有一年新高訊號": [], "60 天內沒等到一年新高": []}
    for (t, j), v in es.items():
        x = (ex(t, j) / v[0] - 1 - cst) * 100 if t + 2 < T else np.nan
        if np.isfinite(x) and t + win < T:
            g["也有一年新高訊號" if any(t <= u <= t + win for u in bb.get(j, [])) else "60 天內沒等到一年新高"].append(x)
    return {**o, **{k: {"n": len(v), "avg": float(np.mean(v)) if v else None, "win": float(np.mean([a > 0 for a in v]) * 100) if v else None} for k, v in g.items()}}


def extra_live(X, p, ent, e0, r, r0, ch, add):
    """實務檢查：追價晚 5 分鐘、比現行多出來的訊號、月報酬差、容量、集中度、最長回撤"""
    F, T = N.feats(), len(G["A"])
    ex, cst, x = exit_px(), costs.cost("stock_swing"), 0.085
    X5 = {k: {**e, x: (e[x, 5][0], e[x, 5][1], e[x, 5][1], e[x, 5][2])} if (x, 5) in e and not e[x][3] else e for k, e in X.items()}
    e5, _ = live_entries(X5, p=p)
    if ch.get("union"):
        e5 = {**e0, **e5}
    z = np.array([(ex(*k) / v[0] - 1 - cst) * 100 for k, v in ent.items() if k not in e0 and k[0] + 2 < T], float)
    z = z[np.isfinite(z)]

    def month(q):
        m = {}
        for d in sorted(q.eq):
            m[d[:7]] = q.eq[d]
        v = np.array([m[k] for k in sorted(m)])
        return v[1:] / v[:-1] - 1
    dm = (month(r) - month(r0)) * 100
    se = dm.std(ddof=1) / np.sqrt(len(dm)) if len(dm) > 1 else 0
    v20 = [F["val20"][k] / 1e8 for k in ent if np.isfinite(F["val20"][k])]
    rt = np.sort([y["ret"] for y in r.trades])[::-1]
    pk, d0, w = 0.0, None, (0, "", "")
    for n, d in enumerate(sorted(r.eq)):
        if r.eq[d] >= pk:
            pk, d0 = r.eq[d], (n, d)
        elif n - d0[0] > w[0]:
            w = (n - d0[0], d0[1], d)
    return {"晚5分鐘": stats(live_port(e5, add=add)), "比現行多的訊號": {"n": len(z), "avg": float(z.mean()) if len(z) else None, "win": float((z > 0).mean() * 100) if len(z) else None},
            "月報酬差": {"月數": len(dm), "平均%": float(dm.mean()), "t": float(dm.mean() / se) if se > 0 else 0.0}, "20日均成交億_p10_50": [float(np.percentile(v20, q)) for q in (10, 50)],
            "前20筆占獲利%": float(rt[:20].sum() / rt.sum() * 100), "單筆最差%": float(rt[-1] * 100), "最長回撤": w}


def short_live(names=PICK, out="short_live.json", charts=((PICK[1], "sw_climb_short_b"), (PICK[2], "sw_climb_short_c"), (PICK[3], "sw_climb_short_d"))):
    """入選組合用上線版（+8.5% 追、13:15 確認、1 分 K）驗證，2020-03 起 → short_live.json、圖、持股明細"""
    import re
    from bt import report as RP
    F, A = N.feats(), G["A"]
    T, S = A.shape
    hi1y = b(A > F["hi250"])
    X0 = hybrid_bars()
    e0, _ = live_entries(X0)
    masks = [np.random.default_rng(sd).random((T, S)) < 0.8 for sd in range(12)]
    ind = json.loads((N.P.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"]
    grp = {n: {c for g in ind.values() for x in g["leaves"].values() if re.search(p, x["name"]) for c in x["codes"]} for n, p in THEMES.items()}
    ex, cst = exit_px(), costs.cost("stock_swing")
    res, base, curves = {"asOf": G["days"][-1], "rows": {}}, None, {}
    for nm in ("A 一年新高（現行）", *names):
        ch = all_variants()[nm]
        p = _p(ch)
        X = X0 if not ch else hybrid_bars(p=p)
        ent, _ = live_entries(X, p=p)
        if ch.get("union"):
            ent = {**e0, **ent}
        q, _, _ = need_mask(p)
        want = int(q[next(i for i, d in enumerate(G["days"]) if d >= "2020-03-02"):].sum())
        add = None
        if ch.get("staged"):
            at = np.zeros((T, S), bool)
            for k, v in ent.items():
                at[k] = v[0] > F["hi250"][k]
            add = (hi1y, at)
        r = live_port(ent, add=add)
        z = [stats(live_port(ent, k, add=add)) for k in masks]
        sh = [y["sharpe"] for y in z]
        base = base or sh
        per = {}
        for lab, a, e in (("全部", "2020", "2100"), ("前段", "2020", "2023-07-01"), ("後段", "2023-07-01", "2100"), ("2026-06起", "2026-06-01", "2100")):
            x = np.array([(ex(*k) / v[0] - 1 - cst) * 100 for k, v in ent.items() if a <= G["days"][k[0]] < e and k[0] + 2 < T])
            x = x[np.isfinite(x)]
            per[lab] = {"n": len(x), "avg": float(x.mean()), "med": float(np.median(x)), "win": float((x > 0).mean() * 100)}
        yr = {}
        ds = sorted(r.eq)
        for d in ds:
            yr[d[:4]] = r.eq[d]
        ys = sorted(yr)
        t60 = T - 60
        res["rows"][nm] = {"p": ch, "1分K可用": len(X), "1分K應有": want, "可進場": len(ent), "單次": stats(r), "前段夏普": stats(r, None, "2023-06-30")["sharpe"], "後段夏普": stats(r, "2023-07-01")["sharpe"],
                           "算到2025": {q2: stats(r, None, "2025-12-31")[q2] for q2 in ("ann", "sharpe", "mdd")},
                           "抽樣": {q2: [float(np.percentile([y[q2] for y in z], c)) for c in (0, 50, 100)] for q2 in ("sharpe", "ann", "mdd")}, "sharpes": sh,
                           "配對贏現行": sum(a > c for a, c in zip(sh, base)), "配對差中位": float(np.median([a - c for a, c in zip(sh, base)])),
                           "滑價0.3%": stats(live_port(ent, add=add, slip=0.003)), "成本加倍": stats(live_port(ent, add=add, cost_mult=2)),
                           "5檔": stats(live_port(ent, P={"N": 5}, add=add)), "20檔": stats(live_port(ent, P={"N": 20}, add=add)),
                           "每筆": per, "早": lead(ent, e0) if ch else None, "逐年": {y: (yr[y] / (yr[ys[i - 1]] if i else 1) - 1) * 100 for i, y in enumerate(ys)},
                           "類股近60天進場": {g: [len([1 for t, j in ent if t >= t60 and G["codes"][j] in cs]), sorted({G["codes"][j] for t, j in ent if t >= t60 and G["codes"][j] in cs})] for g, cs in grp.items()},
                           "目前持股": r.extra["open"], "最長持有": max(x["hold"] for x in r.trades)}
        curves[nm] = r
        res["rows"][nm].update(extra_live(X, p, ent, e0, r, curves["A 一年新高（現行）"], ch, add))
        print(nm, {k: res["rows"][nm][k] for k in ("1分K可用", "1分K應有", "可進場", "前段夏普", "後段夏普", "配對贏現行", "配對差中位")}, res["rows"][nm]["抽樣"], flush=True)
    b0 = curves["A 一年新高（現行）"]
    bc = {k: {d: x for d, x in c.items() if d >= "2020-03-02"} for k, c in bench().items() if "0050" in k}
    for nm, sid in charts:
        r = curves[nm]
        V.LAST_CURVE[sid] = {"rets": r.rets(), "trades": r.trades, "open": r.extra["open"], "extra_curves": {"現行一年新高（上線版）": b0.eq, **bc}}
        RP.charts({"spec": {"id": sid, "name": nm[2:28], "is_end": "2023-06-30", "split_label": " 後段 →"}})
    (OUTD / out).write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")


BENCH: dict = {}
SPEC = Spec(
    id="sw_climb", name="量價階梯＋一年新高（起漲波段）", kind="swing",
    idea="飆股起漲時股價和成交量會一天比一天大。連續 2 天以上「收漲而且量比前一天大」、今天量 ≥ 起漲前均量的 3 倍、收盤創一年新高 → 隔天開盤買，"
         "抱到收盤跌破 20 日線，隔天開盤賣。",
    economics="一年新高代表過去一年買的人幾乎都賺錢，上面沒有等著解套的賣壓；量連續放大代表新資金分好幾天進場、還沒買完（推測）。虧錢給你的是漲一點就賣的持有人和逆勢放空的人。"
              "沒被套利掉：勝率不到四成、單筆波動大、多半是中小型股，大資金放不進去（推測）。會失效：大盤轉空、突破後隔天就反轉、訊號太擁擠。",
    hypothesis="量價連續放大而且突破一年高點的股票，之後 20 天以上報酬高於同時期其他股票",
    universe="普通股、訊號日成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="t 收盤：連 2 天以上收漲且量遞增、量 ≥ 3 倍階梯開始前 20 日均量、還原收盤創 250 日新高（條件第一次成立那天）→ t+1 開盤買（開盤漲停買不到）；同一天太多檔時成交金額大的優先",
    exit="收盤跌破 20 日線 → 隔天開盤賣；最多抱 60 天；跌停順延", stop="不另設固定停損，跌破 20 日線就是停損（−8%、−12% 固定停損有實測）",
    sizing="10 格等權、複利；格子滿了不買", execution="訊號收盤後才算，隔天開盤成交；沒有偷看",
    data=["data/research/yahoo_adj（還原日線 2011 起）", "data/research/intraday_1m（永豐 1 分 K 2020-03 起，盤中買進比較）"],
    start=START, is_end=IS_END, params=dict(FINAL), grid={"k": [2, 3], "m": [2, 3, 5], "exit": ["ma10", "ma20", "ma60"]},
    cost="stock_swing", capital_note="10 格等權（每格＝本金 ÷ 10）", script="scripts/research_climb.py", oos_clean=False,
    notes=["參數用樣本內挑，但第一輪已看過樣本外，不算乾淨的樣本外", "歷史處置股名單拿不到，處置期間分盤撮合的成交困難沒有反映"])


def luck(P, n=20):
    """訊號 1.4 萬個、10 格只買得到 1 成多：同樣訊號隨機挑 n 次的分布；加上「每個訊號都買」的平均（同一套出場、扣成本）"""
    rs = [tri(sim({**P, "rank": f"rand{k}"})) for k in range(n)]
    out = {}
    for sg in ("all", "IS", "OOS"):
        for k in ("sharpe", "ann", "mdd", "avg"):
            x = [r[sg][k] for r in rs]
            out[f"{sg}_{k}"] = [float(np.percentile(x, q)) for q in (0, 25, 50, 75, 100)]
    F, A, Oa = N.feats(), G["A"], G["O"] * G["K"]
    sig = signal(P)
    cst = costs.cost("stock_swing")
    T = len(A)
    ma = F["ma20"]
    t0 = next(i for i, d in enumerate(G["days"]) if d >= START)
    rows = []
    for t, j in zip(*np.nonzero(sig)):
        if t < t0 or t + 1 >= T or G["BAD"][t + 1, j] or G["O"][t + 1, j] >= F["lu"][t + 1, j] - 1e-9:
            continue
        e = Oa[t + 1, j]
        z = min(T - 1, t + 60)
        c = np.flatnonzero(A[t + 1:z + 1, j] < ma[t + 1:z + 1, j])
        u = t + 1 + int(c[0]) + 1 if len(c) else z
        if u >= T or not np.isfinite(Oa[u, j]):
            continue
        rows.append((t, Oa[u, j] / e - 1 - cst))
    r = np.array(rows)
    for nm, m in (("IS", DAYS[r[:, 0].astype(int)] <= IS_END), ("OOS", DAYS[r[:, 0].astype(int)] > IS_END), ("2026-06起", DAYS[r[:, 0].astype(int)] >= "2026-06-01")):
        x = r[m, 1] * 100
        out[f"每個訊號都買_{nm}"] = {"n": len(x), "avg": float(x.mean()), "med": float(np.median(x)), "win": float((x > 0).mean() * 100)}
    return out


def run(p, cost_mult=1.0, seed=None):
    r = sim(p, cost_mult=cost_mult, seed=seed)
    r.extra["curves"] = dict(BENCH)
    return r


def _corr(a, c):
    x, y = a.rets(), c.rets() if hasattr(c, "rets") else c
    ds = sorted(set(x) & set(y))
    return float(np.corrcoef([x[d] for d in ds], [y[d] for d in ds])[0, 1]), ds, x, y


def _blend(parts):
    """每天等權再平衡的混合（{名稱: {日期: 日報酬}} → 統計）"""
    ds = sorted(set.intersection(*[set(x) for x in parts]))
    eq, v = {}, 1.0
    for d in ds:
        v *= 1 + sum(x[d] for x in parts) / len(parts)
        eq[d] = v
    return tri(Result(eq=eq, trades=[]))


def bench():
    import research_winner as W
    bc = W.bench_curves(START)
    out = {}
    for k, c in bc.items():
        ds, v, r = sorted(c), [1.0], None
        for a0, a1 in zip(ds, ds[1:]):
            r = c[a1] / c[a0] - 1
            v.append(v[-1] * (1 + (0.0 if abs(r) > 0.11 else r)))        # 0050 單日不可能超過 11%，壞價當天記 0
        out[k] = dict(zip(ds, v))
    return out


def report():
    P = dict(FINAL)
    F, X = N.feats(), feats()
    bc = bench()
    res = {"asOf": G["days"][-1], "bench": {k: tri(Result(eq=v, trades=[])) for k, v in bc.items()}}
    for k, v in bc.items():
        if "0050" in k:
            BENCH[k] = v
    base = sim(P)
    res["base"] = tri(base)
    res["open"], res["miss"] = base.extra["open"], base.extra["miss"]
    # 10 個優化點（全部實測，從最終版只改一項）
    opt = {}
    for nm, ch in [("1 收盤買（不等隔天開盤）", {"entry": "close"}), ("2 大盤濾網：加權昨收在 60 日線上才買", {"gate": 1}),
                   ("3 固定停損 −8%", {"stop": 0.08}), ("3 固定停損 −12%", {"stop": 0.12}), ("4 檔數 5", {"N": 5}), ("4 檔數 20", {"N": 20}),
                   ("5 排序：量增倍數", {"rank": "vr"}), ("5 排序：階梯累積漲幅", {"rank": "run"}), ("5 排序：小型優先", {"rank": "small"}),
                   ("6 起漲前 20 天漲幅 ≤ 20%", {"pre": 0.2}), ("7 漲幅也要比前一天大（漲幅、量都放大）", {"acc": 1}),
                   ("8 成交 ≥ 1 億", {"vmin": 1e8}), ("8 成交 ≥ 3 億", {"vmin": 3e8}), ("9 訊號日漲幅 ≤ 7%（不追漲停）", {"r1max": 0.07}),
                   ("10 出場：跌破 10 日線", {"exit": "ma10"}), ("10 出場：跌破 60 日線", {"exit": "ma60"}), ("10 出場：固定 20 天", {"exit": "H20"}),
                   ("對照 不用階梯：當天量 ≥ 3 倍", {"trig": "spike"}), ("對照 不看量：只創一年新高", {"trig": "none"}), ("對照 階梯但只創 20 日高", {"bo": 20})]:
        opt[nm] = tri(sim({**P, **ch}))
    res["opt"] = opt
    res["luck"] = luck(P)
    print("運氣檢查", json.dumps(res["luck"], ensure_ascii=False), flush=True)
    res["slip"] = {f"{x * 100:.1f}%": tri(sim(P, slip=x)) for x in (0.001, 0.003, 0.005)}
    # 十輪攻防數字
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    tr = base.trades
    v20 = np.array([F["val20"][di[x["in"]] - 1, ci[x["code"]]] for x in tr])
    vd = np.array([G["VAL"][di[x["in"]], ci[x["code"]]] for x in tr])
    rt = np.array([x["ret"] for x in tr])
    so = np.sort(rt)
    gon = market_gate()
    up = np.array([gon[di[x["in"]]] for x in tr])
    try:
        mj = json.loads((N.P.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))
        ind = {}
        for v in mj["industries"].values():
            for lk, leaf in (v.get("leaves") or {}).items():
                for c in leaf.get("codes", []):
                    ind.setdefault(c, leaf.get("name", lk))
    except (OSError, ValueError, KeyError):
        ind = {}
    held: dict = {}
    for x in tr:
        for t in range(di[x["in"]], di[x["out"]] + 1):
            held.setdefault(t, []).append(ind.get(x["code"], x["code"]))
    conc = [max(Counter(v).values()) / len(v) for v in held.values() if len(v) >= 5]
    q = lambda x: [float(np.nanpercentile(x, k)) for k in (10, 50, 90)]  # noqa: E731
    gap = np.array([G["O"][di[x["in"]], ci[x["code"]]] / G["REF"][di[x["in"]], ci[x["code"]]] - 1 for x in tr])
    res["debate"] = {"val20億_p10_50_90": [x / 1e8 for x in q(v20)], "進場日成交億": [x / 1e8 for x in q(vd)], "why": dict(Counter(x["why"] for x in tr)),
                     "進場跳空%": [x * 100 for x in q(gap)], "進場跳空≥5%": [int((gap >= 0.05).sum()), float(rt[gap >= 0.05].mean() * 100)],
                     "跳空<5%": [int((gap < 0.05).sum()), float(rt[gap < 0.05].mean() * 100)],
                     "conc_mean": float(np.mean(conc)), "conc_max": float(np.max(conc)), "median": float(np.median(rt) * 100),
                     "去掉最好5%": float(so[: int(len(so) * 0.95)].mean() * 100), "最好5%占總獲利": float(so[int(len(so) * 0.95):].sum() / rt.sum() * 100),
                     "大盤60日線上": [int(up.sum()), float(rt[up].mean() * 100)], "線下": [int((~up).sum()), float(rt[~up].mean() * 100)],
                     "≥+30%": float((rt >= 0.3).mean() * 100), "≤−10%": float((rt <= -0.1).mean() * 100), "≤−20%": float((rt <= -0.2).mean() * 100),
                     "近一年": stats(base, "2026-01-01"), "2026-06起": stats(base, "2026-06-01"),
                     "訊號數": int(signal(P)[di[next(d for d in G["days"] if d >= START)]:].sum())}
    res["ev"] = ev_stats(signal(P))
    # 和現行策略比
    cmp = {}
    try:
        import research_volsurge_focus as VF
        a = VF.run({**VF.BASE, "N": 10, "score": "val1", "zmin": 2, "gate": 1})
        cmp["出量做多試行"] = a
    except Exception as e:  # noqa: BLE001
        print("出量做多跑不起來", repr(e)[:200])
    try:
        import research_nh_focus as NF
        cmp["大型低當沖比新高試行"] = NF.run({**NF.BASE, "N": 10})
    except Exception as e:  # noqa: BLE001
        print("低當沖比新高跑不起來", repr(e)[:200])
    res["cmp"] = {}
    for nm, a in cmp.items():
        c, ds, x, y = _corr(base, a)
        res["cmp"][nm] = {"own": tri(a), "corr": c, "同日同檔%": N.overlap(base, a) * 100, "各半混合": _blend([x, y])}
        if nm == "出量做多試行":
            BENCH[nm] = a.eq
    for k, v in bc.items():
        if "0050" in k:
            y = Result(eq=v).rets()
            res["cmp"][k] = {"corr": _corr(base, y)[0], "各半混合": _blend([base.rets(), y])}
    res["case5490"] = [x for x in tr if x["code"] == "5490"]
    tp = N.P.DATA / "research" / "climb" / "texts.json"
    T = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    s2 = sorted(tr, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%" for x in s2[-5:][::-1]]
    cases += [f"最差：{x['code']} {x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%" for x in s2[:5]]
    cases += [f"同亨 5490：{x['in']} 買、{x['out']} 賣（{x['why']}），{x['ret'] * 100:+.1f}%" for x in res["case5490"][-5:]]
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    L = ["## 實測明細", "", "| 版本 | 段 | 年化 | 夏普 | DD | 筆數 | 每筆 | 勝率 |", "|---|---|---|---|---|---|---|---|"]
    for nm, v in [("最終版", res["base"]), *opt.items(), *[(f"每邊滑價 {k}", v) for k, v in res["slip"].items()], *[(f"現行：{k}", v["own"]) for k, v in res["cmp"].items() if "own" in v],
                  *[(f"和{k}各半", v["各半混合"]) for k, v in res["cmp"].items()], *res["bench"].items()]:
        for sg, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            z = v[sg]
            L.append(f"| {nm} | {sl} | {f2(z['ann'], 1)}% | {f2(z['sharpe'])} | {f2(z['mdd'], 1)}% | {z['n'] or '—'} | {f2(z['avg'])}% | {f2(z['win'], 0)}% |")
    texts = {"conclusion": T.get("conclusion", "（待補）"), "opt": [tuple(x) for x in T.get("opt", [["見「實測明細」表", ""]])], "app": T.get("app", "（待補）"), "cases": cases,
             "extra_md": T.get("extra_md", "") + "\n\n" + "\n".join(L)}
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / "final.json").write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    N.main_for(SPEC, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差，做多會偏樂觀", walk=True, live_check="沒有實盤紀錄")


if __name__ == "__main__":
    {"scan": scan, "intraday": intraday, "scan2": scan2, "report": report, "hybrid": hybrid,
     "live": live, "volx": volx, "why": why, "short": short, "short_need": short_need, "short_live": short_live,
     "near": lambda: (short(near_variants(), "near.json"), short_need(PICK2)),
     "near_live": lambda: short_live(PICK + PICK2, "near_live.json", (("F 離一年高 10% 內（不要求新高）", "sw_climb_near10"), ("A 60 日新高", "sw_climb_hi60"), ("A 20 日新高", "sw_climb_hi20"))),
     "luck": lambda: (OUTD / "luck.json").write_text(json.dumps(luck(FINAL), ensure_ascii=False), encoding="utf-8")}[sys.argv[1] if len(sys.argv) > 1 else "scan"]()
