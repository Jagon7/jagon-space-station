#!/usr/bin/env python3
"""
兩個隔日黑K當沖空策略（2026-12-24 使用者給公式）；研究用、只算不下單

A「股性黑K」（dt_blackbody）：T 日成交金額 > 5000 萬的股票裡，近 60 日「收黑那幾天的平均黑K幅度」橫斷面 Z > 1，而且 T 日收紅K
B「弱勢股單日急漲」（dt_weakpop）：T 日成交金額 > 5000 萬；T-20～T-1 平均報酬 < 股池平均（alpha < 0）；T 日報酬 Z > 1 而且 > 0；
   T+1 可買賣當沖；T+1 開盤位階 −3%～+7%
解讀（公式沒寫的）：T 日收盤出訊號 → T+1 放空、T+1 收盤回補；「開盤位階」＝T+1 開盤 ÷ T+1 參考價 − 1（公式沒定義）；
  「昨日紅K[T]」實際算的是 T 日，站在交易日 T+1 來看就是昨天，兩者一致

跑之前寫死（2026-12-24）：
  期間 2014-07-01 起（先賣後買當沖 2014-06-30 開放）；樣本內 ≤ 2019-12-31
  原式＝全部訊號，每天資金平均分（單一檔最多 1/10）；實作版＝當天 Z 最高的 10 檔，每檔 1/10（正式 Spec 用這個）
  停損＝昨收 +7.5%（AGENTS.md 規定）；開盤已 ≥ 停損價不空；收盤鎖漲停補不回 → 隔天開盤補
  成本 0.23%；開盤價成交只當參考，能不能用以 09:05 進場（1 分 K，2020-03 起）為準（12-19 使用者決定）
可當沖代理：不在處置期間、沒被暫停融券賣出（TWT92U，只有上市、2022 起）；官方逐日可當沖名單歷史沒有

用法：python scripts/research_blackk2.py scan｜need｜m1｜sop
  scan  日線（只有 Actions 有 yahoo_adj）：原式、實作版、破壞與重建、變體 → data/research/blackk2/scan.json
  need  實作版兩策略 2020-03 起的 (日期, 代號, 前收) → data/research/blackk2/need_1m.json、signals.json.gz
  m1    1 分 K：進場時間、出場時間、停損（讀 signals.json.gz，本機就能跑）→ m1.json
  sop   八步驗證＋報告
"""
from __future__ import annotations

import bisect
import glob
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
if sys.argv[1:] == ["m1"]:       # 1 分 K 那段不用日線（日線只有 Actions 有）
    import research_px as _px  # noqa: E402
    _px.load = dict
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Result, Spec, costs, report  # noqa: E402
from bt import validate as V  # noqa: E402

G, P = N.G, N.P
b = PH.b
START, IS_END, M1_FROM = "2014-07-01", "2019-12-31", "2020-03-02"
STOP = 0.075
OUTD = P.DATA / "research" / "blackk2"
NAMES = {"A": "股性黑K", "B": "弱勢股單日急漲"}
DEF = {"A": {"win": 60, "z": 1.0, "minval": 5e7, "top": 10}, "B": {"win": 20, "z": 1.0, "minval": 5e7, "top": 10}}
_C: dict = {}


# ------------------------------------------------------------------ 訊號（第 T 天收盤後知道）
def memo(f):
    def g(*a):
        k = (f.__name__, *a)
        if k not in _C:
            _C[k] = f(*a)
        return _C[k]
    return g


@memo
def ret1():
    """還原日報酬；單日超過漲跌幅 +2% 的（分割、減資沒還原）當缺值"""
    A = G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r = np.vstack([np.full((1, A.shape[1]), np.nan), A[1:] / A[:-1] - 1])
    r[np.abs(r) > G["LIM"] + 0.02] = np.nan
    return r


@memo
def body():
    with np.errstate(invalid="ignore", divide="ignore"):
        x = G["C"] / G["O"] - 1
    return np.where(np.abs(x) > 0.25, np.nan, x)


def zs(x, u):
    """每天在 u 裡面算 Z（其他股票也用同一組平均、標準差，但之後只取 u）"""
    y = np.where(u, x, np.nan)
    with np.errstate(invalid="ignore", divide="ignore"):
        n = np.sum(np.isfinite(y), axis=1, keepdims=True)
        mu = np.nansum(y, axis=1, keepdims=True) / n
        sd = np.sqrt(np.nansum((y - mu) ** 2, axis=1, keepdims=True) / (n - 1))
        z = (y - mu) / sd
    z[(n < 30).ravel()] = np.nan
    return z, mu


@memo
def pool(minval):
    with np.errstate(invalid="ignore"):
        return b(G["VAL"] > minval) & np.isfinite(G["C"])


