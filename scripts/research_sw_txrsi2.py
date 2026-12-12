#!/usr/bin/env python3
"""
台指期短波段：多頭回檔買進（加權在年線上、2 日 RSI < 10 → 收盤買；收盤站上 5 日線賣、最多 5 天）—— 2026-12-12 第二輪新策略
用法：python scripts/research_sw_txrsi2.py [--md]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
import research_txswing_lib as T  # noqa: E402
from bt import Result, Spec  # noqa: E402

SPEC = Spec(
    id="sw_txrsi2",
    name="台指期多頭回檔買進（年線上、2 日 RSI < 10）",
    kind="futures",
    idea="大盤在年線上（多頭）時，短線連跌幾天、2 日 RSI 掉到 10 以下（急跌超賣），收盤買 1 口台指期；"
         "收盤站回 5 日線就賣，最多抱 5 個交易日。",
    economics="誰給你錢：多頭裡短線急跌時被迫或恐慌賣出的人——融資追繳、程式停損、看新聞停損的散戶；"
              "多頭格局裡這種急跌常被逢低買盤接住（短線均值回歸，Connors 的 RSI2 策略在美股指數長期有效）。"
              "為什麼沒被套利掉：要在大家害怕的時候買，心理上難做；偶爾遇到真正的崩盤開頭（年線上的第一跌，"
              "例如 2018-10、2020-02、2024-08）會虧大，報酬分布左尾很肥。什麼情況會失效：趨勢轉空（跌破年線）時"
              "均值回歸失效、越跌越深，所以只在年線上做；市場結構變成順勢為主（程式交易、ETF 動能）時效果會變小。",
    hypothesis="多頭市場中短線超賣（2 日 RSI < 10）是暫時的賣壓，之後幾天反彈",
    universe="台指期近月 1 口（用加權指數收盤近似）",
    entry="收盤時加權 2 日 RSI（Wilder 平滑）< 10，而且收盤 > 200 日均線 → 收盤買 1 口大台（持倉中不加碼）",
    exit="收盤站上 5 日均線就收盤賣；最多持有 5 個交易日（第 5 天收盤賣）",
    stop="不設停損（測過指數 −3%／−5% 停損）",
    sizing="大台 1 口；資金＝期交所原始保證金（依當時指數換算），不複利；實際要準備（最大回撤＋1）倍保證金",
    execution="加權指數收盤價近似台指期成交：13:25 用盤中價估 RSI，13:30～13:44 下台指期（回測用收盤，有一點偷看）；每口來回 3 點",
    data=["data/research/yahoo/_TWII.json（加權指數日線，2005 起）"],
    start="2005-01-03",
    is_end="2016-12-31",
    params={"rsi": 10, "maxh": 5},
    grid={"rsi": [5, 10, 15], "maxh": [3, 5, 8]},
    cost="TX",
    capital_note="1 口原始保證金（現在約 70 萬）；一年約 8～10 次、每次平均 2～3 天",
    script="scripts/research_sw_txrsi2.py",
    live="未上線（研究）",
    oos_clean=False,
)


def rsi(x: np.ndarray, n: int = 2) -> np.ndarray:
    d = np.diff(x, prepend=x[0])
    up, dn = np.clip(d, 0, None), np.clip(-d, 0, None)
    au, ad = np.zeros_like(x), np.zeros_like(x)
    a = 1 / n
    for i in range(1, len(x)):
        au[i] = au[i - 1] + a * (up[i] - au[i - 1])
        ad[i] = ad[i - 1] + a * (dn[i] - ad[i - 1])
    with np.errstate(divide="ignore", invalid="ignore"):
        return 100 - 100 / (1 + au / ad)


def ma(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    cs = np.cumsum(np.insert(x, 0, 0.0))
    out[n - 1:] = (cs[n:] - cs[:-n]) / n
    return out


R2, MA5, MA200 = rsi(T.C, 2), ma(T.C, 5), ma(T.C, 200)


def pairs(p: dict) -> list[tuple[int, int]]:
    out, i = [], 200
    while i < len(T.DAYS) - 1:
        if R2[i] < p["rsi"] and T.C[i] > MA200[i]:
            j = i + 1
            while j < len(T.DAYS) - 1 and j - i < p["maxh"] and not T.C[j] > MA5[j]:
                j += 1
            out.append((i, j))
            i = j + 1
            continue
        i += 1
    return out


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    return T.sim(pairs(params), SPEC.start, cost_mult=cost_mult, seed=seed)


TEXTS: dict = {
    "conclusion": "不建議（9 項門檻過 5 項）。多頭（年線上）急跌、2 日 RSI < 10 收盤買台指期，勝率 70%、每次平均指數 +0.33%，"
                  "但賺小賠大（平均賺 +13.8%、賠 −20.2% 保證金），全期夏普只有 0.38；樣本內 2005～2016 夏普 0.15，2017 起 0.59（2023 起 0.85）；"
                  "RSI 門檻改 15 夏普掉 54%、滾動前進 0.26、贏隨機對照不到 1 個標準差（+28.4% vs +15.3% ± 14.7）→ 主要是吃大盤上漲。"
                  "優化：前一晚美股 VIX ≥ 20（真的恐慌）時每次 +0.83%、VIX < 20 只有 +0.16%，但只有 46 次，不夠下結論。和「連 3 黑＋年線上」差不多（+0.36%），RSI2 沒有特別。",
    "app": "不上線。若要小量試：每天 13:20 用盤中價估 2 日 RSI，加權在年線上且 RSI < 10（建議再加前一晚 VIX ≥ 20）→ Telegram 推「多頭回檔」，"
           "13:30～13:44 買小台 1 口；每天收盤檢查，收盤站上 5 日線或滿 5 天就賣（前一天收盤後預告可能出場）。資金放 2.5 倍保證金以上（回撤 −138%）。",
    "opt": [
        ("年線濾網（已測）", "不加年線：每次（指數）+0.22%（276 次）；加了 +0.33%（178 次）→ 保留"),
        ("出場方式（已測）", "固定抱 3 天 +0.17%；收盤站上 5 日線就賣 +0.33% → 5 日線出場比較好"),
        ("停損（已測）", "收盤跌破進場價 −3% 停損：每次 +0.23%（比不停損 +0.33% 差）→ 不設停損（均值回歸停損會停在最低點）"),
        ("RSI 門檻（已測，參數表）", "RSI < 5／10／15：夏普 0.37／0.38／0.18（15 掉 54%，門檻沒過）"),
        ("最長持有（已測，參數表）", "3／5／8 天：夏普 0.20／0.38／0.37"),
        ("美股 VIX（已測）", "前一晚 VIX ≥ 20 每次 +0.83%（46 次；≤2016 +0.29%、2017 起 +1.29%）；VIX < 20 +0.16%（132 次）→ 真恐慌時買比較好，樣本少"),
        ("和簡單規則比（已測）", "連 3 黑＋年線上、抱 5 天：每次 +0.36%（502 次、勝率 54%）≈ RSI2 → RSI2 沒有比「連跌 3 天」特別"),
        ("隨機對照（已測）", "同樣持有天數、隨機進場：年化 +15.3% ± 14.7；策略 +28.4%，差距 < 1 個標準差 → 主要是吃大盤上漲"),
        ("近年表現（已測）", "2023 起夏普 0.85（42 次），2024～2026 每年都賺（+63%／+88%／+231% 保證金）；2005～2016 只有 0.15 → 近年好可能是大多頭"),
        ("用 13:25 盤中價估 RSI", "未測（回測用收盤價算 RSI 又用收盤價買，有一點偷看）"),
        ("加外資期貨淨空單、融資維持率等因子", "未測"),
    ],
    "cases": [
        "最好：2024-08-05（日圓套利平倉，加權單日 −8.4%）收盤 19,831 買 → 08-07 收盤 21,295 賣，淨 +1,461 點（+7.4%，佔保證金 +77%）；2009-04-27 → 04-30 淨 +284 點（+5.0%）",
        "最差：2009-06-08 → 06-15 淨 −406 點（−6.1%，抱滿 5 天沒站回 5 日線）；2010-01-21 → 01-28 淨 −436 點（−5.3%）",
        "最近：2026-08-19 → 08-21 +502 點；2026-09-11 → 09-17 +100 點；2026-10-13 → 10-20 −2,051 點（−4.2%）；2026-11-03 → 11-10 −599 點",
        "現在（2026-12-11）：2 日 RSI 6.2（超賣），但加權 36,814 在年線 42,081 下 → 年線濾網擋掉，不進場",
    ],
}


if __name__ == "__main__":
    N.main_for(SPEC, run, TEXTS, T.data_check, T.TXB)
