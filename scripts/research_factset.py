#!/usr/bin/env python3
"""
鉅亨網「鉅亨速報 - Factset 最新調查」新聞 → 台股分析師預估 EPS／營收／目標價（研究用，不對外公開）
2026-12-20 使用者決定：補歷史（2023 年起，能更早就更早）＋往後每天存；只供研究、不放網站（鉅亨網條款：未經書面授權不得重製）

用法（在 GitHub Actions 跑，沙盒連不到鉅亨網）：
  python scripts/research_factset.py probe                    → 印出各個可能 API 的回應結構（找抓法用）
  python scripts/research_factset.py fetch --since 2023-01-01 --minutes 300  → 往回補（可中斷、下次接著補）
  python scripts/research_factset.py daily                    → 抓最近 3 天

輸出：data/research/factset/news.json {新聞 id: {"date", "code", "name", "title", "est": {...}}}
  est：{"eps": {年: [中位, 平均, 最高, 最低]}, "rev": {年: [...]}, "n": 分析師數, "tp": 目標價, "prev_med": 前次中位數}
"""
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "factset"
TPE = timezone(timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36",
      "Accept": "application/json, text/plain, */*", "Origin": "https://news.cnyes.com", "Referer": "https://news.cnyes.com/"}
TITLE = re.compile(r"Factset\s*最新調查[：:]\s*(.+?)\((\d{4}[A-Z]?)-TW\)")
SLEEP = 1.0


def get(url, params=None, tries=3):
    for i in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=30)
            if r.status_code == 200:
                return r
            print(f"  {r.status_code} {url} {params}", flush=True)
            if r.status_code in (403, 404):
                return r
        except requests.RequestException as e:
            print(f"  ✗ {url}: {e!r}", flush=True)
        time.sleep(3 * (i + 1))
    return None


def probe():
    now = int(time.time())
    day = 86400
    tries = [
        ("newslist tw_stock", "https://api.cnyes.com/media/api/v1/newslist/category/tw_stock", {"limit": 30, "startAt": now - day, "endAt": now, "page": 1}),
        ("newslist all", "https://api.cnyes.com/media/api/v1/newslist/category/all", {"limit": 30, "startAt": now - day, "endAt": now, "page": 1}),
        ("newslist tw_stock 2023-04", "https://api.cnyes.com/media/api/v1/newslist/category/tw_stock",
         {"limit": 30, "startAt": 1681142400, "endAt": 1681228800, "page": 1}),
        ("news 5142493", "https://api.cnyes.com/media/api/v1/news/5142493", None),
        ("ess keyword", "https://ess.api.cnyes.com/ess/api/v1/news/keyword", {"q": "Factset 最新調查", "limit": 20, "page": 1}),
        ("search", "https://api.cnyes.com/media/api/v1/search", {"q": "Factset 最新調查", "limit": 20, "page": 1}),
        ("search list", "https://api.cnyes.com/media/api/v1/search/list", {"q": "Factset 最新調查", "limit": 20, "page": 1}),
    ]
    for name, url, params in tries:
        r = get(url, params, tries=1)
        print(f"== {name}: {r.status_code if r is not None else 'fail'}", flush=True)
        if r is None:
            continue
        txt = r.text
        try:
            j = r.json()
            print(json.dumps(j, ensure_ascii=False)[:1500], flush=True)
            # 找標題
            items = None
            if isinstance(j, dict):
                for k in ("items", "data"):
                    v = j.get(k)
                    if isinstance(v, dict):
                        v = v.get("data") or v.get("items")
                    if isinstance(v, list):
                        items = v
                        break
            if isinstance(items, list):
                for it in items[:30]:
                    t = it.get("title", "")
                    if "Factset" in t:
                        print("   ★", it.get("newsId"), it.get("publishAt"), t, flush=True)
                print("   items", len(items), "keys", list(items[0])[:30] if items else None, flush=True)
        except ValueError:
            print(txt[:500], flush=True)
        time.sleep(SLEEP)


