#!/usr/bin/env python3
"""
早盤力竭反轉往前回測要補的 1 分 K 清單 → data/research/intraday_need_exhaust.json [[日期, 代號, 前一天收盤(原始價)], ...]
候選跟 research_scorecard.exhaust_trades 一樣（build_exhaust）：
  A 散戶擁擠＝週轉前 50、當沖比 ≥ 60%、收漲沒漲停、收紅K；B 高週轉＝週轉前 20、當沖比 ≥ 30%
  → 隔天（要抓 1 分 K 的那天）
期間：永豐 1 分 K 歷史起點 2020-03-02 ～ 主清單起點（intraday_need.py FROM）前一天；新到舊排，抓到一半也是連續的一段
已經在 intraday_1m 的會由 fetch_intraday_1m.py 自己跳過
用法：python scripts/intraday_need_exhaust.py
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import intraday_need as IN  # noqa: E402
import research_crowd_short as cs  # noqa: E402
import research_scorecard as SC  # noqa: E402

SJ_FROM = "2020-03-02"
OUT = SC.DATA / "research" / "intraday_need_exhaust.json"


def main():
    byd = defaultdict(list)
    for r in cs.rows_all():
        if SJ_FROM <= r["n"] < IN.FROM and r["turn"] and r["dt"] is not None:
            byd[r["d"]].append(r)
    raw = {c: {x[0]: x[4] for x in d} for c, d in SC.px().items()}
    need = set()
    for d, xs in byd.items():
        xs.sort(key=lambda r: -r["turn"])
        for k, r in enumerate(xs, 1):
            a = k <= 50 and r["dt"] >= 60 and 0 < r["ret"] < 9.5 and not r["black"]
            b = k <= 20 and r["dt"] >= 30
            pc = raw.get(r["code"], {}).get(d)
            if (a or b) and pc:
                need.add((r["n"], r["code"], pc))
    out = sorted(need, key=lambda x: (x[0], x[1]), reverse=True)
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"{len(out)} 個（{out[-1][0]}～{out[0][0]}）→ {OUT}")


if __name__ == "__main__":
    main()