@memo
def amp(kind, win):
    """近 win 日平均幅度：black 收黑日平均黑K、red 收紅日平均紅K、abs 全部 |K 棒|、sum 黑K幅度總和 ÷ win、freq 收黑天數占比"""
    x = body()
    v = {"black": np.where(x < 0, -x, 0.0), "red": np.where(x > 0, x, 0.0), "abs": np.abs(x), "sum": np.where(x < 0, -x, 0.0),
         "freq": (x < 0).astype(float)}[kind]
    v = np.where(np.isfinite(x), v, np.nan)
    s = P.rmean(v, win) * win
    if kind in ("abs", "sum", "freq"):
        return s / win
    k = np.where(np.isfinite(x), ((x < 0) if kind == "black" else (x > 0)).astype(float), np.nan)
    return s / np.maximum(P.rmean(k, win) * win, 1)


@memo
def alpha(win, minval):
    r = ret1()
    m = np.vstack([np.full((1, r.shape[1]), np.nan), P.rmean(r, win, int(win * 0.9))[:-1]])
    _, mu = zs(m, pool(minval))
    return m - mu


def sig(k, p, kind="black", red=True, weak=True):
    """回傳 (訊號, 分數 Z)"""
    u = pool(p["minval"])
    with np.errstate(invalid="ignore"):
        if k == "A":
            z, _ = zs(amp(kind, p["win"]), u)
            s = u & (z > p["z"])
            if red is not None:
                s = s & ((body() > 0) if red else (body() <= 0))
        else:
            z, _ = zs(ret1(), u)
            s = u & (z > p["z"]) & (ret1() > 0)
            if weak is not None:
                a = alpha(p["win"], p["minval"])
                s = s & ((a < 0) if weak else (a >= 0))
    return b(s), z


# ------------------------------------------------------------------ 交易日 t＝T+1
@memo
def tradable():
    """t 天能先賣後買的代理：不在處置中、沒暫停融券（2022 起上市）、當天有成交"""
    days, ci = G["days"], {c: j for j, c in enumerate(G["codes"])}
    D = np.zeros(G["C"].shape, bool)
    for r in json.loads((P.DATA / "research" / "disposal_hist.json").read_text(encoding="utf-8"))["rows"]:
        j = ci.get(r[1])
        if j is not None:
            D[bisect.bisect_left(days, r[3]):bisect.bisect_right(days, r[4]), j] = True
    for f in glob.glob(str(P.DATA / "research" / "lu_short" / "susp_*.json")):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            t = G["di"].get(d)
            if t is not None:
                for c in v.get("m") or []:
                    if c in ci:
                        D[t, ci[c]] = True
    return ~D & b(G["V"] > 0)


@memo
def gap():
    with np.errstate(invalid="ignore", divide="ignore"):
        return G["O"] / G["REF"] - 1


@memo
def gross(stop, side):
    """空單毛報酬（開盤進、停損或收盤出）；不能做的＝nan；why：0 收盤 1 停損 2 鎖漲停隔天補"""
    O, H, C, REF, K, F = G["O"], G["H"], G["C"], G["REF"], G["K"], N.feats()
    with np.errstate(invalid="ignore", divide="ignore"):
        ex, why = C.copy(), np.zeros(C.shape, np.int8)
        nx = np.vstack([O[1:] * K[1:] / K[:-1], np.full((1, C.shape[1]), np.nan)])
        lock = b(C >= F["lu"] - 1e-9) & np.isfinite(nx) & (np.abs(nx / C - 1) < 0.12)
        ex, why = np.where(lock, nx, ex), np.where(lock, 2, why)
        ok = ~G["BAD"] & (O > F["ld"]) & (O < F["lu"])
        if stop is not None:
            sp = O * (1 + stop[1]) if stop[0] == "open" else REF * (1 + stop[1])
            hit = b(H >= sp)
            ex, why = np.where(hit, sp, ex), np.where(hit, 1, why)
            ok = ok & (O < sp)
        r = -(ex / O - 1)
        r = np.where(ok, r, np.nan)
    return (r if side == "short" else -r), why


def trade_mask(k, p, gapr="def", elig=True, flt=None, **kw):
    s, z = sig(k, p, **kw)
    if flt is not None:
        s = s & flt
    s, z = N.prev(s), N.prev(z)
    if elig:
        s = s & tradable()
    gapr = ((-0.03, 0.07) if k == "B" else None) if gapr == "def" else gapr
    if gapr:
        with np.errstate(invalid="ignore"):
            s = s & (gap() > gapr[0]) & (gap() < gapr[1])
    s[:bisect.bisect_left(G["days"], START)] = False
    return s, z