def probe2():
    """第二輪探測：搜尋 API 的日期涵蓋、台股項目的分類、單篇文章端點、newslist 是否含全文"""
    S = "https://api.cnyes.com/media/api/v1/search"
    tw = []
    for page in (1, 2, 50, 100, 150, 200, 227, 228, 229):
        r = get(S, {"q": "Factset 最新調查", "limit": 20, "page": page}, tries=1)
        if r is None or r.status_code != 200:
            print(f"search p{page}: {r.status_code if r is not None else 'fail'}", flush=True)
            continue
        it = (r.json().get("items") or {})
        data = it.get("data") or []
        ds = [datetime.fromtimestamp(x.get("publishAt") or 0, TPE).strftime("%Y-%m-%d") for x in data]
        cats = {}
        for x in data:
            t = re.sub(r"</?mark>", "", x.get("title", ""))
            c = x.get("categoryName") or x.get("categoryId")
            cats[c] = cats.get(c, 0) + 1
            if "-TW)" in t:
                tw.append((str(x.get("newsId")), x.get("publishAt"), t, x.get("categoryId"), x.get("categoryName")))
        print(f"search p{page}: total {it.get('total')} last {it.get('last_page')} n {len(data)} 日期 {min(ds) if ds else '-'}～{max(ds) if ds else '-'} 分類 {cats}", flush=True)
        time.sleep(SLEEP)
    print("台股樣本：", tw[:8], flush=True)
    for q in ("台股預估", "Factset 最新調查 TW"):
        r = get(S, {"q": q, "limit": 20, "page": 1}, tries=1)
        if r is not None and r.status_code == 200:
            it = r.json().get("items") or {}
            print(f"search '{q}': total {it.get('total')} last {it.get('last_page')}", flush=True)
        time.sleep(SLEEP)
    if not tw:
        return
    nid, pub, title, cid, cname = tw[0]
    print("樣本", nid, title, cid, cname, flush=True)
    for url in (f"https://api.cnyes.com/media/api/v1/news/{nid}", f"https://api.cnyes.com/media/api/v1/news/{nid}?status=no_content",
                f"https://news.cnyes.com/api/v3/news/id/{nid}", f"https://api.cnyes.com/media/api/v1/news/id/{nid}",
                f"https://news.cnyes.com/news/id/{nid}"):
        r = get(url, tries=1)
        txt = r.text if r is not None else ""
        print(f"== {url}: {r.status_code if r is not None else 'fail'} len {len(txt)} 含'分析師' {'分析師' in txt} 含'中位數' {'中位數' in txt}", flush=True)
        if r is not None and r.status_code == 200 and txt.lstrip().startswith("{"):
            print(txt[:600], flush=True)
        time.sleep(SLEEP)
    # 同一天各分類的 newslist 有沒有這則、有沒有全文
    d0 = datetime.fromtimestamp(pub, TPE).replace(hour=0, minute=0, second=0, microsecond=0)
    s = int(d0.timestamp())
    for cat in filter(None, {cid, cname, "tw_stock", "tw_quo", "twstock", "tw_stock_news", "headline", "tw_calc", "forecast"}):
        r = get(f"https://api.cnyes.com/media/api/v1/newslist/category/{cat}", {"limit": 100, "startAt": s, "endAt": s + 86399, "page": 1}, tries=1)
        if r is None or r.status_code != 200:
            print(f"newslist {cat}: {r.status_code if r is not None else 'fail'}", flush=True)
            continue
        it = r.json().get("items") or {}
        data = it.get("data") or []
        hit = [x for x in data if str(x.get("newsId")) == nid]
        fs = [x for x in data if "Factset" in (x.get("title") or "")]
        print(f"newslist {cat}: total {it.get('total')} 找到樣本 {bool(hit)} Factset {len(fs)} 全文長度 {len(hit[0].get('content') or '') if hit else '-'}", flush=True)
        time.sleep(SLEEP)


