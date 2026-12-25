#!/usr/bin/env python3
"""
波段 50 想法（swing50）共用：資料載入（可實體截斷在樣本內）、特徵、訊號→部位、兩種評估
  1 calendar()  日曆時間組合：每天把所有還在持有期的訊號等權持有，減掉同日股池等權（隔夜、日內分開對齊），扣成本
                → 檢定「選股訊號有沒有用」，沒有格子順序的運氣。同一檔持有期內又出訊號＝續抱（不重複扣成本）
  2 slots()     N 個等權格子、複利的實際可操作版（漲停買不到、跌停賣不掉順延、停損）
買賣時點（使用者原則：收盤買、早盤賣）：
  lag 0  訊號只用價量、收盤前算得出來 → 當天收盤買；收漲停排不到、不買
  lag 1  訊號用收盤後才公布的資料（法人、融資、當沖比、營收…）→ 隔天收盤買
  出場   買進後第 H 個交易日的隔天開盤賣（抱滿 H 個完整交易日＋最後一晚）
  放空   隔天開盤空、第 H 天收盤補（不多吃隔夜上漲）
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_px as P  # noqa: E402
from bt import Result, costs  # noqa: E402

IS_END = "2019-12-31"
D = P.DATA / "research"
SW = D / "swing50"
G: dict = {}
LIMIT_TOL = 0.005


def load(end: str | None = None, start: str | None = None) -> dict:
    """start 有給＝只留那天以後（檢查只抓近 3 年日線會不會算出不同訊號）；end 有給＝實體截斷（樣本內階段後面的資料完全不進記憶體，程式想偷看也看不到）"""
    if G:
        return G
    g = dict(P.load())
    days = np.array(g["days"])
    # Yahoo 有些日子整天只剩幾檔（例：2025-08-01 只有 4 檔）→ 整列拿掉，不然滾動視窗會整段斷掉
    n = np.isfinite(g["C"]).sum(1)
    med = pd.Series(n).rolling(60, min_periods=5, center=True).median().to_numpy()
    keep = n >= 0.5 * med
    dropped = [str(x) for x in days[~keep]]
    if end:
        keep &= days <= end
    if start:
        keep &= days >= start
    x = {k: g[k][keep] for k in "OHLCAV"}
    days = [str(d) for d in days[keep]]
    C, A, O, H, L, V = (x[k] for k in "CAOHLV")
    with np.errstate(invalid="ignore", divide="ignore"):
        K = A / C
        Kf, Cf = ff(K), ff(C)
        REF = sh(Cf) * sh(Kf) / K                       # 停牌過的用最後一個成交日
        LIM = np.where(np.array(days) < "2015-06-01", 0.07, 0.10)[:, None] * np.ones((1, C.shape[1]))
        tol = LIM + 0.006
        BAD = (np.isnan(REF) | np.isnan(O) | (O <= 0) | (np.abs(O / REF - 1) > tol) | (np.abs(C / REF - 1) > tol)
               | (H / REF - 1 > tol) | (L / REF - 1 < -tol) | (H < np.maximum(O, C) - 1e-6) | (L > np.minimum(O, C) + 1e-6))
        up, dn = P.limits(REF, LIM)
        lu = np.minimum(up, REF * (1 + LIM)) * (1 - LIMIT_TOL)
        ld = np.maximum(dn, REF * (1 - LIM)) * (1 + LIMIT_TOL)
        AF = ff(A)
        r1 = np.where(np.isfinite(A), A / sh(AF) - 1, np.nan)
        on = np.where(np.isfinite(A), O * K / sh(AF) - 1, np.nan)
        idr = C / O - 1
        jump = np.abs(r1) > 0.25                        # 還原因子錯誤（減資、分割沒調整）→ 當天報酬當 0
        r1, on, idr = (np.where(jump, 0.0, z) for z in (r1, on, idr))
    VAL = C * V
    G.update(days=days, codes=g["codes"], O=O, H=H, L=L, C=C, A=A, V=V, K=K, REF=REF, BAD=BAD, VAL=VAL, AF=AF,
             lu=lu, ld=ld, r1=r1, on=on, id=idr, di={d: i for i, d in enumerate(days)}, ci={c: j for j, c in enumerate(g["codes"])},
             TW=g["TW"][keep], dropped=dropped, end=end)
    val20 = P.rmean(VAL, 20, 15)
    G["val20"], G["v20"] = val20, P.rmean(V, 20, 15)
    with np.errstate(invalid="ignore"):
        G["U"] = (val20 >= 5e7) & (C >= 10) & ~BAD
    G["mkt"] = np.nanmean(np.where(G["U"], r1, np.nan), 1)
    return G


# ------------------------------------------------------------------ 陣列工具
def ff(x):
    return pd.DataFrame(x).ffill().to_numpy()


def sh(x, k=1):
    y = np.full(x.shape, np.nan)
    if k >= 0:
        y[k:] = x[:len(x) - k]
    else:
        y[:k] = x[-k:]
    return y


def shb(x, k=1):
    y = np.zeros(x.shape, bool)
    y[k:] = x[:len(x) - k]
    return y


def b(x):
    return np.nan_to_num(x, nan=0.0).astype(bool)


def rs(x, n, how="sum", mp=None):
    """滾動（含今天）；容忍 20% 缺值"""
    r = pd.DataFrame(x).rolling(n, min_periods=mp or min(n, max(2, int(n * 0.8))))
    return getattr(r, how)().to_numpy()


def ret(k):
    with np.errstate(invalid="ignore", divide="ignore"):
        return G["AF"] / sh(G["AF"], k) - 1


def pct(x, U=None):
    """股池內每天的百分位（0～1）"""
    U = G["U"] if U is None else U
    return pd.DataFrame(np.where(U & np.isfinite(x), x, np.nan)).rank(axis=1, pct=True).to_numpy()


def z(x, U=None):
    U = G["U"] if U is None else U
    y = np.where(U & np.isfinite(x), x, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        return (y - np.nanmean(y, 1, keepdims=True)) / np.nanstd(y, 1, keepdims=True)


def div(a, c):
    with np.errstate(invalid="ignore", divide="ignore"):
        q = a / c
    return np.where(np.isfinite(q), q, np.nan)


def only_days(idx) -> np.ndarray:
    m = np.zeros(len(G["days"]), bool)
    m[[i for i in idx if 0 <= i < len(m)]] = True
    return m[:, None]


def month_ends():
    ds = G["days"]
    return [i for i in range(len(ds) - 1) if ds[i][:7] != ds[i + 1][:7]]


def month_starts():
    return [i + 1 for i in month_ends()]


# ------------------------------------------------------------------ 其他資料
def _gz(p):
    return json.loads(gzip.decompress(Path(p).read_bytes()))


def margin() -> dict:
    """融資餘額 bal、融資買進 buy（張）；當天晚上公布。欄位＝[融資餘額, 融資買, 融資賣, …, 融券餘額]"""
    if "MG" in G:
        return G["MG"]
    T, S = G["C"].shape
    M = {k: np.full((T, S), np.nan) for k in ("bal", "buy")}
    for f in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        doc = _gz(D / f)
        rows = [G["di"].get(d) for d in doc["days"]]
        for c, v in doc["codes"].items():
            j = G["ci"].get(c)
            if j is None:
                continue
            for t, x in zip(rows, v):
                if t is not None and x and x[0] is not None:
                    M["bal"][t, j], M["buy"][t, j] = x[0], x[1] or 0
    G["MG"] = M
    return M


def dtr():
    """當沖比；dt_hist 只存當沖買進 ≥ 3,000 萬的，不在名單又一定 < 5% 的記 0，其餘不知道＝NaN"""
    if "DTR" in G:
        return G["DTR"]
    R = np.full(G["C"].shape, np.nan)
    for f in sorted((D / "dt_hist").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            t = G["di"].get(d)
            if t is None or not (v.get("tw") or v.get("tp")):
                continue
            with np.errstate(invalid="ignore", divide="ignore"):
                R[t] = np.where(3e7 / G["VAL"][t] <= 0.05, 0.0, np.nan)
            for c, x in {**(v.get("tw") or {}), **(v.get("tp") or {})}.items():
                j = G["ci"].get(c)
                if j is not None and G["V"][t, j] > 0:
                    R[t, j] = min(1.0, x / G["V"][t, j])
    G["DTR"] = R
    return R


def insti() -> dict:
    """法人買賣超（張）：f 外資、t 投信、h 自營避險；整天沒資料＝NaN、有資料但沒列到＝0"""
    if "INS" in G:
        return G["INS"]
    M = {k: np.full(G["C"].shape, np.nan) for k in "fth"}
    for f in sorted(SW.glob("insti_*.json.gz")):
        for d, v in _gz(f).items():
            t = G["di"].get(d)
            if t is None or not v:
                continue
            for k in "fth":
                M[k][t] = 0.0
            for c, x in v.items():
                j = G["ci"].get(c)
                if j is not None:
                    M["f"][t, j], M["t"][t, j], M["h"][t, j] = x[0], x[1], x[2]
    M["h"][np.array(G["days"]) < "2014-12-01"] = np.nan
    M["vol"] = G["V"] / 1000
    G["INS"] = M
    return M


def shares() -> tuple:
    """(發行張數, 外資持股比率%)：每月最後交易日抓的，隔天起往後沿用一個多月"""
    if "SHR" in G:
        return G["SHR"]
    S, F = np.full(G["C"].shape, np.nan), np.full(G["C"].shape, np.nan)
    for d, v in _gz(SW / "qfii.json.gz").items():
        t = G["di"].get(d)
        if t is None or not v:
            continue
        for c, x in v.items():
            j = G["ci"].get(c)
            if j is not None and x[0] > 0:
                S[t, j], F[t, j] = x[0], x[1]
    G["SHR"] = tuple(sh(pd.DataFrame(x).ffill(limit=45).to_numpy()) for x in (S, F))
    return G["SHR"]


def revenue() -> dict:
    """月營收：{月份: 陣列}；rev 當月、yoy 年增率（公布值，去年同月用公司自己申報的）"""
    if "REV" in G:
        return G["REV"]
    raw = json.loads((D / "revenue_hist.json").read_text(encoding="utf-8"))
    ind = {}
    for fp in sorted((P.DATA / "fund" / "revenue").glob("20*.json")):
        doc = json.loads(fp.read_text(encoding="utf-8"))
        raw[fp.stem] = {c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4}
        ind.update({c: v[1] for c, v in doc.items()})
    ms = sorted(raw)
    R, Y = (np.full((len(ms), len(G["codes"])), np.nan) for _ in range(2))
    for i, m in enumerate(ms):
        for c, v in raw[m].items():
            j = G["ci"].get(c)
            if j is None or not v or not v[0]:
                continue
            R[i, j] = v[0]
            if v[1] and v[1] > 0:
                Y[i, j] = v[0] / v[1] - 1
    G["REV"] = {"months": ms, "rev": R, "yoy": np.clip(Y, -1, 5), "ind": ind}
    return G["REV"]


def rev_days() -> dict:
    """{營收月份索引: 第一個不偷看的交易日索引}（截止日的下一個交易日）"""
    import research_revtime as RT
    ds, dl = G["days"], RT.deadlines(G["days"])
    out = {}
    for i, m in enumerate(revenue()["months"]):
        e = G["di"].get(RT.effective_day(m, ds, dl))
        if e is not None:
            out[i] = e
    return out


def income() -> dict:
    """單季財報（累計相減）：rev、gp、op、ni、eps；陣列 [季, 股]；qs＝['2013Q1', …]"""
    if "INC" in G:
        return G["INC"]
    raw = {}
    for d in (D / "winner" / "income", P.DATA / "fund" / "income"):
        for f in sorted(d.glob("20*Q*.json")):
            raw[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    qs = sorted(raw)
    cum = {k: np.full((len(qs), len(G["codes"])), np.nan) for k in ("rev", "gp", "op", "ni", "eps")}
    pos = {"rev": 2, "gp": 3, "op": 4, "ni": 6, "eps": 7}
    for i, q in enumerate(qs):
        for c, v in raw[q].items():
            j = G["ci"].get(c)
            if j is None:
                continue
            for k, p in pos.items():
                if v[p] is not None:
                    cum[k][i, j] = v[p]
    out = {}
    for k, x in cum.items():
        y = x.copy()
        for i, q in enumerate(qs):
            if q[-1] != "1":
                y[i] = x[i] - x[i - 1] if i and qs[i - 1] == f"{q[:4]}Q{int(q[-1]) - 1}" else np.nan
        out[k] = y
    out["qs"] = qs
    G["INC"] = out
    return out


def q_days() -> dict:
    """{季索引: 第一個不偷看的交易日索引}：法定截止日（5/15、8/14、11/14、隔年 3/31）的下一個交易日；金融股截止較晚，訊號排除 28xx"""
    ds, out = G["days"], {}
    for i, q in enumerate(income()["qs"]):
        y, k = int(q[:4]), int(q[-1])
        dl = {1: f"{y}-05-15", 2: f"{y}-08-14", 3: f"{y}-11-14", 4: f"{y + 1}-03-31"}[k]
        a = int(np.searchsorted(ds, dl))                      # 第一個 ≥ 截止日的交易日（遇假日順延）
        if a + 1 < len(ds) and a > 0:
            out[i] = a + 1
    return out


def fin_mask():
    return np.array([c[:2] in ("28", "58", "60") for c in G["codes"]])[None, :]


def spread(day_rows: dict, width: int = 1) -> np.ndarray:
    """{交易日索引: 一列值} → [日, 股]，只在那一天（或之後 width 天）有值"""
    X = np.full(G["C"].shape, np.nan)
    for t, row in day_rows.items():
        for k in range(width):
            if t + k < len(X):
                X[t + k] = row
    return X


# ------------------------------------------------------------------ 訊號 → 部位
class Sig:
    """S[t,j] 訊號（t 收盤或 t 晚上知道）；score 越大越優先"""

    def __init__(self, S, score, H, lag=0, side=1):
        self.S = b(S) & G["U"]
        self.score = np.where(np.isfinite(score), score, -1e18) if score is not None else np.zeros(self.S.shape)
        self.H, self.lag, self.side = H, lag, side

    def entries(self):
        """E[t,j]＝在 t 收盤成交（多）／t 開盤成交（空）"""
        if self.side < 0:
            E = shb(self.S, 1 + 0 * self.lag)
            return E & ~G["BAD"] & ~b(G["O"] <= G["ld"]) & ~b(G["O"] >= G["lu"])
        E = shb(self.S, self.lag) if self.lag else self.S
        return E & ~G["BAD"] & ~b(G["C"] >= G["lu"])


def calendar(sig: Sig, start: str, cost_mult=1.0, bench="pool") -> dict:
    E, H, T = sig.entries(), sig.H, len(G["days"])
    t0 = int(np.searchsorted(G["days"], start))
    E[:t0] = False
    cs = np.cumsum(E, 0)
    win = lambda a, c: (np.vstack([np.zeros((1, E.shape[1])), cs])[np.clip(np.arange(T) - a + 1, 0, T)]  # noqa: E731
                        - np.vstack([np.zeros((1, E.shape[1])), cs])[np.clip(np.arange(T) - c, 0, T)]) > 0
    # win(a, c)：進場日落在 [d-c, d-a]
    fin = np.isfinite(G["C"])
    if sig.side > 0:
        ON, ID = win(1, H + 1) & fin, win(1, H) & fin
        newpos = E & ~win(1, H)
    else:
        ID, ON = win(0, H - 1) & fin, win(1, H - 1) & fin
        newpos = E & ~win(1, H)
    on, idr = np.nan_to_num(G["on"]), np.nan_to_num(G["id"])
    U = shb(G["U"]) & fin
    nU = np.maximum(U.sum(1), 1)
    pon, pid = np.where(U, on, 0).sum(1) / nU, np.where(U, idr, 0).sum(1) / nU
    if bench == "none":
        pon, pid = 0 * pon, 0 * pid
    nON, nID = ON.sum(1), ID.sum(1)
    n = np.maximum(nON, nID)
    act = (n > 0) & (np.arange(T) >= t0)
    g = sig.side * ((np.where(ON, on, 0).sum(1) - nON * pon) + (np.where(ID, idr, 0).sum(1) - nID * pid)) / np.maximum(n, 1)
    cst = costs.cost("stock_swing", cost_mult)
    nnew = newpos.sum(1)
    c = cst * nnew / np.maximum(np.maximum(n, nnew), 1)
    if sig.side > 0:                                  # 收盤買進：成本記在隔天（那天才開始有部位）
        c = np.r_[0, c[:-1]]
    return {"act": act, "gross": np.where(act, g, 0), "net": np.where(act, g - np.where(act, c, 0), 0), "n": n, "new": nnew}


def tstat(x, lag=10):
    """Newey-West t（日報酬的重疊持有會有一點自我相關）"""
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 60:
        return np.nan
    e = x - x.mean()
    v = e @ e / n
    for k in range(1, lag + 1):
        v += 2 * (1 - k / (lag + 1)) * (e[k:] @ e[:-k]) / n
    return x.mean() / np.sqrt(v / n) if v > 0 else np.nan


def slots(sig: Sig, N=10, start="2012-06-01", end=None, cost_mult=1.0, stop=None, rnd=None, gate=None, slip=0.0, entry=None,
          exit_="open", trail=None, maxind=None, extend=True, score=None, one_per_day=None, cut=None) -> Result:
    """N 個等權格子、複利。持有期內又出訊號 → 從那天重新算 H 天（extend）。rnd：同樣訊號、順序隨機（運氣檢查）
    entry：None＝照 sig（多：收盤、空：開盤）；"open"＝成交日改成 t+1 開盤買。stop：進場價 −x 收盤判斷、隔天開盤出（多）"""
    E = sig.entries()
    O, C, A, AF, K, BAD, lu, ld = (G[k] for k in ("O", "C", "A", "AF", "K", "BAD", "lu", "ld"))
    days, T, side = G["days"], len(G["days"]), sig.side
    if entry == "open" and side > 0:
        E = shb(sig.S, sig.lag + 1 if sig.lag == 0 else sig.lag) & ~BAD & ~b(O >= lu)
    opening = side < 0 or entry == "open"
    sc = sig.score if score is None else np.where(np.isfinite(score), score, -1e18)
    off = (1 if opening else sig.lag)
    cst = costs.cost("stock_swing", cost_mult) + slip
    t0 = int(np.searchsorted(days, start))
    t1 = T if end is None else int(np.searchsorted(days, end, "right"))
    rng = np.random.default_rng(rnd) if rnd is not None else None
    ind = None
    if maxind:
        im = revenue()["ind"]
        ind = [im.get(c, "?") for c in G["codes"]]
    cash, pos, eq, expo, tr = 1.0, {}, {}, {}, []

    def nav():
        return cash + sum(p["val"] for p in pos.values())

    def mark(p, px):
        p["val"] = p["amt"] * (1 - cst / 2) * (px / p["px"]) if side > 0 else p["amt"] * (1 - cst / 2 + 1 - px / p["px"])

    def close(j, t, px, why):
        nonlocal cash
        p = pos.pop(j)
        mark(p, px)
        v = p["val"] - p["amt"] * cst / 2
        cash += v
        tr.append({"in": days[p["t"]], "out": days[t], "ret": v / p["amt"] - 1, "hold": t - p["t"] + (1 if opening else 0), "code": G["codes"][j], "why": why,
                   "side": "多" if side > 0 else "空"})

    def buy(t, px_of):
        nonlocal cash
        free = N - len(pos)
        if free <= 0 or (gate is not None and not gate[t - 1]):
            return
        js = np.flatnonzero(E[t])
        js = np.array([j for j in js if j not in pos], int)
        if not len(js):
            return
        js = rng.permutation(js) if rng is not None else js[np.argsort(-sc[t - off, js], kind="stable")]
        tot, k = nav(), 0
        for j in js:
            if free <= 0 or (one_per_day and k >= one_per_day):
                break
            if ind and sum(ind[i] == ind[j] for i in pos) >= maxind:
                continue
            amt = min(cash, tot / N)
            if amt < tot * min(0.02, 0.4 / N):
                break
            px = px_of(j)
            if not np.isfinite(px):
                continue
            cash -= amt
            pos[j] = {"t": t, "px": px, "amt": amt, "val": amt, "x": t + sig.H - (1 if opening else 0), "hi": px, "stop": False}
            mark(pos[j], px)
            free -= 1
            k += 1

    for t in range(t0, t1):
        # 開盤：到期或停損出場（多）
        for j in list(pos):
            p = pos[j]
            if side > 0 and exit_ == "open" and (t > p["x"] or p["stop"]) and np.isfinite(A[t, j]) and not BAD[t, j]:
                if O[t, j] > ld[t, j]:
                    close(j, t, O[t, j] * K[t, j], "停損" if p["stop"] else "到期")
        if opening:
            buy(t, lambda j: O[t, j] * K[t, j])
        for j in list(pos):
            p = pos[j]
            if not np.isfinite(A[t, j]):
                continue
            mark(p, A[t, j])
            if extend and t > p["t"] - (1 if opening else 0) and sig.S[t - (0 if opening else sig.lag), j]:
                p["x"] = t + sig.H                       # 持有期內又出訊號 → 重新算 H 天（和 calendar 一致）
            last = p["x"]                                # 最後一個完整持有的交易日
            r = side * (A[t, j] / p["px"] - 1)
            p["hi"] = max(p["hi"], A[t, j])
            if (stop and r <= -stop) or (trail and A[t, j] <= p["hi"] * (1 - trail)) or (cut is not None and cut[t, j]):   # cut：收盤成立、隔天開盤出
                p["stop"] = True
            if side < 0 and (t >= last or p["stop"]) and not BAD[t, j] and C[t, j] < lu[t, j]:
                close(j, t, A[t, j], "停損" if p["stop"] else "到期")
            elif side > 0 and exit_ == "close" and (t >= last or p["stop"]) and not BAD[t, j] and C[t, j] > ld[t, j]:
                close(j, t, A[t, j], "停損" if p["stop"] else "到期")
        if not opening:
            buy(t, lambda j: A[t, j])
        v = nav()
        eq[days[t]] = v
        expo[days[t]] = 1 - cash / v if v > 0 else 0
    op = [{"code": G["codes"][j], "in": days[p["t"]], "ret": p["val"] / p["amt"] - 1} for j, p in pos.items()]
    return Result(eq=eq, trades=tr, expo=expo, extra={"open": op})


def permuted(sig: Sig, seed: int) -> Sig:
    """隨機對照：每一年把訊號整欄搬到「流動性相近的另一檔」身上 → 檔數、時點、連續天數（換手率）都一樣，只有選股變隨機"""
    rng = np.random.default_rng(1000 + seed)
    yr = np.array([d[:4] for d in G["days"]])
    S = np.zeros_like(sig.S)
    for y in np.unique(yr):
        k = np.flatnonzero(yr == y)
        cov = G["U"][k].mean(0)
        js = np.flatnonzero(cov > 0)
        js = js[np.argsort(cov[js] * 1e3 + np.nan_to_num(np.nanmean(np.log(np.maximum(G["val20"][k][:, js], 1)), 0)) / 100, kind="stable")]
        for a in range(0, len(js), 60):                       # 同一組 60 檔內互換
            g = js[a:a + 60]
            S[np.ix_(k, rng.permutation(g))] = sig.S[np.ix_(k, g)]
    out = Sig(S, rng.random(S.shape), sig.H, sig.lag, sig.side)
    return out


def bench_0050() -> dict:
    """0050 含息淨值（Yahoo 還原收盤，第一次在 Actions 抓下來存 swing50/bench0050.json）；單日 |報酬| > 11% 是錯價 → 用加權指數當天報酬代替"""
    f = SW / "bench0050.json"
    if not f.exists():
        import fetch_dm_assets as DM
        rows = DM.one("0050.TW")
        if not rows:
            raise RuntimeError("0050 還原價抓不到")
        f.write_text(json.dumps([[r[0], r[2]] for r in rows if r[0] >= "2011-12-01"]), encoding="utf-8")
    px = dict(json.loads(f.read_text(encoding="utf-8")))
    v, out, prev = 1.0, {}, None
    for i, x in enumerate(G["days"]):
        p = px.get(x)
        if p and prev:
            r = p / prev - 1
            v *= 1 + (G["TW"][i] / G["TW"][i - 1] - 1 if abs(r) > 0.11 else r)
        out[x] = v
        prev = p or prev
    return out


def alpha(rets: dict, bench: dict) -> dict:
    """每日報酬對 0050 含息回歸：年化 alpha %、beta、t"""
    ds = sorted(d for d in rets if d in bench)
    bv = np.array([bench[d] for d in ds])
    x, y = bv[1:] / bv[:-1] - 1, np.array([rets[d] for d in ds[1:]])
    X = np.c_[np.ones(len(x)), x]
    co, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ co
    se = np.sqrt(e @ e / (len(x) - 2) * np.linalg.inv(X.T @ X)[0, 0])
    return {"alpha": co[0] * 245 * 100, "beta": co[1], "t": co[0] / se, "corr": float(np.corrcoef(x, y)[0, 1])}
