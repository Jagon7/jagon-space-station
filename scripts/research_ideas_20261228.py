#!/usr/bin/env python3
"""
每日深度研究 2026-12-28：融資開放隔天當沖放空（dt_marginopen）

現象掃描（scripts/research_phenomena.py mgate_open 1,062 格、mgate_halt 846 格，共 1,908 格）：
  mgate_halt（取消融資）沒有現象；mgate_open（開放融資）隔天開→收 不加條件 樣本內 −0.87%（t −3.1、88 筆）、樣本外 −0.60%（t −2.1、120 筆）
  → 用不加條件的事件，不挑分層（通過的 3 格裡 t 最高的是「季線上 × < 2 億」，樣本外只剩 −0.23%，不用）
  掃描表同時列出樣本外，挑的時候看得到 → 樣本外不乾淨
事先寫死（跑八步驗證之前）：
  樣本內 ≤ 2019-12-31；idle 40、val 5000 萬、top 3，鄰近 idle 20／40／60、val 5000 萬／8000 萬／1.2 億、top 2／3／5
  停損昨收 +7.5%（規定）；處置中不能當沖 → 不做；同一天太多檔時 20 日均成交大的優先
  最重要的反問：這類剛上市的小型股是不是「天天」都盤中走弱？→ 比同一檔前後的日子、同日條件相近的股票、同日其他上市不滿 1 年的股票
用法：python scripts/research_ideas_20261228.py
輸出：docs/research/dt_marginopen.md、data/research/ideas/20261228_dt.json
"""
from __future__ import annotations

import bisect
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261224 as D24  # noqa: E402  共用：處置、錯價過濾、事件統計、逐筆檢查
import research_ideas_20261225 as D25  # noqa: E402  共用：官方日線、1 分 K 比對
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402
from bt import validate as V  # noqa: E402

G, b = N.G, PH.b
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261228_dt.json"
STOP = ("prev", 0.075)

DT = Spec(
    id="dt_marginopen", name="融資開放隔天放空（新上市首次可融資，或停融資 ≥ 40 天後恢復，當沖空）", kind="daytrade",
    idea="一檔股票第一次（或隔很久又）可以融資融券，隔天開盤有新拿到槓桿的散戶追買，同時看壞的人終於能放空 → 隔天開盤空、收盤補。",
    economics="誰虧錢給你：剛開放就用融資在開盤追進去的散戶。"
              "為什麼沒被套利掉：開放以前不能放空，高估沒有人能修正；這類股票小、一年只有十幾檔，大資金不來。"
              "什麼情況會失效：開放前股價已經先跌完；新上市股的承銷價訂得低、沒有高估；當天有真的大利多。",
    hypothesis="融資融券開放讓看壞的人第一次能進場，加上散戶開盤追價，隔天盤中走弱",
    universe="上市櫃普通股、20 日均成交 ≥ val、收盤 ≥ 10 元；進場日不在處置中",
    entry="資料裡第一次出現融資買進（上市已 ≥ 100 個交易日），或連續 ≥ idle 個交易日沒有融資買進後第一次又有（當天晚上公布融資後知道）"
          "→ 隔天開盤空；開盤漲停或跌停不空；20 日均成交大的優先，最多 top 檔",
    exit="當天收盤回補（收漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（碰到就補）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天晚上決定、開盤集合競價成交，沒有盤中訊號，所以沒有決策延遲",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）",
          "data/research/margin_stock_hist、margin_stock_recent（證交所、櫃買每日融資融券，2013 起，當天晚上公布）→ 反推開放日，沒有官方名單",
          "data/research/disposal_hist.json（處置公告，2012 起）"],
    start="2014-07-01", is_end=IS_END, params={"idle": 40, "val": 5e7, "top": 3},
    grid={"idle": [20, 40, 60], "val": [5e7, 8e7, 1.2e8], "top": [2, 3, 5]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；沒有訊號的日子資金閒置", live="未上線（研究）", script="scripts/research_ideas_20261228.py",
    oos_clean=False, notes=["用不加條件的事件，但掃描表同時列出樣本外 → 樣本外不乾淨", "現象掃描共 1,908 格"])


