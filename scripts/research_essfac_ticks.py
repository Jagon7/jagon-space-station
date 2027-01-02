#!/usr/bin/env python3
"""人氣王收紅（dt50b_a24）的小單比例：登記在 docs/research/essfac/prereg_all.md 最後一節。只查行情、不下單
  need   本機：[[進場日, 代號, 訊號日], …] 固定亂數排序 → data/research/essfac/a24_need.json（要 round7/px_*.npz）
  fetch  Actions：永豐歷史逐筆 → 只存各金額級距的買賣金額（不存逐筆）→ a24_flow.json.gz
         a＝T（進場當天 09:00～09:04，每筆約 0.1 MB）或 Y（訊號日整天，每筆約 2.5 MB）、最多幾筆、流量至少留幾 MB、最多幾分鐘
"""
from __future__ import annotations

import csv
import gzip
import json
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
RD = Path(__file__).resolve().parent.parent / "data" / "research"
NEED, FLOW = RD / "essfac" / "a24_need.json", RD / "essfac" / "a24_flow.json.gz"
EDGE = [0, 10, 30, 50, 100, 300, 500, 1000]   # 單筆金額級距（萬元），最後一格＝1,000 萬以上


def need(_):
    import numpy as np
    days = next(z["days"].astype(str).tolist() for z in (np.load(RD / "round7" / f"px_{i}.npz") for i in range(1, 5)) if "days" in z.files)
    at = {d: i for i, d in enumerate(days)}
    q = [[r["日期"], r["代號"], days[at[r["日期"]] - 1]] for r in csv.DictReader(open(RD / "reports" / "dt50b_a24_0905_trades.csv", encoding="utf-8-sig"))]
    random.Random(11).shuffle(q)
    NEED.write_text(json.dumps(q, separators=(",", ":")))
    print(len(q), q[:3])


def agg(ts, px, vol, side, base, end=None):
    """逐筆 → [各級距外盤買進金額, 各級距內盤賣出金額, 不分內外盤金額, 委託筆數]（萬元）；end＝只算到開盤後幾毫秒"""
    out = [[0.0] * len(EDGE), [0.0] * len(EDGE), 0.0, 0]
    cur, opened = None, False

    def put():
        nonlocal opened
        if cur and (not opened or cur[0] >= 265 * 60000):   # 開盤、收盤集合競價不是誰追誰，不分買賣
            opened = True
            out[2] += cur[2]
        elif cur:
            out[3] += 1
            if cur[1] in (1, 2):
                k = max(i for i, e in enumerate(EDGE) if cur[2] >= e)
                out[cur[1] - 1][k] += cur[2]
            else:
                out[2] += cur[2]
    for t, p, v, s in zip(ts, px, vol, side):
        ms = round(t / 1e6 - base)
        if end is not None and ms >= end:
            break
        amt = p * v / 10
        if cur and cur[0] == ms and cur[1] == s:
            cur[2] += amt
        else:
            put()
            cur = [ms, s, amt]
    put()
    return [[round(x, 1) for x in out[0]], [round(x, 1) for x in out[1]], round(out[2], 1), out[3]]


def closed():
    """交易日 07:58～13:40 不抓（流量留給盤中）"""
    t = datetime.now(timezone(timedelta(hours=8)))
    return t.weekday() < 5 and 478 <= t.hour * 60 + t.minute <= 820


def fetch(a):
    import shioaji as sj
    from fetch_tx_night import sj_login
    from sj_quota import night_reserve
    nm, lim, reserve, mins = a[0], int(a[1]), max(float(a[2]), night_reserve()), float(a[3])
    if closed():
        return print("盤中時段不抓")
    out = json.loads(gzip.decompress(FLOW.read_bytes())) if FLOW.exists() else {}
    todo = [x for x in json.loads(NEED.read_text()) if nm not in out.get(f"{x[0]}|{x[1]}", {})][:lim]
    api = sj_login()
    u0, t0, bad, new = api.usage(), time.time(), 0, 0
    print(f"已有 {len(out)}，要抓 {len(todo)}；流量已用 {u0.bytes / 1e6:.0f}／{u0.limit_bytes / 1e6:.0f} MB，留 {reserve:.0f} MB", flush=True)
    for n, (d, c, y) in enumerate(todo):
        if n % 10 == 0:
            r = api.usage().remaining_bytes / 1e6
            if n % 50 == 0:
                print(n, "剩", round(r), "MB", round(time.time() - t0), "秒", flush=True)
            if r < reserve:
                print("流量到下限，停")
                break
        if bad > 20 or closed() or time.time() - t0 > mins * 60:
            break
        day = y if nm == "Y" else d
        try:
            kw = dict(query_type=sj.TicksQueryType.AllDay) if nm == "Y" else dict(query_type=sj.TicksQueryType.RangeTime, time_start="09:00:00", time_end="09:05:00")
            k = api.ticks(contract=api.Contracts.Stocks[c], date=day, **kw)
            base = datetime.fromisoformat(day + "T09:00:00").replace(tzinfo=timezone.utc).timestamp() * 1000
            sd = [int(t) if t in (1, 2) else 1 if s and p >= s else 2 if b and p <= b else 0 for p, b, s, t in zip(k.close, k.bid_price, k.ask_price, k.tick_type)]
            rec = agg(k.ts, k.close, k.volume, sd, base, 300000 if nm == "T" else None)
            if n < 2:
                print(day, c, nm, len(k.ts), "筆", rec, flush=True)
        except Exception as ex:  # noqa: BLE001
            bad += 1
            print(d, c, repr(ex)[:120])
            continue
        if not rec[3]:      # 流量用完時只回空值、不報錯：不存，下次再抓
            bad += 1
            continue
        out.setdefault(f"{d}|{c}", {})[nm] = rec
        new += 1
        time.sleep(0.05)
    u = api.usage()
    FLOW.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode(), mtime=0))
    print(f"本次 {nm} {new}，共 {sum(nm in v for v in out.values())}；用掉 {(u.bytes - u0.bytes) / 1e6:.0f} MB，剩 {u.remaining_bytes / 1e6:.0f} MB；失敗 {bad}")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    {"need": need, "fetch": fetch}[sys.argv[1]](sys.argv[2:])
