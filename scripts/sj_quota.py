#!/usr/bin/env python3
"""永豐行情流量：晚間抓取要留多少給隔天盤中（12/29 實測）
- 上限約 524 MB，每天下午 13:40～14:30 之間重置，不是 08:00。所以重置後用掉的，都算到隔天盤中。
- 快照、kbars、ticks 都會用流量；盤中逐筆訂閱推測是主要用量。用完以後快照只回空值，模擬單就進不了場。
- 下次重置前有盤（明天是交易日）就留 420 MB，否則留 30 MB。
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

TPE = timezone(timedelta(hours=8))
DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parents[1] / "data"))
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
