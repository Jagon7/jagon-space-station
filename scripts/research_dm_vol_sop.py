#!/usr/bin/env python3
"""
制式流程試跑：雙動能・波動控制版（實盤 scripts/dual_momentum_live.py 的規則），用 bt 框架重跑 8 步驗證
用法：python scripts/research_dm_vol_sop.py → docs/research/dual_momentum_vol.md
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import numpy as np  # noqa: E402

import research_dual_momentum_stocks as D  # noqa: E402
from bt import Result, Spec, checks, report, run_pipeline  # noqa: E402

SPEC = Spec(
    id="dual_momentum_vol",
    name="雙動能・波動控制（台股動能前 10＋25% 目標波動）",
    kind="rotation",
    hypothesis="中期動能（6 個月強勢股續強）是行為偏誤造成的；動能崩盤多發生在高波動期，依實現波動降部位可以避開大部分崩跌（Barroso & Santa-Clara 2015）",
    universe="普通股（4 碼）、收盤 ≥ 10 元、20 日均成交 ≥ 1 億、近 12 個月還原報酬 > 0",
    entry="每週／每月最後一個交易日收盤排名近 6 個月報酬，買前 10 名；隔天開盤成交",
    exit="掉出前 20 名賣；股票比例＝min(100%, 25% ÷ 近 63 日年化波動)，差 ≥ 5 個百分點才調",
    stop="不設停損（2026-12 測過 −10%／−15%／−20% 停損都變差）；改用股票比例控制",
    sizing="10 檔等權；空出的資金依資產雙動能抱 00646／00679B，台股訊號時放現金",
    execution="收盤決定、隔天開盤成交、開盤漲停買不到換下一檔；比例調整扣 |Δw|×0.235%",
    data=["data/research/yahoo_adj（個股還原日線 2012 起）", "data/research/dm_assets.json（0050、^GSPC TR、TLT、TWD=X、^IRX）"],
    start="2012-01-01",
    is_end="2018-12-31",
    params={"N": 10, "buf": 2, "freq": "wm", "target": 0.25, "thr": 0.05},
    grid={"N": [5, 10, 15, 20], "target": [0.20, 0.25, 0.30], "thr": [0.0, 0.05, 0.10], "freq": ["wm", "w", "m"]},
    cost="stock_swing",
    capital_note="10 檔、每檔約「股票比例 ÷ 10」的總資金（股票比例平均約 71%）；其餘放 ETF 或現金",
    live="試行中（2026-12-10 起，scripts/dual_momentum_live.py，每天收盤 Telegram）",
    script="scripts/research_dm_vol_sop.py",
    oos_clean=False,
)
_PREP = False


def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    global _PREP
    if not _PREP:
        D.prep()
        _PREP = True
    b0, s0 = D.BUY_FEE, D.SELL_FEE
    D.BUY_FEE, D.SELL_FEE = b0 * cost_mult, s0 * cost_mult
    try:
        e, tr, _ = D.sim({**D.LIVE_CFG, "mkt": "none", "N": params["N"], "buf": params["buf"], "freq": params["freq"]}, seed=seed)
        ev, ws = D.volscale_gem(e, params["target"], cost=0.00235 * cost_mult, thr=params["thr"])
    finally:
        D.BUY_FEE, D.SELL_FEE = b0, s0
    return Result(eq=ev, trades=tr, expo=ws)


def data_check() -> tuple[str, str]:
    G = D.G
    C = G["C"] if "C" in G else None
    if C is None:
        return "未做（價格矩陣不在 G['C']）", checks.survivorship(set())
    days, codes = G["days"], G["codes"]
    px = {codes[j]: [[days[i], float(C[i, j])] for i in range(len(days)) if not np.isnan(C[i, j])] for j in range(len(codes))}
    return checks.fmt(checks.series_check(px)), checks.survivorship(set(codes))


def main():
    out = run_pipeline(SPEC, run, n_random=5, walk_forward=True, train_years=5)
    dc, sv = data_check()
    md = report.build(
        out,
        conclusion="規則照實盤試行版。判定看上面的門檻；要注意這個版本是在看過 2012～2026 全期結果後才定的，"
                   "樣本外（2019 起）不是真正沒看過的資料，實盤試行的紀錄才是真正的樣本外。",
        optimizations=[
            ("目標波動 20%／25%／30%", "見第 4 節參數表"),
            ("調整門檻 0／5／10 個百分點", "見第 4 節參數表"),
            ("持股檔數 5／10／15／20", "見第 4 節參數表（5 檔明顯變差，參數敏感）"),
            ("檢查頻率 每週＋月底／只每週／只月底", "見第 4 節參數表"),
            ("波動計算天數 42／63／126", "63 最好（2026-12 研究：21.6%／22.9%／22.7%）"),
            ("空出的資金放 GEM ETF vs 現金", "GEM ETF 22.9% vs 現金 22.3%"),
            ("停損 −10%／−15%／−20%", "都變差（research_dual_momentum_stocks v2）"),
            ("比例取 10% 級距", "22.3%，略差"),
            ("台股訊號時空餘放 0050", "未測"),
            ("分兩週建倉", "未測"),
        ],
        application="每週最後一個交易日收盤後看 Telegram：掉出前 20 名賣、補排名最高的；股票比例差 5 個百分點以上才等比例加減碼；"
                    "每月底依資產雙動能決定空餘資金放 00646／00679B／現金。網頁 /dual-momentum 有「怎麼用」。",
        cases=["2019-05-29 最大回撤低點（約 −40%）", "2022 全年 −27%（0050 −21%）", "2023 全年 +81%",
               "2026-11 股票波動約 52%～62% → 股票比例 40%～48%"],
        data_check=dc, survivorship=sv,
        live_check="每日程式重播 2026-11：股票比例 48%→42%，回測同期 40%～46%")
    print(report.save(out, md))


if __name__ == "__main__":
    main()
