#!/usr/bin/env python3
"""
加權指數（TSE）與櫃買指數（OTC）盤中 1 分 K 含成交量（永豐 Shioaji api.kbars，只查行情）
→ data/market/index_vol/<YYYY-MM>.json {日期: {"tse": [[分, 開, 高, 低, 收, 量], ...], "otc": [...]}}；分＝09:00 起第幾分鐘
用途：台指期「開盤力竭反轉」看現貨大盤量能（research_tx_exhaust.py）
用法：python scripts/fetch_index_vol_sj.py [--since 2020-03-01] [--minutes 20]（新到舊，一次查一個月，已有的月份不重抓）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_tx_night import DATA, TPE, log, sj_login  # noqa: E402

OUT = DATA / "market" / "index_vol"


def load(ym):
    try:
        return json.loads((OUT / f"{ym}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def pick(group, names, codes):
    items = [group[c] if isinstance(c, str) else c for c in group]
    nm = lambda c: str(getattr(c, "name", "") or "")  # noqa: E731
    return next((c for c in items if nm(c) in names), None) or next((c for c in items if getattr(c, "code", "") in codes), None), items


def by_day(k):
    out = {}
    for ts, o, h, l, c, v in zip(k.ts, k.Open, k.High, k.Low, k.Close, k.Volume):
        tm = datetime.fromtimestamp(ts / 1e9, timezone.utc)
        m = (tm.hour - 9) * 60 + tm.minute
        if 0 <= m <= 271 and c:
            out.setdefault(tm.date().isoformat(), []).append([m, float(o), float(h), float(l), float(c), float(v)])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2020-03-01")
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()
    if not os.environ.get("SHIOAJI_API_KEY"):
        log("沒有永豐金鑰，略過")
        return 0
    deadline = time.time() + a.minutes * 60
    api = sj_login()
    tse, items = pick(api.Contracts.Indexs.TSE, ("發行量加權股價指數", "加權指數", "臺灣加權指數"), ("001", "TSE001"))
    otc, oitems = pick(api.Contracts.Indexs.OTC, ("櫃買指數", "櫃檯買賣指數", "櫃買綜合指數", "OTC指數"), ("101", "OTC101"))
    log(f"TSE {getattr(tse, 'code', None)} {getattr(tse, 'name', None)}；OTC {getattr(otc, 'code', None)} {getattr(otc, 'name', None)}")
    if not otc:
        log("OTC 指數候選：" + str([(getattr(c, 'code', ''), getattr(c, 'name', '')) for c in oitems][:15]))
    if not tse:
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    cur = datetime.now(TPE).date().replace(day=1)
    stop = date.fromisoformat(a.since)
    shift = None
    while cur >= stop and time.time() < deadline:
        ym = cur.isoformat()[:7]
        e = (cur.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        doc = load(ym)
        if len(doc) >= 15 and ym != datetime.now(TPE).strftime("%Y-%m"):
            cur = (cur - timedelta(days=1)).replace(day=1)
            continue
        if __import__("sj_quota").low(api, log, "指數成交量 1 分 K "):
            break
        s0 = max(cur, date.fromisoformat(max(doc)) + timedelta(days=1)) if doc else cur   # 本月已有的不重抓
        if s0 > min(e, datetime.now(TPE).date()):
            cur = (cur - timedelta(days=1)).replace(day=1)
            continue
        t = by_day(api.kbars(contract=tse, start=s0.isoformat(), end=e.isoformat()))
        o = by_day(api.kbars(contract=otc, start=s0.isoformat(), end=e.isoformat())) if otc else {}
        if not t:
            log(f"{ym}：沒有資料，停止")
            break
        if shift is None:
            firsts = sorted(min(b[0] for b in v) for v in t.values())
            shift = 1 if firsts[len(firsts) // 2] == 1 else 0
            log(f"K 棒時間：{'結束時間，往前移 1 分' if shift else '開始時間'}")
        for d, bars in t.items():
            if len(bars) < 200:
                continue
            doc[d] = {"tse": [[b[0] - shift] + b[1:] for b in bars],
                      "otc": [[b[0] - shift] + b[1:] for b in o.get(d, [])]}
        (OUT / f"{ym}.json").write_text(json.dumps(dict(sorted(doc.items())), separators=(",", ":")), encoding="utf-8")
        u = api.usage()
        log(f"{ym}：{len(doc)} 天（剩 {u.remaining_bytes / 1e6:.0f} MB）")
        if u.remaining_bytes < __import__("sj_quota").keep_bytes():   # 隔天有盤留 420 MB 給盤中（12/29 起）
            break
        cur = (cur - timedelta(days=1)).replace(day=1)
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
