#!/usr/bin/env python3
"""
漲停隔日黑K × 券差／借券研究（研究用，只讀公開資料，不下單）

模式：
  probe  看證交所 TWT92U（標借）、TWT93U（借券賣出餘額）、櫃買 sbl 的欄位與歷史可得性（印出來）
用法：python scripts/research_lu_short.py probe
"""
from __future__ import annotations

import json
import sys
import time

import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"


def get(url, params):
    for i in range(3):
        try:
            r = S.get(url, params=params, timeout=60)
            print(f"  GET {url} {params} → {r.status_code} {len(r.content)}B", flush=True)
            if r.status_code == 200:
                return r.text
        except requests.RequestException as e:
            print(f"  失敗 {e!r}", flush=True)
        time.sleep(4 * (i + 1))
    return None


def show(txt):
    if not txt:
        print("  （沒有內容）")
        return
    try:
        d = json.loads(txt)
    except ValueError:
        print("  非 JSON：", txt[:500].replace("\n", " "))
        return
    print("  keys:", list(d)[:12], "stat:", d.get("stat"), "date:", d.get("date"))
    for t in (d.get("tables") or [d]):
        if not isinstance(t, dict):
            continue
        print("  title:", t.get("title"), "fields:", t.get("fields"))
        rows = t.get("data") or []
        print(f"  rows {len(rows)}")
        for r in rows[:4]:
            print("   ", r)


def probe():
    for d in ("20261218", "20240611", "20220104"):
        for path in ("rwd/zh/marginTrading/TWT92U", "exchangeReport/TWT92U", "rwd/zh/marginTrading/TWT93U"):
            print(f"== {path} {d}", flush=True)
            show(get(f"https://www.twse.com.tw/{path}", {"date": d, "response": "json"}))
            time.sleep(3)
    for d in ("2026/12/18", "2022/01/04"):
        print(f"== tpex sbl {d}", flush=True)
        show(get("https://www.tpex.org.tw/www/zh-tw/margin/sbl", {"date": d, "response": "json"}))
        time.sleep(3)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if mode == "probe":
        probe()
