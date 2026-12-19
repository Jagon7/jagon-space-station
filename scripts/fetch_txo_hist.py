#!/usr/bin/env python3
"""
研究用：台指選擇權（TXO）歷史日行情，月選擇權各履約價（2026-12-19 使用者同意補齊，給抄底雷達「買權版本」回測）

來源：期交所 optDataDown（公開的每日行情下載，一次 8 天，太長會逾時）；只留一般交易時段、月選擇權（到期別 6 碼 YYYYMM），週選不留
存 data/research/txo_hist/<YYYY-MM>.json.gz：
  {日期: {到期月份: {履約價: {"C": [開, 高, 低, 收, 量, 結算, 未平倉, 最後買價, 最後賣價], "P": [...]}}}}（沒有就 null）
已抓完的月份不重抓；當月會補新的日期；時間到就停、下次接著補（舊到新）
沙盒連不到期交所，在 GitHub Actions 跑（txo-hist.yml）
用法：python scripts/fetch_txo_hist.py [--from 2001-12-24] [--to 今天] [--minutes 300]
"""
from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "txo_hist"


def num(x):
    x = str(x).strip().replace(",", "")
    try:
        return float(x) if x not in ("", "-") else None
    except ValueError:
        return None


def download(a: date, b: date, tries: int = 5) -> str:
    for i in range(tries):
        try:
            r = requests.post("https://www.taifex.com.tw/cht/3/optDataDown", headers={"User-Agent": "Mozilla/5.0"}, timeout=120,
                              data={"down_type": "1", "commodity_id": "TXO", "queryStartDate": a.strftime("%Y/%m/%d"),
                                    "queryEndDate": b.strftime("%Y/%m/%d")})
            if r.status_code == 200:
                t = r.content.decode("big5", errors="ignore")
                if "交易日期" in t[:200]:
                    return t
                if len(r.content) < 3000:   # 這段期間都休市或還沒有資料
                    print(f"{a}～{b}：回應只有 {len(r.content)} bytes：{t[:120]!r}", flush=True)
                    return ""
            else:
                print(f"{a}～{b}：HTTP {r.status_code}", flush=True)
        except requests.RequestException as e:
            print(f"{a}～{b}：{e}", flush=True)
        time.sleep(15 * (i + 1))
    raise RuntimeError(f"下載失敗 {a}～{b}")


def parse(txt: str, out: dict) -> int:
    """欄位：交易日期,契約,到期月份(週別),履約價,買賣權,開盤價,最高價,最低價,收盤價,成交量,結算價,未沖銷契約數,最後最佳買價,最後最佳賣價,
    歷史最高價,歷史最低價,是否因訊息面暫停交易,交易時段,…（舊資料沒有交易時段欄 → 當一般）"""
    n = 0
    for row in csv.reader(io.StringIO(txt)):
        if len(row) < 14 or row[1].strip() != "TXO":
            continue
        if len(row) > 17 and row[17].strip() and row[17].strip() != "一般":
            continue
        exp = row[2].strip()
        if not (len(exp) == 6 and exp.isdigit()):
            continue   # 只留月選擇權
        k = num(row[3])
        cp = {"買權": "C", "賣權": "P"}.get(row[4].strip())
        if k is None or cp is None:
            continue
        d = row[0].strip().replace("/", "-")
        v = [num(row[i]) for i in range(5, 14)]
        out.setdefault(d, {}).setdefault(exp, {}).setdefault(str(int(k)), {})[cp] = v
        n += 1
    return n


def _read(f: Path) -> dict:
    try:
        return json.loads(gzip.decompress(f.read_bytes()))
    except (OSError, ValueError):
        return {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="d0", default="2001-12-24")
    ap.add_argument("--to", dest="d1", default=date.today().isoformat())
    ap.add_argument("--minutes", type=float, default=300)
    a = ap.parse_args()
    deadline = time.time() + a.minutes * 60
    OUT.mkdir(parents=True, exist_ok=True)
    m = date.fromisoformat(a.d0).replace(day=1)
    end = date.fromisoformat(a.d1)
    done = OUT / "_done.json"   # 抓完的月份（含整個月都沒資料的）
    fin = set(json.loads(done.read_text(encoding="utf-8"))) if done.exists() else set()
    while m <= end:
        nm = (m.replace(day=28) + timedelta(days=4)).replace(day=1)
        key = f"{m:%Y-%m}"
        if key in fin:
            m = nm
            continue
        if time.time() > deadline:
            print(f"時間到，{key} 之後下次再補", flush=True)
            break
        f = OUT / f"{key}.json.gz"
        have = _read(f)
        last = min(nm - timedelta(days=1), end)
        s = date.fromisoformat(max(have)) + timedelta(days=1) if have else max(m, date.fromisoformat(a.d0))
        t0, n = time.time(), 0
        while s <= last:
            e = min(s + timedelta(days=7), last)
            n += parse(download(s, e), have)
            s = e + timedelta(days=1)
            time.sleep(3)
        if have:
            f.write_bytes(gzip.compress(json.dumps(have, ensure_ascii=False, separators=(",", ":")).encode()))
        if nm <= end:
            fin.add(key)
            done.write_text(json.dumps(sorted(fin)), encoding="utf-8")
        print(f"{key}：{len(have)} 天、{n} 筆、{time.time() - t0:.0f} 秒", flush=True)
        m = nm
    return 0


if __name__ == "__main__":
    sys.exit(main())
