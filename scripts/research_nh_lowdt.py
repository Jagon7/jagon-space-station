#!/usr/bin/env python3
"""
大型、低當沖比股創 60 日新高 → 抱 20 天（波段；docs/BACKTEST_SOP.md 八步驗證）
來源：現象掃描（research_phenomena.py new_high60）唯一樣本內外都成立的格子：
  成交值 ≥ 10 億 × 當沖比 < 20%，20 天超額 +2.23%（t 6.1、1,149 筆）／樣本外 +2.20%（t 5.0、2,490 筆）
注意：是看過全期掃描（654 格）才挑的 → oos_clean=False，真正的樣本外要靠紙上試行
用法：python scripts/research_nh_lowdt.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import research_phenomena as PH  # noqa: E402
from bt import Spec  # noqa: E402

G = N.G

SPEC = Spec(
    id="sw_nh_lowdt", name="大型低當沖比股創 60 日新高（抱 20 天）", kind="swing",
    idea="大型股（20 日均成交 ≥ 10 億）收盤創 60 日新高，而且當天當沖比 < 20%（推上新高的是留倉資金、不是當沖客）→ 隔天開盤買、抱 20 天。",
    economics="誰虧錢給你：在舊高點附近解套賣出、之後又追回來的人（錨定在舊價位），以及看到新高就放空的逆勢交易者。"
              "為什麼沒被套利掉：大型股新高常被認為「漲多了」，法人分批建倉要好幾週，價格慢慢反映；當沖比是盤後資料，要逐檔比對。"
              "什麼情況會失效：大盤轉空、單一消息推升（隔天就反映完）、市場都改做大型動能讓新高很快被搶完。",
    hypothesis="大型股由留倉資金推上新高，之後幾週會延續（動能＋法人分批建倉）",
    universe="普通股、20 日均成交 ≥ 10 億、收盤 ≥ 10 元",
    entry="t 收盤：還原收盤 ≥ 60 日最高、20 日均成交 ≥ val、當天當沖比 < dtr → t+1 開盤買（開盤漲停買不到）；當沖比低的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="上線用進場價 −12% 停損（2026-12-17 使用者同意；本體回測不設停損，−8%、−12% 當變體測）",
    sizing="10 個等權格子、複利", execution="收盤確認（當沖比當天晚上公布）、隔天開盤成交",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/dt_hist（個股當沖，2014 起）"],
    start="2014-01-06", is_end="2019-12-31",
    params={"H": 20, "dtr": 0.2, "val": 1e9}, grid={"H": [10, 20, 40], "dtr": [0.1, 0.2, 0.3], "val": [5e8, 1e9, 2e9]},
    cost="stock_swing", capital_note="10 格等權、複利", live="小量試行（2026-12-17 使用者同意，停損 −12%；推播交給營運）", script="scripts/research_nh_lowdt.py",
    oos_clean=False, notes=["現象掃描 new_high60 掃 654 格挑出來的（多重比較），規則看過全期才定"])


def signal(p, mode="low"):
    F = N.feats()
    R = PH.dt_ratio()
    with np.errstate(invalid="ignore"):
        nh = (G["A"] >= F["hi60"] - 1e-9) & (F["val20"] >= p["val"]) & N.liquid(False)
        if mode == "low":
            s = nh & (R < p["dtr"])
        elif mode == "high":
            s = nh & (R >= 0.4)
        else:
            s = nh
    return np.nan_to_num(s, nan=False).astype(bool), -np.nan_to_num(R, nan=1.0)


def run(p, cost_mult=1.0, seed=None, stop=None, mode="low"):
    s, sc = signal(p, mode)
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SPEC.start, seed=seed, stop=stop)


def main():
    p = SPEC.params
    f = lambda m: f"夏普 {m.get('sharpe') or 0:.2f}、每筆 {(m.get('trades') or {}).get('avg') or 0:+.2f}%、DD {m.get('mdd') or 0:.1f}%"  # noqa: E731
    m_all = N.quick(run(p, mode="all"), "對照：大型新高（不看當沖比）")
    m_hi = N.quick(run(p, mode="high"), "對照：大型新高、當沖比 ≥ 40%")
    m8 = N.quick(run(p, stop=0.08), "停損 −8%")
    m12 = N.quick(run(p, stop=0.12), "停損 −12%")
    texts = {"conclusion": "（見下方驗證；現象來源 docs/research/phenomena/new_high60.md）",
             "opt": [("持有天數 H、當沖比門檻 dtr、成交值門檻 val（已測）", "見第 5 步"),
                     ("對照：大型新高不看當沖比（已測）", f(m_all)), ("對照：大型新高、當沖比 ≥ 40%（已測）", f(m_hi)),
                     ("停損 −8%（已測）", f(m8)), ("停損 −12%（已測）", f(m12)),
                     ("大盤季線濾網（已測）", "加權在季線上才開新倉：夏普 0.98→1.06（樣本內 0.58→0.75／樣本外 1.23→1.29）、每筆 +3.35%→+3.89%、DD −41.5%→−40.7% → 小幅變好，回撤沒改善"), ("加法人買超（已測）", "投信近 5 天買超才買：夏普 0.98→1.19、DD −41.5%→−24.1%、每筆 +4.22%，但樣本內 0.58→0.53、好處全在樣本外（1.23→1.55）；外資買超 0.83、外資＋投信合計 0.82 都變差 → 投信買超先當候選"), ("和創新高動能重疊程度（已測）", "786 筆有 100 筆（13%）持有期間和創新高動能同一檔；重疊的每筆 +14.4%、沒重疊的 +1.73%。重疊包含「買進後才被創新高選到」，有後見之明，不能當進場條件"),
                     ("族群強度（已測）", "同產業其他股票 20 日漲幅高於全市場中位才買：夏普 0.98→0.87、DD −45.1%；低於中位才買 0.71 → 兩邊都變差，不用"), ("改月頻換股（已測）", "只在每月最後一個交易日選股：夏普 0.18、每筆 +1.10%；月底買近 20 天出現過訊號的：0.39、+1.16% → 訊號要當天跟，不改月頻")],
             "app": "小量試行（2026-12-17 使用者同意）：t 晚上當沖比公布後推名單 → t+1 開盤買、抱 20 個交易日、第 20 天收盤賣；進場價 −12% 停損；10 格等權、部位放小。"}
    N.main_for(SPEC, run, texts, N.data_check_px,
               "只有現在還掛牌的股票（沒有下市股資料）→ 有存活者偏差；大型股下市較少，影響比小型股小（推測）")


if __name__ == "__main__":
    main()
