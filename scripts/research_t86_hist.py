#!/usr/bin/env python3
"""
研究用：全市場個股三大法人每日買賣超歷史（上市：證交所 T86；上櫃：櫃買 insti/dailyTrade），2014-12-01 起（之前沒有拆自營商避險）
輸出 data/research/t86_hist/<年>.json.gz：{日期: {"tw": {代號: [外資, 投信, 自營自行, 自營避險]}, "tp": {...}}}（單位：張，四捨五入；四個都 0 的不存）
  外資＝外資及陸資＋外資自營商；某市場當天抓不到記 null（不是 0）
當天傍晚公布 → 最快隔天開盤能用。每次間隔 3 秒；在 GitHub Actions 跑（research.yml job=study）
用法：python scripts/research_t86_hist.py 2015 [2016 ...]
"""
from __future__ import annotations

import gzip
import json
import os
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUTD = DATA / "research" / "t86_hist"
START = "2014-12-01"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"}
CODE = re.compile(r"^[1-9]\d{3}$")


def lots(x) -> int:
    try:
        return round(float(str(x).replace(",", "").strip() or 0) / 1000)
    except ValueError:
        return 0


def get(url: str, params: dict):
    for i in range(4):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=60)
            return r.json()
        except (requests.RequestException, ValueError):
            time.sleep(15 * (i + 1))
    return None


def twse(d: str):
    j = get("https://www.twse.com.tw/rwd/zh/fund/T86", {"date": d.replace("-", ""), "selectType": "ALLBUT0999", "response": "json"})
    if j is None or j.get("stat") != "OK":
        return None
    t = (j.get("tables") or [j])[0]
    f = [re.sub(r"\s+", "", x) for x in t.get("fields") or []]
    fo = [i for i, x in enumerate(f) if "買賣超股數" in x and ("外陸資" in x or "外資自營商" in x)]
    tr = next((i for i, x in enumerate(f) if x.startswith("投信買賣超")), None)
    ds = next((i for i, x in enumerate(f) if "自營商買賣超" in x and "自行" in x), None)
    dh = next((i for i, x in enumerate(f) if "自營商買賣超" in x and "避險" in x), None)
    if not fo or None in (tr, ds, dh):
        print(d, "證交所欄位不認得", f, flush=True)
        return None
    return {str(r[0]).strip(): [sum(lots(r[i]) for i in fo), lots(r[tr]), lots(r[ds]), lots(r[dh])] for r in t.get("data") or []}


def tpex(d: str):
    j = get("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade", {"type": "Daily", "sect": "EW", "date": d.replace("-", "/"), "response": "json"})
    out = {}
    for t in (j or {}).get("tables") or []:
        for r in t.get("data") or []:
            if len(r) >= 24:        # 外資合計 10、投信 13、自營自行 16、自營避險 19
                out[str(r[0]).strip()] = [lots(r[i]) for i in (10, 13, 16, 19)]
    return out or None


def main():
    days_known = None
    try:                             # 交易日用加權指數日線
        days_known = {r[0] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"]}
    except OSError:
        pass
    OUTD.mkdir(parents=True, exist_ok=True)
    for y in sys.argv[1:]:
        p = OUTD / f"{y}.json.gz"
        doc = json.loads(gzip.decompress(p.read_bytes())) if p.exists() else {}
        d, n, t0 = date(int(y), 1, 1), 0, time.time()
        last = max(days_known) if days_known else ""
        while d.year == int(y) and d < date.today():
            s = d.isoformat()
            d += timedelta(days=1)
            if s < START or (s <= last and s not in days_known) or (s > last and date.fromisoformat(s).weekday() >= 5):
                continue
            old = doc.get(s) or {}
            if old.get("tw") and old.get("tp"):
                continue
            q = {}
            for k, fn in (("tw", twse), ("tp", tpex)):
                r = old.get(k) or fn(s)
                q[k] = None if r is None else {c: v for c, v in r.items() if CODE.match(c) and any(v)}
            if q["tw"] or q["tp"]:
                doc[s] = q
            n += 1
            if n % 50 == 0:
                print(s, n, f"{time.time() - t0:.0f}s", {k: len(v or {}) for k, v in q.items()}, flush=True)
                p.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), 9))
            time.sleep(3)
        p.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":"), sort_keys=True).encode(), 9))
        miss = [k for k, v in doc.items() if not v.get("tw") or not v.get("tp")]
        print(y, "共", len(doc), "天；缺一邊的", len(miss), miss[:10], f"{p.stat().st_size / 1e6:.1f}MB", flush=True)


if __name__ == "__main__":
    main()
