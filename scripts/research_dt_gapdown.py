#!/usr/bin/env python3
"""
當沖（做多）：強勢股開低急殺搶反彈 —— 2026-12-12 新策略研究（docs/BACKTEST_SOP.md）
  前一天收盤在季線上的股票，今天開盤跳空 ≤ −5%（沒到跌停）→ 開盤買、收盤賣
  大盤恐慌開盤（股池 ≥ 30% 的股票開低 ≥ 2%）的日子不做（那種日子歸 research_dt_panic.py）
用法：python scripts/research_dt_gapdown.py [--md]（--md：用存好的結果重新產生報告）
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="dt_gapdown",
    name="強勢股開低急殺搶反彈（當沖做多）",
    kind="daytrade",
    idea="趨勢向上（季線上）的股票，某天開盤突然跳空開低 5% 以上，常常是隔夜消息或開盤賣單一次砸下來；"
         "盤中賣壓消化後價格會往回彈。做法：開盤用試撮價確認開低 ≥ 5%，開盤買進，收盤賣出，不留倉。",
    economics="誰虧錢給你：開盤前掛市價或低價急著賣的人（融資追繳、停損單、看到壞消息的散戶），開盤集合競價一次成交，價格被壓過頭。"
              "為什麼沒被套利掉：開低 5% 以上的股票通常有壞消息，大資金不敢在開盤接，風險（續跌到跌停）由願意承擔的人賺溢酬；"
              "單檔可做的量也不大（流動性有限）。什麼情況會失效：真的有重大利空（財報暴雷、掏空）會一路殺到跌停；"
              "全市場恐慌（例如美股崩盤隔天）是另一種現象，另外研究；漲跌幅從 7% 改 10% 之後幅度不同。",
    hypothesis="開盤集合競價的急賣單會把強勢股壓過頭，盤中由承接者收回（短期流動性溢酬）",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、前一天收盤 ≥ 10 元、前一天收盤在季線（60 日均線）上",
    entry="今天開盤價 ÷ 參考價 −1 ≤ −5%，而且沒開在跌停；大盤恐慌開盤（股池 ≥ 30% 開低 ≥ 2%）的日子不做；一天最多 5 檔（開最低的優先）",
    exit="當天收盤賣（收盤跌停賣不掉 → 隔天開盤賣）",
    stop="不設停損（測過開盤價 −4% 停損，見參數鄰近）",
    sizing="每筆 1 單位（例：20 萬），一天最多 5 檔；本金＝每天筆數的 90 百分位 × 1 單位，不複利",
    execution="09:00 開盤：用試撮／開盤價判斷跳空幅度，開盤價買進（假設能用開盤價成交）；收盤價賣出；開盤漲停買不到（本策略不會發生）",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，2011 起，只有現在還掛牌的普通股）", "data/research/px_cache.npz（scripts/research_px.py）"],
    start="2014-01-06",
    is_end="2020-12-31",
    params={"gap": 0.05, "trend": "ma60", "panic": 0.3, "stop": 0.0},
    grid={"gap": [0.04, 0.05, 0.06], "trend": ["ma20", "ma60", "ma120"], "stop": [0.0, 0.04]},
    cost="stock_daytrade",
    capital_note="每筆 1 單位（建議 10～20 萬），一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    script="scripts/research_dt_gapdown.py",
    live="未上線（研究，2026-12-12）",
    oos_clean=False,
    notes=["2014-01-06 起（現股當沖開放）；2017-04-28 前當沖稅是 0.3%，回測一律用現在的 0.15%（成本加倍測試涵蓋）"],
)


def signal(p: dict) -> tuple[np.ndarray, np.ndarray]:
    G, F = N.G, N.feats()
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = G["O"] / G["REF"] - 1
        trend = N.prev(G["A"] > F[p["trend"]])
        no_panic = (N.gap_down_share(0.02) < p["panic"])[:, None]
        sig = N.liquid(True) & trend & (gap <= -p["gap"]) & (gap > -(G["LIM"] - 0.005)) & no_panic
    return sig, -np.nan_to_num(gap)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    return N.dt_sim(sig, sc, "long", cost_mult=cost_mult, stop=("open", params["stop"]) if params["stop"] else None,
                    top=5, start=SPEC.start, seed=seed)


TEXTS: dict = {
    'conclusion': '不建議。個股開低 ≥ 5% 搶反彈，扣掉全市場恐慌開盤的日子之後夏普只剩 0.06、成本加倍就虧；初步篩選看到的夏普 0.88 幾乎全部來自恐慌開盤日 → 這個現象改由「恐慌開盤搶反彈」（docs/research/dt_panic.md）做。留這份報告當紀錄：個股自己開低（不是全市場恐慌）不值得接。這次（2026-12-12）一起測了約 35 個當沖想法、25 個短波段想法，只挑出 3＋3 個；挑出來的會偏樂觀（多重測試），以紙上試行結果為準。',
    'app': '不使用。',
    'opt': [
        ('開低門檻 4%／5%／6%', '夏普 −0.44／0.06／0.52，越嚴越好但都不到門檻'),
        ('趨勢濾網 月線／季線／半年線', '−0.11／0.06／0.10，都不行'),
        ('停損 開盤價 −4%', '0.07，沒差'),
        ('包含恐慌開盤日（初步篩選版）', '夏普 0.88 → 證明報酬來自恐慌日，另做 dt_panic'),
        ('不分趨勢、排除恐慌日', '夏普 0.52'),
        ('改成連跌後開低', '夏普 0.96 → 另做 dt_margincall'),
        ('大型股限定', '未測'),
        ('盤中 1 分 K 等開盤 5 分鐘再進', '未測'),
        ('搭配個股消息（重訊）過濾', '未測（沒有歷史重訊資料）'),
        ('隔夜持有（隔天開盤賣）', '未測'),
    ],
    'cases': [
        '2015-08-24 等恐慌日的開低股反彈，已歸到 dt_panic',
    ],
}

if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])))
