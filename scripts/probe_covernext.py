#!/usr/bin/env python3
"""檢查用（probe.yml，只讀不寫）：參數是日期 → 試補那天的個股期買賣價；是代號 → 印契約和快照"""
import os
import sys

import covernext_intraday as I

a = sys.argv[1:] or ["2454", "5483"]
I.backfill(a[0], True) if "-" in a[0] else I.check(a)
sys.stdout.flush()
os._exit(0)
