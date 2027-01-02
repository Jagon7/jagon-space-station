#!/usr/bin/env python3
"""
每日深度研究 2027-01-01（1/2 補做）：強勢股集體回檔日，隔天開盤買被砸最重的強勢股、收盤賣（dt_crowdexit）

現象掃描（scripts/research_phenomena.py mom_unwind、mom_solo、mom_loser，各 1,302 格、共 3,906 格，隨機約 10.5 格是運氣）：
  通過 33＋19＋5 格。mom_unwind 不加條件就過：隔天開→收 樣本內 +0.51%（t 3.0）、樣本外 +0.32%（t 1.6），方向和事前假設（被連累的會彈回）一樣
  → 單層裡 t 最高的是「當天跌 ≥ 6%」：樣本內 +0.99%（t 4.6、月 t 4.1）、樣本外 +0.62%（t 2.4、月 t 2.7），也最符合「被砸越重、彈越多」
  （t 最高的是兩層交叉「季線上 × 2～10 億」4.7，只差 0.1，條件多一個，不用）
  掃描表同時列出樣本外，挑的時候看得到 → 標樣本外不乾淨
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；dd 6%、q 5%、top 5；鄰近 dd 5／6／7%、q 3／5／10%、top 3／5／10
  同一天太多檔時跌最多的優先；進場日在處置中的不做（不能當沖）；本體不設停損（停損當變體）
  最重要的反問：是不是只是「跌 6% 的股票隔天本來就會彈」？→ 比平常日一樣跌 6% 的強勢股、比同一天一樣跌 6% 但不是強勢股的
用法：python scripts/research_ideas_20270101.py
輸出：docs/research/dt_crowdexit.md、data/research/ideas/20270101_dt.json
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：處置、錯價過濾、事件統計、逐筆檢查
import research_ideas_20261225 as D25  # noqa: E402  共用：官方日線、1 分 K 比對
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Result, Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G, b = N.G, PH.b
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20270101_dt.json"

DT = Spec(
    id="dt_crowdexit", name="強勢股集體回檔日，隔天開盤買跌最重的強勢股（當沖做多）", kind="daytrade",
    idea="加權沒有大跌，但最近最強的一批股票同一天一起輸給其他股票，代表有人在砍部位、不分好壞一起賣。隔天開盤買其中跌最重的，收盤賣。",
    economics="誰虧錢給你：抱同一批強勢股、被迫減碼或怕跌跟著賣的人（融資戶、追動能的短線資金），他們不計價格。"
              "為什麼沒被套利掉：前一天才剛大跌，敢隔天開盤接的人少；一年只有十幾天，專門等這種日子的資金不多。"
              "什麼情況會失效：賣壓要好幾天才賣完（題材真的結束）；大盤接著大跌；太多人隔天開盤搶，開盤就反映完。",
    hypothesis="強勢股集體回檔是部位平倉、不是公司壞消息，被砸最重的隔天盤中會彈回",
    factors=[("強勢股整體輸股池的幅度，落在近 250 天最差的 5%", "很多人同時在砍同一批部位，賣的理由和公司無關（推測）", "@@F1@@"),
             ("個股 60 天漲幅在前 10%（只看到昨天）", "擠的人最多，平倉時被賣最重（推測）", "@@F2@@"),
             ("個股當天跌 ≥ 6%", "賣得越急、壓得越低，隔天越有機會補回（推測）", "@@F3@@"),
             ("加權當天跌幅 < 1.5%", "大盤急殺是另一種事件，已經另外測過；排除後才看得出是強勢股自己的平倉", "@@F4@@"),
             ("同一天太多檔時，跌最多的優先", "沿用上一條的道理（推測）", "@@F5@@"),
             ("進場日不在處置中", "交易限制，不是選股因子：處置股不能當沖", "不適用")],
    universe="上市櫃普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；進場日不在處置中",
    entry="收盤後算：強勢股（60 天漲幅前 10%）當天平均漲跌減股池平均，落在前 250 天最低的 q，而且加權跌幅 < 1.5% → 買其中當天跌 ≥ dd 的，隔天開盤買；跌最多的優先，最多 top 檔；開盤漲停買不到",
    exit="當天收盤賣（收跌停賣不掉 → 隔天開盤）", stop="本體不設停損（開盤價 −3%、−5%、−7% 當變體測）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天收盤後決定、隔天開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/yahoo/_TWII（加權指數）",
          "data/research/disposal_hist.json（處置公告，2012 起）"],
    start="2014-07-01", is_end=IS_END, params={"dd": 0.06, "q": 0.05, "top": 5},
    grid={"dd": [0.05, 0.06, 0.07], "q": [0.03, 0.05, 0.10], "top": [3, 5, 10]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；一年只有十幾天有訊號，其他日子資金閒置", live="未上線（研究）", script="scripts/research_ideas_20270101.py",
    oos_clean=False, notes=["格子用樣本內 t 挑，但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 3,906 格（隨機約 10.5 格是運氣），通過 57 格"])


# ------------------------------------------------------------------ 訊號
def mom_n(n: int, q: float) -> dict:
    """強勢股改用 n 天漲幅定義（只給變體用；算法同 PH._mom）"""
    k = ("MOMN", n, q)
    if k not in G:
        F = N.feats()
        x = np.full_like(G["A"], np.nan)
        x[n:] = G["A"][n:] / G["A"][:-n] - 1
        old, hold = F["r60"], G.pop(("MOM", q, 0.10, -0.015), None)
        F["r60"] = x
        try:
            G[k] = PH._mom(q=q)
        finally:
            F["r60"] = old
            G.pop(("MOM", q, 0.10, -0.015), None)
            if hold is not None:
                G[("MOM", q, 0.10, -0.015)] = hold
    return G[k]


def ev(dd=0.06, q=0.05, day="unwind", who="W", top=0.10, tw=-0.015, n=60, dmax=None) -> np.ndarray:
    """day：unwind 平倉日｜calm 平常日｜any；who：W 強勢股｜rest 不是強勢股｜Z 弱勢股｜all；dd < 0 代表「漲 ≥ |dd|」；dmax：跌幅上限（不含）"""
    M = PH._mom(q, top, tw) if n == 60 else mom_n(n, q)
    r1, one = N.feats()["r1"], np.ones(G["C"].shape, bool)
    d = {"unwind": M["unwind"], "calm": M["calm"], "any": np.ones(len(one), bool)}[day][:, None]
    w = {"W": M["W"], "rest": ~M["W"], "Z": M["Z"], "all": one}[who]
    with np.errstate(invalid="ignore"):
        m = b(r1 <= -dd) if dd > 0 else b(r1 >= -dd)
        if dmax is not None:
            m &= b(r1 > -dmax)
    return d & w & m & N.liquid(False) & D24.clean(1)


def cond(name: str) -> np.ndarray:
    F, O, C = N.feats(), G["O"], G["C"]
    one, tw = np.ones(C.shape, bool), G["TW"]
    M = PH._mom()
    with np.errstate(invalid="ignore", divide="ignore"):
        if name in ("gapup", "gapdn", "gap3dn"):
            g = np.vstack([O[1:] / G["REF"][1:] - 1, np.full((1, C.shape[1]), np.nan)])
            return b({"gapup": g > 0, "gapdn": g <= 0, "gap3dn": g <= -0.02}[name])
        if name in ("first", "again"):
            c = np.cumsum(M["unwind"])
            a = (c - np.r_[np.zeros(11), c[:-11]]) - M["unwind"] > 0
            return (a if name == "again" else ~a)[:, None] & one
        if name in ("twup", "twdn"):
            r = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
            return b(r > 0 if name == "twup" else r <= 0)[:, None] & one
        if name in ("indhot", "indalone"):                          # 同產業當天入選（跌 ≥ 6% 的強勢股）≥ 3 檔｜< 3 檔
            E, ind = ev(), D24.industries()
            z = np.array([ind.get(c, "") for c in G["codes"]])
            cnt = np.zeros(C.shape)
            for i in set(z) - {""}:
                k = z == i
                cnt[:, k] = E[:, k].sum(1)[:, None]
            return cnt >= 3 if name == "indhot" else cnt < 3
        if name == "nodisp20":
            D = D24.in_disposal().astype(float)
            return b(N.P.rmax(D, 21, 1) == 0) & (D == 0)
        return b({"nodisp": ~D24.next_disposal(), "up": (tw > F["tw_ma60"])[:, None] & one, "down": (tw <= F["tw_ma60"])[:, None] & one,
                  "ld": C <= F["ld"], "nold": C > F["ld"], "r20up": F["r20"] > 0, "r20dn": F["r20"] <= 0, "ma20up": G["A"] > F["ma20"], "ma20dn": G["A"] <= F["ma20"],
                  "val2": F["val20"] < 2e8, "val2_10": (F["val20"] >= 2e8) & (F["val20"] < 1e9), "val10": F["val20"] >= 1e9,
                  "volhi": G["V"] >= 1.5 * F["v20p"], "vollo": G["V"] < 1.5 * F["v20p"]}[name])


def score(rank="drop"):
    F = N.feats()
    x = {"drop": -F["r1"], "val": F["val20"], "strong": F["r60"], "mild": F["r1"]}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run(p, cost_mult=1.0, seed=None, flt=("nodisp",), stop=None, rank="drop", lag=0, side="long", **kw):
    S = ev(**{"dd": p["dd"], "q": p["q"], **kw})
    for f in flt:
        S = S & cond(f)
    sg, sc = N.prev(S), N.prev(score(rank))
    for _ in range(lag):
        sg, sc = N.prev(sg), N.prev(sc)
    r = N.dt_sim(sg, sc, side, cost_mult=cost_mult, stop=stop, top=p["top"], start=DT.start, seed=seed)
    for x in r.trades:
        x["side"] = "空" if side == "short" else "多"
    return r


def run_v(kw):
    if kw.get("pair"):                                              # 一多一空：本體＋放空同一天漲 ≥ 3% 的弱勢股
        a = run(DT.params)
        c = run(DT.params, dd=-0.03, who="Z", side="short", stop=("prev", 0.075), rank="mild", flt=("nodisp", "nold"))
        return Result(pnl={d: a.pnl.get(d, 0) + c.pnl.get(d, 0) for d in a.pnl}, capital=a.capital + c.capital, trades=a.trades + c.trades)
    if kw.get("hold"):                                              # 抱 h 天的波段版（隔天開盤買、第 h 天收盤賣）
        return N.sw_sim(ev() & D24.clean(kw["hold"]), score(), H=kw["hold"], N=10, start=DT.start, cost_mult=1.0)
    return run({**DT.params, **kw.get("p", {})}, **{k: v for k, v in kw.items() if k != "p"})


# ------------------------------------------------------------------ 事件層級的檢查（每個事件；沒扣成本；正的對做多有利）
def event_checks() -> dict:
    A, O, C, K, BAD, F = G["A"], G["O"], G["C"], G["K"], G["BAD"], N.feats()
    T, X, days, U = len(A), {}, np.array(G["days"]), N.liquid(False)
    i0 = next(i for i, d in enumerate(G["days"]) if d >= DT.start)
    with np.errstate(invalid="ignore", divide="ignore"):
        oc, on = np.where(BAD, np.nan, C / O - 1), np.where(BAD, np.nan, O / G["REF"] - 1)
    oc = np.where(b(O >= F["lu"] - 1e-9), np.nan, oc)               # 開盤漲停買不到
    nx = lambda x: np.vstack([x[1:], np.full((1, x.shape[1]), np.nan)])  # noqa: E731
    noc, non = nx(oc), nx(on)
    e_oc = noc - np.nanmean(np.where(U, noc, np.nan), axis=1)[:, None]
    e_on = non - np.nanmean(np.where(U, non, np.nan), axis=1)[:, None]

    def st(S, x=e_oc, nodisp=True):
        S = S & cond("nodisp") if nodisp else S.copy()
        S[:i0] = False
        t, j = np.nonzero(S & np.isfinite(x))
        return D24.stat(t, x[t, j])

    E = ev() & cond("nodisp")
    E[:i0] = False
    t, j = np.nonzero(E & np.isfinite(noc))
    d = days[t]
    M = PH._mom()
    X["平倉日數"] = {y: int((M["unwind"] & (np.char.startswith(days, y))).sum()) for y in sorted({x[:4] for x in days}) if y >= "2014"}
    X["事件數／不同日期／月份"] = [int(len(t)), len(set(d)), len({a[:7] for a in d})]
    X["隔天開→收 毛報酬"], X["隔天開→收 減股池"] = D24.stat(t, noc[t, j]), D24.stat(t, e_oc[t, j])
    X["隔天跳空（減股池）"] = D24.stat(t, e_on[t, j])
    X["當天收盤買、隔天收盤賣（減股池；收盤前不知道名單，只當對照）"] = D24.stat(t, e_oc[t, j] + e_on[t, j])
    for lab, kw in (("平常日一樣跌 ≥ 6% 的強勢股", {"day": "calm"}), ("同一天一樣跌 ≥ 6%、不是強勢股", {"who": "rest"}), ("平常日跌 ≥ 6%、不是強勢股", {"day": "calm", "who": "rest"}),
                    ("任何一天跌 ≥ 6% 的全部股票", {"day": "any", "who": "all"}), ("平倉日跌 3～6% 的強勢股", {"dd": 0.03, "dmax": 0.06}),
                    ("平倉日跌 0～3% 的強勢股", {"dd": 1e-9, "dmax": 0.03}), ("平倉日逆勢上漲的強勢股", {"dd": -1e-9}), ("平倉日漲 ≥ 3% 的弱勢股", {"dd": -0.03, "who": "Z"}),
                    ("跌 ≥ 4%", {"dd": 0.04}), ("跌 ≥ 8%", {"dd": 0.08}), ("最差 1%", {"q": 0.01}), ("最差 3%", {"q": 0.03}), ("最差 10%", {"q": 0.10}), ("最差 20%", {"q": 0.20}),
                    ("強勢股取前 5%", {"top": 0.05}), ("強勢股取前 20%", {"top": 0.20}), ("強勢股看 20 天漲幅", {"n": 20}), ("強勢股看 120 天漲幅", {"n": 120}),
                    ("不排除大盤急殺", {"tw": -1.0})):
        X["條件：" + lab] = st(ev(**kw))
    # 只看大盤急殺日（加權跌 ≥ 1.5%）又是平倉日
    X["條件：只看大盤急殺的平倉日"] = st(ev(tw=-1.0) & PH._crash_day()[:, None])
    for c in ("up", "down", "twup", "twdn", "first", "again", "ld", "nold", "r20up", "r20dn", "ma20up", "ma20dn", "val2", "val2_10", "val10", "volhi", "vollo", "gapup", "gapdn", "gap3dn",
              "indhot", "indalone", "nodisp20"):
        X["分組：" + c] = st(E & cond(c))
    # 配對：同一天、跌幅最像、不是強勢股的 5 檔（跌幅差 ≤ 1.5 個百分點）
    ctl = np.full(len(t), np.nan)
    P0 = U & ~M["W"] & cond("nodisp") & np.isfinite(noc)
    for i, (a, c) in enumerate(zip(t, j)):
        ps = np.flatnonzero(P0[a])
        z = np.abs(F["r1"][a, ps] - F["r1"][a, c])
        o = np.argsort(z)[:5]
        if len(o) and z[o[0]] <= 0.015:
            ctl[i] = noc[a, ps[o[z[o] <= 0.015]]].mean()
    X["減配對（同一天、跌幅最像、不是強勢股）"] = {"有配對的比例%": float(np.isfinite(ctl).mean() * 100), **D24.stat(t, noc[t, j] - ctl)}
    # 之後每一天（第 1 天＝進場日）：減股池的收盤到收盤
    with np.errstate(invalid="ignore", divide="ignore"):
        cc = np.where(BAD, np.nan, F["r1"])
    ex = cc - np.nanmean(np.where(U, cc, np.nan), axis=1)[:, None]
    X["之後逐日（減股池，收→收）"] = {h: D24.stat(t[t + h < T], ex[t[t + h < T] + h, j[t + h < T]]) for h in range(1, 11)}
    # 隔天又是平倉日嗎（事後才知道）
    k = t + 1 < T
    again = np.zeros(len(t), bool)
    again[k] = M["unwind"][t[k] + 1]
    X["隔天又是平倉日（事後）"] = {"比例%": float(again.mean() * 100), **D24.stat(t[again], e_oc[t, j][again])}
    X["隔天不是平倉日（事後）"] = D24.stat(t[~again], e_oc[t, j][~again])
    for lab, s in (("2014-07～2016", d < "2017"), ("2017～2019", (d >= "2017") & (d < "2020")), ("2020～2022", (d >= "2020") & (d < "2023")), ("2023～2024", (d >= "2023") & (d < "2025")), ("2025 起", d >= "2025")):
        y = e_oc[t, j][s] * 100
        if len(y) >= 10:
            X["分段：" + lab] = {"n": int(s.sum()), "avg": float(y.mean()), "med": float(np.median(y)), "t日": D24.cl_t(d[s], y), "t月": D24.cl_t([a[:7] for a in d[s]], y)}
    cnt = Counter()
    for a, c in zip(t, j):
        cnt[G["codes"][c]] += e_oc[a, c]
    top = [x for x, _ in cnt.most_common(10)]
    s = np.array([G["codes"][c] not in top for c in j], bool)
    X["拿掉貢獻最多的 10 檔"] = {"名單": top, **D24.stat(t[s], e_oc[t, j][s])}
    by = Counter()
    for a, x in zip(d, e_oc[t, j]):
        by[a] += x
    best = {x for x, _ in by.most_common(5)}
    s = np.array([a not in best for a in d], bool)
    X["拿掉貢獻最多的 5 天"] = {"日期": sorted(best), **D24.stat(t[s], e_oc[t, j][s])}
    X["進場日成交金額（萬元）p10／p50"] = [float(np.nanpercentile(G["VAL"][t + 1, j], z)) / 1e4 for z in (10, 50)]
    X["抽查最近事件"] = [f"{days[a]} {G['codes'][c]} 當天 {F['r1'][a, c] * 100:+.1f}%、隔天開→收 {noc[a, c] * 100:+.1f}%；強勢股平均輸股池 {M['ws'][a] * 100:.2f}%" for a, c in list(zip(t, j))[-12:]]
    w = G["TW"][i0:]
    r = w[1:] / w[:-1] - 1
    X["加權指數同期（不含息）"] = {"年化%": float(((w[-1] / w[0]) ** (245 / len(r)) - 1) * 100), "夏普": float(r.mean() / r.std() * 245 ** 0.5), "最大回撤%": float((w / np.maximum.accumulate(w) - 1).min() * 100)}
    return X


FL = lambda *x: {"flt": ("nodisp", *x)}  # noqa: E731
VAR = [("對照：平常日一樣跌 ≥ 6% 的強勢股", {"day": "calm"}), ("對照：同一天一樣跌 ≥ 6%、不是強勢股", {"who": "rest"}), ("對照：不看日子也不看強弱，跌 ≥ 6% 都買", {"day": "any", "who": "all"}),
       ("跌 3～6% 的強勢股（砸得比較輕）", {"dd": 0.03, "dmax": 0.06}), ("不排除大盤急殺日", {"tw": -1.0}), ("強勢股取前 5%", {"top": 0.05}), ("強勢股取前 20%", {"top": 0.20}),
       ("強勢股改看 20 天漲幅", {"n": 20}), ("強勢股改看 120 天漲幅", {"n": 120}), ("晚一天才買", {"lag": 1}), ("晚兩天才買", {"lag": 2}),
       ("抱 3 天（波段成本 0.47%）", {"hold": 3}), ("抱 5 天（波段成本 0.47%）", {"hold": 5}), ("抱 10 天（波段成本 0.47%）", {"hold": 10}),
       ("停損：開盤價 −3%", {"stop": ("open", 0.03)}), ("停損：開盤價 −5%", {"stop": ("open", 0.05)}), ("停損：開盤價 −7%", {"stop": ("open", 0.07)}),
       ("只在加權季線上", FL("up")), ("只在加權季線下", FL("down")), ("排除當天收跌停的", FL("nold")), ("只做 20 日均成交 2～10 億", FL("val2_10")), ("只做 20 日均成交 ≥ 10 億", FL("val10")),
       ("當天量 < 1.5 倍均量", FL("vollo")), ("只做隔天開低或平盤", FL("gapdn")), ("只做隔天開高", FL("gapup")), ("同產業 ≥ 3 檔一起被砸", FL("indhot")), ("同產業不到 3 檔", FL("indalone")),
       ("20 日均成交大的優先", {"rank": "val"}), ("60 天漲最多的優先", {"rank": "strong"}), ("一多一空：同時放空當天漲 ≥ 3% 的弱勢股", {"pair": 1}),
       ("反過來：只放空當天漲 ≥ 3% 的弱勢股", {"dd": -0.03, "who": "Z", "side": "short", "stop": ("prev", 0.075), "rank": "mild", "flt": ("nodisp", "nold")}),
       ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}), ("進出各多付 0.3% 滑價", {"cost_mult": 1 + 0.006 / 0.0023})]


def main():
    X, res = event_checks(), {}
    for label, kw in VAR:
        r = run_v(kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    base = run(DT.params)
    X["組合逐筆"] = D24.trade_checks(base, 1)
    X["官方日線比對"] = D25.official(base)
    X["1 分 K 比對（正的＝09:01 買比開盤貴）"] = D25.m1_check(base)
    X["每天筆數"] = dict(Counter(Counter(x["in"] for x in base.trades).values()))
    dp = [v for v in base.pnl.values() if v]
    X["單日損益（佔投入資金）%"] = {"最差": min(dp) / base.capital * 100, "最好": max(dp) / base.capital * 100, "賺錢日%": float(np.mean(np.array(dp) > 0) * 100), "天數": len(dp), "資金（檔）": base.capital}
    L = c = 0
    for x in base.trades:
        c = c + 1 if x["ret"] <= 0 else 0
        L = max(L, c)
    X["最多連虧筆數"] = L
    mine = {(x["code"], x["in"]) for x in base.trades}
    for f in sorted((N.P.DATA / "research" / "reports").glob("*_trades.csv")):          # 和其他研究同日同檔的比例（欄位：代號、名稱、方向、進場日）
        if DT.id in f.name:
            continue
        o = {tuple(r.split(",")[i] for i in (0, 3)) for r in f.read_text(encoding="utf-8-sig").splitlines()[1:] if r.count(",") > 3}
        q = len(mine & o) / max(1, len(mine))
        if q >= 0.03:
            X.setdefault("同日同檔的比例 ≥ 3%", {})[f.name[:-11]] = q
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "@@結論@@", "opt": [("個股跌幅 5／6／7%、最差 3／5／10% 的日子、最多 3／5／10 檔", "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "@@應用@@", "cases": cs, "extra_md": "@@攻防@@"}
    oc = X["官方日線比對"]
    N.main_for(DT, run, texts, N.data_check_px, D25.SURV,
               live_check=f"沒有和實盤比對（沒有上線過）；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    main()
