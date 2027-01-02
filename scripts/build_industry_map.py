"""
產業鏈地圖 → public/data/industry_map.json、industry_map_more.json（網站 /industry-map 頁讀，頁面本體在 public/maps/industry.html）。
- data/industry_map/map.json：人工查證的題材鏈、個股卡、公司關係（由「打造個股與產業鏈地圖」thread 的 build.py 產生，這裡不改內容）。
- 其餘是排程每天更新的公開資料，這裡只做合併：櫃買中心產業價值鏈（data/industry/chain.json）、
  月營收與季報（data/fund/）、股數×收盤＝市值、法說會日期與公司原始簡報連結（data/fund/events.json）。
拿不到的欄位一律留 null，頁面顯示「不知道」。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _load(p: Path, default):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default


def _pct(a, b):
    return round((a / b - 1) * 100, 1) if a is not None and b and b > 0 else None


def _dump(p: Path, o):
    p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build(data_dir: Path, public_dir: Path):
    src = data_dir / "industry_map" / "map.json"
    if not src.exists():
        print("產業鏈地圖：沒有 data/industry_map/map.json，頁面會顯示讀取失敗")
        return
    d = json.loads(src.read_text(encoding="utf-8"))
    for k in ("cats", "groups", "name", "S", "CH", "C", "X", "R", "G", "N"):
        if k not in d:
            raise ValueError(f"產業鏈地圖資料缺欄位 {k}")
    codes = list(d["name"])

    rev_files = sorted((data_dir / "fund" / "revenue").glob("20??-??.json"))[-25:]
    revs = [(p.stem, _load(p, {})) for p in rev_files]
    inc_files = sorted((data_dir / "fund" / "income").glob("20??Q?.json"))
    inc = _load(inc_files[-1], {}) if inc_files else {}
    day_files = sorted((data_dir / "daily").glob("20??-??-??.json"))
    day = _load(day_files[-1], {}) if day_files else {}
    quotes = day.get("q", {})
    shares = _load(data_dir / "strategy" / "shares.json", {}).get("shares", {})

    # K：[市值億, 當月營收億, 去年同月億, 年增%, 毛利率%, 營益率%, 累計EPS, 收盤]
    K = {}
    month, last = revs[-1] if revs else (None, {})
    for c in codes:
        r, i, q, s = last.get(c), inc.get(c), quotes.get(c), shares.get(c)
        px = q[5] if q else None
        cur, ly = (r[3], r[4]) if r else (None, None)
        sale = i[2] if i else None
        row = [
            round(s * px / 1e8, 1) if s and px else None,
            round(cur / 1e5, 2) if cur is not None else None,
            round(ly / 1e5, 2) if ly is not None else None,
            _pct(cur, ly),
            round(i[3] / sale * 100, 1) if i and sale and i[3] is not None else None,
            round(i[4] / sale * 100, 1) if i and sale and i[4] is not None else None,
            i[7] if i else None,
            px,
        ]
        if any(x is not None for x in row):
            K[c] = row
    d["K"] = K

    # T：櫃買中心產業價值鏈
    tpex = _load(data_dir / "industry" / "chain.json", {})
    d["T"] = [
        dict(id=x["id"], name=x["name"], nodes=[
            [n["name"], n.get("stream") or "", [[s["name"], s["codes"]] for s in n["subs"] if s["codes"]]]
            for n in x["nodes"] if any(s["codes"] for s in n["subs"])])
        for x in tpex.get("industries", [])
    ]
    d["off"] = {c: n for c, n in tpex.get("names", {}).items() if c not in d["name"]}
    q = inc_files[-1].stem if inc_files else None
    d["pub"] = dict(
        month=month, quarter=q,
        quarterText={"1": "第一季", "2": "上半年", "3": "前三季", "4": "全年"}.get(q[-1], "") if q else None,
        price=day.get("date"), tpex=str(tpex.get("updatedAt", ""))[:10] or None,
    )
    _dump(public_dir / "industry_map.json", d)

    # 個股才載入：近 25 個月營收、公司在月營收公告寫的說明、法說會
    today = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    conf: dict = {}
    for e in _load(data_dir / "fund" / "events.json", {}).get("conf", []):
        date, c, pdf = e[0], e[1], e[7]
        if c not in K or not date:
            continue
        o = conf.setdefault(c, {})
        if date >= today and date < o.get("next", "9999"):
            o["next"] = date
        if isinstance(pdf, str) and pdf.startswith("https://") and date <= today and date > o.get("pdf", ["", ""])[0]:
            o["pdf"] = [date, pdf]
    more = dict(
        months=[m for m, _ in revs],
        rev={c: [round(r[c][3] / 1e5, 2) if c in r and r[c][3] is not None else None for _, r in revs] for c in K if any(c in r for _, r in revs)},
        why={c: last[c][7] for c in K if c in last and last[c][7] and last[c][7].strip() not in ("-", "無", "")},
        conf={c: o for c, o in conf.items() if o},
    )
    _dump(public_dir / "industry_map_more.json", more)
    print(f"產業鏈地圖：{len(d['CH'])} 條題材鏈、{len(d['C'])} 張個股卡、{len(d['R'])} 條關係；官方產業鏈 {len(d['T'])} 條；"
          f"市值 {sum(v[0] is not None for v in K.values())} 檔、月營收 {month} {sum(v[1] is not None for v in K.values())} 檔、季報 {q} {sum(v[6] is not None for v in K.values())} 檔、法說 {len(conf)} 檔")
