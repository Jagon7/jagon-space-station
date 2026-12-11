#!/usr/bin/env python3
"""
雙動能・台股完整版：書的「相對動能（選股）＋絕對動能（附錄 B，決定要不要在場）」結合

  ① 絕對動能（附錄 B）：每月最後一個交易日收盤，0050 還原（含息）過去 12 個月報酬 > 0（台幣現金當無風險）→ 股票在場；
     否則全部賣出、放現金（書：國庫券），直到下個月底再翻正
  ② 相對動能（書）：在場時，股池內依過去 12 個月還原報酬排名，買前 10 名等權；持股掉出前 20 名才賣（減少換手）
  ③ 個股本身 12 個月報酬 > 0 才有資格（個股層級的絕對動能）
成交：月底收盤決定、隔天開盤成交、開盤漲停買不到換下一檔；不設停損（書沒有）
對照：現行試行版（6 個月排名＋波動控制，docs/research/dual_momentum_vol.md）、0050 買進持有
程式：選股模擬沿用 research_dual_momentum_stocks.sim（同一套股池、成本、成交規則）
用法：python scripts/research_dm_dual_stocks.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dual_momentum_stocks as D  # noqa: E402
from bt import Result, Spec, run_pipeline  # noqa: E402
from bt import checks, report  # noqa: E402

SPEC = Spec(
    id="dm_dual_stocks",
    name="雙動能・台股完整版（0050 絕對動能＋個股 12 個月相對動能）",
    kind="rotation",
    hypothesis="相對動能：過去 12 個月強的股票續強（Jegadeesh & Titman 1993，行為偏誤：反應不足、群聚）；"
               "絕對動能：大盤 12 個月報酬轉負時趨勢向下，動能股在空頭和空頭反彈時崩得最兇（Daniel & Moskowitz 2016），先退場",
    universe="普通股（4 碼）、收盤 ≥ 10 元、20 日均成交 ≥ 1 億、個股近 12 個月還原報酬 > 0",
    entry="每月最後一個交易日收盤：0050 近 12 個月還原報酬 > 0 時，買近 12 個月報酬前 10 名；隔天開盤成交",
    exit="掉出前 20 名賣；0050 近 12 個月報酬 ≤ 0 → 全部賣出放現金，下個月底再看",
    stop="不設停損（書的規則只有月底動能；停損另測過都變差，見 dual_momentum_vol）",
    sizing="10 檔等權、現金 ÷ 空位數補進",
    execution="月底收盤決定、隔天開盤成交、開盤漲停（≥ +9.5%）買不到換下一檔",
    data=["data/research/yahoo_adj（個股還原日線 2012 起）", "data/research/dm_assets.json（0050 還原、TLT、TWD=X、^IRX）"],
    start="2012-01-01",
    is_end="2018-12-31",
    params={"score": "r12", "mkt": "tw50", "idle": "cash", "N": 10, "freq": "m"},
    grid={"score": ["r12", "r12_1", "r6"], "mkt": ["tw50", "none", "gem"], "idle": ["cash", "bond"], "N": [10, 20], "freq": ["m", "wm"]},
    cost="stock_swing",
    capital_note="10 檔、每檔約總資金 1/10；大盤絕對動能轉負時 0% 股票",
    live="未上線（研究；現行試行是 dual_momentum_vol）",
    script="scripts/research_dm_dual_stocks.py",
    oos_clean=True,
    notes=["規則照書（12 個月、月底、退到現金），沒有用台灣資料挑參數 → 樣本外乾淨",
           "⚠ 存活者偏差：Yahoo 只有現在還掛牌的股票，下市股不在裡面 → 做多報酬偏高；看「贏隨機對照」比較可信"],
)
_PREP = False


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    global _PREP
    if not _PREP:
        D.prep()
        _PREP = True
    b0, s0 = D.BUY_FEE, D.SELL_FEE
    D.BUY_FEE, D.SELL_FEE = b0 * cost_mult, s0 * cost_mult
    try:
        cfg = {"score": params["score"], "N": params["N"], "buf": 2, "mkt": params["mkt"], "stop": 0, "freq": params["freq"]}
        e, tr, ex = D.sim(cfg, seed=seed)
    finally:
        D.BUY_FEE, D.SELL_FEE = b0, s0
    if params["idle"] == "bond":
        e = D.with_bond(e, ex)
    return Result(eq=e, trades=tr, expo=ex)


def data_check() -> tuple[str, str]:
    G = D.G
    days, codes, C = G["days"], G["codes"], G["C"]
    px = {codes[j]: [[days[i], float(C[i, j])] for i in range(len(days)) if not np.isnan(C[i, j])] for j in range(len(codes))}
    return checks.fmt(checks.series_check(px)), checks.survivorship(set(codes))


def main():
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=False)
    dc, sv = data_check()
    md = report.build(out, conclusion=CONCL, optimizations=OPT, application=APP, cases=CASES, data_check=dc, survivorship=sv)
    print(report.save(out, md))


CONCL = ("照書把兩個動能結合（0050 12 個月絕對動能決定在不在場＋個股 12 個月相對動能選前 10 名、月底換）在台股 2012～2026："
         "年化 +5.4%、夏普 0.33、回撤 −64%，**輸給隨機挑股（同樣的大盤濾網，隨機平均 +11.3%）→ 不建議照書原樣用在台股個股**。"
         "原因：①台股個股 12 個月動能比 6 個月差很多（同條件 6 個月夏普 0.63）；②0050 的 12 個月絕對動能太慢，2020-03 急跌時 12 個月報酬還是正的（2 月底 +22%、3 月底 +1.5%）沒出場，回撤 −64% 就在 2020-03；"
         "2018-10 急跌後月底才轉負出場，2019 年 1～6 月訊號在 ±0 附近來回翻 5 次。"
         "結合後最好的是「現行試行（6 個月排名＋波動控制）＋GEM 絕對動能（0050 和美股比 12 個月，較強的還要贏國庫券才持股）」：回撤從 −39.7% 降到 −25.8%，"
         "但年化從 +23.2% 降到 +14.0%、夏普 0.91→0.77。現行試行的波動控制本身就是在做「空頭減碼」，比月底 12 個月絕對動能反應快。")
OPT = [
    ("相對動能回看 12 個月（書）／12 個月跳過最近 1 個月／6 個月", "6 個月最好（夏普 0.40 vs 12 個月 0.33、跳 1 個月 0.26）"),
    ("絕對動能：0050 12 個月（書）／不用／GEM（0050 vs 美股 vs 國庫券）", "不用 0.43、GEM 0.46、0050 0.33：單純 0050 12 個月濾網反而最差"),
    ("退場時放現金／抱長期美債（00679B）", "美債略好（夏普 0.36 vs 0.33）"),
    ("持股 10／20 檔", "差不多（0.33／0.33）"),
    ("月底換（書）／每週＋月底", "每週＋月底較好（0.37）"),
    ("6 個月排名＋0050 絕對動能（每週＋月底）", "年化 +17.8%、夏普 0.63、回撤 −62.8%"),
    ("現行試行（6 個月＋波動控制）", "年化 +23.2%、夏普 0.91、回撤 −39.7%（對照組）"),
    ("現行＋0050 絕對動能", "年化 +15.9%、夏普 0.73、回撤 −46.0%：加了反而變差"),
    ("現行＋GEM 絕對動能", "年化 +14.0%、夏普 0.77、回撤 −25.8%：回撤最小，報酬少 9 個百分點"),
    ("12 個月排名＋0050 絕對動能＋波動控制", "年化 +8.3%、夏普 0.45、回撤 −46.6%"),
]
APP = ("不建議照書原樣（12 個月＋0050 濾網）上線。若想要更小的回撤，可以把現行試行加上 GEM 絕對動能："
       "每月最後一個交易日，0050 和 00646 比 12 個月報酬，較強的是台股而且贏國庫券才持有個股動能部位，否則改抱 00646 或 00679B；"
       "代價是年化少約 9 個百分點。要不要換由使用者決定，目前維持現行試行。")
CASES = ["2020-03-19 書版最大回撤 −64%：0050 12 個月報酬還是正的，濾網沒出場",
         "2018 書版 −37%：0050 12 個月報酬 2018-10-31 才轉負（−5.1%）出場", "2013 書版 +40%", "2020 書版 +52%"]

if __name__ == "__main__":
    main()
