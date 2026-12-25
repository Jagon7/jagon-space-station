#!/usr/bin/env python3
"""
當沖（放空）：除息日開盤放空（個股期貨）—— 2026-12-12 第三輪新策略（docs/BACKTEST_SOP.md）
  殖利率 ≥ 3%、有個股期貨的股票在除息日（參考價已扣掉股利）開盤放空、收盤回補，停損昨收 +7.5%
  ⚠ 這個想法是看到「除息日開盤買、收盤賣」每筆 −0.85% 之後才反過來測的（資料啟發，不是事先想好的），樣本外不乾淨
  ⚠ 現股做不了：除息前後停券期間「暫停先賣後買」，2026/6 起 207 筆有 205 筆在名單上 → 只做有個股期的（sf=1，用現在的個股期名單）
用法：python scripts/research_dt_exday.py [--md]
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="dt_exday",
    name="除息日開盤放空（個股期當沖）",
    kind="daytrade",
    idea="高殖利率股（現金股利 ÷ 前一天收盤 ≥ 3%）除息那一天，開盤後價格常常一路往下走，收盤比開盤低。"
         "做法：除息日 09:00 股票開盤時用個股期貨放空，收盤前買回；碰到昨收（除息後參考價）+7.5% 停損。除息日期與股利金額事先公告，前一天就能列名單。"
         "現股不能做：除息前後停券，現股當沖「暫停先賣後買」（2026/6 起 207 筆有 205 筆在名單上），所以只做有個股期貨的股票。",
    economics="誰虧錢給你：除息日開盤前掛單「撿便宜／等填息」的散戶（參考價扣掉股利後看起來變便宜，開盤集合競價追價），"
              "白天則是為了領股利才買進、領到就走的資金（存股換股、領息後調整部位的法人與 ETF）在賣。開盤價反映了填息的期待，白天賣壓把它修正回來。"
              "為什麼沒被套利掉：除息前後停券、融券強制回補，現股當沖也暫停先賣後買，能放空的只剩個股期貨和借券，套利資金少；"
              "每筆只有 +0.3～0.5%，成本吃掉一部分，大資金做不了。"
              "什麼情況會失效：大多頭、題材股的填息行情（除息當天就一路填息）；"
              "個股期貨流動性差（開盤價差大）時，實際成交會比回測差。",
    hypothesis="除息日開盤集合競價反映了散戶的填息期待（開盤價偏高），白天領息資金賣出 → 開盤放空、收盤回補有正報酬",
    universe="普通股、有個股期貨（sf=1，data/strategy/stockfutures.json 現在的名單）、前一天 20 日均成交 ≥ 5000 萬、前一天收盤 ≥ 10 元；"
             "除息日（還原因子跳升＝現金股利 ÷ 前一天收盤）殖利率 ≥ y",
    entry="除息日 09:00 股票開盤價放空（個股期貨）；一天最多 top 檔，殖利率高的優先；開盤漲停／跌停不做",
    exit="當天收盤回補（收盤漲停補不回 → 隔天開盤回補）",
    stop="昨收 +7.5% 停損（使用者規定，所有當沖空單一律；除息日的昨收＝除息參考價）",
    sizing="每筆 1 口個股期（2000 股），一天最多 10 檔；本金＝每天筆數 p90 × 1 單位，不複利",
    execution="用股票的開盤價放空、收盤價回補（個股期貨跟著現貨，基差與期貨價差沒算）；成本保守用現股當沖 0.23%（個股期實際約 0.1%）；"
              "殖利率用還原因子的跳幅算（含配股的除權也會算進去，實盤只看現金股利）",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，2011 起，只有現在還掛牌的普通股）", "data/research/px_cache.npz",
          "data/strategy/stockfutures.json（現在有個股期的 275 檔；用今天的名單回測過去＝前視偏差，早年有些股票當時還沒有個股期）",
          "data/strategy/daytrade.json（暫停先賣後買名單，2026-06 起，用來檢查現股能不能做）"],
    start="2014-01-06",
    is_end="2020-12-31",
    params={"y": 0.03, "top": 10, "sf": 1},
    grid={"y": [0.02, 0.03, 0.05], "top": [5, 10, 20]},
    cost="stock_daytrade",
    capital_note="每筆 1 口個股期（2000 股，保證金約契約值 13.5%），一天最多 10 檔；集中在 6～9 月除息旺季",
    script="scripts/research_dt_exday.py",
    live="未上線（研究）",
    oos_clean=False,
)


def exjump() -> np.ndarray:
    """第 t 天的還原因子跳幅（K＝還原價 ÷ 原始價；除息日跳升，跳幅≈現金股利 ÷ 前一天收盤）"""
    if "exj" not in N.G:
        K = N.G["K"]
        with np.errstate(invalid="ignore", divide="ignore"):
            N.G["exj"] = K / N.prev(K) - 1
    return N.G["exj"]


def sf_mask() -> np.ndarray:
    """有個股期貨的股票（現在的名單）"""
    if "sf_mask" not in N.G:
        try:
            codes = set(json.loads((N.P.DATA / "strategy" / "stockfutures.json").read_text(encoding="utf-8")).get("codes", []))
        except (OSError, ValueError):
            codes = set()
        N.G["sf_mask"] = np.array([c in codes for c in N.G["codes"]])
    return N.G["sf_mask"]


def signal(p: dict):
    ex = exjump()
    with np.errstate(invalid="ignore"):
        sig = N.liquid(True) & (ex >= p["y"]) & (ex < 0.2)
    if p.get("sf", 1):
        sig &= sf_mask()[None, :]
    return sig, np.nan_to_num(ex)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    sig, sc = signal(params)
    return N.dt_sim(sig, sc, "short", cost_mult=cost_mult, stop=("prev", 0.075), top=params["top"], start=SPEC.start, seed=seed)


def _names() -> dict:
    out = {}
    for f in sorted((N.P.DATA / "daily").glob("20*.json"))[-5:]:
        for c, v in json.loads(f.read_text(encoding="utf-8")).get("q", {}).items():
            out[c] = v[0]
    return out


def cases(trades: list[dict]) -> list[str]:
    nm = _names()
    by = defaultdict(list)
    for x in trades:
        by[x["in"]].append(x)
    f = lambda xs: "、".join(f"{nm.get(x['code'], x['code'])} {x['ret'] * 100:+.1f}%" for x in sorted(xs, key=lambda z: -z["ret"])[:3])  # noqa: E731
    day = sorted(by.items(), key=lambda kv: np.mean([x["ret"] for x in kv[1]]))
    out = ["最好：" + "；".join(f"{d} {len(xs)} 檔平均 {np.mean([x['ret'] for x in xs]) * 100:+.1f}%（{f(xs)}）" for d, xs in day[::-1][:2]),
           "最差：" + "；".join(f"{d} {len(xs)} 檔平均 {np.mean([x['ret'] for x in xs]) * 100:+.1f}%（{f(xs)}）" for d, xs in day[:2]),
           "最近：" + "；".join(f"{d} {len(xs)} 檔平均 {np.mean([x['ret'] for x in xs]) * 100:+.1f}%（{f(xs)}）" for d, xs in sorted(by.items())[-3:])]
    return out


TEXTS: dict = {
    "conclusion": "（由 main 依結果填）",
    "app": "① 每年 5～9 月除息旺季：前一天晚上（除權息黑K 推播）Telegram 列「明天除息、殖利率 ≥ 3%、有個股期」的名單（代號、名稱、空、"
           "09:00 開盤、13:25 前回補、停損＝除息參考價 ×1.075）；② 隔天 09:00 股票開盤時用個股期貨空 1 口，一天最多 10 檔、殖利率高的優先；"
           "③ 股票碰停損價就買回期貨，否則 13:25 前買回；④ 現股做不了（除息日幾乎都在「暫停先賣後買」名單）；"
           "⑤ 和「除權息黑K」（live_exdiv，個股期拿 4 天）是同一批事件：符合 exdiv 條件的照 exdiv 拿 4 天，其他的做這支當沖版。",
    "opt": [
        ("現股 vs 個股期（已測）", "全部股票（現股）夏普 1.68、每筆 +0.36%，但 2026/6 起 207 筆有 205 筆在「暫停先賣後買」名單上，現股當沖做不了；"
                              "只做有個股期的（本版）：夏普 1.34、每筆 +0.34%（樣本內 0.59／樣本外 1.99）"),
        ("成本（已測）", "個股期實際成本約 0.10%（期交稅 0.004%＋手續費＋1 檔滑價）：夏普 1.83；本報告保守用現股當沖 0.23%"),
        ("殖利率門檻（已測）", "見參數表；全部股票版 ≥ 5% 夏普 1.57、每筆 +0.48%（筆數少一半）"),
        ("成交門檻（已測，全部股票版）", "前一天 20 日均成交 ≥ 1 億：夏普 1.74、每筆 +0.44%（樣本內 0.95、樣本外 2.36）→ 流動性好的效果更好"),
        ("開高／開低（已測，全部股票版）", "只做開平以上（填息開高）夏普 1.40、每筆 +0.31%；只做開低的 1.31、+0.52% → 兩種都賺，不分"),
        ("隨機對照（已測）", "同一天隨機挑股票放空：見門檻表；全部股票版夏普 −0.10、每筆 −0.02% → 效果是除息股特有的"),
        ("反向（已測）", "除息日開盤買、收盤賣：每筆 −0.85%、夏普 −3.49（本策略就是從這裡反過來的）"),
        ("除息前一天買（已測）", "除息前一天開盤買、收盤賣（殖利率 ≥ 4%）：每筆 −0.49% → 除息前一天也沒有「搶息」行情"),
        ("除息後第 2、3 天繼續當沖空（已測）", "除息當天夏普 1.34、每筆 +0.34%；第 2 天 0.32、+0.07%；第 3 天 0.49、+0.11%（樣本內 −0.00%）；第 4 天 −0.23、−0.05% → 只有除息當天有效，不延長"),
        ("因子評分（前一天加權、費半、融資）（已測）", "三個因子各 1 分（加權沒跌 ≥ 1%、費半沒跌 ≥ 1%、融資買進佔成交 < 5%），只做滿分：夏普 1.34→1.13、每筆 +0.34%→+0.43%、筆數 1,430→502。單看前一天加權跌 ≥ 1%：樣本內每筆 −0.56%、樣本外 +0.82%，方向相反 → 不採用"),
    ],
}


def main():
    if "--md" not in sys.argv:
        res = run(SPEC.params)
        TEXTS["cases"] = cases(res.trades)
        json.dump(TEXTS["cases"], open(N.P.DATA / "research" / "reports" / "dt_exday_cases.json", "w", encoding="utf-8"), ensure_ascii=False)
    else:
        try:
            TEXTS["cases"] = json.load(open(N.P.DATA / "research" / "reports" / "dt_exday_cases.json", encoding="utf-8"))
        except OSError:
            pass
    TEXTS["conclusion"] = CONCLUSION
    N.main_for(SPEC, run, TEXTS, N.data_check_px, checks.survivorship(set(N.G["codes"])))


CONCLUSION = ("除息日（殖利率 ≥ 3%、有個股期）09:00 用個股期放空、收盤前回補：全期每筆 +0.34%、勝率 54%、夏普 1.34（成本保守用現股當沖 0.23%；"
              "個股期實際約 0.10% 時夏普 1.83）；樣本內（2014～2020）夏普 0.59、樣本外 1.99；同一天隨機放空別的股票年化 +1.5%，策略 +9.5%。"
              "⚠ 現股做不了：除息日幾乎都在「暫停先賣後買」名單（2026/6 起 207 筆有 205 筆）；⚠ 這是看到「除息日開盤買」大虧之後反過來測的，"
              "屬於資料啟發、樣本外不乾淨；2020 年以前大致打平、獲利集中在 2020 年後。建議小量試行（每天 1～2 口）累積實盤紀錄。")

if __name__ == "__main__":
    main()
