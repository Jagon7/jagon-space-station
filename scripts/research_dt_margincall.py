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
    live="不上線（開盤後才進來不及；改用 dt_margincall_pre）",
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
    'conclusion': '不上線（改用 dt_margincall_pre）。近 3 天跌 ≥ 12% 再開低 ≥ 4%，開盤價買、收盤賣：每筆 +1.37%、勝率 56%、夏普 0.83（9 項全過，樣本外 0.76）。但這版是「開盤後看到開低才進」：1 分 K（2020-03 起 59 筆）開盤價進 −0.23%、09:01 −0.39%、09:03 −1.23%、09:10 −2.16% → 晚 1 分鐘就沒利潤，回測的開盤價拿不到。可執行的是前一晚給名單、開盤前掛「參考價 −4%」限價單的 dt_margincall_pre（夏普 0.98、9 項全過）。連跌定義：測了 2～5 天 × 跌 8～20% × 開低 3～5%，2014～2020 和 2021 起兩段幾乎每一格都賺（夏普 0.4～1.4）；選的 3 天／12%／4% 是看完結果才選的（樣本內 1.10、樣本外 0.87），但附近都賺 → 是現象、不是調參。這次（2026-12-12）一共測了約 35 個當沖、25 個短波段想法；挑出來的會偏樂觀（多重測試），以試行結果為準。',
    'app': '不使用；改看 docs/research/dt_margincall_pre.md。',
    'opt': [
        ('連跌天數 2／3／4／5 天 × 跌幅 8～20%（兩段期間）', '幾乎每一格都 > 0（夏普 0.4～1.4）；「連續 N 天收黑」定義比較差（0.3～0.9）'),
        ('3 日跌幅 10%／12%／15%', '夏普 0.81／0.83／0.70'),
        ('今天開低 3%／4%／5%', '0.81／0.83／0.92'),
        ('停損 開盤價 −5%', '0.88（日線近似）'),
        ('進場時間（1 分 K，59 筆）', '開盤價 −0.23%／09:01 −0.39%／09:03 −1.23%／09:10 −2.16% → 開盤後才進不行'),
        ('個股融資 3 日減幅 ≥ 15%（融資斷頭已發生，2022-03 起）', '每筆 +3.88%（28 筆、勝率 68%），沒減的 ≈ 0%；加這個條件夏普 1.29（34 筆）vs 0.65'),
        ('大盤融資 20 日減 ≥ 10%', '每天 +3.21%，但 U 型（中間差、兩端好），不採用'),
        ('恐慌日也做', '和 dt_panic 重疊，分開做'),
        ('前一晚名單＋開盤前限價單（dt_margincall_pre）', '夏普 0.98、9 項全過 → 採用這版'),
        ('散戶持股比例、投信停損、風險指標', '未測（資料太短）'),
        ('第二輪優化（連 2 跌停、量縮、抱隔夜等）', '見 docs/research/dt_margincall_pre.md（前一晚名單版，實際用那一版）'),
    ],
    'cases': [
        '2021-07-19 東森 +20.2%；2021-06-08 高端疫苗 +19.5%',
        '2020-07-17 合一 −15.7%；2018-10-09 信驊 −15.5%（連跌還沒停）',
        '2026-11-09 健策 +12.2%；2026-11-16 AMAX-KY −13.7%',
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])))
