#!/usr/bin/env python3
"""
早盤拉抬是散戶還是法人（research_exflow.py）的資料：在 GitHub Actions 跑，只查行情、不下單
  need     本機：力竭訊號清單（早盤力竭優先、其他黑K策略其次，各自固定亂數排序，抓到一半也不偏）→ need.json
  ticks    永豐歷史逐筆 09:00～進場後 6 分鐘 → ticks/<批>.json.gz {日期|代號: [[毫秒差, 價, 張, 方向], …]}；方向 1 外盤、2 內盤、0 不明
  brokers  富邦公開頁：訊號日買超／賣超前 15 名分點 → brokers.json.gz
  bars     orderflow_ticks 的 Actions 快取（成交前 100 大、5 分鐘內外盤）→ bars.json.gz，只留 09:45 前
"""
from __future__ import annotations

import glob
import gzip
import json
import os
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
OUTD = Path(__file__).resolve().parent.parent / "data" / "research" / "exflow"


def rd(p):
    return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}


def wr(p, o):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode()))


def need(_):
    import pandas as pd
    import research_dtentry as R
    D = pd.read_pickle(R.SIM)
    D = D[D.ks.str.contains("[GWAHVTX]") & D.ex45.notna()]
    rnd, out = random.Random(11), []
    for m in (D.ks.str.contains("X"), ~D.ks.str.contains("X")):
        q = [[d, c, int(t)] for d, c, t in zip(D.d[m], D.c[m], D.t_ex45[m])]
        rnd.shuffle(q)
        out += q
    (OUTD / "need.json").write_text(json.dumps(out, separators=(",", ":")))
    print(len(out))


def closed():
    """交易日 07:58～13:36 不抓永豐（流量留給盤中）"""
    t = datetime.fromtimestamp(time.time() + 8 * 3600, timezone.utc)
    return t.weekday() < 5 and 7 * 60 + 58 <= t.hour * 60 + t.minute <= 13 * 60 + 36


def ticks(a):
    """a[0]＝最多幾檔、a[1]＝流量剩多少 MB 就停"""
    import shioaji as sj
    from fetch_tx_night import sj_login
    lim, reserve = int(a[0]), float(a[1])
    have = set()
    for f in glob.glob(str(OUTD / "ticks" / "*.json.gz")):
        have |= set(rd(Path(f)))
    todo = [x for x in json.loads((OUTD / "need.json").read_text()) if f"{x[0]}|{x[1]}" not in have][:lim]
    if closed():
        return print("盤中時段不抓")
    api = sj_login()
    u0 = api.usage()
    print(f"已有 {len(have)}，要抓 {len(todo)}；流量已用 {u0.bytes / 1e6:.0f}／{u0.limit_bytes / 1e6:.0f} MB", flush=True)
    out, bad, t0 = {}, 0, time.time()
    for n, (d, c, t) in enumerate(todo):
        if n % 25 == 0:
            r = api.usage().remaining_bytes / 1e6
            if n % 100 == 0:
                print(n, "剩", round(r), "MB", round(time.time() - t0), "秒", flush=True)
            if r < reserve:
                break
        if bad > 20 or closed():
            break
        e = t + 6
        try:
            k = api.ticks(contract=api.Contracts.Stocks[c], date=d, query_type=sj.TicksQueryType.RangeTime, time_start="09:00:00", time_end=f"09:{e:02d}:00")
        except Exception as ex:  # noqa: BLE001
            bad += 1
            print(d, c, repr(ex)[:120])
            continue
        base = datetime.fromisoformat(d + "T09:00:00").replace(tzinfo=timezone.utc).timestamp() * 1000
        rows, p = [], 0
        for ts, px, v, b, s, tt in zip(k.ts, k.close, k.volume, k.bid_price, k.ask_price, k.tick_type):
            ms = round(ts / 1e6 - base)
            side = int(tt) if tt in (1, 2) else 1 if s and px >= s else 2 if b and px <= b else 0
            rows.append([ms - p, float(px), int(v), side])
            p = ms
        out[f"{d}|{c}"] = rows
        if n < 3:
            print(d, c, len(rows), rows[:4], rows[-1:], {x: list(k.tick_type).count(x) for x in (0, 1, 2)}, flush=True)
        time.sleep(0.05)
    u = api.usage()
    if out:
        wr(OUTD / "ticks" / f"{datetime.now().strftime('%m%d%H%M')}.json.gz", out)
    print(f"本次 {len(out)}，空的 {sum(not v for v in out.values())}，用掉 {(u.bytes - u0.bytes) / 1e6:.0f} MB，剩 {u.remaining_bytes / 1e6:.0f} MB")
    sys.stdout.flush()
    os._exit(0)


def brokers(a):
    import fetch_limitup_brokers as B
    import requests
    p = OUTD / "brokers.json.gz"
    out, bad, s, t0 = rd(p), 0, requests.Session(), time.time()
    for d, c, _ in json.loads((OUTD / "need.json").read_text())[:int(a[0])]:
        k = f"{d}|{c}"
        if k in out or d < "2021":
            continue
        if time.time() - t0 > 3 * 3600 or bad > 20:
            break
        try:
            r = s.get(f"{B.SITE}/z/zc/zco/zco.djhtm", params={"a": c, "e": d, "f": d}, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            r = B.parse(r.content.decode("big5", "ignore"))
        except Exception as ex:  # noqa: BLE001
            bad += 1
            print(k, repr(ex)[:120])
            time.sleep(3)
            continue
        out[k] = r
        if len(out) % 200 == 0:
            print(len(out), k, flush=True)
            wr(p, out)
        time.sleep(0.8)
    wr(p, out)
    print("分點", len(out), "沒資料", sum("none" in v for v in out.values()))


def bars(_):
    out = {}
    for f in sorted((Path.home() / ".cache" / "jss-orderflow").glob("20*.json")):
        for c, b in json.loads(f.read_text()).items():
            if c[0] != "_" and b:
                out[f"{f.stem}|{c}"] = [x for x in b if x[0] < 9] + [["全天", sum(x[3] for x in b), sum(x[4] for x in b), sum(x[5] for x in b), sum(x[6] for x in b), sum(x[8] for x in b)]]
    wr(OUTD / "bars.json.gz", out)
    print("5 分鐘內外盤", len(out))


if __name__ == "__main__":
    {"need": need, "ticks": ticks, "brokers": brokers, "bars": bars}[sys.argv[1]](sys.argv[2:])
