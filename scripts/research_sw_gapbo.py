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
    live="不上線（漲停判斷修正後不過門檻）",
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
    'conclusion': '不建議（9 項過 5 項）。⚠ 2026-12-12 修正：Yahoo 價格是單精度浮點、又有還原權值，原本漲跌停判斷用 1e-9 容差，很多「其實收漲停（買不到）」被當成可買；改成離理論漲跌停 0.5% 內都算漲跌停後重跑。 修正後：夏普 0.64、每筆 +0.38%、成本加倍虧、持有改 5 天夏普掉 51%、滾動前進 0.33。回答問題：為什麼第 3 天開盤賣？不是因為第 3 天特別：拆解後每多抱一天＝多一個白天（平均為負）＋多一個晚上（平均為正），修正前持有 1／2／3／4／5 天（開盤賣）夏普 2.82／1.79／1.68／1.61／1.13，越短越好；修正後（排除接近漲停）第 2 天 0.50、第 3 天 0.67、第 2 天收盤賣更差 → 參數是看結果挑的，有 overfit 疑慮，而且修正後整體不夠好。第二輪優化（2026-12-12）：突破當天加權漲 ≥ 1% 每筆 +0.80%、加權跌 ≥ 1% −1.16%；季線下 +1.12%（樣本少）。這次（2026-12-12）一共測了約 35 個當沖、25 個短波段想法；挑出來的會偏樂觀（多重測試），以試行結果為準。',
    'app': '不使用。',
    'opt': [
        ('開高 2%／3%／4%', '夏普 0.57／0.64／0.37'),
        ('突破 20／60／250 日高', '0.69／0.64／0.66'),
        ('持有 2／3／5 天（開盤賣）', '0.54／0.64／0.31'),
        ('第 2 天收盤賣、第 3 天收盤賣', '修正前 0.52／0.81，都比開盤賣差'),
        ('隔天開盤賣（H=1）排除接近漲停', '−0.67'),
        ('收在最高 vs 沒收最高（H=1，修正前）', '4.15 vs −0.75 → 一樣是收漲停的貢獻'),
        ('每段拆解（白天／晚上）', '每多一天：白天負、晚上正，抵銷後越抱越差'),
        ('停損 −7%', '修正前 1.53，沒幫助'),
        ('不要求量 2 倍', '未重測（修正前 2.55，是看結果才知道）'),
        ('只做大盤季線上', '未重測'),
        ('大盤季線上／下（第二輪）', '季線下 +1.12%、季線上 +0.25% → 反直覺：弱勢市場裡的突破反而有效（樣本較少）'),
        ('突破當天加權漲跌（第二輪）', '加權漲 ≥ 1% 的那天突破：+0.80%；加權跌 ≥ 1% 那天：−1.16% → 只做大盤同步上漲那天的突破'),
        ('星期（第二輪）', '一 +0.04%、三 −0.06%'),
        ('股價 < 50 元（第二輪）', '+0.63%'),
        ('6～8 月（第二輪）', '0.00%'),
    ],
    'cases': [
        '2018-06-08（修正前最好的一天，3 檔平均 +24.1%）：富鼎、聚積當天收漲停（買不到），只有華容沒漲停',
        '2026-12-01：資拓宏宇 +12.3%、敬鵬 +6.6%、事欣科 −5.2%（修正前案例）',
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])), live_check=live_check())
