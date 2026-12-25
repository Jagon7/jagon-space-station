#!/usr/bin/env python3
"""
波段第二輪（swing51）用的公開歷史資料（只在 GitHub Actions 跑；只讀公開網頁、不用任何密鑰）
  probe   先看每個來源的欄位、最早有哪一年
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_fundamentals as FF  # noqa: E402
import fetch_strategy as FS  # noqa: E402
import research_swing50_fetch as F0  # noqa: E402

OUT = FS.DATA_DIR / "research" / "swing51"
TW, TP = F0.TW, F0.TP
UA = {"User-Agent": "Mozilla/5.0"}


def show(tag, j, k=2):
    ts = F0.tables(j)
    print(f"## {tag}：", "沒資料" if not ts else "", flush=True)
    for t in ts[:3]:
        d = t.get("data") or []
        print("  ", len(d), "列", t.get("title"), t.get("fields"), d[:k], flush=True)
    time.sleep(2.5)


def probe():
    for d in ("20050104", "20080702", "20110104", "20130103", "20160104"):
        for p in ("rwd/zh/marginTrading/TWT93U", "rwd/zh/afterTrading/BWIBBU_d", "rwd/zh/block/BFIAUU", "rwd/zh/fund/T86", "rwd/zh/marginTrading/MI_MARGN"):
            show(f"{p} {d}", FS.get_json(TW + p, {"date": d, "selectType": "ALL", "response": "json"}), 1)
    for p, a in (("rwd/zh/marginTrading/BFI84U", {"startDate": "20160301", "endDate": "20160331"}), ("rwd/zh/marginTrading/BFI84U2", {"startDate": "20160301", "endDate": "20160331"}),
                 ("rwd/zh/marginTrading/TWT92U", {"date": "20160401"})):
        show(p, FS.get_json(TW + p, {**a, "response": "json"}))
    for d in ("2008/07/02", "2011/01/04", "2013/01/03", "2016/01/04"):
        for p in ("margin/sbl", "afterTrading/peQryDate", "blockTrade/day", "margin/balance"):
            show(f"{p} {d}", FS.get_json(TP + p, {"date": d, "response": "json"}), 1)
    for p in ("margin/term", "bulletin/term", "margin/stop"):
        show(p, FS.get_json(TP + p, {"startDate": "2016/03/01", "endDate": "2016/03/31", "date": "2016/03/15", "response": "json"}))
    for a in ("ajax_t163sb05", "ajax_t163sb20"):
        for y, q in (("102", "01"), ("108", "03")):
            try:
                page = FF.ajax(a, {"TYPEK": "sii", "year": y, "season": q})
                for t in re.findall(r"<table[^>]*hasBorder.*?</table>", page, re.S)[:6]:
                    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, re.S)
                    print(a, y, q, len(rows), FF.cells(rows[0], "th"), FF.cells(rows[1]), flush=True)
            except Exception as e:  # noqa: BLE001
                print(a, y, q, repr(e)[:200], flush=True)
            time.sleep(6)
    for q in ({"queryStartDate": "2012/07/02", "queryEndDate": "2012/07/31"}, {"queryStartDate": "2016/01/04", "queryEndDate": "2016/01/29"}):
        r = requests.post("https://www.taifex.com.tw/cht/3/largeTraderFutDown", data=q, headers=UA, timeout=120)
        t = r.content.decode("ms950", "replace").splitlines()
        print("largeTraderFut", r.status_code, len(t), t[:3], [x for x in t if ",CD" in x or "台積電" in x][:3], flush=True)
        time.sleep(3)
    for s in ("SOXX", "MU", "HG=F", "CL=F", "TWD=X", "TLT", "GLD", "00679B.TWO", "00631L.TW", "2330.TW", "6488.TWO", "^VIX"):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{s}", headers=UA, timeout=60, params={"period1": 946684800, "period2": int(time.time()), "interval": "1d"})
            x = r.json()["chart"]["result"][0]["timestamp"]
            print("yahoo", s, len(x), time.strftime("%Y-%m-%d", time.gmtime(x[0])), flush=True)
        except Exception as e:  # noqa: BLE001
            print("yahoo", s, repr(e)[:150], flush=True)


if __name__ == "__main__":
    {"probe": probe}[sys.argv[1]](*sys.argv[2:])