def probe3():
    """第三輪：文章網頁內嵌資料（分類代號）、搜尋是否只有近半年、2023 年的分類清單"""
    r = get("https://news.cnyes.com/news/id/6613881", tries=1)
    if r is not None and r.status_code == 200:
        t = r.text
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
        print("NEXT_DATA", bool(m), flush=True)
        blob = m.group(1) if m else t
        for k in ("categoryId", "categoryName", "category", "slug", "columnists", "otherProduct", "categories"):
            for mm in list(re.finditer(rf'"{k}"\s*:\s*("[^"]*"|\d+|\[[^\]]{{0,300}}\]|\{{[^}}]{{0,300}}\}})', blob))[:3]:
                print(f"  {k}: {mm.group(1)[:300]}", flush=True)
        i = blob.find("中位數")
        print("  內文片段", re.sub(r"\s+", " ", blob[max(0, i - 300):i + 200]), flush=True)
    time.sleep(SLEEP)
    S = "https://api.cnyes.com/media/api/v1/search"
    for q in ("Factset 台積電", "台積電 EPS預估", "Factset 最新調查 2023", "Factset 最新調查 大立光"):
        r = get(S, {"q": q, "limit": 20, "page": 1}, tries=1)
        if r is None or r.status_code != 200:
            continue
        it = r.json().get("items") or {}
        last = it.get("last_page") or 1
        r2 = get(S, {"q": q, "limit": 20, "page": last}, tries=1)
        d2 = ((r2.json().get("items") or {}).get("data") or []) if r2 is not None and r2.status_code == 200 else []
        ds = [datetime.fromtimestamp(x.get("publishAt") or 0, TPE).strftime("%Y-%m-%d") for x in d2]
        print(f"search '{q}': total {it.get('total')} last {last} 最舊頁日期 {min(ds) if ds else '-'}", flush=True)
        time.sleep(SLEEP)
    # 2023-04-11（台積電 Factset 5142493 那天）各分類
    s = int(datetime(2023, 4, 11, tzinfo=TPE).timestamp())
    for cat in ("tw_stock", "tw_stock_news", "headline", "tw_quo", "tw_calc", "stock_forecast", "tw_forecast", "twstock_forecast",
                "tw_stock_forecast", "forecast_tw", "factset", "us_stock_forecast", "wd_stock"):
        r = get(f"https://api.cnyes.com/media/api/v1/newslist/category/{cat}", {"limit": 100, "startAt": s, "endAt": s + 86399, "page": 1}, tries=1)
        if r is None or r.status_code != 200:
            print(f"newslist {cat}: {r.status_code if r is not None else 'fail'}", flush=True)
            continue
        it = r.json().get("items") or {}
        data = list(it.get("data") or [])
        for pg in range(2, min(it.get("last_page") or 1, 6) + 1):
            rr = get(f"https://api.cnyes.com/media/api/v1/newslist/category/{cat}", {"limit": 100, "startAt": s, "endAt": s + 86399, "page": pg}, tries=1)
            if rr is not None and rr.status_code == 200:
                data += (rr.json().get("items") or {}).get("data") or []
            time.sleep(SLEEP)
        fs = [(x.get("newsId"), x.get("title")) for x in data if "Factset" in (x.get("title") or "")]
        has = any(str(x.get("newsId")) == "5142493" for x in data)
        print(f"newslist {cat} 2023-04-11: total {it.get('total')} 頁 {it.get('last_page')} 有台積電那則 {has} Factset {len(fs)} {fs[:3]} content長 {len(data[0].get('content') or '') if data else '-'}", flush=True)
        time.sleep(SLEEP)


# ---------------- 解析 ----------------

def _num(s):
    s = s.replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def parse(content: str) -> dict:
    """內文（HTML）→ est。表格每列像「2026 | 187.55 | 187.89 | 199.16 | 175.24」；第一張 EPS、第二張營收（千元）"""
    t = html.unescape(re.sub(r"<[^>]+>", " | ", content))
    t = re.sub(r"[ \t\u3000]+", " ", t)
    est: dict = {}
    m = re.search(r"共\s*(\d+)\s*位分析師", t) or re.search(r"(\d+)\s*位分析師", t)
    if m:
        est["n"] = int(m.group(1))
    m = re.search(r"目標價[為是]?\s*([\d,\.]+)\s*元", t)
    if m:
        est["tp"] = _num(m.group(1))
    m = re.search(r"中位數由\s*([\d,\.\-]+)\s*元?\s*(?:上修|下修)", t)
    if m:
        est["prev_med"] = _num(m.group(1))
    # 表格：找「年份 + 4 個數字」的列，依出現順序分成 EPS 表與營收表（年份重複出現就換下一張表）
    rows = re.findall(r"(20\d\d)\s*\|?\s*[\| ]+([\-\d,\.]+)\s*\|?\s*[\| ]+([\-\d,\.]+)\s*\|?\s*[\| ]+([\-\d,\.]+)\s*\|?\s*[\| ]+([\-\d,\.]+)", t)
    tables, cur, seen = [], {}, set()
    for y, a, b, c, d in rows:
        if y in seen:
            tables.append(cur)
            cur, seen = {}, set()
        cur[y] = [_num(a), _num(b), _num(c), _num(d)]
        seen.add(y)
    if cur:
        tables.append(cur)
    if tables:
        est["eps"] = tables[0]
    if len(tables) > 1:
        est["rev"] = tables[1]
    # 欄位順序（中位、平均、最高、最低）以表頭為準；表頭順序不同時記下來
    hdr = re.search(r"(預估值|年度)[^\n]{0,80}?(中位數|平均數|最高|最低)[^\n]{0,80}", t)
    if hdr:
        est["hdr"] = re.findall(r"中位數|平均數|最高|最低", hdr.group(0))
    return est


