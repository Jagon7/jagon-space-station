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
         "做法：收盤集合競價買動能最強、還沒持有的股票，持有到第 5 個交易日開盤賣掉（最多一週），每天有空位就補。",
    economics="誰虧錢給你：反應太慢、追高太晚的投資人（動能／反應不足：好消息分好幾天才反映到股價）；"
              "以及每天開盤追價的散戶（隔夜報酬）。為什麼沒被套利掉：動能股波動大、偶爾會崩（動能崩盤），"
              "法人不能集中押；成本高（一週換一次，一年 50 次 × 0.47%），大資金做不划算。"
              "什麼情況會失效：空頭市場（動能股跌最兇）、動能崩盤期（2022 年那種）；"
              "這是用全期資料挑的規則，樣本外不乾淨。",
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
    live="未上線（研究，2026-12-12）",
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
    'conclusion': '小量試行（8 過 1 沒過：持有天數換 3 天夏普掉 34%）。動能輪動同一批股票（近 5 天創一年新高、站上 50 日線，依 20 日漲幅排名），改成收盤買、第 5 天開盤賣：年化 +37.3%、夏普 1.13、最大回撤 −44.5%（2025-04 關稅崩跌）、每筆 +0.81%。⚠ 進出場時點非常敏感：改成隔天開盤買 → 夏普 −0.03；第 5 天收盤賣 → 0.55；2025 起用 13:24 價格判斷，每筆從 +1.24% 降到 +0.72%。和動能輪動（20 天）高度重疊、回撤一樣大，不建議再多開一個；適合「想把動能輪動改成最多抱一週」時參考。這次（2026-12-12）一起測了約 35 個當沖想法、25 個短波段想法，只挑出 3＋3 個；挑出來的會偏樂觀（多重測試），以紙上試行結果為準。',
    'app': '不建議另外上線；如果要用：13:20 掃描動能排名 → Telegram 推播「今天收盤買」、第 4 天晚上推「明天開盤賣」。',
    'opt': [
        ('持有 3／4／5 天', '夏普 0.75／0.77／1.13（不穩定，沒過門檻）'),
        ('最多 5／10／15 檔', '0.96／1.13／0.95'),
        ('排名 20 日／60 日／5 日漲幅', '1.13／0.86／1.27'),
        ('只做大盤在季線上', '夏普 1.03、回撤 −49.8%'),
        ('加權＋櫃買都在季線上（同動能輪動）', '夏普 1.10、回撤 −43.6%'),
        ('停損 −7%', '夏普 0.50，停損傷害很大'),
        ('第 5 天收盤賣', '0.55 → 要開盤賣'),
        ('隔天開盤買', '−0.03 → 一定要收盤買'),
        ('40% 波動控制', '未測（動能輪動測過有效：回撤 −54% → −39%）'),
        ('13:24 價格判斷（1 分 K，2025 起）', '87% 的訊號仍成立，但平均 +0.72%（全部 +1.24%）'),
    ],
    'cases': [
        '2026-02-09：9 檔平均 +19.3%（青雲 +56.5%、聯亞 +15.4%、雍智科技 +12.8%）',
        '2026-04-27：9 檔平均 +18.1%（睿生光電 +40.9%、博磊 +40.8%、大量 +21.4%）',
        '2021-05-10：航運 3 檔平均 −32.4%（台航 −39.5%、四維航 −29.4%、慧洋-KY −28.2%）',
        '2026-07-23：9 檔平均 −21.8%（和成 −24.4%、台塑化 −17.8%）',
    ],
}

if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])), live_check=live_check())
