#!/usr/bin/env python3
"""
13:15 看到的價格 ÷ 當天收盤價（1 分 K 算的），給策略總表的「13:15 判斷、當天收盤買」用
清單：data/research/entry_timing/need_1m.json（research_entry_timing.py need 產生：盤中可能成立的日子，2020-03 起）
輸出 data/research/entry_timing/px1315.json {"日期|代號": 比值}；沒有 1 分 K 的不寫，用的人要自己退回收盤價
用法：python scripts/research_px1315.py
"""
from __future__ import annotations

import gzip
import json
import os
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
D = DATA / "research" / "entry_timing"


def month(a):
    ym, keys = a
    f = DATA / "research" / "intraday_1m" / f"{ym}.json.gz"
    if not f.exists():
        return {}
    doc, out = json.loads(gzip.decompress(f.read_bytes())), {}
    for k in keys:
        v = doc.get(k)
        if not v or not v[1] or v[1][-1][0] < 250:
            continue
        b = [x for x in v[1] if x[0] <= 254]                     # 254＝13:14 那根的收盤＝13:15 看到的價
        if b:
            out[k] = round((1 + b[-1][4] / 1e4) / (1 + v[1][-1][4] / 1e4), 5)
    return out


def main():
    by = defaultdict(list)
    for d, c, _ in json.loads((D / "need_1m.json").read_text(encoding="utf-8")):
        by[d[:7]].append(f"{d}|{c}")
    out = {}
    with Pool(2) as p:
        for x in p.imap_unordered(month, by.items()):
            out.update(x)
    (D / "px1315.json").write_text(json.dumps(dict(sorted(out.items())), separators=(",", ":")), encoding="utf-8")
    print("清單", sum(map(len, by.values())), "有 13:15 價", len(out))


if __name__ == "__main__":
    main()
