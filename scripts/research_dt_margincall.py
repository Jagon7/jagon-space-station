#!/usr/bin/env python3
"""
當沖（做多）：連跌後開低搶反彈（融資斷頭賣壓）—— 2026-12-12 新策略研究（docs/BACKTEST_SOP.md）
  近 3 天跌 ≥ 12% 的股票，今天又開低 ≥ 4%（沒開跌停）→ 開盤買、收盤賣；大盤恐慌開盤日不做（歸 research_dt_panic.py）
用法：python scripts/research_dt_margincall.py [--md]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="dt_margincall",
    name="連跌後開低搶反彈（融資斷頭賣壓，當沖做多）",
    kind="daytrade",
    idea="一檔股票連續幾天大跌（3 天跌 12% 以上）之後，第 3、4 天又開低，常常是融資戶被追繳、券商開盤斷頭賣出，"
         "賣完之後價格就撐住、往回彈。做法：開盤確認又開低 4% 以上就買，收盤賣。",
    economics="誰虧錢給你：被追繳的融資戶。台股融資維持率低於 130% 收到追繳通知，2 個營業日內補不足，券商就在開盤賣出（斷頭），"
              "這種賣單不看價格、集中在開盤，價格被壓過頭。為什麼沒被套利掉：連跌的股票通常有壞消息，接刀子的風險大、"
              "很多法人規定不能買；每檔量小。什麼情況會失效：公司真的出大事（下市、掏空）會繼續跌；"
              "融資餘額低的股票沒有斷頭賣壓（這版沒有用個股融資資料篩，因為沒有歷史資料）。",
    hypothesis="連跌後的開盤斷頭賣壓（不看價格的被迫賣出）讓價格超跌，盤中反彈",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、前一天收盤 ≥ 10 元",
    entry="到昨天為止近 3 個交易日還原跌幅 ≥ 12%，今天開盤又開低 ≥ 4% 且沒開跌停；大盤恐慌開盤日（股池 ≥ 30% 開低 ≥ 2%）不做；"
          "一天最多 5 檔（3 日跌最多的優先）",
    exit="當天收盤賣（收盤跌停賣不掉 → 隔天開盤賣）",
    stop="不設停損（測過開盤價 −5% 停損，見優化點）",
    sizing="每筆 1 單位（例：10 萬），一天最多 5 檔；本金＝每天筆數 p90 × 1 單位，不複利",
    execution="09:00 開盤價買進（用試撮／開盤價判斷開低幅度）；收盤價賣出",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，2011 起，只有現在還掛牌的普通股）", "data/research/px_cache.npz"],
    start="2014-01-06",
    is_end="2020-12-31",
    params={"drop": 0.12, "gap": 0.04, "panic": 0.3, "stop": 0.0},
    grid={"drop": [0.10, 0.12, 0.15], "gap": [0.03, 0.04, 0.05], "stop": [0.0, 0.05]},
    cost="stock_daytrade",
    capital_note="每筆 1 單位（建議 5～10 萬），一天最多 5 檔；一年約 30 筆",
    script="scripts/research_dt_margincall.py",
    live="未上線（研究，2026-12-12）",
    oos_clean=False,
)


def signal(p: dict):
    G = N.G
    A = G["A"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r3 = np.full_like(A, np.nan)
        r3[3:] = A[3:] / A[:-3] - 1
        gap = G["O"] / G["REF"] - 1
        no_panic = (N.gap_down_share(0.02) < p["panic"])[:, None]
        sig = N.liquid(True) & N.prev(r3 <= -p["drop"]) & (gap <= -p["gap"]) & (gap > -(G["LIM"] - 0.005)) & no_panic
    return sig, -np.nan_to_num(N.prev(r3))


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    return N.dt_sim(sig, sc, "long", cost_mult=cost_mult, stop=("open", params["stop"]) if params["stop"] else None,
                    top=5, start=SPEC.start, seed=seed)


TEXTS: dict = {
    'conclusion': '可用（9 項門檻全過）。近 3 天跌 ≥ 12% 的股票再開低 ≥ 4%，開盤買、收盤賣（恐慌開盤日除外）：每筆平均 +1.55%（中位 +0.75%）、勝率 56%、夏普 0.96、最大回撤 −18.8%；一年約 34 筆。2023 年後變弱（2023+ 夏普 0.70；虧損年份 2017 −6.8%、2025 −0.4%），樣本外 0.87；單筆風險大（接刀子，最差一天 5 檔平均 −11.9%）。建議：小量試行，每筆金額小、一天最多 5 檔。這次（2026-12-12）一起測了約 35 個當沖想法、25 個短波段想法，只挑出 3＋3 個；挑出來的會偏樂觀（多重測試），以紙上試行結果為準。',
    'app': '① 每天收盤後推「明天觀察名單」：近 3 天跌 ≥ 12%、20 日均成交 ≥ 5000 萬的股票（前一天通知）；② 09:00 開盤：名單裡開低 ≥ 4%、沒跌停、而且不是全市場恐慌開盤 → Telegram 推播買進；③ 收盤賣出。',
    'opt': [
        ('3 日跌幅 10%／12%／15%', '夏普 0.98／0.96／0.83'),
        ('今天開低 3%／4%／5%', '0.94／0.96／0.99（穩）'),
        ('停損 開盤價 −5%', '0.94，沒幫助'),
        ('恐慌日也做（不排除）', '夏普 1.27（但和 dt_panic 重疊，分開做比較清楚）'),
        ('只做大盤在季線上', '夏普 0.90、筆數剩一半'),
        ('只做大型股（20 日均成交 ≥ 3 億）', '0.57，小一點的股票反彈比較大'),
        ('昨天收跌停的不做', '0.74，跌停隔天反而彈最多，不要排除'),
        ('昨天也下跌才做', '0.93，差不多'),
        ('一天最多 10 檔', '0.80、回撤 −34.5%，不建議放大'),
        ('用個股融資餘額／融資維持率篩', '未測（沒有個股融資歷史資料）'),
    ],
    'cases': [
        '2024-08-07（8/5 股災後）：5 檔平均 +11.4%（金麗科 +16.9%、宏碩系統 +15.1%、富宇 +11.4%）',
        '2014-08-19：5 檔平均 +10.1%（合一 +13.0%、智擎 +11.9%）',
        '2026-11-05：5 檔平均 −11.9%（禾伸堂 −15.3%、華邦電 −14.1%、穩懋 −13.6%）＝連跌還沒停',
        '2026-11-09 健策 +12.2%；2026-11-16 AMAX-KY −13.7%',
    ],
}

if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])))