def run(k, p=None, cost_mult=1.0, seed=None, top="p", stop=("prev", STOP), rank="z", detail=True, slip=0.0, **kw):
    """top=None：全部訊號，每天資金平均分、單一檔最多 1/10；top=N：分數最高 N 檔、每檔 1/N"""
    p = {**DEF[k], **(p or {})}
    top = p["top"] if top == "p" else top
    s, z = trade_mask(k, p, **kw)
    R, why = gross(stop, "short")
    s = s & np.isfinite(R)
    cst = costs.cost("stock_daytrade", cost_mult) + slip
    rng = np.random.default_rng(seed) if seed is not None else None
    if rng is not None:
        pl = N.prev(pool(p["minval"])) & tradable() & np.isfinite(R)
        gr = kw.get("gapr", "def")
        gr = ((-0.03, 0.07) if k == "B" else None) if gr == "def" else gr
        if gr:
            with np.errstate(invalid="ignore"):
                pl = pl & (gap() > gr[0]) & (gap() < gr[1])
    sc = {"z": z, "val": N.prev(G["VAL"]), "small": -N.prev(G["VAL"]), "gap": gap(), "gaplow": -gap()}[rank]
    days, pnl, tr = G["days"], {}, []
    for t in range(bisect.bisect_left(days, START), len(days) - 1):
        js = np.flatnonzero(s[t])
        if top and len(js) > top:
            js = js[np.argsort(-np.nan_to_num(sc[t, js], nan=-1e18), kind="stable")[:top]]
        if rng is not None and len(js):
            q = np.flatnonzero(pl[t])
            js = rng.choice(q, size=min(len(js), len(q)), replace=False)
        r = R[t, js] - cst
        pnl[days[t]] = float(r.sum() / (top or max(len(js), 10))) if len(js) else 0.0
        if detail:
            tr += [{"in": days[t], "out": days[t], "ret": float(x), "hold": 0, "code": G["codes"][j], "side": "空",
                    "why": ("收盤", "停損", "鎖漲停→隔天開盤補")[why[t, j]], "open": float(G["O"][t, j])} for x, j in zip(r, js)]
    return Result(pnl=pnl, capital=1.0, trades=tr)


def nolu():
    """第 T 天沒收漲停（T 收盤後知道）"""
    return ~b(G["C"] >= N.feats()["lu"] - 1e-9)


# 修正版 v2（看過 scan 才定，條件都在樣本內挑、樣本內外同方向）：T 日收漲停的不做、開盤位階 0～+3%、同一天太多檔時成交金額大的優先
def sets():
    return {"A": ("A", {}), "B": ("B", {}), "A2": ("A", {"flt": nolu(), "gapr": (0, 0.03), "rank": "val"}),
            "B2": ("B", {"flt": nolu(), "gapr": (0, 0.03), "rank": "val"})}


# ------------------------------------------------------------------ 統計
def summ(res, label=""):
    f, i, o = V.metrics(res) or {}, V.metrics(res, None, IS_END) or {}, V.metrics(res, "2020-01-01") or {}
    t = f.get("trades") or {}
    ti, to = i.get("trades") or {}, o.get("trades") or {}
    x = {"label": label, "sharpe": f.get("sharpe"), "is": i.get("sharpe"), "oos": o.get("sharpe"), "ann": f.get("perYearPct"), "mdd": f.get("mdd"),
         "mddDays": f.get("mddDays"), "n": t.get("n"), "avg": t.get("avg"), "med": t.get("med"), "win": t.get("win"), "avgIS": ti.get("avg"),
         "avgOOS": to.get("avg"), "yearly": f.get("yearly"), "stop%": float(np.mean([y["why"] == "停損" for y in res.trades]) * 100) if res.trades else None,
         "lock": sum(y["why"].startswith("鎖") for y in res.trades), "perDay": t.get("n", 0) / max(1, len(res.pnl))}
    z = lambda v: v if v is not None else float("nan")  # noqa: E731
    print(f"{label:44s} 夏普 {z(x['sharpe']):5.2f}（內 {z(x['is']):5.2f}／外 {z(x['oos']):5.2f}）年 {z(x['ann']):+6.1f}% DD {z(x['mdd']):6.1f}% "
          f"每筆 {z(x['avg']):+.3f}%（{z(x['avgIS']):+.3f}／{z(x['avgOOS']):+.3f}）勝 {z(x['win']):.0f}% n {x['n']} 停損 {z(x['stop%']):.1f}% 日均 {x['perDay']:.1f}", flush=True)
    return x


def dayt(x, m, base=None):
    """事件毛報酬 %：每天先平均再跨日算 t；base：同日股池平均"""
    d = np.array(G["days"])
    out = {}
    with np.errstate(invalid="ignore", divide="ignore"):
        y = np.where(m & np.isfinite(x), x, np.nan)
        n = np.sum(np.isfinite(y), axis=1)
        mu = np.nansum(y, axis=1) / np.where(n > 0, n, np.nan)
    if base is not None:
        mu = mu - base
    for nm, s in (("IS", (d >= START) & (d <= IS_END)), ("OOS", d > IS_END)):
        v = mu[s & np.isfinite(mu)] * 100
        out[nm] = {"n": int(n[s].sum()), "days": len(v), "avg": float(v.mean()), "t": float(v.mean() / (v.std(ddof=1) / len(v) ** 0.5))} if len(v) > 20 else None
    return out


def pool_mean(R):
    m = N.prev(pool(5e7)) & tradable() & np.isfinite(R)
    m[:bisect.bisect_left(G["days"], START)] = False
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.nansum(np.where(m, R, 0), axis=1) / np.maximum(m.sum(axis=1), 1), m


