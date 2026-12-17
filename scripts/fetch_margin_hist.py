#!/usr/bin/env python3
"""
研究用：往回補個股每日融資融券（證交所 MI_MARGN、櫃買中心 margin/balance），2013 起到 margin-backfill 的起點（2021-11-12）
→ data/research/margin_stock_hist.json.gz {"days": [日期...], "codes": {代號: [[融資餘額, 融資買進, 融資賣出, 現金償還, 融券餘額], ...]}}（張；沒資料記 null）
只給策略研究用（連跌開低、恐慌開盤的融資因子、融資斷頭波段），不影響 margin-backfill 的融資成本推估
每天的原始資料存在 --cache（GitHub Actions cache），時間到就停、下次接著補；新到舊抓（近的先有）
沙盒連不到證交所（安全性阻擋），一律由 GitHub Actions 執行（research.yml job=marginhist）
用法：python scripts/fetch_margin_hist.py [--start 2013-01-02] [--end 2021-11-12|yesterday] [--minutes 300] [--cache 目錄] [--out 檔案]
2021-11-15 以後（含融券）：margin-short.yml 跑 --start 2021-11-15 --end yesterday --out data/research/margin_stock_recent.json.gz，每週六補新的日子
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_market_daily import log, tpex_margin, twse_margin  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "margin_stock_hist.json.gz"


def fetch(days: list[date], cache: Path, deadline: float):
    cache.mkdir(parents=True, exist_ok=True)
    n = 0
    for d in days:
        f = cache / f"{d.isoformat()}.json"
        if f.exists():
            continue
        if time.time() > deadline:
            log(f"時間到，{d} 以前下次再補")
            return
        try:
            t = twse_margin(d)
            time.sleep(2.5)
            o = tpex_margin(d) if t else {}
            time.sleep(2.5 if t else 0.5)
        except Exception as e:  # noqa: BLE001
            log(f"{d} 抓取失敗：{e}（下次再補）")
            time.sleep(10)
            continue
        f.write_text(json.dumps({"t": t, "o": o}, separators=(",", ":")), encoding="utf-8")
        n += 1
        if n % 50 == 0:
            log(f"已抓 {n} 天（到 {d}）")


def dump(cache: Path, out_path: Path = OUT):
    files = sorted(cache.glob("20*.json"))
    days, rows = [], []
    for f in files:
        doc = json.loads(f.read_text(encoding="utf-8"))
        if not doc.get("t"):
            continue   # 休市
        days.append(f.stem)
        rows.append({**(doc.get("o") or {}), **doc["t"]})
    codes = sorted({c for r in rows for c in r if len(c) == 4 and c.isdigit()})
    out = {"days": days, "codes": {}}
    for c in codes:
        seq = []
        for r in rows:
            v = r.get(c)
            # fetch_market_daily：[融資餘額, 增減, 融券餘額, 融券增減, 資券相抵, 融資買進, 融資賣出, 現金償還, 限額]
            seq.append(None if not v else [v[0], v[5], v[6], v[7], v[2]])
        out["codes"][c] = seq
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode()))
    log(f"{out_path}：{len(days)} 天（{days[0] if days else '-'}～{days[-1] if days else '-'}）、{len(codes)} 檔")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2013-01-02")
    ap.add_argument("--end", default="2021-11-12")
    ap.add_argument("--minutes", type=float, default=300)
    ap.add_argument("--cache", default=str(Path.home() / ".cache" / "jss-margin-hist"))
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    today = (datetime.now(timezone.utc) + timedelta(hours=8)).date()
    s = date.fromisoformat(a.start)
    # 當天的融資融券 21:00 後才公布，太早抓會拿到空的、被當成休市快取起來 → 只抓到昨天
    e = today - timedelta(days=1) if a.end == "yesterday" else date.fromisoformat(a.end)
    days = []
    d = e
    while d >= s:
        if d.weekday() < 5:
            days.append(d)
        d -= timedelta(days=1)
    cache = Path(a.cache)
    fetch(days, cache, time.time() + a.minutes * 60)
    dump(cache, Path(a.out))


if __name__ == "__main__":
    main()
