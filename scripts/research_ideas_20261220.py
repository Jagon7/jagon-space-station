#!/usr/bin/env python3
"""
每日深度研究 2026-12-20：大盤急殺日的抗跌強勢股，隔天開盤放空、收盤回補（當沖空）

現象掃描（scripts/research_phenomena.py crash_resilient，654 格、通過 15 格）：
  加權當天跌 ≥ 1.5%、個股收紅 → 隔天跳空 +0.26%、隔天開→收超額 −0.43%（樣本內 t −4.6）／−0.46%（樣本外 t −3.7）。
  「20 天走勢｜20 天漲」這一層和它的 4 個交叉格子（成交值 2～10 億、大盤波動高、大盤季線下）隔天開→收都通過，
  單層 −0.54%（樣本內 t −4.4、前後半 −0.62%／−0.41%）。
事先寫死（跑八步驗證之前）：
  訊號（第 t−1 天收盤後就知道）：加權當天跌 ≥ th、個股收紅（對參考價 > 0）、20 天還原報酬 > r20、在股池（20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元）
  第 t 天開盤放空、收盤回補（開盤漲停或跌停不空）；20 天漲最多的優先，最多 top 檔，每檔等額
  停損：昨收 +7.5%（當沖空單一律，build_strategy.DT_STOP）
  樣本內 ≤ 2019-12-31；參數 th 0.015、r20 0、top 5（掃描的格子），鄰近 th 1／1.5／2%、r20 0／5／10%、top 3／5／10
用法：python scripts/research_ideas_20261220.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_newstrat_lib as N  # noqa: E402
from bt import Spec  # noqa: E402

G = N.G
IS_END = "2019-12-31"
OUT = N.P.DATA / "research" / "ideas" / "20261220.json"
STOP = ("prev", 0.075)

SPEC = Spec(
    id="dt_crashfade", name="大盤急殺日抗跌強勢股隔天放空（當沖空）", kind="daytrade",
    idea="加權指數某天跌 ≥ 1.5%（急殺日），大部分股票都被賣，但有些近 20 天在漲的強勢股當天還收紅（抗跌）。"
         "隔天這些股票常常小開高，之後一路走弱 → 隔天開盤放空、收盤回補。",
    economics="誰虧錢給你：急殺日看到「抗跌強勢股」、隔天開盤去追的短線買盤（以為有人護盤或有消息），以及急殺日硬撐股價的主力隔天撐不住。"
              "為什麼沒被套利掉：急殺日之後大家忙著搶反彈或避險，很少人反過來空強勢股；台股放空要融券或當沖資格，一年只有十幾個急殺日，資金不願專門等。"
              "什麼情況會失效：抗跌是因為真的有基本面消息（法人買進、利多），隔天續漲；大盤隔天強力反彈時強勢股跟著漲；"
              "現象掃描顯示抗跌股之後 3～20 天也落後，可能只是低 beta 股在反彈時落後（推測），當沖只吃隔天一天。",
    hypothesis="大盤急殺日的抗跌強勢股，隔天開高後會回吐（開盤追價買盤被套）",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元（前一天就知道）",
    entry="第 t−1 天：加權跌 ≥ th、個股收紅、20 天漲 > r20 → 第 t 天開盤放空（開盤漲停或跌停不空）；20 天漲最多的優先，最多 top 檔",
    exit="當天收盤回補（收漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（當沖空單一律；碰到就出）",
    sizing="每檔等額；資金＝同時筆數的 90 百分位 × 每檔金額", execution="前一天收盤就知道訊號，開盤前掛單、開盤價成交（沒有盤中訊號，所以沒有決策延遲）",
    data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/yahoo/_TWII.json（加權指數）"],
    start="2012-01-02", is_end=IS_END, params={"th": 0.015, "r20": 0.0, "top": 5},
    grid={"th": [0.01, 0.015, 0.02], "r20": [0.0, 0.05, 0.10], "top": [3, 5, 10]}, cost="stock_daytrade",
    capital_note="每檔等額，最多 top 檔；一年只有十幾個急殺日，其他日子資金閒置",
    live="未上線（研究）", script="scripts/research_ideas_20261220.py",
    oos_clean=False,
    notes=["格子（20 天漲）是用現象掃描的樣本內 t 和相鄰格子挑的，但掃描表同時列出樣本外，挑的時候看得到 → 標樣本外不乾淨",
           "現象掃描掃了 crash_resilient、crash_loser 各 654 格（共 1,308 格，隨機約 3.5 格是運氣）"])


def tw_ret():
    tw = G["TW"]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.r_[np.nan, tw[1:] / tw[:-1] - 1]


def signal(p, r20_side="up", crash=True):
    """第 t−1 天收盤的條件 → 回傳第 t 天要做的 sig 與 score"""
    F = N.feats()
    U = N.liquid(False)
    tr = tw_ret()
    with np.errstate(invalid="ignore"):
        day = (tr <= -p["th"]) if crash else (tr > -0.005)
        m = U & (F["r1"] > 0) & day[:, None]
        if r20_side == "up":
            m &= F["r20"] > p["r20"]
        elif r20_side == "down":
            m &= F["r20"] <= 0
    m = np.nan_to_num(m, nan=False).astype(bool)
    return N.prev(m), N.prev(np.nan_to_num(F["r20"], nan=-9))


def run(p, cost_mult=1.0, seed=None, r20_side="up", crash=True, stop=STOP):
    sig, sc = signal(p, r20_side, crash)
    return N.dt_sim(sig, sc, "short", cost_mult=cost_mult, stop=stop, top=p["top"], start=SPEC.start, seed=seed)


def cases(res, k=12):
    tr = sorted(res.trades, key=lambda x: x["in"])
    pick = tr[-k:]
    return [f"{x['in']} {x['code']} 開 {x['open']:.2f} → {x['why']} {x['exit']:.2f}，{x['ret'] * 100:+.2f}%" for x in pick]


def main():
    p = SPEC.params
    f = lambda m: (f"夏普 {m.get('sharpe') or 0:.2f}、每筆 {(m.get('trades') or {}).get('avg') or 0:+.2f}%、"  # noqa: E731
                   f"勝率 {(m.get('trades') or {}).get('win') or 0:.0f}%、{(m.get('trades') or {}).get('n') or 0} 筆")
    cmp = {}
    for label, kw in (("全部抗跌（不看 20 天）", {"r20_side": "any"}), ("反過來：抗跌但 20 天跌", {"r20_side": "down"}),
                      ("對照：非急殺日（加權 > −0.5%）收紅＋20 天漲", {"crash": False}),
                      ("不設停損", {"stop": None}), ("停損改開盤 +3%", {"stop": ("open", 0.03)})):
        cmp[label] = N.quick(run(p, **kw), label)
    base = run(p)
    cs = cases(base)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"cmp": {k: {"sharpe": v.get("sharpe"), "trades": v.get("trades"), "mdd": v.get("mdd")} for k, v in cmp.items()},
                               "cases": cs}, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    texts = {"conclusion": "（見 docs/research/ideas/20261220.md）",
             "opt": [("急殺門檻 th 1／1.5／2%（已測）", "見第 5 步"), ("20 天漲幅門檻 r20 0／5／10%（已測）", "見第 5 步"),
                     ("每天檔數 top 3／5／10（已測）", "見第 5 步"), *[(k + "（已測）", f(v)) for k, v in cmp.items()],
                     ("成交值 2～10 億分層", "未測（掃描有通過，但只挑一層）"), ("隔天開高才空（跳空 > 0）", "未測"),
                     ("盤中 09:15 確認走弱再空（要 1 分 K、算決策延遲）", "未測")],
             "app": "研究中，不上線。", "cases": cs}
    N.main_for(SPEC, run, texts, N.data_check_px, "只有現在還掛牌的股票（沒有下市股資料）→ 存活者偏差；對放空策略，下市股多半是弱勢股，缺了反而讓回測偏保守（推測）")


if __name__ == "__main__":
    main()
