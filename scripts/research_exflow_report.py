#!/usr/bin/env python3
"""
早盤力竭＋排除法人拉抬（research_exflow.py）的制式報告：八步驗證 → docs/research/dt_exflow.md；逐筆分數檔給合併策略用
  python3 scripts/research_exflow_report.py      要先跑 research_dtentry.py cache、sim，與逐筆資料 data/research/exflow/ticks
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dtentry as R  # noqa: E402
import research_exflow_lib as L  # noqa: E402
from bt import Result, Spec, costs, report, run_pipeline  # noqa: E402
from research_exflow_texts import APPLY, CASES, CHECK, CONC, EXTRA, FACTORS, OPT, SURV  # noqa: E402

CAP = 3
SPEC = Spec(
    id="dt_exflow", name="早盤力竭（排除法人拉抬）", kind="daytrade",
    idea="早盤力竭賺的是散戶追高之後沒人接的錢。所以放空之前先看大單：如果到進場前大單還是淨買進，代表可能有法人在買，這檔就不空。",
    economics="虧錢給你的是早盤追高的當沖客，他們當天一定要賣。沒被套利掉，是因為個股量不大、拉高時放空要冒被軋的風險，而且要盤中即時算逐筆。會失效的情況：法人改成拆小單買（大單就看不到），或散戶追價變少。",
    factors=FACTORS, hypothesis="同樣是拉高後轉弱，大單沒有在買的才容易一路跌到收盤",
    universe="前一天成交 ≥ 1 億、週轉率前 50 名、當沖比 ≥ 60%、收漲沒漲停、收紅K（和現行早盤力竭相同）",
    entry="開高 < 3%；09:45 前比開盤再拉高 ≥ 2%、最高漲幅 3～9%，5 分K 連續創高 ≥ 2 根後第一次收盤跌破前一根最低；再加一條：09:00～進場前，單筆 ≥ 100 萬的外盤買進減內盤賣出，占同期成交金額 ≤ 2.9%",
    exit="13:25 回補", stop="昨收 +7.5%（使用者固定）。另測停損改在進場前最高價上方 0.5%：每筆 +0.76%，夏普 1.72，比現在的 +0.88%、1.91 差", sizing="每筆 100 萬、最多同時 2 筆（這是 58% 樣本的筆數；補齊後會是 3 筆左右）",
    execution="5 分K 收完、下一分鐘開盤價進場；大單只算進場那一分鐘之前的成交；另加滑價 0.1%",
    data=["永豐歷史逐筆 09:00～進場（data/research/exflow/ticks）", "1 分K（intraday_1m）", "三大法人、融資、當沖比、富邦分點前 15 名（只拿來驗證身分）"],
    start="2020-06-01", is_end="2023-12-31", params={"cut": .029, "big": 100}, grid={"cut": [.02, .029, .04, .06], "big": [50, 100, 300]},
    cost="stock_daytrade", capital_note="每筆 100 萬、最多同時 2 筆＝200 萬", script="scripts/research_exflow_report.py", oos_clean=False, live="期中結果（58% 資料），未上線",
    parts=[("2020-06～2021", "2020-06-01", "2021-12-31"), ("2022～2023", "2022-01-01", "2023-12-31"), ("2024～2026", "2024-01-01", "2026-12-18")])
_S: dict = {}


def run(params, cost_mult=1.0, seed=None):
    x = _S["x"]
    skip = (x[f"大淨{params['big']}"] > params["cut"]).to_numpy()
    if seed is not None:                       # 隨機對照：一樣多檔不做，但隨便挑
        skip = np.random.default_rng(seed).permutation(skip)
    c = costs.cost("stock_daytrade", cost_mult) + .001 * cost_mult
    q = x[~skip]
    pnl = dict.fromkeys(_S["days"], 0.0)
    tr = []
    for d, code, b, s in zip(q.d, q.c, q.base, q.s_ex45):
        pnl[d] += (b - c) * 100
        tr.append({"in": d, "out": d, "ret": b - c, "hold": 0, "code": code, "side": "空", "why": "停損" if s else "13:25"})
    a, v = {}, 1.0
    for d, g in x.assign(p=x.base - c).groupby("d").p.sum().reindex(_S["days"], fill_value=0).items():
        v *= 1 + g / CAP
        a[d] = v
    return Result(pnl=pnl, capital=100.0 * CAP, trades=tr, extra={"curves": {"現行（不看大單）": a}})


def main():
    import pandas as pd
    R.load("X")
    s = L.table()
    _S["x"], _S["days"] = s[s.F1.notna()].reset_index(drop=True), [str(d) for d in R._W["days"]]
    o = pd.DataFrame({"日期": s.d, "代號": s.c, "大單買減賣占成交%": (s["大淨100"] * 100).round(2), "判斷": np.where(s.F1.isna(), "還沒有逐筆", np.where(s["大淨100"] > .029, "像法人拉抬", "像散戶拉抬")),
                      "要不要做": np.where(s.F1.isna(), "未知", np.where(s["大淨100"] > .029, "不做", "做")), "原版淨損益%": s.r.round(3), "加入分數後淨損益%": np.where(s.F1.isna(), np.nan, np.where(s["大淨100"] > .029, 0, s.r.round(3))),
                      "進場分鐘": s.t_base.astype(int), "收盤後外資投信買賣超占量%（只驗證）": (s["法人今"].astype(float) * 100).round(2)})
    o.to_csv(L.OUTD / "scores.csv", index=False, encoding="utf-8-sig")
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=True, train_years=2)
    md = report.build(out, conclusion=CONC, optimizations=OPT, application=APPLY, cases=CASES, data_check=CHECK, survivorship=SURV, live_check="沒有實盤比對；規則還沒接進盤中程式")
    print(report.save(out, md.rstrip() + "\n\n" + EXTRA))
    for k in ("full", "is", "oos", "cost2"):
        print(k, str(out["steps"].get(k))[:420])
    print([r["ann"] for r in out["steps"]["random"] if r], out["steps"].get("walk"))
    print(out["gate"])


if __name__ == "__main__":
    main()