def scan():
    X = {"資料": N.data_check_px(), "period": [START, G["days"][-1]]}
    print(X["資料"], flush=True)
    R0, _ = gross(None, "short")
    bm, pm = pool_mean(R0)
    ev = {"全股池（成交 > 5000 萬）": dayt(R0, pm)}
    masks = {}
    for k in "AB":
        p = DEF[k]
        m = masks[k] = trade_mask(k, p)[0]
        ev[f"{k} 原式"], ev[f"{k} 原式 − 股池"] = dayt(R0, m), dayt(R0, m, bm)
    # 破壞：A 是不是只是「波動大」；紅K有沒有用。B 弱勢、急漲各自的貢獻
    F = N.feats()
    for lab, kw in (("黑K大＋T 日收黑（拿掉紅K條件反過來）", {"red": False}), ("只看黑K大（不看紅黑）", {"red": None}), ("改用紅K平均幅度大", {"kind": "red"}),
                    ("改用全部 K 棒平均幅度大（純波動）", {"kind": "abs"}), ("改用收黑天數多", {"kind": "freq"}), ("改用黑K總和大", {"kind": "sum"})):
        m = trade_mask("A", DEF["A"], **kw)[0]
        ev["A " + lab], ev["A " + lab + " − 股池"] = dayt(R0, m), dayt(R0, m, bm)
    for lab, kw in (("強勢股急漲（alpha ≥ 0）", {"weak": False}), ("不看強弱", {"weak": None}), ("不看開盤位階", {"gapr": None})):
        m = trade_mask("B", DEF["B"], **kw)[0]
        ev["B " + lab], ev["B " + lab + " − 股池"] = dayt(R0, m), dayt(R0, m, bm)
    m = trade_mask("A", DEF["A"], gapr=(-0.03, 0.07))[0]
    ev["A 加開盤位階 −3～7%"] = dayt(R0, m)
    # 同波動分組：每天股池依「全部 K 棒平均幅度」分 5 組，減掉同組平均 → 扣掉波動後黑K／急漲還剩多少
    av = N.prev(amp("abs", 60))
    ctl = np.full(R0.shape, np.nan)
    qret = [[] for _ in range(5)]
    for t in range(bisect.bisect_left(G["days"], START), len(G["days"])):
        js = np.flatnonzero(pm[t] & np.isfinite(av[t]))
        if len(js) < 50:
            continue
        q = np.minimum((np.argsort(np.argsort(av[t, js])) * 20 // len(js)), 19)
        for g in range(20):
            ctl[t, js[q == g]] = R0[t, js[q == g]].mean()
        for g in range(5):
            qret[g].append(R0[t, js[q // 4 == g]].mean() * 100)
    ev["股池依波動分 5 組（低→高）毛報酬%"] = [float(np.mean(v)) for v in qret]
    for k in "AB":
        ev[f"{k} 原式 − 同波動組（20 組）"] = dayt(R0 - ctl, masks[k])
    # 開高多少、大盤狀態、當沖比分組（毛報酬）
    tw = G["TW"]
    twr = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    twp, ma = np.r_[np.nan, twr[:-1]], np.r_[np.nan, F["tw_ma60"][:-1]]
    one = np.ones(R0.shape, bool)
    dtr = N.prev(PH.dt_ratio())
    REDB, VALP, R20 = N.prev(body()), N.prev(G["VAL"]), N.prev(F["r20"])
    with np.errstate(invalid="ignore"):
        LAY = {f"開盤位階 {a:+.0%}～{z:+.0%}": (gap() >= a) & (gap() < z) for a, z in ((-.03, -.01), (-.01, 0), (0, .01), (.01, .02), (.02, .03), (.03, .05), (.05, .07))}
        LAY |= {"T 日加權跌 ≥ 1%": (twp <= -.01)[:, None] & one, "T 日加權 −1～0%": ((twp > -.01) & (twp <= 0))[:, None] & one,
                "T 日加權 0～1%": ((twp > 0) & (twp < .01))[:, None] & one, "T 日加權漲 ≥ 1%": (twp >= .01)[:, None] & one,
                "加權在季線上": (np.r_[np.nan, tw[:-1]] > ma)[:, None] & one, "加權在季線下": (np.r_[np.nan, tw[:-1]] <= ma)[:, None] & one,
                "當沖比 < 30%": dtr < .3, "當沖比 30～50%": (dtr >= .3) & (dtr < .5), "當沖比 50～65%": (dtr >= .5) & (dtr < .65), "當沖比 ≥ 65%": dtr >= .65,
                "成交 0.5～1 億": VALP < 1e8, "成交 1～5 億": (VALP >= 1e8) & (VALP < 5e8), "成交 5～20 億": (VALP >= 5e8) & (VALP < 2e9), "成交 ≥ 20 億": VALP >= 2e9,
                "T 日紅K < 2%": REDB < .02, "T 日紅K 2～5%": (REDB >= .02) & (REDB < .05), "T 日紅K ≥ 5%": REDB >= .05,
                "T 日收漲停": N.prev(b(G["C"] >= F["lu"] - 1e-9)), "T 日沒漲停": ~N.prev(b(G["C"] >= F["lu"] - 1e-9)),
                "20 日漲幅 < −10%": R20 < -.1, "20 日 −10～0%": (R20 >= -.1) & (R20 < 0), "20 日 0～20%": (R20 >= 0) & (R20 < .2), "20 日 ≥ 20%": R20 >= .2}
        for a, z in ((1, 1.5), (1.5, 2), (2, 3), (3, 99)):
            LAY[f"Z {a}～{z}"] = None
    lay = {}
    for k in "AB":
        zz = trade_mask(k, DEF[k])[1]
        for lab, q in LAY.items():
            if q is None:
                a, z = (float(x) for x in lab[2:].split("～"))
                with np.errstate(invalid="ignore"):
                    q = (zz >= a) & (zz < z)
            lay[f"{k}｜{lab}"] = dayt(R0, masks[k] & b(q))
    both = masks["A"] & masks["B"]
    ev["A 且 B 同時成立"], ev["A、B 重疊檔數占比"] = dayt(R0, both), [float(both.sum() / masks[k].sum()) for k in "AB"]
    X["event"], X["layer"] = ev, lay
    for k, v in {**ev, **lay}.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)) if not isinstance(v, dict) else
              "  ".join(f"{a} {w['avg']:+.3f}%（t {w['t']:.1f}, n {w['n']}）" if w else f"{a} —" for a, w in v.items()), flush=True)
    # 組合
    va = {}
    for k in "AB":
        add = lambda lab, **kw: va.__setitem__(f"{k}｜{lab}", summ(run(k, **kw), f"{k}｜{lab}"))  # noqa: E731,B023
        add("原式全部、不停損", top=None, stop=None, elig=(k == "B"))
        add("原式全部、停損 7.5%", top=None)
        add("原式全部、毛（不扣成本）", top=None, cost_mult=0.0)
        add("前 10 檔（正式）")
        add("前 10 檔、不停損", stop=None)
        for s in (0.03, 0.05):
            add(f"停損：進場 +{s:.0%}", stop=("open", s))
        for n in (3, 5, 20):
            add(f"前 {n} 檔", top=n)
        for r in ("val", "small", "gap", "gaplow"):
            add(f"排序改 {r}", rank=r)
        for g in ((0, .07), (.01, .07), (.02, .07), (0, .03), (-.03, .07)):
            add(f"開盤位階 {g[0]:+.0%}～{g[1]:+.0%}", gapr=g)
        for q in (1.5, 2.0, 3.0):
            add(f"Z > {q}", p={"z": q})
        for q in (1e8, 5e8, 2e9):
            add(f"成交 > {q / 1e8:g} 億", p={"minval": q})
        for w in ((20, 40, 120) if k == "A" else (10, 40, 60)):
            add(f"視窗 {w}", p={"win": w})
        for lab in ("T 日加權跌 ≥ 1%", "T 日加權漲 ≥ 1%", "加權在季線上", "加權在季線下", "當沖比 ≥ 65%", "T 日沒漲停", "T 日收漲停", "T 日紅K ≥ 5%", "20 日 ≥ 20%"):
            q = b(LAY[lab])
            add(lab, flt=np.vstack([q[1:], np.zeros((1, q.shape[1]), bool)]))
        for s in (0.001, 0.002, 0.003):
            add(f"多付滑價 {s:.1%}", slip=s)
        for sd in range(2):
            add(f"隨機對照 {sd}", seed=sd)
    X["variants"] = va
    # 和現有策略重疊
    try:
        import research_scorecard as S
        Pm = S.params()
        have = {"85g": S.sig_g85(Pm), "漲停隔日黑K": S.sig_lulock(Pm)[0], "高當沖比開高走低": S.sig_dtfade(Pm)[0], "空族群弱勢": S.sig_gweak(Pm)}
        ov = {}
        for nm, sg in have.items():
            st = {(x[0], x[1]) for x in sg}
            d0 = max(START, min(x[0] for x in sg))
            for k in "AB":
                mine = {(G["days"][G["di"][t["in"]] - 1], t["code"]) for t in run(k, top=None).trades}
                mine = {x for x in mine if x[0] >= d0}
                ov[f"{k}×{nm}"] = {"占新策略%": len(mine & st) / len(mine) * 100, "占現有策略%": len(mine & st) / max(1, len(st)) * 100}
        X["overlap"] = ov
        print(json.dumps(ov, ensure_ascii=False, indent=1), flush=True)
    except Exception as e:  # noqa: BLE001
        X["overlap"] = f"失敗 {e!r}"
        print(X["overlap"], flush=True)
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / "scan.json").write_text(json.dumps(X, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


def need():
    """實作版（前 10 檔）與修正版 v2，2020-03 起；signals 帶日線開高低收、參考價、特徵，m1 在本機就能算"""
    have = set()
    for f in glob.glob(str(P.DATA / "research" / "intraday_1m" / "*.json.gz")):
        have |= set(json.loads(gzip.decompress(Path(f).read_bytes())))
    F = N.feats()
    R20, VAL, dtr = N.prev(F["r20"]), N.prev(G["VAL"]), N.prev(PH.dt_ratio())
    twr = np.r_[np.nan, G["TW"][1:] / G["TW"][:-1] - 1]
    lu = N.prev(b(G["C"] >= F["lu"] - 1e-9))
    sg, nd, cnt, ci = {}, {}, {}, {c: j for j, c in enumerate(G["codes"])}
    for nm, (k, kw) in sets().items():
        z = trade_mask(k, DEF[k])[1]
        rows = []
        res = run(k, **kw)
        summ(res, nm)
        for x in res.trades:
            if x["in"] < M1_FROM:
                continue
            t, j = G["di"][x["in"]], ci[x["code"]]
            f = lambda v, n=4: None if not np.isfinite(v) else round(float(v), n)  # noqa: E731
            rows.append([x["in"], x["code"]] + [f(G[q][t, j]) for q in ("REF", "O", "H", "L", "C")]
                        + [f(z[t, j], 2), f(VAL[t, j] / 1e8, 2), f(dtr[t, j], 3), f(R20[t, j], 3), f(twr[t - 1], 4), int(lu[t, j]), f(x["ret"], 5), x["why"]])
            nd[(x["in"], x["code"])] = f(G["C"][t - 1, j])
        sg[nm] = rows
        cnt[nm] = [len(rows), sum(f"{r[0]}|{r[1]}" in have for r in rows)]
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / "signals.json.gz").write_bytes(gzip.compress(json.dumps(sg, ensure_ascii=False, separators=(",", ":")).encode()))
    todo = sorted(([d, c, pc] for (d, c), pc in nd.items() if f"{d}|{c}" not in have and pc), key=lambda x: x[0], reverse=True)
    (OUTD / "need_1m.json").write_text(json.dumps(todo, separators=(",", ":")), encoding="utf-8")
    print("訊號數、已有 1 分 K：", cnt, "還要抓", len(todo), flush=True)


# ------------------------------------------------------------------ 1 分 K（本機可跑，不需要日線）
M1_CUT = "2025-01-01"


def m1_rows(sets_=None):
    """讀 signals.json.gz＋intraday_1m → {組: [(訊號列, 對齊日線開盤後的 [分, 開, 高, 低, 收, 量])]}、{組: 訊號總數}"""
    sg = json.loads(gzip.decompress((OUTD / "signals.json.gz").read_bytes()))
    want = {f"{r[0]}|{r[1]}" for rows in sg.values() for r in rows}
    M = {}
    for f in sorted(glob.glob(str(P.DATA / "research" / "intraday_1m" / "*.json.gz"))):
        for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
            if k in want and v and v[1] and v[1][0][0] <= 5:
                M[k] = v[1]
    out = {}
    for k, rows in sg.items():
        o = []
        for r in rows:
            bars = M.get(f"{r[0]}|{r[1]}")
            if bars is None or bars[0][0] != 0:
                continue
            q = r[3] / (1 + bars[0][1] / 10000)          # 1 分 K 第一根開盤對齊日線開盤
            a = np.array(bars, float)
            a[:, 1:5] = q * (1 + a[:, 1:5] / 10000)
            o.append((r, a))
        out[k] = o
    return out, {k: len(v) for k, v in sg.items()}, sg


def m1_ret(r, a, m, stop=STOP, side_stop="prev", exit_m=None):
    """第 m 分那根 1 分 K 開盤放空；停損碰到就用停損價；exit_m：那根開盤回補，None＝日線收盤。回傳 (毛報酬, 停損否) 或 None"""
    ref, c1 = r[2], r[6]
    i = int(np.searchsorted(a[:, 0], m))
    if i >= len(a) or a[i, 0] > m + 2:
        return None
    ent = r[3] if m == 0 else a[i, 1]
    sp = ref * (1 + stop) if side_stop == "prev" else ent * (1 + stop)
    if side_stop == "prev" and ((i and a[:i, 2].max() >= sp) or ent >= sp):
        return None
    z = len(a) if exit_m is None else int(np.searchsorted(a[:, 0], exit_m))
    if z <= i:
        return None
    if a[i:z, 2].max() >= sp:
        return -(sp / ent - 1), True
    ex = c1 if exit_m is None or z >= len(a) else a[z, 1]
    return -(ex / ent - 1), False


def m1_port(rows, days, m, cost_mult=1.0, slip=0.0, top=10, keep=None, **kw):
    cst = costs.cost("stock_daytrade", cost_mult) + slip
    pnl, tr = {d: 0.0 for d in days}, []
    for r, a in rows:
        if keep and not keep(r, a):
            continue
        x = m1_ret(r, a, m, **kw)
        if x is None:
            continue
        pnl[r[0]] += (x[0] - cst) / top
        tr.append({"in": r[0], "out": r[0], "ret": x[0] - cst, "hold": 0, "code": r[1], "side": "空", "why": "停損" if x[1] else "收盤"})
    return Result(pnl=pnl, capital=1.0, trades=tr)


def m1_summ(res, label):
    f = V.metrics(res) or {}
    t = f.get("trades") or {}
    pr = {n: V.metrics(res, a, z) or {} for n, a, z in (("2020-22", "2020-01-01", "2022-12-31"), ("2023-24", "2023-01-01", "2024-12-31"), ("2025+", M1_CUT, None))}
    x = {"label": label, "sharpe": f.get("sharpe"), "ann": f.get("perYearPct"), "mdd": f.get("mdd"), "mddDays": f.get("mddDays"), "n": t.get("n"),
         "avg": t.get("avg"), "med": t.get("med"), "win": t.get("win"), "stop%": float(np.mean([y["why"] == "停損" for y in res.trades]) * 100) if res.trades else None,
         "yearly": f.get("yearly"), "parts": {k: [v.get("sharpe"), (v.get("trades") or {}).get("avg")] for k, v in pr.items()}}
    g = lambda v: float("nan") if v is None else v  # noqa: E731
    print(f"{label:40s} 夏普 {g(x['sharpe']):5.2f} 年 {g(x['ann']):+6.1f}% DD {g(x['mdd']):6.1f}% 每筆 {g(x['avg']):+.3f}% 勝 {g(x['win']):.0f}% n {x['n']} 停損 {g(x['stop%']):.0f}% | "
          + "  ".join(f"{k} {g(v[0]):.2f}／{g(v[1]):+.3f}%" for k, v in x["parts"].items()), flush=True)
    return x


def m1():
    R, tot, sg = m1_rows()
    days = sorted({r[0] for rows in sg.values() for r in rows})
    X = {"days": [days[0], days[-1], len(days)], "coverage": {k: [len(R[k]), tot[k]] for k in R}, "res": {}}
    print(X["coverage"], flush=True)
    add = lambda k, lab, **kw: X["res"].__setitem__(f"{k}｜{lab}", m1_summ(m1_port(R[k], days, **kw), f"{k}｜{lab}"))  # noqa: E731
    for k in R:
        for m in (0, 1, 2, 3, 4, 5, 10, 15, 20, 30, 45, 60):
            add(k, f"09:{m:02d} 放空" if m < 60 else "10:00 放空", m=m)
        # 沒有 1 分 K 的訊號是不是比較好／差（用日線開盤價報酬比，已扣成本）
        cov = {(r[0], r[1]) for r, _ in R[k]}
        X["res"][f"{k}｜日線口徑：有／沒有 1 分 K 的每筆%"] = v = [float(np.mean([r[13] for r in sg[k] if ((r[0], r[1]) in cov) == z] or [np.nan]) * 100) for z in (True, False)]
        print(k, "日線開盤口徑每筆：有 1 分 K", v[0], "沒有", v[1], flush=True)
        for ex, lab in ((30, "09:30"), (60, "10:00"), (120, "11:00"), (180, "12:00"), (240, "13:00"), (260, "13:20")):
            add(k, f"09:05 放空、{lab} 回補", m=5, exit_m=ex)
        for sp in (0.02, 0.03, 0.05):
            add(k, f"09:05 放空、停損 進場 +{sp:.0%}", m=5, stop=sp, side_stop="open")
        add(k, "09:05 放空、不停損", m=5, stop=9.0)
        add(k, "09:05 放空、成本加倍", m=5, cost_mult=2.0)
        for q in (0.001, 0.002):
            add(k, f"09:05 放空、滑價多 {q:.1%}", m=5, slip=q)
        # 開盤 5 分鐘自己的走勢（09:05 前收完的 K 棒）
        e = lambda r, a: a[a[:, 0] < 5][-1, 4] / r[3] - 1  # noqa: E731
        for lab, f in (("前 5 分鐘漲 > 0.5%", lambda r, a: e(r, a) > .005), ("前 5 分鐘 ±0.5%", lambda r, a: abs(e(r, a)) <= .005), ("前 5 分鐘跌 > 0.5%", lambda r, a: e(r, a) < -.005),
                       ("T 日加權漲 < 1%", lambda r, a: r[11] is not None and r[11] < .01), ("T 日加權收跌", lambda r, a: r[11] is not None and r[11] < 0),
                       ("成交 ≥ 5 億", lambda r, a: r[8] >= 5), ("當沖比 ≥ 50%", lambda r, a: (r[9] or 0) >= .5), ("T 日沒漲停", lambda r, a: not r[12])):
            add(k, "09:05 放空、" + lab, m=5, keep=f)
    (OUTD / "m1.json").write_text(json.dumps(X, ensure_ascii=False, indent=1, default=float), encoding="utf-8")


# ------------------------------------------------------------------ 八步驗證與報告
IDS = {"A": "dt_blackbody", "B": "dt_weakpop"}
SURV = "只有現在還掛牌的股票（沒有下市股）→ 存活者偏差；放空策略少了下市前大跌的股票，回測可能偏保守（推測，影響多大不知道）"


def spec(k):
    a = k == "A"
    return Spec(
        id=IDS[k], name="股性黑K隔日放空（當沖空）" if a else "弱勢股單日急漲隔日放空（當沖空）", kind="daytrade",
        idea=("有些股票一收黑就跌很深（近 60 日收黑那幾天的平均黑K幅度，比同一天其他股票大一個標準差以上）。這種股票今天收紅，隔天放空、收盤回補，賭它照老習慣收黑。" if a else
              "過去 20 天跑輸大家的弱勢股，今天突然漲得比同一天其他股票多一個標準差以上。隔天開盤不太離譜（−3%～+7%）就放空、收盤回補，賭急漲是一次性的。"),
        economics=("誰虧錢給你：前一天看到紅K、隔天早上追進去的短線散戶。為什麼沒被套利掉：高波動股要有券、可當沖、每檔放不了多少錢，軋空時一天虧 7%。"
                   "什麼情況會失效：大盤強漲、族群輪動題材剛開始（紅K是起漲不是反彈）、券源不足或券差變貴、當沖稅減半取消。"),
        hypothesis="高波動股收紅後隔天盤中回吐" if a else "弱勢股單日急漲多半沒有後續買盤，隔天盤中回吐",
        universe="上市櫃普通股、T 日成交金額 > 5000 萬（Yahoo 收盤 × 股數，不能扣鉅額交易）、T+1 不在處置期間、沒暫停融券（2022 起上市）",
        entry=(("T 日：近 60 日收黑平均幅度的橫斷面 Z > z、T 日收紅K" if a else "T 日：T-20～T-1 平均報酬 < 股池平均、T 日報酬 Z > z 且 > 0；T+1 開盤位階 −3%～+7%")
               + "（收盤後知道）→ T+1 放空；當天 Z 最高的 top 檔"),
        exit="T+1 收盤回補；收盤鎖漲停補不回 → 隔天開盤補", stop="昨收 +7.5%；開盤已 ≥ 停損價不空（進場 +2／3／5%、不停損都測過，見優化點）",
        sizing="每檔 1/top、固定本金不複利", execution="這張表用 T+1 開盤價成交（只當參考）；能不能用以 09:05 那根 1 分 K 開盤成交為準（門檻最後一項）",
        data=["data/research/yahoo_adj（Yahoo 日線，2011 起）", "data/research/intraday_1m（永豐 1 分 K，2020-03 起，只查行情）",
              "data/research/disposal_hist.json（處置）", "data/research/lu_short/susp_*.json（暫停融券，上市、2022 起）"],
        start=START, is_end=IS_END, params=dict(DEF[k]),
        grid={"z": [1.0, 1.5, 2.0], "win": [40, 60, 120] if a else [10, 20, 40], "minval": [5e7, 1e8, 5e8], "top": [5, 10, 20]},
        cost="stock_daytrade", capital_note="最多同時 10 檔、每檔 1/10；例：本金 100 萬＝每檔 10 萬（買不到整張的高價股用零股不能當沖 → 實際要更多錢）",
        live="未上線（研究）", script="scripts/research_blackk2.py sop", notes=["使用者 2026-12-24 給的公式；公式怎麼來的不知道，可能看過同一段歷史"])


def sop():
    from bt import run_pipeline
    texts = json.loads((OUTD / "texts.json").read_text(encoding="utf-8"))
    X1 = json.loads((OUTD / "m1.json").read_text(encoding="utf-8"))["res"]
    for k in "AB":
        sp = spec(k)
        out = run_pipeline(sp, lambda p, cost_mult=1.0, seed=None, k=k: run(k, p, cost_mult, seed), n_random=5, walk_forward=True)
        x = X1[f"{k}｜09:05 放空"]
        ok = x["sharpe"] >= 0.8 and x["avg"] > 0
        g = out["gate"]
        g["checks"].append({"name": "09:05 放空還能賺（2020-03 起，1 分 K）", "ok": bool(ok),
                            "detail": f"夏普 {x['sharpe']:+.2f}、每筆 {x['avg']:+.2f}%（門檻夏普 ≥ 0.8；開盤價空不到，這項沒過就不建議）"})
        g["pass" if ok else "fail"] += 1
        if not ok:
            g["verdict"] = "不建議"
        t = texts[k]
        md = report.build(out, conclusion=t["conclusion"], optimizations=[tuple(o) for o in t["opt"]], application=t["app"], cases=t["cases"],
                          data_check=N.data_check_px() + "；" + t["check"], survivorship=SURV, live_check=t["live"])
        md += "\n" + (Path(__file__).resolve().parent.parent / "docs" / "research" / "blackk2_debate.md").read_text(encoding="utf-8")
        print(report.save(out, md), g["verdict"])
        for c in g["checks"]:
            print("  ", c["ok"], c["name"], c["detail"], flush=True)


if __name__ == "__main__":
    for a in sys.argv[1:]:
        {"scan": scan, "need": need, "m1": m1, "sop": sop}[a]()
