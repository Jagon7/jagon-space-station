#!/usr/bin/env python3
"""
當沖進場優化：抽樣看 09:01～09:20 每分鐘開始時的真實買一、賣一（永豐歷史逐筆，只查行情、不下單）
目的：1 分 K 開盤價看起來 09:01 空比 09:05 好，要確認扣掉實際買賣價差之後還好不好
  need  本機：每個策略抽 quota 筆（樣本內外各半，固定亂數種子）→ data/research/dtentry/need_quotes.json
  fetch Actions：→ data/research/dtentry/quotes.json：{日期|代號: [[分鐘, 買一, 賣一, 該分鐘第一筆成交價], …]}
"""
from __future__ import annotations

import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
OUTD = Path(__file__).resolve().parent.parent / "data" / "research" / "dtentry"
MINS = (1, 2, 3, 5, 10, 20)


def need(quota=90):
    import research_dtentry as R
    rnd, out = random.Random(7), set()
    for k in "LGWAHTV":
        q = R.load(k)
        q = q[q.m5.notna()]
        for a, b in (R.IS, R.OOS):
            xs = sorted({(d, c) for d, c in zip(q.d, q.c) if a <= d <= b})
            out |= set(rnd.sample(xs, min(len(xs), quota // 2)))
    L = sorted(out)
    rnd.shuffle(L)
    (OUTD / "need_quotes.json").write_text(json.dumps(L))
    print(len(L))


def fetch(limit_s=3000):
    import shioaji as sj
    from fetch_tx_night import sj_login
    f = OUTD / "quotes.json"
    out = json.loads(f.read_text()) if f.exists() else {}
    api, t0, bad = sj_login(), time.time(), 0
    for n, (d, c) in enumerate(json.loads((OUTD / "need_quotes.json").read_text())):
        if f"{d}|{c}" in out:
            continue
        if time.time() - t0 > limit_s or bad > 20:
            break
        try:
            k = api.ticks(contract=api.Contracts.Stocks[c], date=d, query_type=sj.TicksQueryType.RangeTime, time_start="09:00:00", time_end="09:20:30")
        except Exception as ex:  # noqa: BLE001
            bad += 1
            print(d, c, repr(ex)[:120])
            continue
        rows = []
        for ts, px, b, a in zip(k.ts, k.close, k.bid_price, k.ask_price):
            t = datetime.fromtimestamp(ts / 1e9, timezone.utc)
            rows.append(((t.hour - 9) * 60 + t.minute + t.second / 60, float(px), float(b), float(a)))
        q = []
        for m in MINS:
            pre, post = [r for r in rows if r[0] < m], [r for r in rows if r[0] >= m]
            if pre and post:
                q.append([m, pre[-1][2], pre[-1][3], post[0][1]])
        out[f"{d}|{c}"] = q
        if n % 100 == 0:
            u = api.usage()
            print(n, "剩", round(u.remaining_bytes / 1e6), "MB", flush=True)
            if u.remaining_bytes < 80e6:
                break
        time.sleep(0.05)
    f.write_text(json.dumps(out, separators=(",", ":")))
    print("報價", len(out))
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    {"need": need, "fetch": fetch}[sys.argv[1]]()
