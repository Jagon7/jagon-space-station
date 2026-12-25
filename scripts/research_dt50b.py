#!/usr/bin/env python3
"""
當沖第二輪（63 個新想法）的流程；研究用、只算不下單。過關標準：docs/research/dt50/second/gate.md（看結果前寫死）
  prereg               登記表 → docs/research/dt50/second/prereg.md
  scan [代號…]         Actions：A 組樣本內（2014-07～2019-12），對照、股池、成本全部沿用第一輪 research_dt50.py
  attack 代號…         Actions：樣本內攻防
  need／oos 代號…      Actions：訊號清單、樣本外（只看一次）
  early 代號…          Actions：2012～2014-06 往前驗證（第一輪沒碰過；當時還不能先賣後買、漲跌幅 7%，只看現象在不在）
輸出 data/research/dt50/second/
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50 as Q  # noqa: E402
import research_dt50b_ideas as S  # noqa: E402

I = Q.I
OUTD, DOCD = Q.ROOT / "data" / "research" / "dt50" / "second", Q.ROOT / "docs" / "research" / "dt50" / "second"
Q.OUTD = OUTD


def prereg():
    DOCD.mkdir(parents=True, exist_ok=True)
    L = ["# 當沖第二輪登記表（看結果之前寫死，2026-12-26）", "", f"共 **{len(S.ORDER)}** 個新想法，每個一組規則、一組門檻。T＝訊號日，T+1＝交易日。過關標準見 [gate.md](gate.md)。",
         "「線索」＝靈感來自第一輪看過 2020 年後資料的發現，樣本外可信度低。", ""]
    cat = None
    for k in S.ORDER:
        v = I.IDEAS[k]
        if v["cat"] != cat:
            cat = v["cat"]
            L += ["", f"## {cat}", "", "| 代號 | 方向 | 名稱 | 規則 | 誰虧錢給你、為什麼還在、何時失效 | 線索 |", "|---|---|---|---|---|---|"]
        L.append(f"| {k} | {'空' if v['side'] < 0 else '多' if v['side'] > 0 else '多空'} | {v['name']} | {v['rule']}{'；T+1 開平高、T 日沒漲停才空' if v.get('reb') else ''} | {v['econ']} | {'是' if v.get('clue') else ''} |")
    (DOCD / "prereg.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(len(S.ORDER))


def early(only):
    """往前驗證：同一套規則，2012-01～2014-06（股池、對照相同；不排除「能不能先賣後買」以外的條件）"""
    Q.setup()
    Q.START = "2012-01-01"
    for x in ("BM", "BML", "GR", "NS"):
        I.X.pop(x, None)
    for k in only:
        pk, m = Q.picks(k)
        s, _ = Q.summarize(k, pk, "2012-01-01", "2014-06-30")
        print(k, I.IDEAS[k]["name"], {a: round(b, 3) if isinstance(b, float) else b for a, b in s.items() if a != "yearly"}, flush=True)


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    A = a or [k for k in S.ORDER if k.startswith("BA")]
    {"prereg": prereg, "scan": lambda: Q.scan(A), "attack": lambda: Q.attack(a), "need": lambda: Q.need(a), "early": lambda: early(a)}[c]()
