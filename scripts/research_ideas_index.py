#!/usr/bin/env python3
"""
每日研究結果索引（給網站「每日研究」頁與 Telegram 摘要用；2026-12-19 使用者要求每日研究結果上網頁＋推播）

讀 docs/research/ideas/README.md 的「已測想法索引」表、docs/research/phenomena/*.md 的現象掃描報告，
輸出 data/research/ideas/index.json：
  {"updatedAt", "days": [{"date", "items": [{"kind", "idea", "verdict", "summary", "doc"}]}],   # 新到舊
   "phenomena": [{"event", "title", "doc", "updated"}]}
判定字串原樣保留（例：「小量試行（7／2）」「不建議（1／8）」）；網站、推播只顯示，不重算。
用法：python scripts/research_ideas_index.py
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
IDEAS = ROOT / "docs" / "research" / "ideas"
PHEN = ROOT / "docs" / "research" / "phenomena"
OUT = DATA / "research" / "ideas" / "index.json"
LINK = re.compile(r"[（(]?\[(?:報告|report)\]\(([^)]+)\)[）)]?")


def rows() -> list:
    out = []
    for line in (IDEAS / "README.md").read_text(encoding="utf-8").splitlines():
        if not re.match(r"^\| 20\d\d-\d\d-\d\d \|", line):
            continue
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) < 5:
            continue
        summ = c[4]
        m = LINK.search(summ)
        doc = f"docs/research/ideas/{m.group(1)}" if m else None
        out.append({"date": c[0], "kind": c[1], "idea": c[2], "verdict": c[3].replace("**", ""),
                    "summary": LINK.sub("", summ).strip(), "doc": doc})
    return out


def phenomena() -> list:
    out = []
    for f in sorted(PHEN.glob("*.md")):
        head = f.read_text(encoding="utf-8").splitlines()[:1]
        out.append({"event": f.stem, "title": head[0].lstrip("# ").strip() if head else f.stem, "doc": f"docs/research/phenomena/{f.name}"})
    return out


def main():
    days = {}
    for r in rows():
        days.setdefault(r.pop("date"), []).append(r)
    res = {"updatedAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes"),
           "days": [{"date": d, "items": days[d]} for d in sorted(days, reverse=True)],
           "phenomena": phenomena()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {OUT}（{len(res['days'])} 天、{sum(len(x['items']) for x in res['days'])} 筆、現象 {len(res['phenomena'])} 個）")


if __name__ == "__main__":
    main()
