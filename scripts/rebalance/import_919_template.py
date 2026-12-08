#!/usr/bin/env python3
"""
把使用者的 00919 計算範本（919做莊_YYMMx.xlsx）轉成 config/rebalance/919_template.json，
00919 預估在「資料日＝範本資料日」時，以下欄位以範本為準（使用者確認範本正確，2026/12）：
  近四季現金股利、Q3開了沒（TEJ 會把董事會決議不配息記 0，半年配／年配平攤口徑不同）
  累積前三季EPS成長率（TEJ 單季 EPS 是財報公告的單季數，且去年各季用重編後數字；公開資料只有原始公告的累計數）
  近四季稅後ROE（範本用常續性稅後淨利）、自由流通係數條件、自由流通量
用法：python scripts/rebalance/import_919_template.py <範本.xlsx>
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "config" / "rebalance" / "919_template.json"
COLS = {"ff_ok": "自由流通係數條件", "ff": "自由流通量", "roe": "近四季稅後ROE", "q3_open": "Q3開了沒",
        "div4q": "近四季現金股利", "eps_g": "累積前三季EPS成長率"}


def num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def main(path: str) -> int:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    px = list(wb["股價"].iter_rows(max_row=2, values_only=True))
    asof = next(x for x in px[1] if isinstance(x, datetime)).date().isoformat()
    rows = list(wb["919條件篩選(全版)"].iter_rows(values_only=True))
    h = list(rows[0])
    idx = {k: h.index(v) for k, v in COLS.items()}
    out = {}
    for r in rows[1:]:
        if not isinstance(r[0], str) or " " not in r[0]:
            continue
        code = r[0].split()[0]
        out[code] = {k: num(r[i]) for k, i in idx.items()}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"asof": asof, "source": Path(path).name, "imported": datetime.now().isoformat(timespec="minutes"),
                               "rows": out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{OUT}：資料日 {asof}，{len(out)} 檔")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
