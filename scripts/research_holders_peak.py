#!/usr/bin/env python3
"""
大戶／散戶／股東人數能不能預測股票高點（2026-12-23 使用者，起因是經濟日報航海王、記憶體三雄的籌碼文章）

  python scripts/research_holders_peak.py fetch    抓集保股權分散每週歷史（norway.twsthr.info 公開頁，原始資料是集保；robots 沒有禁止規則）
      股池：2023-09 起每月底「當時」20 日均成交值前 300 名的聯集（避免用今天的熱門股回頭看）；一檔一頁、間隔 2 秒，遇到 403／429 就停、不繞過
      → data/research/holders_peak/pyramid.json.gz {代號: [[日期, 儲存格...], ...]}
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
OUT = ROOT / "data" / "research" / "holders_peak"
RAW = OUT / "pyramid.json.gz"


def _dump(p: Path, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(gzip.compress(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode(), mtime=0))


def pool(top=300, start="2023-09-01"):
    """每月最後一個交易日、當時 20 日均成交值前 top 名的聯集"""
    import research_px as P
    G = P.load()
    v20 = np.nan_to_num(P.rmean(G["VAL"], 20, 15))
    days = G["days"]
    ends = [t for t in range(len(days) - 1) if days[t] >= start and days[t][:7] != days[t + 1][:7]] + [len(days) - 1]
    s = set()
    for t in ends:
        s |= {G["codes"][j] for j in np.argsort(-v20[t])[:top]}
    return sorted(s | {"2603", "2609", "2615", "2408", "2344", "2337"})


def fetch(minutes=100):
    import requests
    codes = pool()
    doc = json.loads(gzip.decompress(RAW.read_bytes())) if RAW.exists() else {}
    todo = [c for c in codes if c not in doc]
    print(f"股池 {len(codes)} 檔、待抓 {len(todo)}", flush=True)
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (compatible; python-requests)"
    end, bad = time.time() + minutes * 60, 0
    for i, c in enumerate(todo):
        if time.time() > end:
            break
        try:
            r = s.get("https://norway.twsthr.info/StockHolders.aspx", params={"stock": c}, timeout=60)
        except requests.RequestException as e:
            print(c, type(e).__name__, flush=True)
            bad += 1
            if bad > 8:
                break
            time.sleep(10)
            continue
        if r.status_code in (403, 429, 503):
            print(f"{c}：網站回 {r.status_code}，停止（不繞過）", flush=True)
            break
        rows = []
        for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, re.S | re.I):
            if "<tr" in tr.lower():
                tr = tr[tr.lower().rfind("<tr"):]
            cell = [re.sub(r"<[^>]+>|&nbsp;|\s", "", x) for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
            cell = [x for x in cell if x]
            if cell and re.fullmatch(r"20\d{6}", cell[0]) and len(cell) >= 6:
                rows.append(cell)
        if i < 3:
            print(c, r.status_code, len(r.text), len(rows), rows[:1], rows[-1:], flush=True)
            print([re.sub(r"<[^>]+>|\s", "", x) for x in re.findall(r"<t[hd][^>]*>([^<]*(?:張|人數|比)[^<]*)<", r.text)][:40], flush=True)
        if not rows:
            bad += 1
            if bad > 8:
                print("連續沒有資料，停止", flush=True)
                break
        else:
            bad = 0
        doc[c] = rows
        if i % 50 == 49:
            _dump(RAW, doc)
            print(i + 1, "檔", flush=True)
        time.sleep(2)
    _dump(RAW, doc)
    print(f"共 {len(doc)} 檔", flush=True)


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) > 1 else ""
    if a == "fetch":
        fetch()
