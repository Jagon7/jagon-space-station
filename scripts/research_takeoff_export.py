#!/usr/bin/env python3
"""
題材起飛點研究（takeoff）的資料準備，只在 Actions 跑（research.yml job=study）：
  px    把 yahoo_adj 日線壓成小檔（價格 ×1000 存整數、還原因子、成交股數）→ data/research/takeoff/px_*.npz；只放研究分支，不進 main
  news probe        看鉅亨網台股新聞清單一天幾則、有沒有標股票代號、最早到哪一年
  news <起> <迄> <分鐘>  每天每檔被提到幾則 → data/research/takeoff/news_<起年>.json.gz（只存則數，不存標題與內文）
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_px as P  # noqa: E402

OUT = P.DATA / "research" / "takeoff"
TPE = timezone(timedelta(hours=8))
API = "https://api.cnyes.com/media/api/v1/newslist/category/tw_stock"


def px():
    g = P.load()
    OUT.mkdir(parents=True, exist_ok=True)
    q = lambda x: np.nan_to_num(np.round(x * 1000), nan=-1).astype(np.int32)  # noqa: E731
    C = q(g["C"])
    d = lambda x: np.where(C < 0, 0, q(x) - C).astype(np.int32)  # noqa: E731
    np.savez_compressed(OUT / "px_1.npz", days=np.array(g["days"]), codes=np.array(g["codes"]), C=C.T, O=d(g["O"]).T)
    np.savez_compressed(OUT / "px_2.npz", H=d(g["H"]).T, L=d(g["L"]).T, K=np.nan_to_num(g["K"], nan=-1).astype(np.float32).T)
    np.savez_compressed(OUT / "px_3.npz", V=np.nan_to_num(np.round(g["V"] / 100), nan=-1).astype(np.int32).T)
    print(len(g["days"]), len(g["codes"]), g["days"][-1], [f"{f.name} {f.stat().st_size / 1e6:.1f}MB" for f in OUT.glob("px_*.npz")])


def page(day, p):
    import research_factset as FS
    t = datetime.fromisoformat(day).replace(tzinfo=TPE)
    r = FS.get(API, {"limit": 30, "startAt": int(t.timestamp()), "endAt": int(t.timestamp()) + 86399, "page": p})
    return (r.json().get("items") or {}) if r is not None and r.status_code == 200 else {}


def codes_of(it):
    out = set()
    for m in it.get("market") or []:
        c = str(m.get("code") or "")
        if len(c) == 4 and c.isdigit():
            out.add(c)
    return out


def news_probe():
    for day in ("2013-05-15", "2016-05-18", "2019-05-15", "2021-05-19", "2023-05-17", "2025-05-21", "2026-12-16"):
        x = page(day, 1)
        it = x.get("data") or []
        print(day, "total", x.get("total"), "last_page", x.get("last_page"), "有代號", sum(bool(codes_of(i)) for i in it), "/", len(it),
              "keys", sorted(it[0])[:40] if it else None, "market", (it[0].get("market") or [])[:2] if it else None)
        time.sleep(1)


def news(a, b, minutes):
    f = OUT / f"news_{a[:4]}.json.gz"
    doc = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
    t0, d = time.time(), datetime.fromisoformat(b)
    n = 0
    while d >= datetime.fromisoformat(a) and time.time() - t0 < minutes * 60:
        k = d.strftime("%Y-%m-%d")
        d -= timedelta(days=1)
        if k in doc:
            continue
        cnt, tot, p, last = {}, 0, 1, 1
        while p <= last:
            x = page(k, p)
            if not x:
                break
            last = min(int(x.get("last_page") or 1), 40)
            for it in x.get("data") or []:
                cs = codes_of(it)
                tot += 1
                if 1 <= len(cs) <= 8:                      # 一則掛太多檔的是盤勢清單，不算
                    for c in cs:
                        cnt[c] = cnt.get(c, 0) + 1
            p += 1
            time.sleep(0.4)
        else:
            doc[k] = {"n": tot, "c": cnt}
        n += 1
        if n % 100 == 0:
            print(k, tot, len(cnt), f"{time.time() - t0:.0f}s", flush=True)
            f.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode()))
    f.write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode()))
    print("天數", len(doc), min(doc), max(doc))


if __name__ == "__main__":
    a = sys.argv[1:]
    OUT.mkdir(parents=True, exist_ok=True)
    if a[0] == "px":
        px()
    elif a[1] == "probe":
        news_probe()
    else:
        news(a[1], a[2], float(a[3]))
