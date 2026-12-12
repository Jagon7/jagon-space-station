#!/usr/bin/env python3
"""
動能波段（持有一週）：創新高動能股週持有 —— 2026-12-12 新策略研究（docs/BACKTEST_SOP.md）
  近 5 天創一年新高、在 50 日線上的股票，依近 20 日漲幅排名 → 收盤集合競價買前幾名，第 5 個交易日開盤賣（約一週）
  和動能輪動（momo_rotation，持有到 20 天、週二換股）同一批股票，差在：最多抱一週、收盤買、開盤賣（吃隔夜報酬）
用法：python scripts/research_sw_momo5.py [--md]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="sw_momo5",
    name="創新高動能股週持有（收盤買、第 5 天開盤賣）",
    kind="swing",
    idea="創一年新高、20 天漲最多的股票，短期還會再強一陣子；但台股的漲幅大多發生在晚上（隔天開盤跳空），白天反而常常回吐。"
         "做法：收盤集合競價買動能最強、還沒持有的股票，持有到第 5 個交易日開盤賣掉（最多一週），每天有空位就補。"
         "（2026-12-12 拆解：持有期報酬 ≈ 全市場隔夜溢酬＋一點點動能，詳見經濟意涵）",
    economics="2026-12-12 重寫。賺的是什麼：拆成白天和晚上，所有沒漲停的股票隔夜平均 +0.29%、白天 −0.27%；"
              "動能資格的股票隔夜 +0.33%、白天 −0.31% → 這個策略賺的主要是台股整體的「隔夜溢酬」，動能只多一點點（每晚約 0.04%）。"
              "誰虧錢給你：隔夜溢酬來自開盤時的追價買盤（看到新聞、排行榜才買的投資人集中在開盤），以及承擔一晚消息風險的補償。"
              "為什麼沒被套利掉：不是「動能股會崩」（崩盤風險我也要扛），也不是「法人不能集中押」（基金、外資都能買很多）；"
              "真正的限制是成本——要吃隔夜就要高頻換手，台股一次來回 0.47%（證交稅 0.3% 佔大部分），比幾個晚上的溢酬扣掉白天回吐還多；"
              "法人買動能股是長抱，拿到的是動能本身，不是隔夜溢酬。什麼情況會失效：成本大於溢酬（現在就是）、動能崩盤（2022）。"
              "修正漲停判斷前看到的超額報酬，一部分是「收漲停買不到」的假訊號。結論：動能要用低換手的方式拿（momo_rotation）。",
    hypothesis="創新高動能股的短期續強主要發生在隔夜，收盤買、開盤賣可以吃到動能又避開盤中回吐",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；資格：近 5 天內收盤創 250 日新高、收盤在 50 日線上",
    entry="每天收盤：資格內依近 20 日還原漲幅排名，有空位就買排名最高、還沒持有的；收盤集合競價買（收盤漲停排不到 → 換下一檔）",
    exit="買進後第 5 個交易日開盤賣（開盤跌停賣不掉 → 順延）",
    stop="不設停損（測過進場價 −7% 停損，見優化點）",
    sizing="10 個等權格子（每檔＝淨值 ÷ 10），複利",
    execution="13:25 用當時價格判斷（回測用收盤價＝有一點偷看，2025 起用 1 分 K 13:24 價格重判比對），收盤集合競價買；第 5 天 09:00 開盤價賣",
    data=["data/research/yahoo_adj（Yahoo 日線，2011 起，只有現在還掛牌的普通股）", "data/research/px_cache.npz",
          "data/research/intraday_1m（永豐 1 分 K，2025 起每天成交前 120 名；只用來檢查 13:24 判斷）"],
    start="2012-01-02",
    is_end="2019-12-31",
    params={"H": 5, "N": 10, "score": "r20", "stop": 0.0},
    grid={"H": [3, 4, 5], "N": [5, 10, 15], "score": ["r20", "r60", "r5"]},
    cost="stock_swing",
    capital_note="10 個格子、每檔＝淨值 ÷ 10，複利",
    script="scripts/research_sw_momo5.py",
    live="不上線（漲停判斷修正後不過門檻；動能用 momo_rotation）",
    oos_clean=False,
)


def elig():
    G, F = N.G, N.feats()
    if "momo_elig" not in G:
        with np.errstate(invalid="ignore"):
            nh = G["A"] > F["hi250"]
            nh5 = nh.copy()
            for k in range(1, 5):
                nh5 |= np.roll(nh, k, axis=0)
            G["momo_elig"] = (F["val20"] >= 5e7) & (G["C"] >= 10) & ~G["BAD"] & nh5 & (G["A"] > F["ma50"])
    return G["momo_elig"]


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    F = N.feats()
    return N.sw_sim(elig(), np.nan_to_num(F[params["score"]], nan=-9), H=params["H"], N=params["N"], cost_mult=cost_mult,
                    stop=params["stop"] or None, start=SPEC.start, seed=seed, entry="close", exit="open")


def live_check() -> str:
    G, F = N.G, N.feats()
    res = run(SPEC.params)

    def at(t, j, px, hi, lo):
        k = G["K"][t, j]
        nh_before = any(G["A"][t - k2, j] > F["hi250"][t - k2, j] for k2 in range(1, 5))
        return px < F["lu"][t, j] - 1e-9 and (px * k > F["hi250"][t, j] or nh_before) and px * k > F["ma50"][t, j]
    return N.close_entry_check(res, at)


TEXTS: dict = {
    'conclusion': '不建議，動能還是用「動能輪動」（20 天持有、換手低、不受這個錯誤影響）。⚠ 2026-12-12 修正：Yahoo 價格是單精度浮點、又有還原權值，原本漲跌停判斷用 1e-9 容差，很多「其實收漲停（買不到）」被當成可買；改成離理論漲跌停 0.5% 內都算漲跌停後重跑。 修正後：夏普 0.61、樣本外 0.38、滾動前進 0.03、持有 3 天掉 77%、最大回撤 −58.5%、成本加倍虧。重新想本質：這個策略賺的主要不是動能，是台股的「隔夜溢酬」——所有沒漲停的股票隔夜平均 +0.29%、白天 −0.27%；動能股隔夜 +0.33%、白天 −0.31%，只比大盤多一點點（每天約 0.04%）。收盤買、開盤賣只吃到晚上，一週換一次要付 0.47% 的來回成本（證交稅 0.3% 佔大部分），5 個晚上的溢酬扣掉白天回吐後不夠付。上次寫「動能股會崩、法人不能集中押」是錯的理由：崩盤風險我也要扛、基金外資也能買很多；真正讓它沒被套利掉的是證交稅與換手成本。修正前看起來的超額報酬，一部分是「收漲停買不到」的訊號。這次（2026-12-12）一共測了約 35 個當沖、25 個短波段想法；挑出來的會偏樂觀（多重測試），以試行結果為準。',
    'app': '不使用；動能用 momo_rotation（已加 40% 波動控制）。',
    'opt': [
        ('持有 3／4／5 天', '夏普 0.14／0.48／0.61'),
        ('最多 5／10／15 檔', '0.38／0.61／0.54'),
        ('排名 20 日／60 日／5 日漲幅', '0.61／0.50／0.84'),
        ('進出場時點（修正前）', '收盤買開盤賣 +37%／年；開盤買收盤賣 −7.6%（夏普 −0.03）'),
        ('40% 波動控制（修正前）', '幾乎沒變'),
        ('大盤季線濾網、H=10／H=20（修正前）', '0.92～1.08'),
        ('收在最高 vs 沒收最高（修正前，H=5）', '1.52 vs 0.56（收漲停的貢獻）'),
        ('隔夜／白天拆解（修正後）', '動能股隔夜 +0.33%、白天 −0.31%；全市場 +0.29%／−0.27%'),
        ('停損 −7%', '修正前 0.50，停損傷害大'),
        ('降低換手（抱更久、只在排名掉出才換）', '＝動能輪動，已上線'),
    ],
    'cases': [
        '2022 年：−51.1%；2025 年 −19.6%、2026 年 −18.4%（修正後逐年）',
        '2023 年 +64.3%、2017 年 +67.9%（修正後，多頭動能年）',
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])), live_check=live_check())
