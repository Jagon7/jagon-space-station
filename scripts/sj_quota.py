#!/usr/bin/env python3
"""永豐行情流量：晚間抓取要留多少給隔天盤中（12/29 實測）
- 上限約 524 MB，每天下午 13:40～14:30 之間重置，不是 08:00。所以重置後用掉的，都算到隔天盤中。
- 快照、kbars、ticks 都會用流量；盤中逐筆訂閱推測是主要用量。用完以後快照只回空值，模擬單就進不了場。
- 下次重置前有盤（明天是交易日）就留 420 MB，否則留 30 MB。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

TPE = timezone(timedelta(hours=8))
DATA = Path(__file__).resolve().parents[1] / "data"   # 固定讀 repo 的 calendar.json（紙上追蹤會把 JSS_DATA_DIR 指到 /tmp，那裡沒有行事曆）
DAY_MB, IDLE_MB = 420.0, 30.0


def night_reserve(now=None) -> float:
    """晚間抓取的保留量（MB）"""
    now = now or datetime.now(TPE)
    nxt = (now + timedelta(days=1) if now.hour >= 14 else now).date()
    try:
        hol = set(json.loads((DATA / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    except (OSError, ValueError):
        hol = set()
    return IDLE_MB if nxt.weekday() >= 5 or nxt.isoformat() in hol else DAY_MB


def keep_bytes(now=None) -> float:
    return night_reserve(now) * 1e6


def low(api, log=print, what="") -> bool:
    """抓之前先看：剩餘低於保留量就回 True（並記一行），呼叫端不要再抓。
    12/29 夜盤補指數是「抓完一個月才檢查」，印了快用完還是多抓約 12 MB → 一律抓之前檢查"""
    try:
        left = api.usage().remaining_bytes
    except Exception as e:  # noqa: BLE001
        log(f"讀不到永豐流量（{type(e).__name__}），{what}先不抓")
        return True
    if left < keep_bytes():
        log(f"永豐流量剩 {left / 1e6:.0f} MB，低於要留給隔天盤中的 {night_reserve():.0f} MB，{what}不抓")
        return True
    return False