# ---------------- 抓取 ----------------

def load():
    f = OUT / "news.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {}


def save(db, state):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "news.json").write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    (OUT / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def list_day(d0: datetime, cat: str):
    """某一天（台北時間）某分類的所有新聞 [(id, 發布 unix, 標題)]"""
    s = int(d0.timestamp())
    e = s + 86400 - 1
    out, page = [], 1
    while True:
        r = get(f"https://api.cnyes.com/media/api/v1/newslist/category/{cat}", {"limit": 100, "startAt": s, "endAt": e, "page": page})
        if r is None or r.status_code != 200:
            return None
        j = r.json()
        it = j.get("items") or {}
        data = it.get("data") or []
        for x in data:
            out.append((str(x.get("newsId")), x.get("publishAt"), x.get("title", "")))
        last = it.get("last_page") or 1
        if page >= last or not data:
            return out
        page += 1
        time.sleep(SLEEP)


def fetch_news(nid: str):
    r = get(f"https://api.cnyes.com/media/api/v1/news/{nid}")
    if r is None or r.status_code != 200:
        return None
    j = r.json()
    return (j.get("items") or j.get("data") or {})


def crawl(since: str, until: str | None, minutes: float, cat: str):
    db = load()
    sf = OUT / "state.json"
    state = json.loads(sf.read_text(encoding="utf-8")) if sf.exists() else {"done_days": []}
    done = set(state.get("done_days", []))
    t_end = time.time() + minutes * 60
    d = datetime.fromisoformat(until).replace(tzinfo=TPE) if until else datetime.now(TPE).replace(hour=0, minute=0, second=0, microsecond=0)
    stop = datetime.fromisoformat(since).replace(tzinfo=TPE)
    n_new = 0
    while d >= stop and time.time() < t_end:
        key = d.strftime("%Y-%m-%d")
        recent = (datetime.now(TPE) - d).days <= 3
        if key in done and not recent:
            d -= timedelta(days=1)
            continue
        lst = list_day(d, cat)
        if lst is None:
            print(f"✗ {key} 清單抓不到，跳過（下次再補）", flush=True)
            d -= timedelta(days=1)
            continue
        hits = [(i, p, t) for i, p, t in lst if TITLE.search(t or "")]
        for nid, pub, title in hits:
            if nid in db:
                continue
            m = TITLE.search(title)
            it = fetch_news(nid)
            time.sleep(SLEEP)
            if not it:
                continue
            est = parse(it.get("content") or "")
            db[nid] = {"date": datetime.fromtimestamp(pub or it.get("publishAt") or 0, TPE).strftime("%Y-%m-%d %H:%M"),
                       "code": m.group(2), "name": m.group(1).strip(), "title": title, "est": est}
            n_new += 1
        print(f"{key}：{len(lst)} 則、Factset 台股 {len(hits)} 則；累計 {len(db)}", flush=True)
        if not recent:
            done.add(key)
        state["done_days"] = sorted(done)
        if n_new and n_new % 50 == 0:
            save(db, state)
        d -= timedelta(days=1)
        time.sleep(SLEEP)
    state["updatedAt"] = datetime.now(TPE).isoformat(timespec="minutes")
    save(db, state)
    days = sorted({v["date"][:10] for v in db.values()})
    print(f"完成：新增 {n_new}、共 {len(db)} 則、{len({v['code'] for v in db.values()})} 檔、"
          f"{days[0] if days else '—'}～{days[-1] if days else '—'}", flush=True)


def main():
    a = sys.argv[1:]
    if not a or a[0] == "probe":
        probe()
        return
    if a[0] == "probe3":
        probe3()
        return
    if a[0] == "probe2":
        probe2()
        return
    opt = lambda k, dv=None: a[a.index(k) + 1] if k in a else dv  # noqa: E731
    cat = opt("--cat", "tw_stock")
    if a[0] == "fetch":
        crawl(opt("--since", "2023-01-01"), opt("--until"), float(opt("--minutes", 300)), cat)
    elif a[0] == "daily":
        crawl((datetime.now(TPE) - timedelta(days=3)).strftime("%Y-%m-%d"), None, 20, cat)


if __name__ == "__main__":
    main()
