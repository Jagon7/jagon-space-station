#!/usr/bin/env python3
"""一次性探測：永豐行情流量各種查詢各花多少（只看報價、不下單、不寫檔）
用法：probe.yml script=probe_sj_usage.py quote=true
量：usage() 本身、snapshots 1／30／400 檔、kbars 一天、ticks 一天；每項前後讀 usage().bytes 相減
"""
import os
import time
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))


def main():
    import shioaji as sj
    api = sj.Shioaji()
    api.login(api_key=os.environ["SHIOAJI_API_KEY"], secret_key=os.environ["SHIOAJI_SECRET_KEY"], subscribe_trade=False)
    for _ in range(120):
        try:
            if api.Contracts.Stocks["2330"] is not None:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    u = api.usage()
    print(f"{datetime.now(TPE):%H:%M:%S} 已用 {u.bytes / 1e6:.2f} MB／上限 {u.limit_bytes / 1e6:.0f} MB，剩 {u.remaining_bytes / 1e6:.2f} MB，連線 {u.connections}")
    if u.remaining_bytes < 50e6:
        print("剩不到 50 MB，不測")
        return
    codes = [c.code for c in api.Contracts.Stocks.TSE if c is not None and len(c.code) == 4][:400]
    cons = [api.Contracts.Stocks[c] for c in codes]

    def used():
        return api.usage().bytes

    b0 = used()
    b1 = used()
    print(f"usage() 一次：{b1 - b0} bytes")

    def measure(name, fn, n):
        a = used()
        for _ in range(n):
            fn()
        b = used()
        per = (b - a - (b1 - b0)) / n
        print(f"{name}：{n} 次共 {(b - a) / 1e3:.1f} KB，每次約 {per / 1e3:.2f} KB")
        return per

    s1 = measure("snapshots 1 檔", lambda: api.snapshots(cons[:1]), 20)
    s30 = measure("snapshots 30 檔", lambda: api.snapshots(cons[:30]), 20)
    s400 = measure("snapshots 400 檔", lambda: api.snapshots(cons[:400]), 3)
    print(f"→ 快照每檔約 {(s400 - s1) / 399 / 1e3:.2f} KB、每次固定約 {(s1 - (s400 - s1) / 399) / 1e3:.2f} KB")
    day = (datetime.now(TPE) - timedelta(days=1 if datetime.now(TPE).hour >= 14 else 0)).strftime("%Y-%m-%d")
    today = datetime.now(TPE).strftime("%Y-%m-%d")
    measure(f"kbars 2330 {today}", lambda: api.kbars(contract=cons[0], start=today, end=today), 1)
    measure(f"ticks 2330 {today}", lambda: api.ticks(contract=cons[0], date=today), 1)
    _ = day
    a = used()
    for _ in range(10):
        api.snapshots(cons[:400])
    for c in cons[:5]:
        api.kbars(contract=c, start=today, end=today)
    print(f"快照 400 檔×10、kbars×5 剛做完：{(used() - a) / 1e3:.1f} KB")
    time.sleep(60)
    print(f"等 60 秒後再讀：{(used() - a) / 1e3:.1f} KB（看用量是不是晚記）")
    u = api.usage()
    print(f"{datetime.now(TPE):%H:%M:%S} 結束：已用 {u.bytes / 1e6:.2f} MB，剩 {u.remaining_bytes / 1e6:.2f} MB")
    api.logout()


if __name__ == "__main__":
    main()
