#!/usr/bin/env python3
"""
新高法＋因子 結合的制式八步驗證（docs/BACKTEST_SOP.md；2026-12-14 使用者要求）
  combo_nh_cgo   新高法，排除訊號日 CGO（未實現獲利）百分位落在樣本內最低 q 的交易
  combo_nh_arpp  新高法，只做訊號日 arpp（20 天相對價格位置）百分位 ≤ 樣本內 q 分位的交易
  combo_comp30   三因子合成（price_space＋amivest＋CGO 股池百分位平均）前 N 檔，月頻
  combo_blend    新高法 w ＋ 合成前 30 檔 (1−w)，每日按比例（近似）
切點：濾網門檻只用 ≤ 2019-12-31 的新高法交易分布決定（程式裡算，不用看過全期的數字）。
⚠ 這兩個濾網和合成方式是看過全期分組結果（research_factor_combo.py）才挑出來的 → 樣本外不乾淨。
用法：python scripts/research_combo_valid.py [combo_nh_cgo combo_nh_arpp combo_comp30 combo_blend]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_factor_combo as C  # noqa: E402
import research_factors as F  # noqa: E402
import research_factors_b2 as B2  # noqa: E402
import research_factors_b3 as B3  # noqa: E402
import research_live_sop as L  # noqa: E402
from bt import Result, Spec, checks, report, run_pipeline  # noqa: E402

IS_END = "2019-12-31"
_S: dict = {}


def _setup():
    if _S:
        return _S
    import research_newstrat_lib as N
    G = N.G
    univ = N.liquid(False)
    ps, _ = B2.f_price_space()
    amv, _ = B2.f_amivest()
    cgo = C._cgo_daily()
    arpp, _ = B3.f_arpp_d()
    legs, _ = L._legs("newHigh")
    ci = {c: k for k, c in enumerate(G["codes"])}
    cache, pct = {}, []
    for leg in legs:
        e = G["di"].get(leg["raw"][0][0])
        j = ci.get(leg["code"])
        rec = {"in": leg["raw"][0][0]}
        for n, x in (("cgo", cgo), ("arpp", arpp)):
            if e is None or e < 1 or j is None:
                rec[n] = None
                continue
            if (n, e - 1) not in cache:
                cache[(n, e - 1)] = C._pct_row(x[e - 1], univ[e - 1])
            v = cache[(n, e - 1)][j]
            rec[n] = float(v) if np.isfinite(v) else None
        pct.append(rec)
    me = F._month_ends(G["days"])
    comp = np.full(ps.shape, np.nan)
    for t in me:
        comp[t] = np.mean([C._pct_row(x[t], univ[t]) for x in (-ps, amv, cgo)], axis=0)
    _S.update(G=G, univ=univ, legs=legs, pct=pct, comp=comp)
    return _S


def _is_q(kind: str, q: float) -> float:
    v = sorted(p[kind] for p in _setup()["pct"] if p[kind] is not None and p["in"] <= IS_END)
    if q <= 0 or not v:
        return -1.0
    if q >= 1:
        return 2.0
    return v[min(len(v) - 1, int(len(v) * q))]


def nh_filter(kind: str):
    def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
        S = _setup()
        cut = _is_q(kind, params["q"])
        if kind == "cgo":        # 排除 CGO 低的（沒有值的保留）
            sel = [lg for lg, p in zip(S["legs"], S["pct"]) if p["cgo"] is None or p["cgo"] >= cut]
        else:                    # 只做 arpp 低的（沒有值的不做）
            sel = [lg for lg, p in zip(S["legs"], S["pct"]) if p["arpp"] is not None and p["arpp"] <= cut]
        key = f"nh_{kind}_{params['q']}"
        L._SW[key] = (sel, None)
        r = L.sw_run(key)({"hold": 11}, cost_mult, seed)
        r.extra["cut"] = cut
        return r
    return run


def _comp_port(n: int, cost_mult: float, seed: int | None):
    S = _setup()
    score = S["comp"]
    if seed is not None:
        score = np.where(np.isfinite(score), np.random.default_rng(seed).normal(size=score.shape), np.nan)
    return C.portfolio(score, S["univ"], topn=n, cost_mult=cost_mult)


def run_comp(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    r, hold, info = _comp_port(params["n"], cost_mult, seed)
    return Result(eq=C._eq(r), trades=info["trades"], extra={"avgHold": info["avgHold"], "avgTurn": info["avgTurn"]})


def run_blend(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    w = params["w"]
    nh = L.sw_run("newHigh")({"hold": 11}, cost_mult, seed)
    r_nh = nh.rets()
    r_p, _, info = _comp_port(30, cost_mult, seed)
    d0 = max(min(r_nh), min(r_p))
    ds = sorted(d for d in set(r_nh) | set(r_p) if d >= d0)
    eq = C._eq({d: w * r_nh.get(d, 0.0) + (1 - w) * r_p.get(d, 0.0) for d in ds})
    return Result(eq=eq, trades=nh.trades + info["trades"], extra={"capUnitsNewHigh": nh.extra.get("capUnits")})


IDEA_NH = ("族群龍頭放量突破一年新高、1～3 天回測不破，隔天開盤買、抱 11 天（現行新高法）；",
           "突破後回測不破＝籌碼換手完成。誰虧錢給你：太早賣出、之後才追的人。")
SPECS = {
    "combo_nh_cgo": (Spec(
        id="combo_nh_cgo", name="新高法＋排除低 CGO", kind="swing",
        idea=IDEA_NH[0] + "再排除「訊號日未實現獲利（CGO）在股池偏低」的股票：籌碼成本離現價近＝上面還有解套賣壓。",
        economics=IDEA_NH[1] + "CGO 低代表近期買進的人還沒賺多少，一漲就有解套賣壓（處分效應），突破較容易失敗。"
                  "失效情況：大盤急漲把所有股票的 CGO 都拉高、篩選失去區分力；CGO 用現在股本算換手，股本變動大的股票不準。",
        hypothesis="新高法訊號中，CGO 低的突破較容易失敗，排除後每筆報酬與夏普提高",
        universe="新高法訊號（族群龍頭、加權 > 60 日線）", entry="同新高法：隔天開盤買",
        exit="第 11 個交易日收盤賣", stop="不設停損（同新高法）", sizing="每筆 1 單位，本金＝同時持有 p90 × 1 單位",
        execution="收盤決定、隔天開盤成交", data=["data/research/yahoo_adj", "data/strategy/shares.json（現在股本，算換手）"],
        start="2012-01-01", is_end=IS_END, params={"q": 0.33}, grid={"q": [0.0, 0.2, 0.33, 0.5]}, cost="stock_swing",
        capital_note="每筆 1 單位，本金＝同時持有 p90 × 1 單位", script="scripts/research_combo_valid.py", live="未上線", oos_clean=False), nh_filter("cgo")),
    "combo_nh_arpp": (Spec(
        id="combo_nh_arpp", name="新高法＋只做低 arpp（剛脫離低檔）", kind="swing",
        idea=IDEA_NH[0] + "只做訊號日「過去 20 天收盤平均在 20 天高低區間的相對位置」偏低的：之前都在低檔、最近才急拉突破。",
        economics=IDEA_NH[1] + "arpp 低＝突破前沒有在高檔盤整、追價者少，突破是新的資訊（推測）。"
                  "失效情況：題材急拉股的隔日沖賣壓、或突破只是單日事件。",
        hypothesis="新高法訊號中，arpp 低的突破後續表現較好",
        universe="新高法訊號（族群龍頭、加權 > 60 日線）", entry="同新高法：隔天開盤買",
        exit="第 11 個交易日收盤賣", stop="不設停損（同新高法）", sizing="每筆 1 單位，本金＝同時持有 p90 × 1 單位",
        execution="收盤決定、隔天開盤成交", data=["data/research/yahoo_adj"],
        start="2012-01-01", is_end=IS_END, params={"q": 0.33}, grid={"q": [0.25, 0.33, 0.5, 1.0]}, cost="stock_swing",
        capital_note="每筆 1 單位，本金＝同時持有 p90 × 1 單位", script="scripts/research_combo_valid.py", live="未上線", oos_clean=False), nh_filter("arpp")),
    "combo_comp30": (Spec(
        id="combo_comp30", name="三因子合成前 30 檔（月頻）", kind="rotation",
        idea="每月底把股池股票依「離 52 週高點近、流動性好（Amivest）、未實現獲利高（CGO）」三個百分位平均排序，"
             "買前 30 檔等權，隔天開盤買、下個月底換股。",
        economics="錨定效應：投資人以 52 週高點與自己的成本當參考價，接近高點時不敢追、好消息反應不足，之後慢慢補漲；"
                  "流動性好的避開小型股雜訊。誰虧錢給你：在高點附近太早賣、等回檔的人。"
                  "失效情況：急跌反轉月份（動能崩盤，如 2022），高點附近的股票跌最兇。",
        hypothesis="三因子合成分數高的股票，下個月報酬高於股池平均",
        universe="20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元", entry="月底收盤算分數，隔天開盤買前 N 檔",
        exit="下個月底收盤換股", stop="不設停損", sizing="N 檔等權",
        execution="月底收盤決定、隔天開盤成交（開盤漲停買不到未處理）",
        data=["data/research/yahoo_adj", "data/strategy/shares.json（現在股本，算換手）"],
        start="2012-01-01", is_end=IS_END, params={"n": 30}, grid={"n": [20, 30, 50]}, cost="stock_swing",
        capital_note="N 檔等權，全額投入", script="scripts/research_combo_valid.py", live="未上線", oos_clean=False), run_comp),
    "combo_blend": (Spec(
        id="combo_blend", name="新高法＋三因子前 30 檔 資金混合", kind="asset",
        idea="資金拆兩半：一半跑新高法（11 天事件型），一半跑三因子合成前 30 檔（月頻）。兩者選到的股票類型相似，但扣掉大盤後報酬幾乎不相關（月相關 0.05）。",
        economics="兩個報酬來源不同：新高法吃突破後籌碼換手的短期事件，三因子吃一年期參考價的反應不足；"
                  "不相關的報酬混在一起，回撤互相抵銷。失效情況：大盤急跌時兩者都是高 beta 多頭，一起跌（相關 0.5 大部分是大盤）。",
        hypothesis="兩者混合後夏普高於各自單獨",
        universe="同兩個子策略", entry="同兩個子策略", exit="同兩個子策略", stop="不設停損",
        sizing="資金比例 w（新高法）／1−w（三因子），每日再平衡近似",
        execution="同兩個子策略", data=["data/research/yahoo_adj", "data/strategy/shares.json"],
        start="2012-01-01", is_end=IS_END, params={"w": 0.5}, grid={"w": [0.25, 0.5, 0.75]}, cost="stock_swing",
        capital_note="總資金 w 給新高法（本金＝同時持有 p90）、1−w 平均分到 30 檔", script="scripts/research_combo_valid.py", live="未上線", oos_clean=False), run_blend),
}

SV = L.SV + "；CGO 用現在股本算換手（有偏差）"
APP = {
    "combo_nh_cgo": "推播照新高法；訊號日 CGO 股池百分位低於門檻的不推（要營運改 scan_new_high，使用者確認後才改）。",
    "combo_nh_arpp": "推播照新高法；只推訊號日 arpp 股池百分位低於門檻的（要營運改 scan_new_high，使用者確認後才改）。",
    "combo_comp30": "每月最後一個交易日收盤後算分數，推前 30 檔名單，隔天開盤買；換股前一天通知（要營運新增推播，使用者確認後才做）。",
    "combo_blend": "總資金一半照新高法、一半照三因子前 30 檔；每月檢查比例。",
}


def main():
    want = [a for a in sys.argv[1:] if a in SPECS] or list(SPECS)
    dc = checks.fmt(checks.series_check({c: [[r[0], r[4]] for r in d] for c, d in L.SC.px().items()}))
    for k in want:
        spec, run = SPECS[k]
        print(f"===== {k}", flush=True)
        out = run_pipeline(spec, run, n_random=5, walk_forward=True)
        g = out["gate"]
        bad = [c["name"] for c in g["checks"] if c["ok"] is False]
        x = out["steps"].get("base_extra") or {}
        md = report.build(
            out,
            conclusion=f"制式流程判定「{g['verdict']}」" + (f"，沒過：{'、'.join(bad)}" if bad else "，門檻全部通過")
            + "。濾網／合成方式是看過全期分組才挑的，樣本外不乾淨；門檻值只用 ≤ 2019 交易決定。"
            + (f" 門檻（股池百分位）＝{x['cut']:.3f}。" if "cut" in x else "")
            + (f" 平均持股 {x['avgHold']:.0f} 檔、月換手 {x['avgTurn'] * 100:.0f}%。" if "avgHold" in x else ""),
            optimizations=[(f"參數 {p}", "見第 5 節參數表") for p in spec.grid],
            application=APP[k] + " 參數與上線都要使用者確認。",
            cases=None, data_check=dc, survivorship=SV)
        print(report.save(out, md), g["verdict"], f"{out.get('elapsed')}s", flush=True)


if __name__ == "__main__":
    main()
