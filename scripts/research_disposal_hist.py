#!/usr/bin/env python3
"""
歷史處置股名單（研究用；之前所有回測都寫「沒有歷史處置名單」，這支補上）
  上市：證交所 announcement/punish（查詢期間）；上櫃：櫃買中心 bulletin/disposal（查詢期間）；網址同 scripts/fetch_strategy.py
  每次查一季、間隔 3 秒；2012 起。抓不到的季寫進 missing，不補、不猜
輸出：data/research/disposal_hist.json
  {"asOf", "coverage": {"tw"|"tp": {季: 筆數}}, "missing": [...],
   "rows": [[市場, 代號, 公布日, 處置起日, 處置迄日, 撮合分鐘數（內文讀不到＝null）, 累計次數]]}
用法（只在 Actions 跑）：python scripts/research_disposal_hist.py
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_strategy as FS  # noqa: E402  （只用它的 get_json／period_of／code_of，不寫檔）

OUT = FS.DATA_DIR / "research" / "disposal_hist.json"
START_Y = 2012
NUM = {"二": 2, "三": 3, "五": 5, "十": 10, "十五": 15, "二十": 20, "二十五": 25, "三十": 30, "四十五": 45, "六十": 60, "九十": 90}
ROC = re.compile(r"^\s*(\d{2,3})[/.](\d{1,2})[/.](\d{1,2})\s*$")


def announce_of(row) -> str | None:
    """第一個「單獨一個日期」的欄位＝公布日期"""
    for cell in row[:4]:
        m = ROC.match(re.sub(r"<[^>]+>", " ", str(cell)))
        if m:
            y, mo, d = (int(x) for x in m.groups())
            return date(y + 1911, mo, d).isoformat()
    return None


def minutes_of(row) -> int | None:
    """處置內容「約每五分鐘撮合一次」→ 5"""
    txt = re.sub(r"<[^>]+>|\s", "", "".join(str(c) for c in row))
    m = re.search(r"每([一二三四五六七八九十\d]{1,4})分鐘", txt)
    if not m:
        return None
    return int(m.group(1)) if m.group(1).isdigit() else NUM.get(m.group(1))


def count_of(row) -> int | None:
    x = str(row[4]).strip() if len(row) > 4 else ""
    return int(x) if x.isdigit() else None


def query(mk: str, a: date, z: date):
    if mk == "tw":
        doc = FS.get_json("https://www.twse.com.tw/rwd/zh/announcement/punish",
                          {"startDate": a.strftime("%Y%m%d"), "endDate": z.strftime("%Y%m%d"), "response": "json"})
    else:
        doc = FS.get_json("https://www.tpex.org.tw/www/zh-tw/bulletin/disposal",
                          {"startDate": a.strftime("%Y/%m/%d"), "endDate": z.strftime("%Y/%m/%d"), "response": "json"})
    if doc is None:
        return None
    return doc.get("data") or (doc.get("tables") or [{}])[0].get("data") or []


def main():
    rows, cov, miss, shown = {}, {"tw": {}, "tp": {}}, [], set()
    today = date.today()
    for y in range(START_Y, today.year + 1):
        for q in range(4):
            a = date(y, q * 3 + 1, 1)
            z = date(y + (q == 3), (q * 3 + 3) % 12 + 1, 1)
            z = min(date.fromordinal(z.toordinal() - 1), today)
            if a > today:
                continue
            for mk in ("tw", "tp"):
                raw = query(mk, a, z)
                key = f"{y}Q{q + 1}"
                if raw is None:
                    miss.append(f"{mk} {key}")
                    continue
                if raw and mk not in shown:
                    shown.add(mk)
                    print("樣本", mk, json.dumps(raw[0], ensure_ascii=False)[:900], flush=True)
                n = 0
                for r in raw:
                    c, p = FS.code_of(r), FS.period_of(r)
                    if not c or not p:
                        continue
                    n += 1
                    rows[(mk, c, *p)] = [mk, c, announce_of(r), *p, minutes_of(r), count_of(r)]
                cov[mk][key] = n
                time.sleep(3)
        print(y, {m: sum(v for k, v in cov[m].items() if k.startswith(str(y))) for m in cov}, "缺", len(miss), flush=True)
    out = sorted(rows.values(), key=lambda r: (r[3], r[1]))
    OUT.write_text(json.dumps({"asOf": today.isoformat(), "coverage": cov, "missing": miss, "rows": out},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    from collections import Counter
    print("總筆數", len(out), "分鐘", Counter(r[5] for r in out), "沒公布日", sum(r[2] is None for r in out), "缺季", miss)


if __name__ == "__main__":
    main()
