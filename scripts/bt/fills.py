"""台股成交規則：tick、漲跌停、開盤漲停買不到、跳空穿過停損用開盤價"""
from __future__ import annotations

import math


def tick(p: float) -> float:
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5


def limit_up(prev: float) -> float:
    raw = prev * 1.1
    t = tick(raw)
    return round(math.floor(raw / t + 1e-6) * t, 2)


def limit_down(prev: float) -> float:
    raw = prev * 0.9
    t = tick(raw)
    return round(math.ceil(raw / t - 1e-6) * t, 2)


def can_buy(px: float, prev: float) -> bool:
    """價格在漲停（或以上）＝排隊買不到，回測一律當作沒成交"""
    return px < limit_up(prev) - 1e-9


def can_sell(px: float, prev: float) -> bool:
    """價格在跌停＝賣不掉"""
    return px > limit_down(prev) + 1e-9


def stop_fill(stop: float, o: float, h: float, lo: float, side: str = "long") -> float | None:
    """停損成交價：跳空穿過停損 → 用開盤價；盤中碰到 → 用停損價；沒碰到 → None"""
    if side == "long":
        if o <= stop:
            return o
        return stop if lo <= stop else None
    if o >= stop:
        return o
    return stop if h >= stop else None
