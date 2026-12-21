#!/usr/bin/env python3
"""
漲停隔日黑K × 券差／借券研究（研究用，只讀公開資料，不下單）

模式：
  probe  看證交所 TWT92U（平盤下可融借券名單＋暫停融券／借券）、TWT93U（信用額度總量管制餘額表）、櫃買 sbl 的欄位
  fetch  抓 2022-01-03 起每天的融券＋借券賣出（上市 TWT93U、上櫃 sbl）與暫停融券／借券（上市 TWT92U）
         → data/research/lu_short/sbl_<年>.json.gz {日期: {代號: [融券當日賣出, 融券餘額, 借券當日賣出, 借券餘額, 次日可借券賣出限額]}}（張）
           data/research/lu_short/susp_<年>.json {日期: {"m": [暫停融券賣出代號], "b": [暫停借券賣出代號]}}
         已有的日子跳過；--minutes 時間到就存檔停下（下次接著抓）
用法：python scripts/research_lu_short.py probe｜fetch [--minutes 280] [--start 2022-01-03]
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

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


ROOT = Path(__file__).resolve().parent.parent
LS = ROOT / "data" / "research" / "lu_short"
CODE = re.compile(r"\d{4}")


def jget(url, params):
    for i in range(4):
        try:
            r = S.get(url, params=params, timeout=60)
            if r.status_code == 200 and r.text.strip()[:1] == "{":
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(5 * (i + 1))
    return None


def num(x) -> int:
    try:
        return int(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0


def parse93(fields, rows):
    """信用額度總量管制餘額表：前半融券（前日餘額、賣出、買進、現券、今日餘額、限額），後半借券賣出（前日餘額、當日賣出、當日還券、當日調整、當日餘額、次一營業日可限額）"""
    out = {}
    if not fields or not rows:
        return out
    prev = [i for i, x in enumerate(fields) if str(x).startswith("前日餘額")]
    if len(prev) < 2:
        return out
    a, b = prev
    for r in rows:
        c = str(r[0]).strip()
        if not CODE.fullmatch(c):
            continue
        v = [num(r[a + 1]) // 1000, num(r[a + 4]) // 1000, num(r[b + 1]) // 1000, num(r[b + 4]) // 1000, num(r[b + 5]) // 1000]
        if any(v):
            out[c] = v
    return out


def fetch(minutes: float, start: str):
    LS.mkdir(parents=True, exist_ok=True)
    t_end = time.time() + minutes * 60
    store, susp, dirty = {}, {}, set()

    def load(y):
        if y not in store:
            f = LS / f"sbl_{y}.json.gz"
            store[y] = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
            g = LS / f"susp_{y}.json"
            susp[y] = json.loads(g.read_text(encoding="utf-8")) if g.exists() else {}
        return store[y], susp[y]

    def save():
        for y in dirty:
            (LS / f"sbl_{y}.json.gz").write_bytes(gzip.compress(json.dumps(store[y], separators=(",", ":")).encode()))
            (LS / f"susp_{y}.json").write_text(json.dumps(susp[y], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        dirty.clear()

    d = date.fromisoformat(start)
    last = date.today() - timedelta(days=1)
    n = 0
    while d <= last and time.time() < t_end:
        if d.weekday() < 5:
            ds, y = d.isoformat(), str(d.year)
            sb, su = load(y)
            if ds not in sb:
                tw = jget("https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U", {"date": d.strftime("%Y%m%d"), "response": "json"})
                time.sleep(2.5)
                if tw and tw.get("stat") == "OK" and str(tw.get("date")) == d.strftime("%Y%m%d"):
                    day = parse93(tw.get("fields"), tw.get("data"))
                    ot = jget("https://www.tpex.org.tw/www/zh-tw/margin/sbl", {"date": d.strftime("%Y/%m/%d"), "response": "json"})
                    time.sleep(2.5)
                    for t in (ot or {}).get("tables") or []:
                        day.update(parse93(t.get("fields"), t.get("data")))
                    s92 = jget("https://www.twse.com.tw/rwd/zh/marginTrading/TWT92U", {"date": d.strftime("%Y%m%d"), "response": "json"})
                    time.sleep(2.5)
                    m_, b_ = [], []
                    for r in (s92 or {}).get("data") or []:
                        c = str(r[0]).strip()
                        if CODE.fullmatch(c):
                            if str(r[2]).strip():
                                m_.append(c)
                            if str(r[3]).strip():
                                b_.append(c)
                    sb[ds] = day
                    su[ds] = {"m": m_, "b": b_, "ok": bool(s92)}
                    dirty.add(y)
                    n += 1
                    if n % 20 == 0:
                        save()
                        print(f"{ds} 已抓 {n} 天（{len(day)} 檔、暫停融券 {len(m_)}、暫停借券 {len(b_)}）", flush=True)
        d += timedelta(days=1)
    save()
    print(f"完成：本次抓 {n} 天，停在 {d}", flush=True)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    arg = dict(zip(sys.argv[2::2], sys.argv[3::2]))
    if mode == "probe":
        probe()
    elif mode == "fetch":
        fetch(float(arg.get("--minutes", 280)), arg.get("--start", "2022-01-03"))
