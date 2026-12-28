#!/usr/bin/env python3
"""
新研究範本：複製成 scripts/research_<代號>.py，照 docs/BACKTEST_SOP.md 的順序填

步驟（不要跳）：
  1 先填 SPEC（交易想法 idea、經濟意涵 economics、進場因子 factors、假設、規則、資料、樣本內切點 is_end、參數範圍 grid）→ commit，之後 is_end 不能動
  2 寫 run(params, cost_mult=1.0, seed=None) → bt.Result
       訊號只能用「當時已經知道」的資料（收盤後才知道的，最快隔天開盤成交）
       成本一律 bt.costs.cost(SPEC.cost, cost_mult)；成交規則用 bt.fills（漲停買不到、跳空停損用開盤價）
       seed 不是 None：選股／進場改隨機（同樣的檔數、持有天數），做不到就 raise NotImplementedError
  3 data_check()：bt.checks 檢查用到的價格
  4 python scripts/research_<代號>.py → 自動跑完 8 步驗證、產生 docs/research/<代號>.md 和 registry
  5 把報告的「結論」「10 個優化點」「應用」補完整，再回報使用者
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import Result, Spec, run_pipeline  # noqa: E402
from bt import checks, costs, report  # noqa: E402,F401

SPEC = Spec(
    id="template",
    name="範本策略",
    kind="swing",                                   # daytrade／swing／rotation／futures／asset
    idea="（交易想法，白話：看到什麼現象、打算怎麼交易）",
    economics="（經濟意涵：誰在虧錢給你、為什麼不會馬上被套利掉、什麼情況會失效）",
    factors=[  # 進場因子（必填，白話、寫實際數值）：每個進場條件一列，為什麼看、拿掉或反過來的結果
        ("（看什麼、門檻，例：昨天收紅K）", "（為什麼看，例：有漲才有人追，隔天容易回吐；沒數據就寫「推測」）", "（例：收黑每筆只有 +0.12%，收紅 +0.24%；沒測寫「沒拆測」）"),
    ],
    hypothesis="（一句話：上面兩項的濃縮）",
    universe="（例：普通股、股價 ≥ 10、20 日均成交 ≥ 1 億）",
    entry="（例：收盤創 60 日新高，隔天開盤買）",
    exit="（例：持有 10 天或跌破 20 日線）",
    stop="（例：進場價 −8%，跳空穿過用開盤價）",
    sizing="（例：每筆 10 萬、最多同時 10 筆）",
    execution="收盤決定、隔天開盤成交、開盤漲停買不到",
    data=["data/research/yahoo_adj（還原日線 2012 起）"],
    start="2012-01-01",
    is_end="2019-12-31",
    params={"n": 20},
    grid={"n": [10, 20, 40]},
    cost="stock_swing",
    capital_note="（每筆多少、最多幾筆）",
    script="scripts/research_template.py",
)


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    raise NotImplementedError("範本：請實作")


def data_check() -> tuple[str, str]:
    return "未做", checks.survivorship(set())


def main():
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=False)
    dc, sv = data_check()
    md = report.build(out, conclusion="（一兩句：能不能用、怎麼用）",
                      optimizations=[("（已測項目）", "（結果）")],
                      application="（怎麼下單、資金怎麼配、推播什麼時候發）", cases=None, data_check=dc, survivorship=sv)
    print(report.save(out, md))


if __name__ == "__main__":
    main()
