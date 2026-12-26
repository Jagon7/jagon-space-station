#!/usr/bin/env python3
"""
動能輪動改法驗證（docs/research/verify3.md）：13:20 用永豐快照記一次觀察名單的價格，只看報價、只記錄，不推播、不下單
flow_live.py 啟動後呼叫 momo_px13.start(api, 今天, log)；名單 data/strategy/momo_px13_watch.json（前一晚 research_verify3.py run 寫，最多 200 檔）
→ data/strategy/momo_px13.json {days: {日期: {at, px: {代號: 價格}}}}；13:25 以後才拿到的不記；流量用完快照會回空值 → 那天沒有紀錄，晚上改用收盤價並標明
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
WATCH, OUT = DATA / "strategy" / "momo_px13_watch.json", DATA / "strategy" / "momo_px13.json"
TPE = timezone(timedelta(hours=8))
AT, END = (13, 20), (13, 25)


def codes_for(today: str) -> list[str]:
    """名單要是「上一個交易日」的才用"""
    import build_margin
    try:
        w = json.loads(WATCH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    known = sorted(f.stem for f in (DATA / "daily").glob("20*.json"))
    return w["codes"] if build_margin.add_trading_days(DATA, w["date"], 1, known) == today else []


def record(api, codes: list[str], today: str, now: datetime, log=print) -> int:
    if not AT <= (now.hour, now.minute) < END:
        log(f"動能輪動 13:20 價格：{now:%H:%M} 不在 13:20～13:25，不記")
        return 0
    cons = [k for k in (api.Contracts.Stocks[c] for c in codes) if k is not None]
    px = {s.code: float(s.close) for s in api.snapshots(cons) if s.close}
    if len(px) < len(cons) * 0.9:
        log(f"動能輪動 13:20 價格：{len(cons)} 檔只拿到 {len(px)} 檔，今天不記")
        return 0
    try:
        doc = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {"note": "動能輪動改法驗證用的 13:20 價格（docs/research/verify3.md），只記錄", "days": {}}
    doc["days"][today] = {"at": now.strftime("%H:%M:%S"), "px": px}
    OUT.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    log(f"動能輪動 13:20 價格：記 {len(px)} 檔")
    return len(px)


def start(api, today: str, log=print):
    codes = codes_for(today)
    if not codes:
        log("動能輪動 13:20 價格：沒有給今天的名單，不記")
        return None

    def loop():
        while (now := datetime.now(TPE)) and (now.hour, now.minute) < AT:
            time.sleep(5)
        try:
            record(api, codes, today, datetime.now(TPE), log)
        except Exception as e:  # noqa: BLE001
            log(f"動能輪動 13:20 價格失敗：{e}")
    th = threading.Thread(target=loop, daemon=True)
    th.start()
    log(f"動能輪動 13:20 價格：觀察 {len(codes)} 檔")
    return th
