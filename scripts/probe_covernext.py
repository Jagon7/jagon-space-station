#!/usr/bin/env python3
"""檢查用（probe.yml，只讀不寫）：參數是日期 → 試補那天的個股期買賣價；是代號 → 印契約和快照"""
import os
import sys

import covernext_intraday as I

a = sys.argv[1:] or ["2454", "5483"]
if len(a) > 4:   # 日期 代號 期貨類別 起 迄：印逐筆核對
    api = I.login()
    f = [c for c in getattr(api.Contracts.Futures, a[2]) if c.code.endswith("R1")][0]
    for n, k in (("股票", api.Contracts.Stocks[a[1]]), ("期貨", f)):
        r = I.ticks(api, k, a[0], a[3], a[4])
        hi = max(r, key=lambda z: z["px"])
        print(n, len(r), "筆；最高", hi, "；", [(z["t"], z["px"], z["bid"], z["ask"]) for z in r[::max(1, len(r) // 12)]])
    kb = api.kbars(api.Contracts.Stocks[a[1]], start=a[0], end=a[0])
    print("1分K", [(I.hms(t), h, c) for t, h, c in zip(kb.ts, kb.High, kb.Close)][:16], "全日最高", max(kb.High))
    I.backfill(a[0], True)
    api.logout()
    os._exit(0)
I.backfill(a[0], True) if "-" in a[0] else I.check(a)
sys.stdout.flush()
os._exit(0)
