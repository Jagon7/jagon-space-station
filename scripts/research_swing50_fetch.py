#!/usr/bin/env python3
"""
波段 50 想法研究（swing50）用的公開歷史資料（只在 GitHub Actions 跑；只讀公開網頁、不用任何密鑰）
  t86 <起年> <迄年>  每日個股法人買賣超（上市 T86、上櫃 insti/dailyTrade，2012-05 起）→ data/research/swing50/insti_<年>.json.gz
                    {日期: {代號: [外資, 投信, 自營避險, 自營自行]}}，單位張（四捨五入）；都是 0 的不存；自營拆兩類從 2014-12 起，之前記 0；整天抓不到記 null、不猜
  qfii              每月最後一個交易日：發行股數（千股）、外資持股比率% → qfii.json {日期: {代號: [千股, %]}}
  redu              減資恢復買賣（上市 TWTAUU、上櫃 revivt）→ redu.json（原始列，含欄名）
  exright           除權除息計算結果（上市 TWT49U、上櫃 exDailyQ）→ exright.json.gz（原始列，含欄名）
  notice            注意股公布（上市 announcement/notice、上櫃 bulletin/attention）→ notice.json.gz [[市場, 代號, 日期]]
每次間隔 3 秒；已經有的日子跳過
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_strategy as FS  # noqa: E402  （只用 get_json）

ROOT = Path(__file__).resolve().parent.parent
DATA = FS.DATA_DIR
OUT = DATA / "research" / "swing50"
TW, TP = "https://www.twse.com.tw/", "https://www.tpex.org.tw/www/zh-tw/"
STOCK = re.compile(r"^[1-9]\d{3}$")
ROC = re.compile(r"(\d{2,3})[/.年](\d{1,2})[/.月](\d{1,2})")
PAUSE = 3.0


def num(x):
    try:
        return float(re.sub(r"<[^>]+>|,|%|\s", "", str(x)))
    except ValueError:
        return 0.0


def days_all() -> list:
    d = json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"]
    return [r[0] for r in d if r[4] and r[0] >= "2012-01-01"]


def tables(j) -> list:
    if not j:
        return []
    return j.get("tables") or [j]


def dump(p: Path, x):
    OUT.mkdir(parents=True, exist_ok=True)
    s = json.dumps(x, ensure_ascii=False, separators=(",", ":"))
    p.write_bytes(gzip.compress(s.encode(), 9, mtime=0)) if p.suffix == ".gz" else p.write_text(s, encoding="utf-8")
    print("→", p, p.stat().st_size, flush=True)


def load(p: Path, d):
    if not p.exists():
        return d
    return json.loads(gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_text(encoding="utf-8"))


def _col(f, *keys, no=()):
    for k in keys:
        for i, x in enumerate(f):
            if x.startswith(k) and not any(n in x for n in no):
                return i
    return None


def t86_day(d: str):
    out, ok = {}, 0
    j = FS.get_json(TW + "rwd/zh/fund/T86", {"date": d.replace("-", ""), "selectType": "ALLBUT0999", "response": "json"})
    if j is not None:
        ok += 1
        for t in tables(j)[:1]:
            f = [str(x).replace(" ", "") for x in t.get("fields") or []]
            a, b = _col(f, "外陸資買賣超股數", "外資買賣超股數"), _col(f, "投信買賣超股數")
            h = _col(f, "自營商買賣超股數(避險)")
            s = _col(f, "自營商買賣超股數(自行買賣)")
            if a is None or b is None:
                continue
            for r in t.get("data") or []:
                c = str(r[0]).strip()
                if STOCK.match(c):
                    out[c] = [num(r[a]), num(r[b]), num(r[h]) if h is not None else 0.0, num(r[s]) if s is not None else 0.0]
    time.sleep(PAUSE)
    j = FS.get_json(TP + "insti/dailyTrade", {"type": "Daily", "sect": "EW", "date": d.replace("-", "/"), "response": "json"})
    if j is not None:
        ok += 1
        for t in tables(j):
            f = [str(x) for x in t.get("fields") or []]
            for r in t.get("data") or []:
                c = str(r[0]).strip()
                if not STOCK.match(c):
                    continue
                if len(r) >= 24:
                    out[c] = [num(r[10]), num(r[13]), num(r[19]), num(r[16])]
                elif "外資及陸資淨買股數" in f and "投信淨買股數" in f:
                    out[c] = [num(r[f.index("外資及陸資淨買股數")]), num(r[f.index("投信淨買股數")]), 0.0, 0.0]
    time.sleep(1.0)
    if ok < 2 or not out:
        return None
    x = {c: [round(v / 1000) for v in vs] for c, vs in out.items()}
    return {c: v for c, v in x.items() if any(v)}


def t86(y0: int, y1: int):
    t0 = time.time()
    for y in range(y0, y1 + 1):
        p = OUT / f"insti_{y}.json.gz"
        have = load(p, {})
        todo = [d for d in days_all() if d[:4] == str(y) and d >= "2012-05-02" and not have.get(d)]
        print(y, "要抓", len(todo), flush=True)
        for i, d in enumerate(todo, 1):
            have[d] = t86_day(d)
            if i % 60 == 0:
                print(y, i, d, len(have[d] or {}), f"{time.time() - t0:.0f}s", flush=True)
            if time.time() - t0 > 285 * 60:
                break
        dump(p, dict(sorted(have.items())))
        print(y, "沒資料的日子", [d for d, v in have.items() if not v][:40], flush=True)


def qfii():
    ds, p = days_all(), OUT / "qfii.json.gz"
    have = load(p, {})
    ends = [d for d, n in zip(ds, ds[1:]) if d[:7] != n[:7]]
    for d in ends:
        if have.get(d):
            continue
        doc = {}
        j = FS.get_json(TW + "rwd/zh/fund/MI_QFIIS", {"date": d.replace("-", ""), "selectType": "ALLBUT0999", "response": "json"})
        for t in tables(j)[:1]:
            f = [str(x).replace(" ", "") for x in t.get("fields") or []]
            a, b = _col(f, "發行股數"), _col(f, "全體外資及陸資持股比率", "全體外資持股比率", "全體僑外資及陸資持股比率")
            if a is None or b is None:
                print(d, "欄位不認得", f, flush=True)
                continue
            for r in t.get("data") or []:
                c = str(r[0]).strip()
                if STOCK.match(c):
                    doc[c] = [round(num(r[a]) / 1000), num(r[b])]
        time.sleep(PAUSE)
        j = FS.get_json(TP + "insti/qfii", {"date": d.replace("-", "/"), "response": "json"})
        for t in tables(j):
            for r in t.get("data") or []:
                c = str(r[1]).strip() if len(r) > 8 else ""
                if STOCK.match(c):
                    doc[c] = [round(num(r[3]) / 1000), num(r[7])]
        time.sleep(1)
        have[d] = doc
        print(d, len(doc), flush=True)
    dump(p, have)


def ranged(name: str, urls: dict, step: int, gz: bool):
    """查詢期間型的公告：{市場: [{fields, rows}]}，原始列照存"""
    out, miss = {}, []
    for mk, (url, ka, kb, sep, extra) in urls.items():
        got = []
        for y in range(2012, date.today().year + 1):
            for m in range(1, 13, step):
                a = date(y, m, 1)
                if a > date.today():
                    continue
                z = min(date.fromordinal((date(y + (m + step > 12), (m + step - 1) % 12 + 1, 1)).toordinal() - 1), date.today())
                j = FS.get_json(url, {ka: a.strftime(f"%Y{sep}%m{sep}%d"), kb: z.strftime(f"%Y{sep}%m{sep}%d"), "response": "json", **extra})
                if j is None:
                    miss.append(f"{mk} {a}")
                for t in tables(j):
                    if t.get("data"):
                        got.append({"from": a.isoformat(), "fields": t.get("fields"), "rows": t["data"]})
                time.sleep(PAUSE)
            print(name, mk, y, sum(len(g["rows"]) for g in got), flush=True)
        if got:
            print(name, mk, got[-1]["fields"], got[-1]["rows"][0], flush=True)
        out[mk] = got
    print(name, "缺", miss, flush=True)
    return out


def redu():
    dump(OUT / "redu.json.gz", ranged("redu", {
        "tw": (TW + "rwd/zh/reducation/TWTAUU", "startDate", "endDate", "", {}),
        "tp": (TP + "bulletin/revivt", "startDate", "endDate", "/", {})}, 6, True))


def exright():
    x = ranged("exright", {
        "tw": (TW + "rwd/zh/exRight/TWT49U", "startDate", "endDate", "", {}),
        "tp": (TP + "bulletin/exDailyQ", "startDate", "endDate", "/", {})}, 3, True)
    for mk in x:                                  # 拿掉連結欄，檔案才不會太大
        for g in x[mk]:
            g["rows"] = [[re.sub(r"<[^>]+>", "", str(c))[:24] for c in r] for r in g["rows"]]
    dump(OUT / "exright.json.gz", x)


def notice():
    x = ranged("notice", {
        "tw": (TW + "rwd/zh/announcement/notice", "startDate", "endDate", "", {"querytype": "1", "selectType": "", "stockNo": "", "sortKind": "DATE"}),
        "tp": (TP + "bulletin/attention", "startDate", "endDate", "/", {})}, 1, True)
    rows = set()
    for mk, gs in x.items():
        for g in gs:
            for r in g["rows"]:
                c = next((str(v).strip() for v in r[:4] if STOCK.match(str(v).strip())), None)
                m = next((ROC.search(re.sub(r"<[^>]+>", "", str(v))) for v in r if len(str(v)) < 14 and ROC.search(str(v))), None)
                if c and m:
                    rows.add((mk, c, date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()))
    dump(OUT / "notice.json.gz", sorted(rows, key=lambda r: (r[2], r[1])))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "t86":
        t86(int(a[1]), int(a[2]))
    else:
        for k in a:
            try:
                {"qfii": qfii, "redu": redu, "exright": exright, "notice": notice}[k]()
            except Exception as e:  # noqa: BLE001
                print("✗", k, repr(e), flush=True)
