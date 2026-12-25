#!/usr/bin/env python3
"""
族群弱勢換成「一檔一個主要業務」後，新名單缺的 1 分 K 清單（2026-12-25；給 fetch_intraday_1m.py 補抓）
2020-03 起、隔天開高在 0～3% 內（會進場）、intraday_1m 還沒有的才列；格式 [[交易日, 代號, 前一天收盤], ...] 新到舊
輸出 data/research/round7/need_1m_main.json。用法（Actions study，要 yahoo_adj）：python scripts/research_main_need.py
接著 research.yml job=intraday_main 抓，再重跑 research_scorecard.py、research_dt_besttime.py
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as S  # noqa: E402


def main():
    px, want = S.px(), {}
    for _, c, i, lo, hi in S.sig_gweak(S.params()):
        d = px[c]
        if i + 1 < len(d) and d[i + 1][0] >= "2020-03" and S.short(d, i, lo, hi) is not None:
            want[(d[i + 1][0], c)] = d[i][4]
    have = set()
    for ym in sorted({d[:7] for d, _ in want}):
        f = S.DATA / "research" / "intraday_1m" / f"{ym}.json.gz"
        if f.exists():
            have |= set(json.loads(gzip.decompress(f.read_bytes())))
    need = sorted(([d, c, p] for (d, c), p in want.items() if f"{d}|{c}" not in have), reverse=True)
    out = S.DATA / "research" / "round7" / "need_1m_main.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(need, separators=(",", ":")), encoding="utf-8")
    print(f"會進場 {len(want)} 筆，已有 1 分 K {len(want) - len(need)} 筆，要補 {len(need)} 筆")


if __name__ == "__main__":
    main()
