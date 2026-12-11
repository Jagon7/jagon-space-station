#!/usr/bin/env python3
"""
動能波段（持有 3 天）：跳空突破續強 —— 2026-12-12 新策略研究（docs/BACKTEST_SOP.md）
  今天開高 ≥ 3%、收盤守住開盤價（紅 K）、收盤創 60 日新高、成交金額 ≥ 20 日均 2 倍 → 收盤買，第 3 個交易日開盤賣
用法：python scripts/research_sw_gapbo.py [--md]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="sw_gapbo",
    name="跳空突破續強（收盤買、第 3 天開盤賣）",
    kind="swing",
    idea="一檔股票有消息（法說、營收、訂單）時，常常一開盤就跳空開高；如果盤中沒有回補缺口、收紅 K、還突破近 3 個月高點、"
         "成交量放大，代表有大資金真的在買，接下來幾天還會續強。做法：收盤確認後買進，第 3 個交易日開盤賣。",
    economics="誰虧錢給你：反應太慢的投資人（資訊一天反映不完：法人要開會、研究員要寫報告、散戶看到新聞才進場，"
              "買盤會分好幾天進來），以及在突破前賣掉的人。跳空後守住缺口＝當天賣壓被吸收，是需求強的訊號。"
              "為什麼沒被套利掉：跳空股隔天常常開高走低、波動大，抱過夜要承擔消息反轉的風險；成本 0.47% 吃掉大部分短線利潤，"
              "只有跳空夠強的才划算。什麼情況會失效：空頭市場（突破多半失敗）、消息是假的或被證實不如預期。",
    hypothesis="跳空守住＋放量突破代表新資訊進來且買盤強，價格在之後幾天（主要是隔夜）繼續反映",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="今天開盤 ÷ 參考價 −1 ≥ +3%、收盤 ≥ 開盤（紅 K、沒回補）、還原收盤 ≥ 前 60 日最高、成交金額 ≥ 前 20 日均 2 倍、收盤沒漲停；"
          "收盤集合競價買；最多 10 檔（跳空大的優先）",
    exit="買進後第 3 個交易日開盤賣（開盤跌停賣不掉 → 順延）",
    stop="不設停損（測過進場價 −7% 停損，見優化點）",
    sizing="10 個等權格子（每檔＝淨值 ÷ 10），複利",
    execution="13:25 用當時價格判斷（回測用收盤價＝有一點偷看，2025 起用 1 分 K 13:24 價格重判比對），收盤集合競價買；第 3 天 09:00 開盤價賣",
    data=["data/research/yahoo_adj（Yahoo 日線，2011 起，只有現在還掛牌的普通股）", "data/research/px_cache.npz",
          "data/research/intraday_1m（永豐 1 分 K，2025 起每天成交前 120 名；只用來檢查 13:24 判斷）"],
    start="2012-01-02",
    is_end="2019-12-31",
    params={"gap": 0.03, "hi": 60, "H": 3, "N": 10, "stop": 0.0},
    grid={"gap": [0.02, 0.03, 0.04], "hi": [20, 60, 250], "H": [2, 3, 5]},
    cost="stock_swing",
    capital_note="10 個格子、每檔＝淨值 ÷ 10，複利",
    script="scripts/research_sw_gapbo.py",
    live="未上線（研究，2026-12-12）",
    oos_clean=False,
)


def signal(p):
    G, F = N.G, N.feats()
    hi = {20: F["hi20"], 60: F["hi60"], 250: F["hi250"]}[p["hi"]]
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = G["O"] / G["REF"] - 1
        sig = (N.liquid() & (gap >= p["gap"]) & (G["C"] >= G["O"]) & (G["A"] >= hi) & (G["VAL"] >= 2 * F["val20p"]))
    return sig, np.nan_to_num(gap)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    return N.sw_sim(sig, sc, H=params["H"], N=params["N"], cost_mult=cost_mult, stop=params["stop"] or None,
                    start=SPEC.start, seed=seed, entry="close", exit="open")


def live_check() -> str:
    G, F = N.G, N.feats()
    p = SPEC.params
    res = run(p)

    def at(t, j, px, hi, lo):
        return px >= G["O"][t, j] and px * G["K"][t, j] >= F["hi60"][t, j] and px < F["lu"][t, j] - 1e-9
    return N.close_entry_check(res, at)


TEXTS: dict = {
    'conclusion': '小量試行（8 過 1 沒過：持有改 5 天夏普掉 32%）。開高 ≥ 3%、收紅 K 守住缺口、創 60 日新高、成交金額 2 倍的股票，收盤買、第 3 天開盤賣：年化 +26.0%、夏普 1.68、最大回撤 −19.4%、每筆 +0.98%、勝率 50%，每年都賺。2025 起用 13:24 價格重判：66% 仍成立，平均 +1.32%（全部 +1.21%）→ 收盤判斷的偷看影響小。和隔日沖策略有 1/3 的交易重疊（同樣是強勢股），一起做要分開算資金。這次（2026-12-12）一起測了約 35 個當沖想法、25 個短波段想法，只挑出 3＋3 個；挑出來的會偏樂觀（多重測試），以紙上試行結果為準。',
    'app': '① 13:20 掃描（開高 ≥ 3%、現價 ≥ 開盤、創 60 日新高、成交金額已 ≥ 20 日均 2 倍、沒鎖漲停）→ Telegram 推播「今天收盤買」；② 收盤集合競價買；③ 第 2 天晚上推「明天開盤賣」（前一天通知）；④ 第 3 天 09:00 開盤賣。',
    'opt': [
        ('開高 2%／3%／4%', '夏普 1.62／1.68／1.60（穩）'),
        ('突破 20／60／250 日高', '1.70／1.68／1.68（穩）'),
        ('持有 2／3／5 天', '1.79／1.68／1.13（越短越好；5 天沒過門檻）'),
        ('只做大盤在季線上', '夏普 1.50、回撤 −17.3%'),
        ('停損 −7%', '夏普 1.53，沒幫助'),
        ('第 3 天收盤賣（不是開盤）', '0.81 → 要開盤賣'),
        ('隔天開盤買（不是收盤）', '−0.62 → 一定要收盤買'),
        ('不要求量 2 倍', '夏普 2.55、年化 +53%（比較好，但這是看完結果才知道，先不改）'),
        ('最多 5 檔', '1.73、回撤 −32%'),
        ('排除開高 ≥ 7%', '1.45'),
    ],
    'cases': [
        '2018-06-08：3 檔平均 +24.1%（華容 +32.1%、富鼎 +26.3%、聚積 +13.9%）',
        '2026-04-30：5 檔平均 +16.5%（麗臺 +25.8%、惠特 +22.2%、聚鼎 +19.9%）',
        '2020-01-03：6 檔平均 −7.6%（國巨 −17.5%、華新科 −12.0%）；2026-07-08 平均 −9.6%（風青 −21.0%）',
        '2026-12-01：資拓宏宇 +12.3%、敬鵬 +6.6%、事欣科 −5.2%',
    ],
}

if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])), live_check=live_check())
