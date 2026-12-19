#!/usr/bin/env python3
"""
當沖空單（85g、漲停隔日黑K、空族群弱勢）最近 N 個交易日「隔天放空」那天要補的 1 分 K 清單
→ [[日期, 代號, 前一天收盤(原始價)], ...]，給 fetch_intraday_1m.py --need 用（每週復盤先補，重播才能用 09:05／09:20 進場，dt_entry.py）
訊號＝research_live_sop 的上線參數＋開盤跳空區間；也加上實盤推薦（data/strategy/daytrade_journal.json）
已經在 intraday_1m 的會由 fetch_intraday_1m.py 自己跳過
用法：python scripts/intraday_need_dt.py --recent 25 --out 清單檔
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dt_entry as DE  # noqa: E402
import research_live_sop as L  # noqa: E402
import research_scorecard as SC  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--recent", type=int, default=25)
    ap.add_argument("--out", required=True)
    x = ap.parse_args()
    days = SC.all_days()
    lo = days[-x.recent] if len(days) >= x.recent else days[0]
    px = SC.px()
    need = set()
    for name in [k for k, m in DE.ENTRY_M.items() if m]:
        spec = L.JOBS[name][0]
        for t, c, i, glo, ghi in L._sigs(name, spec.params)[0]:
            d = px[c]
            if i + 1 >= len(d) or d[i + 1][0] < lo:
                continue
            gap = (d[i + 1][1] / d[i][4] - 1) * 100
            if glo <= gap < ghi:
                need.add((d[i + 1][0], c))
    raw = {}
    for f in sorted((SC.DATA / "daily").glob("20*.json")):
        if f.stem >= lo[:4]:
            raw[f.stem] = (json.loads(f.read_text(encoding="utf-8")).get("q") or {})
    j = json.loads((SC.DATA / "strategy" / "daytrade_journal.json").read_text(encoding="utf-8")) if (SC.DATA / "strategy" / "daytrade_journal.json").exists() else {}
    for d, day in j.items():
        if d >= lo:
            for k, picks in (day.get("picks") or {}).items():
                if DE.ENTRY_M.get(k):
                    need |= {(d, p["code"]) for p in picks}
    out = []
    ds = sorted(raw)
    for d, c in need:
        prev = [p for p in ds if p < d]
        pc = (raw[prev[-1]].get(c) or [None] * 6)[5] if prev else None
        if pc:
            out.append([d, c, pc])
    out.sort(reverse=True)
    Path(x.out).write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out)} 個 → {x.out}")


if __name__ == "__main__":
    main()
