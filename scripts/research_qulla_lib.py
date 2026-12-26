#!/usr/bin/env python3
"""
Qullamaggie 三種交易（突破 bo／EP 跳空 ep／拋物線做空 ps）共用：特徵、進場事件、出場路徑、帳戶模擬；規格 docs/research/qulla/prereg.md；只算、不下單
  feats()    全部用 t-1 以前的資料，存在索引 t
  events_*() 事件 dict：t、j、px（還原價）、stop、side、min（進場分鐘，收盤＝999、開盤＝-1）、day（進場當天就出場時的 (價格, 原因)）
  path()     單一事件從進場到出場，和帳戶無關；回傳每天「已收回、還在場上」的金額（投入 1 元）
  book()     同一批事件放進一個帳戶：1% 風險倒算股數、單檔上限、不借錢
"""
from __future__ import annotations

import bisect
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_lib as L  # noqa: E402
from bt import Result, costs  # noqa: E402
from bt import validate as V  # noqa: E402

G, sh, b, rs = L.G, L.sh, L.b, L.rs
OUT = L.D / "qulla"
CS, CD = costs.cost("stock_swing"), costs.cost("stock_daytrade")
SLIP, BORROW = 0.002, 0.001
START, M_START = "2012-06-01", "2020-03-02"
_F: dict = {}

EXIT = {"part_day": 5, "part": 0.5, "be": True, "ma": 10, "stop": True, "maxd": 250, "exit_at": "close"}
BO = {**EXIT, "kind": "bo", "side": 1, "rank": 0.90, "adr": 0.04, "run": 0.30, "age": 10, "base": 40, "hl": True, "contr": True, "trend": True,
      "width": 1.0, "gate": 1, "half": None, "orn": 5, "line": "top"}
EP = {**EXIT, "kind": "ep", "side": 1, "gap": 0.05, "vol": 3.0, "pace": 1.0, "rev": 0.25, "eps": None, "quiet": None, "width": 1.5, "gate": 0,
      "half": "red", "orn": 5}
PS = {"kind": "ps", "side": -1, "up": 0.50, "small": None, "run": 3, "short": True, "above": False, "gate": 0, "half": None, "orn": 5, "way": "any",
      "maxd": 20, "stop": True, "cover": "ma", "width": None}
LIT = {"bo": {**BO, "rank": 0.98, "adr": 0.05}, "ep": {**EP, "gap": 0.0999, "rev": 0.5, "eps": 0.5}, "ps": {**PS, "small": 3.0}}
SIZE = {"risk": 0.01, "cap": 0.20}


def ma(n):
    k = f"ma{n}"
    if k not in _F:
        _F[k] = rs(G["AF"], n, "mean", n)
    return _F[k]


def light(x):
    """指數燈號（t-1 收盤）：2 綠、1 黃、0 紅"""
    a, z = L.P.ma1(x, 10), L.P.ma1(x, 20)
    ua, uz = np.r_[False, a[1:] > a[:-1]], np.r_[False, z[1:] > z[:-1]]
    lt = np.where((a < z) | (~ua & ~uz), 0, np.where((a > z) & ua & uz, 2, 1))
    lt[:25] = 0
    return np.r_[0, lt[:-1]]


