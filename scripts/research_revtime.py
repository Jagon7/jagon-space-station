#!/usr/bin/env python3
"""
月營收「什麼時候算知道」（研究回測共用；2026-12-22 使用者決定改用實際截止日）
  法規：M 月營收在 M+1 月 10 日（含）以前公布，10 日遇假日順延到下一個上班日 → 截止日 D＝M+1 月 10 日（含）後第一個交易日
  公司常在 D 當晚才公布 → 
    D 收盤後決定、隔天開盤成交（decide_close=True）：d ≥ D 就算知道
    d 當天開盤／盤中／收盤成交（decide_close=False）：d > D 才算知道
"""
from __future__ import annotations

import bisect


def deadlines(days) -> dict:
    """{'YYYY-MM'（公布月）: 截止日 D}；days＝排序好的交易日字串"""
    days = sorted(days)
    out = {}
    for d in days:
        k = d[:7]
        if k not in out and d[8:10] >= "10":
            out[k] = d
    return out


def _deadline(ym: str, dl: dict) -> str:
    return dl.get(ym, f"{ym}-10")


def latest_known(day: str, dl: dict, decide_close: bool) -> str:
    """day 時已公布的最新營收月份 'YYYY-MM'"""
    y, m = int(day[:4]), int(day[5:7])
    D = _deadline(day[:7], dl)
    ok = day >= D if decide_close else day > D
    y2, m2 = (y, m - 1) if ok else (y, m - 2)
    while m2 < 1:
        y2, m2 = y2 - 1, m2 + 12
    return f"{y2}-{m2:02d}"


def effective_day(month: str, days, dl: dict) -> str:
    """M 月營收「當天成交也不偷看」的第一個交易日＝D 的下一個交易日"""
    y, m = int(month[:4]), int(month[5:7]) + 1
    if m > 12:
        y, m = y + 1, 1
    D = _deadline(f"{y}-{m:02d}", dl)
    days = sorted(days) if not isinstance(days, list) else days
    i = bisect.bisect_right(days, D)
    return days[i] if i < len(days) else f"{y}-{m:02d}-31"
