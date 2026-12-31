#!/usr/bin/env python3
"""
股性黑K 訊號股 T 日的買超／賣超前 15 名分點（富邦 MoneyDJ 個股分點進出，公開頁；2021 起）。研究用，只在 Actions 抓
清單 data/research/blackk3/need_brokers.json：[[T 日, 代號], ...]
輸出 data/research/blackk3/brokers_<YYYY>.json.gz：{"日期|代號": {"b": [[分點, 買張, 賣張, 占成交%], ...], "s": [...]}}；查無資料 {"none": 1}
用法：python scripts/research_blackk3_brokers.py <起日> <迄日（不含）> [最多幾分鐘]；可中斷續抓
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_limitup_brokers import SITE, parse  # noqa: E402

OUTD = Path(__file__).resolve().parent.parent / "data" / "research" / "blackk3"


def main():
    lo, hi, mins = sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 270
    todo = sorted((x for x in json.loads((OUTD / "need_brokers.json").read_text()) if lo <= x[0] < hi), reverse=True)
    have: dict = {}
    for y in {d[:4] for d, _ in todo}:
        p = OUTD / f"brokers_{y}.json.gz"
        have[y] = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
    todo = [x for x in todo if f"{x[0]}|{x[1]}" not in have[x[0][:4]]]
    print("待抓", len(todo), flush=True)
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0"
    dirty, t0, bad = set(), time.time(), 0

    def save():
        for y in dirty:
            (OUTD / f"brokers_{y}.json.gz").write_bytes(gzip.compress(json.dumps(have[y], ensure_ascii=False, separators=(",", ":")).encode()))
        dirty.clear()

    for i, (d, c) in enumerate(todo):
        if time.time() - t0 > mins * 60:
            print("時間到", flush=True)
            break
        try:
            r = s.get(f"{SITE}/z/zc/zco/zco.djhtm", params={"a": c, "e": d, "f": d}, timeout=30)
            r.raise_for_status()
            txt = r.content.decode("cp950", "replace")
            bad = 0
        except requests.RequestException as e:
            bad += 1
            print(d, c, "失敗", e, flush=True)
            if bad >= 10:
                break
            time.sleep(10)
            continue
        if i == 0:      # 看頁面有沒有家數、合計
            print(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt))[-900:], flush=True)
        z = parse(txt)
        have[d[:4]][f"{d}|{c}"] = z if "none" in z else {k: [[q[0], q[2], q[3], q[5]] for q in z[k]] for k in "bs"}
        dirty.add(d[:4])
        if i % 500 == 499:
            save()
            print(i + 1, d, f"{time.time() - t0:.0f} 秒", flush=True)
        time.sleep(0.5)
    save()
    print("完成", {y: len(v) for y, v in have.items()}, flush=True)


if __name__ == "__main__":
    main()
