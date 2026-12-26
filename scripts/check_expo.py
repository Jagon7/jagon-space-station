"""
展會日期每週核對：到 config/expo_calendar.json 每場的來源頁，看原本的日期字樣還在不在 → data/intel/expo_check.json

state：ok＝官網還寫著同一個日期；changed＝以前比對得到、現在頁面打得開卻找不到（可能改期，notify.py --expo-alert 會提醒人工確認）；
       unknown＝打不開、不准自動抓，或從來沒比對到（例如日期是用程式畫出來的），不當成改期
只讀公開頁面、遵守 robots.txt，被擋就算 unknown，不繞過。不會自動改日期。
用法：python3 scripts/check_expo.py [--print]（--print 只印不寫檔）
"""
from __future__ import annotations

import html
import json
import re
import sys
import urllib.robotparser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "intel" / "expo_check.json"
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (compatible; expo-date-check/1.0)"


def page_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))


def next_state(prev: str | None, found: bool | None) -> str:
    """found：True 比對到、False 頁面打得開但沒有、None 打不開"""
    if found:
        return "ok"
    if found is None:
        return prev or "unknown"   # 一時打不開：沿用上次結果，下次還能判斷有沒有改期
    return "changed" if prev in ("ok", "changed") else "unknown"


def allowed(url: str, cache: dict) -> bool:
    p = urlsplit(url)
    base = f"{p.scheme}://{p.netloc}"
    if base not in cache:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = requests.get(base + "/robots.txt", headers={"User-Agent": UA}, timeout=20)
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except requests.RequestException:
            rp.parse([])
        cache[base] = rp
    return cache[base].can_fetch(UA, url)


def fetch(url: str, cache: dict) -> tuple[str | None, str]:
    if not allowed(url, cache):
        return None, "robots 不允許"
    try:
        r = requests.get(url, headers={"User-Agent": UA}, timeout=30)
    except requests.RequestException as ex:
        return None, type(ex).__name__
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    if "charset" not in r.headers.get("content-type", "").lower():
        r.encoding = r.apparent_encoding
    return page_text(r.text), "200"


def main() -> int:
    now = datetime.now(TPE)
    cfg = json.loads((ROOT / "config" / "expo_calendar.json").read_text(encoding="utf-8"))
    try:
        old = json.loads(OUT.read_text(encoding="utf-8")).get("events", {})
    except (OSError, ValueError):
        old = {}
    out, cache = {}, {}
    for e in cfg["events"]:
        if not e.get("check") or (e.get("end") or "9999") < now.date().isoformat():
            continue
        prev = old.get(e["id"], {})
        # 人工改過日期就重新開始比對，不沿用舊狀態
        was = prev.get("state") if prev.get("start") == e["start"] else None
        txt, why = fetch(e["src"], cache)
        found = bool(re.search(e["check"], txt)) if txt is not None else None
        st = next_state(was, found)
        out[e["id"]] = {"state": st, "start": e["start"], "at": now.date().isoformat() if found is not None else prev.get("at"), "http": why}
        print(f"{st:8} {e['id']:12} {why}{'' if found is not False else '（頁面沒有原本的日期字樣）'}")
    if "--print" not in sys.argv:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"updatedAt": now.isoformat(timespec="minutes"), "events": out}, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
