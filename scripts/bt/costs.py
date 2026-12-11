"""
標準成本表（來回、佔成交金額）。新研究一律從這裡拿，不要自己寫數字；要改口徑先改這裡、再全部重算。
  手續費 0.1425%：當沖用 2.8 折、波段用 6 折（沿用目前所有策略的假設）
  證交稅：股票 0.3%、當沖 0.15%、股票 ETF 0.1%、債券 ETF 0（免稅期間）
  滑價：另外用 SLIP 加在進出場價格，成本加倍測試會一起放大
台指期：每口來回 3 點（手續費＋期交稅＋滑價），小台 3 點
"""
from __future__ import annotations

FEE = 0.001425
DISC_DT, DISC_SWING = 0.28, 0.6

COST = {
    "stock_daytrade": FEE * DISC_DT * 2 + 0.0015,   # ≈ 0.23%
    "stock_swing": FEE * DISC_SWING * 2 + 0.003,    # ≈ 0.47%
    "etf": FEE * DISC_SWING * 2 + 0.001,            # ≈ 0.27%
    "bond_etf": FEE * DISC_SWING * 2,               # ≈ 0.17%
}
TX_POINTS = {"TX": 3.0, "MTX": 3.0}
TX_MULT = {"TX": 200, "MTX": 50}
SLIP = {"stock_daytrade": 0.0, "stock_swing": 0.0, "etf": 0.0, "bond_etf": 0.0}


def cost(key: str, mult: float = 1.0) -> float:
    """來回成本（小數），mult＝成本加倍測試倍數"""
    return (COST[key] + SLIP.get(key, 0.0)) * mult


def describe(key: str) -> str:
    if key in COST:
        return f"{key} 來回 {cost(key) * 100:.3f}%"
    if key in TX_POINTS:
        return f"{key} 每口來回 {TX_POINTS[key]:g} 點（每點 {TX_MULT[key]} 元）"
    return "不知道"