def feats():
    if "adr" in _F:
        return _F
    H, Lw, A, AF, K = G["H"], G["L"], G["A"], G["AF"], G["K"]
    T, S = A.shape
    with np.errstate(invalid="ignore", divide="ignore"):
        Ha, La, Oa = H * K, Lw * K, G["O"] * K
        rg = np.where(G["BAD"], np.nan, H / Lw - 1)
        _F.update(Ha=Ha, La=La, Oa=Oa, adr=sh(rs(rg, 20, "mean", 15)), U=L.shb(G["U"]))
        rk = [L.pct(L.ret(n)) for n in (20, 60, 120)]
        _F["rank"] = sh(np.fmax(np.fmax(rk[0], rk[1]), rk[2]))
        _F["r60"], _F["r120"] = sh(L.ret(60)), sh(L.ret(120))
        for n in (10, 20):
            m = ma(n)
            _F[f"up{n}"] = L.shb(b(m > sh(m, 5)))
        _F["on20"] = L.shb(b(AF >= ma(20)))
        r1 = G["r1"]
        upd = b(r1 > 0)
        c = np.zeros((T, S), np.int16)
        for t in range(1, T):
            c[t] = np.where(upd[t], c[t - 1] + 1, 0)
        _F["cons"] = c
        g = np.full((T, S), -np.inf)
        for n in range(3, 16):
            g = np.fmax(g, L.ret(n))
        _F["para"] = g
        _F["v20p"] = sh(G["v20"])
    base(40)
    _F["light"] = light(G["TW"])
    R = L.revenue()
    y = L.spread({t: R["yoy"][i] for i, t in L.rev_days().items()})
    _F["yoy"] = L.pd.DataFrame(y).ffill(limit=40).to_numpy()
    q = L.income()["eps"]
    e = np.full(q.shape, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        e[4:] = np.where(q[:-4] > 0, q[4:] / q[:-4] - 1, np.where(q[4:] > 0, 9.0, -9.0))
        e[4:][np.isnan(q[4:]) | np.isnan(q[:-4])] = np.nan
    _F["eps"] = L.pd.DataFrame(L.spread({t: e[i] for i, t in L.q_days().items()})).ffill(limit=130).to_numpy()
    try:
        _F["short"] = sh(short_bal()) > 0
    except OSError:
        _F["short"] = np.ones((T, S), bool)
    D = np.zeros((T, S), bool)
    for r in json.loads((L.D / "disposal_hist.json").read_text(encoding="utf-8"))["rows"]:
        j = G["ci"].get(r[1])
        if j is not None:
            D[bisect.bisect_left(G["days"], r[3]):bisect.bisect_right(G["days"], r[4]), j] = True
    _F["disp"] = D
    return _F


def short_bal():
    """前一天融券餘額（張）；> 0 當作可以融券的代理"""
    X = np.full(G["C"].shape, np.nan)
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        doc = L._gz(L.D / f)
        rows = [G["di"].get(d) for d in doc["days"]]
        for c, v in doc["codes"].items():
            j = G["ci"].get(c)
            if j is not None:
                for t, x in zip(rows, v):
                    if t is not None and x and x[-1] is not None:
                        X[t, j] = x[-1]
    return X


def base(W):
    """橫盤：前 W 天最高 top、離現在幾天 age、起漲幅度 run（高點前 60 天最低 → 高點）、低點墊高 hl、波動收斂 contr、近 10 天高點 top10"""
    k = f"top{W}_"
    if k in _F:
        return
    Ha, La = _F["Ha"], _F["La"]
    T, S = Ha.shape
    top, age, run = (np.full((T, S), np.nan, np.float32) for _ in range(3))
    hl, co = np.zeros((T, S), bool), np.zeros((T, S), bool)
    P = 60
    rg = Ha / La - 1
    for j in range(S):
        h, lo, g = Ha[:, j], La[:, j], rg[:, j]
        hf = np.where(np.isfinite(h), h, -np.inf)
        lf = np.where(np.isfinite(lo), lo, np.inf)
        if T < W + P + 2 or not np.isfinite(h).any():
            continue
        w = np.lib.stride_tricks.sliding_window_view(hf, W)[:T - W]          # w[i]＝[i, i+W-1] → t=i+W
        p = W - 1 - np.argmax(w[:, ::-1], 1)                                  # 最後一次創高的位置
        ti = np.arange(W, T)
        pk = ti - W + p
        a = ti - pk
        tp = hf[pk]
        lp = np.lib.stride_tricks.sliding_window_view(np.r_[np.full(P, np.inf), lf], P + 1).min(1)   # lp[q]＝[q-60, q] 最低
        rn = tp / lp[pk] - 1
        top[ti, j], age[ti, j], run[ti, j] = np.where(np.isfinite(tp), tp, np.nan), a, np.where(np.isfinite(rn), rn, np.nan)
        with np.errstate(invalid="ignore"):                      # 逐格算比較慢，只算最寬參數範圍內的格子
            z = (a >= 4) & (rn >= 0.15) & _F["U"][ti, j] & (_F["rank"][ti, j] >= 0.6) & (_F["adr"][ti, j] >= 0.02)
        for t, q, n in zip(ti[z], pk[z], a[z]):
            m = q + 1 + (n - 1) // 2
            x, y = lf[q + 1:m], lf[m:t]
            u, v = g[q + 1:m], g[m:t]
            if len(x) and len(y):
                hl[t, j] = y.min() > x.min()
                if np.isfinite(u).any() and np.isfinite(v).any():
                    co[t, j] = np.nanmean(v) < np.nanmean(u)
    _F.update({k: top, f"age{W}": age, f"run{W}": run, f"hl{W}": hl, f"contr{W}": co})
    if "top10" not in _F:
        _F["top10"] = L.P.rmax(Ha, 10)


# ------------------------------------------------------------------ 進場條件（只用 t-1 以前）
def setup(p):
    F = feats()
    ok = F["U"] & ~G["BAD"]
    with np.errstate(invalid="ignore"):
        if p["kind"] == "bo":
            W = p["base"]
            base(W)
            ok = ok & (F["rank"] >= p["rank"]) & (F["adr"] >= p["adr"]) & (F[f"run{W}"] >= p["run"]) & (F[f"age{W}"] >= p["age"])
            if p["hl"]:
                ok &= F[f"hl{W}"]
            if p["contr"]:
                ok &= F[f"contr{W}"]
            if p["trend"]:
                ok &= F["up10"] & F["up20"] & F["on20"]
        elif p["kind"] == "ep":
            g = G["O"] / G["REF"] - 1
            ok = ok & (g >= p["gap"])
            if p["rev"] is not None:
                ok &= F["yoy"] >= p["rev"]
            if p["eps"] is not None:
                ok &= F["eps"] >= p["eps"]
            if p["quiet"] is not None:
                ok &= F["r120"] <= p["quiet"]
        else:
            big = True
            if p["small"]:                                      # 原文：小型股門檻高很多；市值 ≥ 500 億當大型
                cap = L.shares()[0] * 1000 * G["C"]
                big = b(cap >= 5e10)
                para = np.where(big, F["para"] >= p["up"], F["para"] >= p["small"])
            else:
                para = F["para"] >= p["up"]
            armed = b(para & (F["cons"] >= p["run"]))
            ok = ok & (rs(sh(armed.astype(float)), 5, "max", 1) > 0)          # 最近 5 天內達成過拋物線
            if p["short"]:
                ok &= F["short"] & ~F["disp"] & ~sh(b(G["C"] <= G["ld"]).astype(float)).astype(bool)
    return b(ok)


def line_of(p):
    F = feats()
    return F["top10"] if p["line"] == "top10" else F[f"top{p['base']}_"]


def _ev(ts, js, px, stop, side, mi, **k):
    e = {"t": np.asarray(ts, int), "j": np.asarray(js, int), "px": np.asarray(px, float), "stop": np.asarray(stop, float),
         "side": side, "min": np.asarray(mi, int)}
    e["day"] = k.get("day", [None] * len(e["t"]))
    e["intraday"] = k.get("intraday", False)
    return e


def events_close(p, start=START):
    """收盤版：多單當天收盤買；做空＝第一根收黑收跌的隔天開盤空"""
    F = feats()
    A, C, O, La, Ha = G["A"], G["C"], G["O"], F["La"], F["Ha"]
    s = setup(p)
    with np.errstate(invalid="ignore", divide="ignore"):
        if p["kind"] == "ps":
            weak = s & b((C < O) & (C < G["REF"]))
            weak &= ~L.shb(weak) & ~L.shb(weak, 2) & ~L.shb(weak, 3)
            E = L.shb(weak) & ~G["BAD"] & b(O > G["ld"]) & b(O < G["lu"])
            if p["above"]:
                E &= b(O >= G["REF"])
            stp = rs(sh(Ha), 5, "max", 1)
            px, w = F["Oa"], stp / F["Oa"] - 1
            E &= b(w > 0)
            mi = -1
        else:
            E = s & b(C < G["lu"])
            if p["kind"] == "bo":
                E &= b(A > line_of(p))
            else:
                E &= b(O < G["lu"]) if p["gap"] < 0.09 else True
                E &= b(C > O) & b(G["V"] >= p["vol"] * F["v20p"])
            px, stp, mi = A, La, 999
            w = px / stp - 1
            E &= b(w > 0)
        if p["width"]:
            E &= b(w <= p["width"] * F["adr"])
    E[:bisect.bisect_left(G["days"], start)] = False
    E[-1] = False
    t, j = np.nonzero(E)
    return _ev(t, j, px[t, j], stp[t, j], p["side"], [mi] * len(t))


def need_mask(p):
    """1 分 K 可能會進場的股票日（條件都是必要條件，沒有用結果挑）"""
    F = feats()
    s = setup(p)
    with np.errstate(invalid="ignore"):
        if p["kind"] == "bo":
            s &= b(F["Ha"] > line_of(p)) & b(G["L"] < G["lu"])
        elif p["kind"] == "ep":
            s &= b(G["L"] < G["lu"]) & b(G["V"] >= 0.05 * F["v20p"])
        else:
            s &= b(G["H"] > G["L"])
    s[:bisect.bisect_left(G["days"], M_START)] = False
    return s


BARS: dict = {}


def load_bars(mask):
    """{(t, j): (n,6) 分、開高低收（還原價）、量（股）}；一個月一個月讀"""
    want = {}
    for t, j in zip(*np.nonzero(mask)):
        if (t, j) not in BARS:
            want.setdefault(G["days"][t][:7], []).append((int(t), int(j)))
    F, chk = feats(), {"有": 0, "沒有": 0, "對不上": 0}
    for m, ks in sorted(want.items()):
        f = L.D / "intraday_1m" / f"{m}.json.gz"
        doc = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
        for t, j in ks:
            v = doc.get(f"{G['days'][t]}|{G['codes'][j]}")
            if not v or not v[1]:
                chk["沒有"] += 1
                BARS[(t, j)] = None
                continue
            x = np.array(v[1], np.float64)
            q = 1 + x[:, 1:5] / 1e4
            q = q * (F["Oa"][t, j] / q[0, 0])
            if x[0, 0] > 10 or (x[-1, 0] >= 265 and abs(q[-1, 3] / G["A"][t, j] - 1) > 0.015):
                chk["對不上"] += 1
                BARS[(t, j)] = None
                continue
            chk["有"] += 1
            BARS[(t, j)] = np.column_stack([x[:, 0], q, x[:, 5] * 1000]).astype(np.float64)
        del doc
    return chk


def entry_bo(B, p, lv, lu, vref, delay=1, rnd=None):
    """回傳 (進場那根的索引, 價格, 停損)；看到第 i 根越過 → 第 i+delay 根開盤買"""
    m = B[:, 0]
    o = np.flatnonzero(m < p["orn"])
    if not len(o):
        return None
    k0 = o[-1] + 1
    orh = B[:k0, 2].max()
    lvl = orh if lv is None else max(orh, lv)
    ok = (np.arange(len(B)) >= k0) & (B[:, 2] > lvl) & (m <= 260)
    if vref is not None:
        ok &= np.cumsum(B[:, 5]) >= vref * np.minimum(1.0, (m + 1) / 20)
    ix = np.flatnonzero(ok)
    if not len(ix) and rnd is None:
        return None
    i = ix[0] + delay if len(ix) else 0
    if rnd is not None:                                          # 隨機對照：同一批候選隨機挑一分鐘，不看當天後來有沒有突破
        i = int(rnd.integers(k0, max(k0 + 1, int((m <= 260).sum()))))
    if i >= len(B):
        return None
    e = B[i, 1]
    return None if e >= lu else (i, e, B[:i, 3].min())


def entry_ps(B, p, ref, ld, delay=1, rnd=None):
    m, O, H, Lw, C, Vv = B.T
    k0 = int((m < p["orn"]).sum())
    if k0 == 0 or k0 >= len(B):
        return None
    n = len(B)
    cand = {}
    a = np.flatnonzero((np.arange(n) >= k0) & (Lw < Lw[:k0].min()))
    if len(a):
        cand["1"] = a[0]
    hh = np.maximum.accumulate(H)
    for s in range(5, 265, 5):                                   # 第一根 5 分鐘黑 K，之前要先往上衝 ≥ 3%
        q = np.flatnonzero((m >= s) & (m < s + 5))
        if len(q) and hh[q[-1]] >= ref * 1.03 and hh[q[-1]] > H[0] and C[q[-1]] < O[q[0]]:
            cand["2"] = q[-1]
            break
    vw = np.cumsum((H + Lw + C) / 3 * Vv) / np.maximum(np.cumsum(Vv), 1)
    f = np.flatnonzero((C <= hh * 0.97) & (C < vw))
    if len(f):
        g = np.flatnonzero((np.arange(n) > f[0]) & (H >= vw) & (C < vw))
        if len(g):
            cand["3"] = g[0]
    if p["way"] != "any":
        cand = {k: v for k, v in cand.items() if k == p["way"]}
    if not cand and rnd is None:
        return None
    i = min(cand.values()) + delay if cand else 0
    if rnd is not None:
        i = int(rnd.integers(k0, max(k0 + 1, int((m <= 260).sum()))))
    if i >= n or m[i] > 262:
        return None
    if p["above"]:                                               # 只准平盤上放空：排在平盤價等成交
        q = np.flatnonzero((np.arange(n) >= i) & (O >= ref) & (m <= 262))
        if not len(q):
            return None
        i = int(q[0])
    e = O[i]
    return None if e <= ld else (i, e, H[:i].max())


def events_min(p, delay=1, seed=None, light=None):
    """1 分 K 版；進場當天之後的停損也用 1 分 K 判斷"""
    F = feats()
    s = need_mask(p)
    load_bars(s)
    rng = np.random.default_rng(seed) if seed is not None else None
    lv = line_of(p) if p["kind"] == "bo" else None
    K, side = G["K"], p["side"]
    rows, day = [], []
    for t, j in zip(*np.nonzero(s)):
        B = BARS.get((t, j))
        if B is None or t >= len(G["days"]) - 1:
            continue
        lu, ld = G["lu"][t, j] * K[t, j], G["ld"][t, j] * K[t, j]
        if p["kind"] == "ps":
            z = entry_ps(B, p, G["REF"][t, j] * K[t, j], ld, delay, rng)
        else:
            z = entry_bo(B, p, None if lv is None else lv[t, j], lu, p["pace"] * F["v20p"][t, j] if p["kind"] == "ep" else None, delay, rng)
        if z is None:
            continue
        i, e, st = z
        w = side * (e / st - 1)
        if w <= 0 or (p["width"] and w > p["width"] * F["adr"][t, j]):
            continue
        d = None
        if p["stop"]:
            h = np.flatnonzero(B[i:, 3] <= st) if side > 0 else np.flatnonzero(B[i:, 2] >= st)
            if len(h):
                x = B[i + h[0]]
                d = (min(st, x[1]) if side > 0 else max(st, x[1]), "當天停損")
                if (side > 0 and d[0] <= ld) or (side < 0 and d[0] >= lu):
                    d = None                                     # 鎖住出不掉 → 留到隔天
        rows.append((t, j, e, st, B[i, 0]))
        day.append(d)
    r = np.array(rows, float).reshape(-1, 5)
    return _ev(r[:, 0], r[:, 1], r[:, 2], r[:, 3], side, r[:, 4], day=day, intraday=True)


def daystop(E):
    """停損價換過以後，重算進場當天有沒有碰到（盤中版用 1 分 K；收盤買、隔天開盤空不用）"""
    if not E["intraday"]:
        return {**E, "day": [None] * len(E["t"])}
    K, side, out = G["K"], E["side"], []
    for t, j, st, mi in zip(E["t"], E["j"], E["stop"], E["min"]):
        t, j, d = int(t), int(j), None
        B = BARS[(t, j)]
        B = B[B[:, 0] >= mi]
        h = np.flatnonzero(B[:, 3] <= st) if side > 0 else np.flatnonzero(B[:, 2] >= st)
        if len(h):
            o = B[h[0], 1]
            d = (min(st, o) if side > 0 else max(st, o), "當天停損")
            if (side > 0 and d[0] <= G["ld"][t, j] * K[t, j]) or (side < 0 and d[0] >= G["lu"][t, j] * K[t, j]):
                d = None                                         # 鎖住出不掉 → 留到隔天
        out.append(d)
    return {**E, "day": out}


# ------------------------------------------------------------------ 出場路徑
def path(t0, j, px, st, side, p, day=None, mult=1.0, slip=0.0, intraday=False, minute=999):
    """投入 1 元（做空＝空 1 元）：回傳 days（日索引）、rel（累計收回）、rem（場上市值）、ret、hold、why、r（賺賠是一開始風險的幾倍）"""
    A, C, O, lu, ld, BAD = G["A"], G["C"], G["O"], G["lu"], G["ld"], G["BAD"]
    Oa, Ha, La = _F["Oa"], _F["Ha"], _F["La"]
    T = len(G["days"])
    c = (CS * mult + slip + (BORROW * mult if side < 0 else 0)) / 2
    left, rel, stop, pend = 1.0, 0.0, st, None
    D, R, M = [], [], []
    val = lambda x: 1 + side * (x / px - 1)  # noqa: E731
    why, t = "", t0
    part = 0

    def sell(frac, x, w, cc=None):
        nonlocal left, rel, why
        rel += frac * (val(x) - (c if cc is None else cc) * x / px)
        left -= frac
        why = w if not why else f"{why}＋{w}"

    m10, m20 = ma(10), ma(20)
    mx = ma(p["ma"]) if p.get("ma") else None
    while t < T:
        a = A[t, j]
        if not np.isfinite(a) or (BAD[t, j] and t > t0):
            D.append(t), R.append(rel), M.append(left * val(G["AF"][t, j]) if np.isfinite(G["AF"][t, j]) else left)
            t += 1
            continue
        held = t - t0 + 1
        if t == t0:
            if day is not None:
                sell(left, day[0], day[1], c - (CS - CD) / 2 * mult * 2 if side > 0 else c - (CS - CD) * mult)
            elif p.get("cover") == "day":
                sell(left, a, "當天收盤", c - (CS - CD) * mult)
            elif minute < 0 and side < 0 and p["stop"] and Ha[t, j] >= stop and stop > px:   # 開盤空：當天日線就能判斷停損
                if stop < lu[t, j] * G["K"][t, j]:
                    sell(left, stop, "當天停損", c - (CS - CD) * mult)
        else:
            canS, canSo = C[t, j] > ld[t, j], O[t, j] > ld[t, j]
            canB, canBo = C[t, j] < lu[t, j], O[t, j] < lu[t, j]
            if side > 0:
                if pend and canSo:
                    sell(left, Oa[t, j], pend)
                elif p["stop"] and not pend and La[t, j] <= stop:
                    x = min(stop, Oa[t, j])
                    if x <= ld[t, j] * G["K"][t, j] and not canS:
                        pend = "停損（跌停順延）"
                    else:
                        sell(left, x, "停損" if not part else "成本停損")
                if left > 1e-9 and not pend:
                    if p["part"] and not part and held >= p["part_day"] and held < p["part_day"] + 1 and a > px and canS:
                        sell(p["part"], a, f"第 {held} 天賣部分")
                        part = 1
                        if p["be"]:
                            stop = max(stop, px)
                    out = f"跌破 {p['ma']} 日線" if mx is not None and a < mx[t, j] else f"抱滿 {p['maxd']} 天" if held >= p["maxd"] else None
                    if out:
                        if p["exit_at"] == "close" and canS:
                            sell(left, a, out)
                        else:
                            pend = out
            else:
                if pend and canBo:
                    sell(left, Oa[t, j], pend)
                elif p["stop"] and not pend and Ha[t, j] >= stop:
                    x = max(stop, Oa[t, j])
                    if x >= lu[t, j] * G["K"][t, j] and not canB:
                        pend = "停損（漲停順延）"
                    else:
                        sell(left, x, "停損")
                if left > 1e-9 and not pend and p["cover"] == "ma":
                    if not part and La[t, j] <= m10[t - 1, j]:
                        sell(0.5, min(Oa[t, j], m10[t - 1, j]), "碰 10 日線補一半")
                        part = 1
                    if La[t, j] <= m20[t - 1, j]:
                        sell(left, min(Oa[t, j], m20[t - 1, j]), "碰 20 日線")
                if left > 1e-9 and not pend and held >= p["maxd"]:
                    if canB:
                        sell(left, a, f"抱滿 {p['maxd']} 天")
                    else:
                        pend = "到期"
        D.append(t), R.append(rel), M.append(left * val(a) if left > 1e-9 else 0.0)
        if left <= 1e-9:
            break
        t += 1
    done = left <= 1e-9
    ret = rel + M[-1] - 1 - c
    return {"d": np.array(D), "rel": np.array(R), "rem": np.array(M), "ret": ret, "hold": len(D), "why": why or "還在場上", "c0": c,
            "r": ret / abs(px / st - 1), "done": done}


def paths(E, p, mult=1.0, slip=None):
    slip = (SLIP if E["intraday"] else 0.0) * mult if slip is None else slip
    return [path(int(t), int(j), x, s, E["side"], p, d, mult, slip, E["intraday"], int(m))
            for t, j, x, s, m, d in zip(E["t"], E["j"], E["px"], E["stop"], E["min"], E["day"])]


# ------------------------------------------------------------------ 帳戶
def book(parts, start=START, end=None, size=SIZE, rnd=None, score=None):
    """parts：[(事件, 路徑, 參數)…]，可以混多個策略；score：同一天同一分鐘時誰先（預設前一天動能排名）"""
    F = feats()
    ds = G["days"]
    t0, t1 = bisect.bisect_left(ds, start), len(ds) if end is None else bisect.bisect_right(ds, end)
    rng = np.random.default_rng(rnd) if rnd is not None else None
    by = {}
    for k, (E, P, p) in enumerate(parts):
        s = F["rank"][E["t"], E["j"]] if score is None else score[k]
        s = np.nan_to_num(s) if rng is None else rng.random(len(E["t"]))
        for i, t in enumerate(E["t"]):
            lt = F["light"][t]
            if lt < p["gate"] or not t0 <= t < t1:
                continue
            by.setdefault(int(t), []).append((E["min"][i] if rng is None or E["intraday"] else 0, -s[i], k, i, 0.5 if p["half"] == "red" and lt == 0 else 1.0))
    cash, nav, pos, eq, expo, tr, skip = 1.0, 1.0, {}, {}, {}, [], 0
    for t in range(t0, t1):
        for q in sorted(by.get(t, [])):
            E, P, p = parts[q[2]]
            i, j = q[3], int(E["j"][q[3]])
            if j in pos:
                continue
            w = abs(E["px"][i] / E["stop"][i] - 1)
            want = nav * (min(size["cap"], size["risk"] / w) if size["risk"] else size["cap"]) * q[4]
            a = min(want, cash)
            if a < max(0.25 * want, 0.005 * nav) or (size.get("n") and len(pos) >= size["n"]):
                skip += 1
                continue
            h = P[i]
            cash -= a * (1 + h["c0"])
            pos[j] = [a, h, 0.0, t, q[2], i]
        for j in list(pos):
            a, h, got, s, k, i = pos[j]
            n = t - s
            cash += a * (h["rel"][n] - got)
            pos[j][2] = h["rel"][n]
            if n == len(h["d"]) - 1 and h["done"]:
                tr.append({"in": ds[s], "out": ds[t], "ret": float(h["ret"]), "hold": int(h["hold"]), "code": G["codes"][j], "why": h["why"],
                           "side": "多" if parts[k][0]["side"] > 0 else "空", "r": float(h["r"]), "w": float(a / nav), "k": parts[k][2]["kind"]})
                del pos[j]
        v = cash + sum(q[0] * q[1]["rem"][t - q[3]] for q in pos.values())
        nav = v
        eq[ds[t]], expo[ds[t]] = v, 1 - cash / v if v > 0 else 0
    op = [{"code": G["codes"][j], "in": ds[q[3]], "ret": float(q[1]["rel"][len(ds) - 1 - q[3]] + q[1]["rem"][len(ds) - 1 - q[3]] - 1)} for j, q in pos.items()] if t1 == len(ds) else []
    return Result(eq=eq, trades=tr, expo=expo, extra={"open": op, "skip": skip})


def single(E, P, p, gate=True):
    """單筆統計（不受資金限制）：每筆平均、按月分群 t、勝率、賺賠比、平均 R、最大幾筆的貢獻"""
    F = feats()
    k = np.array([F["light"][t] >= p["gate"] for t in E["t"]], bool) if gate else np.ones(len(E["t"]), bool)
    return k, np.array([h["ret"] for h in P]), np.array([h["r"] for h in P]), np.array([h["hold"] for h in P])


def stat(x, r, h, mon):
    n = len(x)
    if n < 5:
        return {"n": n}
    m = x.mean()
    _, i = np.unique(mon, return_inverse=True)
    s = np.bincount(i, x - m)
    w, l = x[x > 0], x[x <= 0]
    q = np.sort(x)[::-1]
    return {"n": n, "avg": m * 100, "med": float(np.median(x) * 100), "t": float(m * n / np.sqrt((s ** 2).sum())) if len(s) > 5 else None, "win": float((x > 0).mean() * 100),
            "aw": float(w.mean() * 100) if len(w) else None, "al": float(l.mean() * 100) if len(l) else None, "R": float(np.mean(np.clip(r, -20, 50))),
            "hold": float(h.mean()), "ex5": float(q[max(1, int(n * .05)):].mean() * 100)}


def split(E, P, p, cut, gate=True, mask=None):
    k, x, r, h = single(E, P, p, gate)
    if mask is not None:
        k = k & mask
    d = np.array([G["days"][t] for t in E["t"]])
    mon = np.array([z[:7] for z in d])
    out = {}
    for nm, m in (("all", k), ("IS", k & (d <= cut)), ("OOS", k & (d > cut))) if len(d) else ():
        out[nm] = stat(x[m], r[m], h[m], mon[m])
    return out


def acct(r, a=None, z=None):
    m = V.metrics(r, a, z) or {}
    t = m.get("trades") or {}
    return {k: v for k, v in {"ann": V.annual(m), "sharpe": m.get("sharpe"), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "n": t.get("n"), "avg": t.get("avg"),
                              "win": t.get("win"), "hold": t.get("holdAvg"), "expo": m.get("expo")}.items()}