# ------------------------------------------------------------------ 訊號
def ev(idle=40, val=5e7, kind="all") -> np.ndarray:
    g = PH.margin_gate(idle)
    m = {"all": g["first"] | g["reopen"], "first": g["first"], "reopen": g["reopen"]}[kind]
    with np.errstate(invalid="ignore"):
        return m & N.liquid(False) & D24.clean(1) & b(N.feats()["val20"] >= val)


def cond(name: str) -> np.ndarray:
    F, O, C = N.feats(), G["O"], G["C"]
    one = np.ones(C.shape, bool)
    tw = G["TW"]
    with np.errstate(invalid="ignore", divide="ignore"):
        if name in ("gapup", "gapdn", "gap3"):
            g = np.vstack([O[1:] / G["REF"][1:] - 1, np.full((1, C.shape[1]), np.nan)])
            return b({"gapup": g > 0, "gapdn": g <= 0, "gap3": (g > 0) & (g <= 0.03)}[name])
        return b({"nodisp": ~D24.next_disposal(), "up": (tw > F["tw_ma60"])[:, None] & one, "down": (tw <= F["tw_ma60"])[:, None] & one,
                  "red": C > O, "black": C <= O, "r5up": F["r5"] > 0, "r5dn": F["r5"] <= 0, "r20up": F["r20"] > 0, "r20dn": F["r20"] <= 0,
                  "val2": F["val20"] < 2e8, "val2_10": F["val20"] >= 2e8}[name])


def score(rank="val"):
    F = N.feats()
    x = {"val": F["val20"], "small": -F["val20"], "r5": F["r5"]}[rank]
    return np.where(np.isfinite(x), x, -1e18)


def run(p, cost_mult=1.0, seed=None, flt=("nodisp",), stop=STOP, rank="val", lag=0, side="short", kind="all"):
    S = ev(p["idle"], p["val"], kind)
    for f in flt:
        S = S & cond(f)
    sg, sc = N.prev(S), N.prev(score(rank))
    for _ in range(lag):
        sg, sc = N.prev(sg), N.prev(sc)
    r = N.dt_sim(sg, sc, side, cost_mult=cost_mult, stop=stop, top=p["top"], start=DT.start, seed=seed)
    for x in r.trades:
        x["side"] = "空" if side == "short" else "多"
    return r


