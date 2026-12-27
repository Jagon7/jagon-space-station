#!/usr/bin/env python3
"""檢查用（probe.yml，只讀）：櫃買停券預告抓不抓得到、永豐個股期契約和買賣價對不對"""
import os
import sys

import covernext_intraday as I
import covernext_live as L

L.fetch(True)
from datetime import datetime  # noqa: E402
rows = L.fetch_tp(datetime.now(L.TPE).date()) or []
print("櫃買：", rows[:4], "…", rows[-4:])
if os.environ.get("SHIOAJI_API_KEY"):
    I.check(sys.argv[1:] or ["2454", "5483"])
sys.stdout.flush()
os._exit(0)
