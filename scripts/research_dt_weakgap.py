#!/usr/bin/env python3
"""
當沖（放空）：弱勢股開高放空（解套賣壓）—— 2026-12-12 新策略研究（docs/BACKTEST_SOP.md）
  前一天收盤在季線下的股票，今天開高 ≥ 5%（沒到漲停）→ 開盤空、收盤補；停損昨收 +7.5%（使用者規定）
用法：python scripts/research_dt_weakgap.py [--md]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="dt_weakgap",
    name="弱勢股開高放空（解套賣壓，當沖放空）",
    kind="daytrade",
    idea="跌在季線下面的弱勢股，某天突然開高 5% 以上（利多消息、跟著族群拉），上面有很多之前買在高點、一直套著的人，"
         "看到開高就想賣出解套，盤中常常開高走低。做法：開盤空、收盤補，停損昨收 +7.5%。",
    economics="誰虧錢給你：開盤追價買進的人（看到消息、看到開高就追）。賣壓來源是套牢者的「處分效果」"
              "（虧損時抱著、回到成本附近急著賣）和開高時券商、主力出貨。為什麼沒被套利掉：放空要有券源或當沖資格、"
              "停損很近（昨收 +7.5%，開高 5% 只剩 2.5% 空間）、勝率只有 3 成多，大部分人受不了連續停損；"
              "什麼情況會失效：真的轉機（重大利多、被併購）會一路漲停；多頭全面噴出（全市場開高）時效果比較差。",
    hypothesis="季線下的弱勢股開高時，套牢者的解套賣壓和追價買盤的錯配讓股價開高走低",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、前一天收盤 ≥ 10 元、前一天收盤在季線（60 日均線）下",
    entry="今天開盤價 ÷ 參考價 −1 ≥ +5%、沒開漲停（開盤價 < 漲停價）；一天最多 5 檔（開最高的優先）",
    exit="當天收盤補（收盤漲停補不回 → 隔天開盤補）",
    stop="昨收 +7.5%（使用者規定的當沖停損；盤中碰到就以停損價出場，跳空不會發生因為開盤 < 停損才進場）",
    sizing="每筆 1 單位（例：10 萬），一天最多 5 檔；本金＝每天筆數 p90 × 1 單位，不複利",
    execution="09:00 開盤價放空（用試撮／開盤價判斷開高幅度；需有當沖資格、不是平盤下不得空的限制——開高時都在平盤上）；收盤價回補",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，2011 起，只有現在還掛牌的普通股）", "data/research/px_cache.npz"],
    start="2014-01-06",
    is_end="2020-12-31",
    params={"gap": 0.05, "trend": "ma60", "stop": 0.075},
    grid={"gap": [0.04, 0.05, 0.06], "trend": ["ma20", "ma60", "ma120"], "stop": [0.075, 0.085]},
    cost="stock_daytrade",
    capital_note="每筆 1 單位（建議 5～10 萬），一天最多 5 檔；一年約 100 筆",
    script="scripts/research_dt_weakgap.py",
    live="未上線（研究，2026-12-12）",
    oos_clean=False,
)


def signal(p: dict):
    G, F = N.G, N.feats()
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = G["O"] / G["REF"] - 1
        weak = N.prev(G["A"] < F[p["trend"]])
        sig = N.liquid(True) & weak & (gap >= p["gap"]) & (G["O"] < F["lu"] - 1e-9) & (G["O"] < G["REF"] * (1 + p["stop"]))
    return sig, np.nan_to_num(gap)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    return N.dt_sim(sig, sc, "short", cost_mult=cost_mult, stop=("prev", params["stop"]), top=5, start=SPEC.start, seed=seed)


TEXTS: dict = {
    'conclusion': '可用（9 項門檻全過），但很薄。季線下的弱勢股開高 ≥ 5% 就開盤放空、收盤回補，停損昨收 +7.5%：每筆平均 +0.29%（中位 −0.69%）、勝率只有 32%（常被停損、少數大賺）、夏普 0.92、最大回撤 −10.9%；一年約 115 筆。成本加倍只剩 +1.7%／年 → 很怕滑價。建議：小量試行，嚴守停損；虧損年份 2016 −7.2%、2019 −2.7%、2025 −0.3%。和現有的空單策略（85g、高當沖比）是不同的股票（強勢股 vs 弱勢股）。這次（2026-12-12）一起測了約 35 個當沖想法、25 個短波段想法，只挑出 3＋3 個；挑出來的會偏樂觀（多重測試），以紙上試行結果為準。',
    'app': '① 每天收盤後推「明天弱勢股名單」（季線下、20 日均成交 ≥ 5000 萬）＝前一天通知；② 09:00 開盤：名單裡開高 ≥ 5% 且沒漲停 → Telegram 推播放空，同時掛停損昨收 +7.5%；③ 收盤回補。',
    'opt': [
        ('開高門檻 4%／5%／6%', '夏普 0.68／0.92／1.26（越嚴越好，但筆數少；6% 在 2015 前碰不到）'),
        ('弱勢定義 月線／季線／半年線下', '0.73／0.92／0.84'),
        ('停損 昨收 +7.5%／+8.5%', '0.92／0.99（使用者規定 +7.5%，不改）'),
        ('停損改進場價 +3%', '0.35，停損太近反而差'),
        ('全市場開高日（≥ 30% 股票開高 2%）不做', '0.57，全市場開高的日子反而賺，不要排除'),
        ('只做 20 日跌 ≥ 10%', '0.79、回撤 −5.3%（更穩但更少）'),
        ('只做大盤在季線下', '0.83'),
        ('只做大型股', '0.37，小型股效果比較好'),
        ('一天最多 10 檔', '0.80'),
        ('券源、平盤下不得空的限制', '未測（開高時都在平盤上，影響應該小）'),
    ],
    'cases': [
        '2026-07-29：嘉基 +15.0%、萊德光電-KY +14.6%（開高後殺到跌停附近）',
        '2020-03-18：5 檔平均 +5.8%（神盾 +8.9%、致茂 +6.7%）',
        '2018-11-02：5 檔平均 −1.9%（多半是停損）',
        '2026-12-02：律勝 +9.6%、訊芯-KY +7.2%；2026-12-03 平均 −0.4%',
    ],
}

if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])))