# ------------------------------------------------------------------ 事件層級的檢查（全部事件；數字是股價方向，負的對放空有利）
def event_checks() -> dict:
    O, H, L, C, K, A, VAL, BAD = (G[k] for k in ("O", "H", "L", "C", "K", "A", "VAL", "BAD"))
    F, T, X = N.feats(), len(G["C"]), {}
    days = np.array(G["days"])
    t0 = bisect.bisect_left(G["days"], DT.start)
    with np.errstate(invalid="ignore", divide="ignore"):
        oc = np.where(BAD, np.nan, C / O - 1)
        on = np.where(BAD, np.nan, O / G["REF"] - 1)
        rng = N.P.rmean(np.where(BAD, np.nan, (H - L) / G["REF"]), 20, 15)
    U = N.liquid(False)
    u = N.prev(U) & ~BAD
    pool = np.nanmean(np.where(u, oc, np.nan), axis=1)
    pon = np.nanmean(np.where(u, on, np.nan), axis=1)
    ex = oc - pool[:, None]                                        # 開→收 減同日股池

    def pick(m, start=True):
        m = m & cond("nodisp")
        if start:
            m[:t0] = False
        t, j = np.nonzero(m)
        k = t + 1 < T
        t, j = t[k], j[k]
        with np.errstate(invalid="ignore"):
            ok = ~BAD[t + 1, j] & b(O[t + 1, j] < F["lu"][t + 1, j] - 1e-9) & b(O[t + 1, j] > F["ld"][t + 1, j] + 1e-9)
        return t[ok], j[ok], int((~ok).sum())

    E = ev()
    t, j, nx = pick(E.copy())
    r, rx = oc[t + 1, j], ex[t + 1, j]
    X["事件數（2014-07 起、不在處置中）"] = {"做得到": int(len(t)), "開盤漲跌停或壞價": nx, "初次": int(PH.margin_gate()["first"][t, j].sum()),
                                "恢復": int(PH.margin_gate()["reopen"][t, j].sum())}
    X["隔天開→收 毛報酬"] = D24.stat(t, r)
    X["減同日股池"] = D24.stat(t, rx)
    with np.errstate(invalid="ignore"):
        typ = (H + L + C) / 3
        X["用當天均價進場"] = D24.stat(t, C[t + 1, j] / typ[t + 1, j] - 1)
    X["隔夜跳空（減股池）"] = D24.stat(t, on[t + 1, j] - pon[t + 1])
    for h in (3, 5, 10):                                           # 抱更久（只列毛報酬；要用融券，成本另計 0.47%）
        k = t + h < T
        X[f"抱 {h} 天毛報酬"] = D24.stat(t[k], A[t[k] + h, j[k]] / (O[t[k] + 1, j[k]] * K[t[k] + 1, j[k]]) - 1)
    # 事件前後每一天：第 0 天＝第一個融資日，第 1 天＝進場日
    prof = {}
    for q in range(-10, 16):
        k = (t + q >= 0) & (t + q < T)
        prof[q] = {"開→收": D24.stat(t[k], ex[t[k] + q, j[k]]), "跳空": D24.stat(t[k], (on - pon[:, None])[t[k] + q, j[k]])}
    X["事件前後逐日（減同日股池）"] = prof
    # 反問：是不是天天都弱
    own = np.full(len(t), np.nan)
    ownb = own.copy()
    for i, (a, c) in enumerate(zip(t, j)):
        z1, z2 = ex[max(0, a - 20):max(0, a - 2), c], ex[a + 6:a + 26, c]
        z = np.r_[z1, z2]
        own[i] = np.nanmean(z) if np.isfinite(z).sum() >= 10 else np.nan
        ownb[i] = np.nanmean(z1) if np.isfinite(z1).sum() >= 8 else np.nan
    X["同一檔前後的日子（−20～−3、+6～+25 平均）"] = D24.stat(t, own)
    X["同一檔只看開放前（−20～−3 平均）"] = D24.stat(t, ownb)
    X["減掉同一檔平常的日子"] = D24.stat(t, rx - own)
    X["減掉同一檔開放前"] = D24.stat(t, rx - ownb)
    age = np.cumsum(np.isfinite(C), axis=0)
    first_px = np.array([np.flatnonzero(np.isfinite(C[:, c]))[0] if np.isfinite(C[:, c]).any() else T for c in range(C.shape[1])])
    young = (age >= 100) & (age <= 300) & (first_px > 20)[None, :]
    lv = np.log(np.maximum(np.nan_to_num(F["val20"], nan=1), 1))
    ctl, cty = np.full(len(t), np.nan), np.full(len(t), np.nan)
    for i, (a, c) in enumerate(zip(t, j)):
        ok = U[a] & ~E[a] & ~D24.next_disposal()[a] & np.isfinite(oc[a + 1]) & np.isfinite(F["r20"][a]) & np.isfinite(rng[a])
        ps = np.flatnonzero(ok)
        if len(ps) > 50 and np.isfinite(F["r20"][a, c]) and np.isfinite(rng[a, c]):
            z = ((F["r20"][a, ps] - F["r20"][a, c]) / 0.10) ** 2 + (lv[a, ps] - lv[a, c]) ** 2 + ((rng[a, ps] - rng[a, c]) / 0.01) ** 2
            ctl[i] = oc[a + 1, ps[np.argsort(z)[:5]]].mean()
        py = np.flatnonzero(ok & young[a])
        if len(py) >= 2:
            cty[i] = oc[a + 1, py].mean()
    X["配對對照（同日，20 天漲幅、成交值、平均振幅最像的 5 檔）"] = D24.stat(t, ctl)
    X["減掉配對對照"] = D24.stat(t, r - ctl)
    X["同日其他上市 100～300 天的股票"] = D24.stat(t, cty)
    X["減掉同日其他新上市股"] = D24.stat(t, r - cty)
    # 真的能當沖、能放空嗎：當沖歷史（只存當沖買進 ≥ 3,000 萬的）事件前後有沒有紀錄
    di, ci = G["di"], {c: x for x, c in enumerate(G["codes"])}
    R = np.zeros(C.shape, bool)
    for f in sorted((N.P.DATA / "research" / "dt_hist").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            if d in di:
                js = [ci[c] for c in {**(v.get("tw") or {}), **(v.get("tp") or {})} if c in ci]
                R[di[d], js] = True
    S_ = PH.short_bal()
    fi = PH.margin_gate()["first"][t, j]
    X["當沖紀錄出現比例%（當沖買進 ≥ 3,000 萬才有）"] = {
        lab: {q: float(R[t[k] + q, j[k]].mean() * 100) for q in (-10, -5, -2, -1, 0, 1, 2, 5) if len(t[k])} for lab, k in (("初次", fi & (t + 5 < T)), ("恢復", ~fi & (t + 5 < T)))}
    X["融券餘額 > 0 的比例%"] = {
        lab: {q: float((np.nan_to_num(S_[t[k] + q, j[k]]) > 0).mean() * 100) for q in (-5, -1, 0, 1, 2, 5)} for lab, k in (("初次", fi & (t + 5 < T)), ("恢復", ~fi & (t + 5 < T)))}
    X["隔天量 ÷ 20 日均量（中位）"] = float(np.nanmedian(G["V"][t + 1, j] / F["v20"][t, j]))
    for lab, n in (("季線上", "up"), ("季線下", "down"), ("第一天收紅", "red"), ("第一天收黑或平", "black"), ("前 5 天漲", "r5up"), ("前 5 天跌", "r5dn"),
                   ("前 20 天漲", "r20up"), ("前 20 天跌", "r20dn"), ("開高", "gapup"), ("開低或平", "gapdn"), ("成交值 < 2 億", "val2"), ("成交值 ≥ 2 億", "val2_10")):
        s = cond(n)[t, j]
        X["分組：" + lab] = D24.stat(t[s], rx[s])
    X["分組：初次開放"], X["分組：恢復"] = D24.stat(t[fi], rx[fi]), D24.stat(t[~fi], rx[~fi])
    d = days[t]
    X["逐年（減股池）"] = {y: {"n": int((np.char.startswith(d, y)).sum()), "avg": float(np.nanmean(rx[np.char.startswith(d, y)])) * 100} for y in sorted({x[:4] for x in d})}
    s = np.sort(rx[np.isfinite(rx)])
    X["去掉極端"] = {"中位%": float(np.median(s) * 100), "拿掉跌最多 5% 後平均%": float(s[max(1, len(s) // 20):].mean() * 100)}
    q = lambda x: {f"p{z}": float(np.nanpercentile(x, z)) / 1e4 for z in (10, 50)}  # noqa: E731
    X["進場日成交金額（萬元）"] = {"全部": q(VAL[t + 1, j]), "2023 起": q(VAL[t + 1, j][d >= "2023"])}
    X["同一天事件數"] = {str(k): int(v) for k, v in zip(*np.unique(np.unique(t, return_counts=True)[1], return_counts=True))}
    return X


FL = lambda *x: {"flt": ("nodisp", *x)}  # noqa: E731
VAR = [("只做初次開放（新上市）", {"kind": "first"}), ("只做恢復融資", {"kind": "reopen"}), ("第一個融資日當天就空（要事前公告才做得到，融資資料當晚才有）", {"lag": -1}),
       ("晚一天才空（第 2 天）", {"lag": 1}), ("晚兩天才空（第 3 天）", {"lag": 2}), ("只在加權季線上", FL("up")), ("只在加權季線下", FL("down")),
       ("只做第一天收紅", FL("red")), ("只做第一天收黑或平", FL("black")), ("只做前 5 天漲", FL("r5up")), ("只做前 5 天跌", FL("r5dn")),
       ("只做開高", FL("gapup")), ("只做開低或平", FL("gapdn")), ("只做開高 0～3%", FL("gap3")), ("只做成交值 < 2 億", FL("val2")), ("只做成交值 ≥ 2 億", FL("val2_10")),
       ("不設停損", {"stop": None}), ("停損：開盤價 +5%", {"stop": ("open", 0.05)}), ("進出各多付 0.1% 滑價", {"cost_mult": 1 + 0.002 / 0.0023}),
       ("進出各多付 0.2% 滑價", {"cost_mult": 1 + 0.004 / 0.0023}), ("處置中的也算（做不到，只當對照）", {"flt": ()}), ("改成成交值小的優先", {"rank": "small"}),
       ("反過來：隔天開盤做多（不停損）", {"side": "long", "stop": None})]


def run_v(**kw):
    """lag=-1：第一個融資日當天開盤空；股池和排序用前一天的資料，名單假設前一天已公告"""
    if kw.get("lag") != -1:
        return run(DT.params, **kw)
    g = PH.margin_gate()
    S = (g["first"] | g["reopen"]) & N.liquid(True) & ~D24.in_disposal()
    S[1:] &= D24.clean(1)[:-1]
    return N.dt_sim(S, N.prev(score()), "short", stop=STOP, top=DT.params["top"], start=DT.start)


def main():
    X, res = event_checks(), {}
    for label, kw in VAR:
        r = run_v(**kw)
        m = N.quick(r, label)
        t = m.get("trades") or {}
        res[label] = {"sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "n": t.get("n"), "avg": t.get("avg"), "win": t.get("win"),
                      "is": (V.metrics(r, None, IS_END) or {}).get("sharpe"), "oos": (V.metrics(r, "2020-01-01") or {}).get("sharpe")}
        if kw.get("stop"):
            res[label]["stop"] = D24.stop_stat(r)
    base = run(DT.params)
    X["組合逐筆"] = D24.trade_checks(base, 1)
    X["採用版停損"] = D24.stop_stat(base)
    X["官方日線比對"] = D25.official(base)
    X["1 分 K 比對"] = D25.m1_check(base)
    mine = {(x["code"], x["in"]) for x in base.trades}
    for f in sorted((N.P.DATA / "research" / "reports").glob("dt*_trades.csv")):        # 和其他當沖研究同日同檔的比例
        if DT.id in f.name:
            continue
        o = {tuple(r.split(",")[i] for i in (0, 3)) for r in f.read_text(encoding="utf-8-sig").splitlines()[1:] if r.count(",") > 3}
        X.setdefault("同日同檔的比例", {})[f.name[:-11]] = len(mine & o) / max(1, len(mine))
    cs = D24.cases(base)
    for k, v in X.items():
        print(k, json.dumps(v, ensure_ascii=False, default=lambda x: round(float(x), 3)), flush=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"checks": X, "variants": res, "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    z = lambda v, k: v.get(k) or 0  # noqa: E731
    g = lambda v: (f"夏普 {z(v, 'sharpe'):.2f}（樣本內 {z(v, 'is'):.2f}／樣本外 {z(v, 'oos'):.2f}）、每筆 {z(v, 'avg'):+.2f}%、"  # noqa: E731
                   f"勝率 {z(v, 'win'):.0f}%、最大回撤 {z(v, 'mdd'):.1f}%、{z(v, 'n')} 筆" + (f"；{v['stop']}" if v.get("stop") else ""))
    texts = {"conclusion": "（判讀中，數字見下表）", "opt": [("、".join(f"{k} {'／'.join(f'{x:g}' for x in v)}" for k, v in DT.grid.items()), "已測，見第 5 節參數鄰近")]
             + [(k, g(v)) for k, v in res.items()], "app": "（判讀中）", "cases": cs}
    oc = X["官方日線比對"]
    N.main_for(DT, run, texts, N.data_check_px, D25.SURV,
               live_check=f"沒有和實盤比對；2026-06 起的進場日和官方日線核對 {oc['比對筆數']} 筆，開盤或收盤差超過 0.2% 的 {oc['差 > 0.2%']} 筆")


if __name__ == "__main__":
    main()
