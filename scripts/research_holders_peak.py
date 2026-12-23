#!/usr/bin/env python3
"""
大戶／散戶／股東人數能不能預測股票高點（2026-12-23 使用者，起因是經濟日報航海王、記憶體三雄的籌碼文章）

  python scripts/research_holders_peak.py fill [--minutes 75]
      補集保官方查詢（qryStock，最近約 52 週）缺的格子：曾經進過「當週成交值前 300 名」的股票，其他週也要有，
      不然剛變熱門的股票（最需要看的）沒有 4～13 週前的資料可以比。先補每 4 週一格，再補中間的週。
      → data/research/holders_peak/fill.json.gz {資料日: {代號: [股東人數, 千張%, 400張以上%, 50張以下%, 千張人數, 集保總股數]}}
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "data" / "research" / "holders_peak"
FILL = OUT / "fill.json.gz"
FULL_FROM = "2026-10-08"      # 這週起 data/holders 有全市場


def _dump(p: Path, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), mtime=0))


def _load(p: Path) -> dict:
    return json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}


def fill(minutes: float):
    import fetch_holders as FH
    import research_holders_whale as W
    w, doc = W.weeks(), _load(FILL)
    tok, dates = FH.qry_session()
    state = {"tok": tok, "first": dates[0]}
    ds = list(w)
    pool = sorted({c for d in ds if d < FULL_FROM for c in w[d]})
    order = [d for k in (0, 2, 1, 3) for i, d in enumerate(ds) if i % 4 == k]
    end, n, miss = time.time() + minutes * 60, 0, 0
    for d in order:
        wk = d.replace("-", "")
        if wk not in dates:
            continue
        cur = doc.setdefault(d, {})
        for c in pool:
            if c in w[d] or c in cur:
                continue
            if time.time() > end or miss > 40:
                _dump(FILL, doc)
                print(f"停止：抓了 {n} 筆，連續沒資料 {miss}", flush=True)
                return
            lv = FH.qry(c, wk, state, raw=True)
            if lv:
                cur[c] = FH.summarize({k: (x[0], x[2]) for k, x in lv.items()}) + [int(lv.get(17, (0, 0, 0))[1])]
                n, miss = n + 1, 0
            else:
                cur[c] = None       # 那週還沒掛牌
                miss += 1
            time.sleep(0.6)
        _dump(FILL, doc)
        print(d, len(cur), f"累計 {n}", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["fill"]:
        fill(float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 75)
