#!/usr/bin/env python3
"""
波段（做多）：庫藏股宣告隔天買、持有 10 天 —— 2026-12-12 第三輪新策略（docs/BACKTEST_SOP.md）
  公司在 MOPS 公告「買回庫藏股」（董事會決議）→ 公告日收盤後成立 → 隔天開盤買，拿 10 個交易日收盤賣
  ⚠ 資料只有 2024-10 起（data/fund/buyback.json，615 筆），樣本很短；公告集中在大跌之後（2025-04 一個月 134 筆）
用法：python scripts/research_sw_buyback.py [--md]
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, checks  # noqa: E402

SPEC = Spec(
    id="sw_buyback",
    name="庫藏股宣告隔天買（持有 10 天）",
    kind="swing",
    idea="公司宣告買回庫藏股（董事會決議、MOPS 公告買回張數與價格區間），代表公司自己認為股價偏低、而且接下來 2 個月會自己進場買。"
         "做法：公告日收盤後確認 → 隔天開盤買，拿 10 個交易日收盤賣；同時最多 10 檔，20 日跌最多的先買。",
    economics="誰虧錢給你：公告前恐慌賣出、公告後沒注意到的人（小型股公告多在盤後，研究覆蓋少，市場反應慢）。"
              "公司是最了解自己的人（資訊優勢），而且買回期間每天都可能進場買（實際的買盤）。"
              "為什麼沒被套利掉：公告集中在大跌之後（市場最怕的時候），願意接的人少；多是中小型股，大資金進不去；"
              "台灣的公告資料要自己整理（MOPS），一般投資人不會即時看。"
              "什麼情況會失效：公司宣告了卻不買（執行率低，買回期滿只買一點）；空頭市場一路跌，庫藏股撐不住；"
              "宣告太多（大家都宣告）時訊號變弱。",
    hypothesis="庫藏股宣告後 10 天，股價會因公司買盤與低估訊號而優於大盤（隨機挑同一天的股票做對照）",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元（訊號日）；MOPS 庫藏股公告（data/fund/buyback.json，2024-10 起）",
    entry="公告日（遇假日順延到下一個交易日）收盤後成立 → 隔天開盤買（還原價）；10 個等權格子，20 日跌最多的先買；已持有的不重複買",
    exit="第 H 個交易日收盤賣（H＝10）",
    stop="不設停損",
    sizing="10 個等權格子（每格 1/10 資金），複利；同時最多 10 檔",
    execution="開盤價買、收盤價賣（還原價）；公告時間沒有精確到分鐘，盤中公告也一律等隔天開盤買（保守）",
    data=["data/fund/buyback.json（MOPS 庫藏股公告：代號、公告日、張數、價格區間、買回期間、是否執行完畢，2024-10 起 615 筆）",
          "data/research/yahoo_adj（日線還原價）"],
    start="2024-10-01",
    is_end="2025-09-30",
    params={"H": 10, "N": 10},
    grid={"H": [5, 10, 20], "N": [5, 10, 20]},
    cost="stock_swing",
    capital_note="10 個等權格子（例：100 萬一格 10 萬）；公告集中在大跌後，有時一次滿倉、有時好幾週空手",
    script="scripts/research_sw_buyback.py",
    live="未上線（研究；notify.py --buyback-alert 已經有推「最新宣告庫藏股的公司」）",
    oos_clean=True,
)


def events() -> list[tuple[str, str]]:
    """[(西元公告日, 代號)]"""
    rows = json.loads((N.P.DATA / "fund" / "buyback.json").read_text(encoding="utf-8"))
    out = []
    for x in rows:
        try:
            y, m, d = x[3].split("/")
            out.append((f"{int(y) + 1911:04d}-{int(m):02d}-{int(d):02d}", x[0]))
        except (ValueError, AttributeError, IndexError):
            continue
    return out


def signal() -> np.ndarray:
    if "bb_sig" in N.G:
        return N.G["bb_sig"]
    G = N.G
    days, ci = G["days"], {c: i for i, c in enumerate(G["codes"])}
    sig = np.zeros(G["C"].shape, bool)
    for ad, c in events():
        j = ci.get(c)
        t = next((k for k, dd in enumerate(days) if dd >= ad), None)
        if j is None or t is None:
            continue
        sig[t, j] = True
    sig &= N.liquid(False)
    N.G["bb_sig"] = sig
    return sig


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    F = N.feats()
    return N.sw_sim(signal(), np.nan_to_num(-F["r20"]), H=params["H"], N=params["N"], cost_mult=cost_mult, start=SPEC.start, seed=seed)


def data_check() -> str:
    ev = events()
    G = N.G
    codes = set(G["codes"])
    inG = sum(1 for _, c in ev if c in codes)
    sig = signal()
    by = Counter(d[:7] for d, _ in ev)
    top = "、".join(f"{k} {v} 筆" for k, v in by.most_common(4))
    return (f"庫藏股公告 {len(ev)} 筆（{min(d for d, _ in ev)}～{max(d for d, _ in ev)}），代號在日線資料裡的 {inG} 筆、"
            f"過了股池（20 日均成交 ≥ 5000 萬、收盤 ≥ 10）的訊號 {int(sig.sum())} 個；公告最多的月份：{top}（集中在大跌後）。"
            "公告日用 MOPS 的公告日期（盤中或盤後不知道 → 一律隔天開盤買）。" + N.data_check_px())


def _names() -> dict:
    out = {}
    for f in sorted((N.P.DATA / "daily").glob("20*.json"))[-3:]:
        for c, v in json.loads(f.read_text(encoding="utf-8")).get("q", {}).items():
            out[c] = v[0]
    return out


def cases(trades: list[dict]) -> list[str]:
    nm = _names()
    s = sorted(trades, key=lambda x: x["ret"])
    f = lambda xs: "、".join(f"{x['in']} {nm.get(x['code'], x['code'])} {x['ret'] * 100:+.1f}%" for x in xs)  # noqa: E731
    return ["最好：" + f(s[::-1][:3]), "最差：" + f(s[:3]), "最近：" + f(sorted(trades, key=lambda x: x["in"])[-3:])]


TEXTS: dict = {
    "conclusion": "（由 main 填）",
    "app": "① notify.py --buyback-alert 已經每天推「最新宣告庫藏股的公司」；要做這個策略就在推播裡加「明天開盤買、第 10 個交易日收盤賣」；"
           "② 同時最多 10 檔，20 日跌最多的先買；③ 不設停損；④ 公告集中在大跌之後，常常一次好幾檔，資金照格子分。",
    "opt": [
        ("持有天數 H（已測）", "見參數表（5／10／20 天）"),
        ("同時幾檔 N（已測）", "見參數表（5／10／20 檔）"),
        ("隨機對照（已測）", "同一天隨機挑股池股票：見門檻表 → 檢驗是不是只是「大跌後買什麼都漲」"),
        ("買回張數佔股本比例（已測）", "< 0.5%／0.5～1%／1～2%／≥ 2% 每筆 +3.73%／+4.94%／+1.25%／+2.53% → 不是越大越好；只做 ≥ 1% 夏普 1.11→0.90。股本用現在的數字"),
        ("價格區間上限 ÷ 現價（已測）", "< 1.2 倍／1.2～1.4／1.4～1.6／≥ 1.6 倍 每筆 +4.73%／+4.99%／+0.47%／+2.00%；只做 ≥ 1.4 倍夏普 1.11→0.47 → 上限訂得高沒有比較好"),
        ("公司過去執行率（已測，樣本少）", "上次執行率 < 50%／50～90%／≥ 90% 每筆 +1.70%（13 筆）／−2.57%（19 筆）／+2.56%（31 筆），76 筆沒有前一次紀錄 → 沒有單調關係，不用"),
        ("大盤在季線下才做（已測）", "季線下每筆 +6.72%、勝率 71%（49 筆）；季線上 +0.40%、43%（93 筆）。只做季線下：夏普 1.11（不變）、年化 +16.8%→+14.8%、DD 一樣 −15.0% → 報酬幾乎都來自大跌後的宣告，樣本內外都是；但只有 49 筆"),
        ("公告當天收盤就買（已測，偏樂觀）", "夏普 1.11→1.68、每筆 +4.31%，但假設收盤前就知道公告；公告時間沒有歷史資料，盤後公告的買不到，不能採用。隔天收盤才買 0.53、+1.23%"),
        ("董監事同時增持（已測，樣本少）", "上次申報月淨買 −2.71%（16 筆）、淨賣 +1.81%（12 筆）、沒動 +2.52%（97 筆）→ 增持沒有加分，不用。只用當時已公布的月份（次月 15 日後）"),
        ("宣告後第 2～3 天才買（已測）", "公告後第 1／2／3／4／5 天開盤買：夏普 1.11／0.60／0.12／0.11／0.02、每筆 +2.70%／+1.48%／+0.16%／+0.11%／−0.10% → 晚一天少一半，第 3 天就沒了"),
    ],
}


def main():
    res = run(SPEC.params)
    TEXTS["cases"] = cases(res.trades)
    tr = res.trades
    r = np.array([x["ret"] for x in tr]) if tr else np.array([0.0])
    a = [x["ret"] for x in tr if x["in"] <= SPEC.is_end]
    b = [x["ret"] for x in tr if x["in"] > SPEC.is_end]
    TEXTS["conclusion"] = (f"庫藏股宣告隔天開盤買、拿 10 天：{len(tr)} 筆、每筆 {r.mean() * 100:+.2f}%、勝率 {(r > 0).mean() * 100:.0f}%"
                           f"（前一年 {np.mean(a) * 100 if a else 0:+.2f}%／{len(a)} 筆、後一年 {np.mean(b) * 100 if b else 0:+.2f}%／{len(b)} 筆）。"
                           "⚠ 資料只有 2024-10 起約 2 年、公告集中在大跌後（2025-04、2026-11）。隨機對照（同一天隨機買股池股票）年化 +12.3%、"
                           "策略 +18.5% → 大部分報酬來自「大跌後買進」的時機，選股只多約 6%／年（1.3 個標準差）；中位數每筆只有 +0.10%（靠少數大漲）；"
                           "2025-06～2026-03 這段虧損、只做 5 檔時夏普掉一半 → 不穩、樣本太短，不建議單獨當策略；"
                           "可以當「大跌後要買什麼」的名單參考（公司自己也在買），等累積更多年資料再驗證。")
    N.main_for(SPEC, run, TEXTS, data_check, checks.survivorship(set(N.G["codes"])))


if __name__ == "__main__":
    main()
