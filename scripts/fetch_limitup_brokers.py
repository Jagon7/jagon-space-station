#!/usr/bin/env python3
"""
漲停隔日黑K專案：抓「收盤鎖漲停」股票當天的買超／賣超前 15 名分點（鎖漲停的人＝買超分點的近似）

來源：富邦證券（MoneyDJ）個股分點進出 /z/zc/zco/zco.djhtm?a=<代號>&e=<日>&f=<日>（公開頁面；2021 起有資料）
  只有張數、沒有價位 → 「買在漲停價」用「鎖漲停當天的買超分點」近似（收盤＝最高＝漲停價、成交 ≥ 1 億）
樣本：data/research/yahoo_adj 日線（原始價）找出 FROM 起收盤鎖漲停（收＝高＝漲停價）、成交金額 ≥ MIN_VALUE 的「日期×股票」
輸出 data/research/limitup_brokers/<YYYY>.json：{"日期|代號": {"b": [[分點, 分點代號, 買, 賣, 買超, 佔成交%], ...前 15], "s": [...賣超前 15]}}
  查無資料記成 {"none": 1}；從最新往回抓；每 SAVE 筆存一次，可中斷續抓
用法：python scripts/fetch_limitup_brokers.py [--from 2022-01-01] [--to 2025-01-01] [--max 3000] [--sleep 0.8]
  GitHub Actions：.github/workflows/limitup-brokers.yml（手動觸發；yahoo_adj 不在 repo，先用 fetch_yahoo_adj.py 補日線）
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "limitup_brokers"
SITE = "https://ebroker-dj.fbs.com.tw"
MIN_VALUE = 1e8
SAVE = 100
sys.path.insert(0, str(ROOT / "scripts"))
from build_strategy import limit_up  # noqa: E402


NEED = DATA / "research" / "limitup_need.json"   # 候選清單（給沒有 yahoo_adj 的 GitHub Actions 用）


def candidates(start: str, end: str = "9999") -> list[tuple[str, str]]:
    """[(日期, 代號)]：收盤鎖漲停（收＝高＝漲停價）、成交 ≥ 1 億，且有下一個交易日（才能看隔日）"""
    if not (DATA / "research" / "yahoo_adj").exists() and NEED.exists():
        return sorted(((d, c) for d, c in json.loads(NEED.read_text(encoding="utf-8")) if start <= d < end), reverse=True)
    out = []
    for f in (DATA / "research" / "yahoo_adj").glob("*.json"):
        j = json.loads(f.read_text(encoding="utf-8"))
        code = j["code"]
        if not (len(code) == 4 and code.isdigit()):
            continue
        d = j["d"]
        for i in range(1, len(d) - 1):
            dt, o, h, lo, c, v = d[i][:6]
            pc = d[i - 1][4]
            if dt < start or dt >= end or not pc or not c or not v:
                continue
            lu = limit_up(pc)
            if abs(c - lu) < 0.001 + 1e-6 * lu and abs(h - c) < 0.001 and v * c >= MIN_VALUE:
                out.append((dt, code))
    return sorted(out, reverse=True)


def parse(s: str) -> dict:
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S | re.I)
    b, sl = [], []
    num = lambda x: float(x.replace(",", "").replace("%", "") or 0)  # noqa: E731
    for r in rows:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", r, re.S | re.I)
        if len(tds) != 10:
            continue
        cells = [html.unescape(re.sub(r"<[^>]+>", "", x)).strip() for x in tds]
        ids = re.findall(r"BHID=([0-9A-Za-z]+)", r)
        try:
            if cells[0]:
                b.append([cells[0], ids[0] if ids else "", num(cells[1]), num(cells[2]), num(cells[3]), num(cells[4])])
            if cells[5]:
                sl.append([cells[5], ids[-1] if ids else "", num(cells[6]), num(cells[7]), num(cells[8]), num(cells[9])])
        except ValueError:
            continue
    return {"b": b, "s": sl} if (b or sl) else {"none": 1}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="start", default="2022-01-01")
    ap.add_argument("--to", dest="end", default="9999", help="只抓這天以前（不含）")
    ap.add_argument("--max", type=int, default=100000)
    ap.add_argument("--sleep", type=float, default=0.8)
    ap.add_argument("--write-need", action="store_true", help="只把候選清單寫到 limitup_need.json")
    ap.add_argument("--only", default="", help="事後補抓指定日期與代號，格式 2026-12-30:3363,2471（不讀候選清單）")
    ap.add_argument("--late", action="store_true", help="每筆加 late＝今天日期，標明是事後補抓")
    a = ap.parse_args()
    if a.write_need:
        NEED.write_text(json.dumps(candidates(a.start, a.end), separators=(",", ":")), encoding="utf-8")
        print(f"候選清單寫入 {NEED}")
        return
    OUT.mkdir(parents=True, exist_ok=True)
    have: dict[str, dict] = {}
    for f in OUT.glob("*.json"):
        have[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    if a.only:
        day, codes = a.only.split(":", 1)
        cand = [(day, c.strip()) for c in codes.split(",") if c.strip()]
    else:
        cand = candidates(a.start, a.end)
    todo = [(d, c) for d, c in cand if f"{d}|{c}" not in have.get(d[:4], {})]
    late = time.strftime("%Y-%m-%d") if a.late else ""
    print(f"候選 {len(todo)} 筆待抓", flush=True)
    sess = requests.Session()
    sess.headers["User-Agent"] = "Mozilla/5.0"
    dirty, n, fails = set(), 0, 0

    def save():
        for y in dirty:
            (OUT / f"{y}.json").write_text(json.dumps(have[y], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        dirty.clear()
    for d, c in todo[:a.max]:
        try:
            r = sess.get(f"{SITE}/z/zc/zco/zco.djhtm", params={"a": c, "e": d, "f": d}, timeout=30)
            r.raise_for_status()
            rec = parse(r.content.decode("big5", "ignore"))
            fails = 0
        except requests.RequestException as e:
            fails += 1
            print(f"{d} {c} 失敗：{e}", flush=True)
            if fails >= 10:
                print("連續失敗 10 次，停止", flush=True)
                break
            time.sleep(10)
            continue
        if late:
            rec["late"] = late   # 事後補抓（2026-12-31：富邦舊主機 410，12/30 當晚沒抓到）
        have.setdefault(d[:4], {})[f"{d}|{c}"] = rec
        dirty.add(d[:4])
        n += 1
        if n % SAVE == 0:
            save()
            print(f"{n} 筆（{d}）", flush=True)
        time.sleep(a.sleep)
    save()
    print(f"完成 {n} 筆", flush=True)


if __name__ == "__main__":
    main()
