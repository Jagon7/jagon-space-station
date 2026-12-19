#!/usr/bin/env python3
"""
籌碼透視鏡（集保股權分散表每週變化）：網站 /holders-lens 與每週 Telegram 推播共用。

輸入：data/holders/<週>.json（fetch_holders.py）、data/holders_lv/<週>.json.gz（各分級，2026-12-19 起才有）、data/daily/（收盤、開盤）
輸出：compute(data_dir) → dict；build(data_dir, public_dir) 寫 public/data/chips/lens.json

定義（照使用者給的參考圖，2026-12-19）：
  大戶＝400 張以上合計持股比例（pp＝百分點）；千張＝1000 張以上；散戶＝50 張以下
  週增榜＝本週大戶增加前 50；週減榜＝大戶減少 ≥ 1pp 的全部（最多 80）
  標籤：連買N／連賣N＝連續 N 週大戶增／減 ≥ 1pp；回頭車＝上週減、本週增 ≥ 1pp；下車＝上週增、本週減 ≥ 1pp
        中大戶升格＝千張增 ≥ 0.3pp 且比大戶增得多（400～1000 張的大戶升到千張）；千張降級＝大戶減少、千張減 ≥ 0.3pp 且比大戶減得多
  換手＝本週大戶變動 ≥ 1pp 的股票 × 上週方向：續買、回頭車、下車、續賣
  成績單＝每週大戶增前 50（大戶買組）與大戶減前 50（大戶賣組，等於散戶買）在「下一週」的報酬：
        集保資料週五晚上才公布 → 下個交易日開盤買、下一個資料日收盤算；等權平均、不含成本；漲停開盤買不到沒處理（偏樂觀）
  只用「兩週都是全市場」的資料（2026-10-08 起；更早只有成交值前 300～600 名，排行會偏向大型股）
  剔除：股東人數 < 10 或一週變 10 倍的異常筆（集保查詢偶發錯誤）、ETF（0 開頭）、興櫃（沒有日線）、兩個資料日沒有都有收盤價的（新上市、停牌、下市）；有分級資料時，集保總股數變動 > 1% 的（增資、減資、合併會讓比例假變動）。分級資料 2026-12-18 前沒有，那之前沒剔除。
這是觀察紀錄，不是回測驗證過的策略（樣本只有十來週）。
"""
from __future__ import annotations

import gzip
import json
import re
import statistics as st
from pathlib import Path

STOCK = re.compile(r"[1-9]\d{3}")
FULL_MARKET = 2000   # 一週的檔數 ≥ 這個才算全市場
TOP = 50
LEVELS = ["1張以下", "1-5張", "5-10張", "10-15張", "15-20張", "20-30張", "30-40張", "40-50張", "50-100張",
          "100-200張", "200-400張", "400-600張", "600-800張", "800-1000張", "1000張以上"]


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _load_lv(data_dir: Path, d: str) -> dict:
    try:
        return json.loads(gzip.decompress((data_dir / "holders_lv" / f"{d}.json.gz").read_bytes()))
    except (OSError, ValueError):
        return {}


def _r(v, n=2):
    return None if v is None else round(v, n)


def _avg(xs):
    xs = [x for x in xs if x is not None]
    return round(st.mean(xs), 2) if xs else None


def _med(xs):
    xs = [x for x in xs if x is not None]
    return round(st.median(xs), 2) if xs else None


def _prices(data_dir: Path):
    """{交易日: {代號: (開, 收, 名稱)}}，加權收盤 {交易日: 指數}"""
    px, ix = {}, {}
    for f in sorted((data_dir / "daily").glob("20*.json")):
        d = _load(f, {}) or {}
        q = d.get("q") or {}
        if not q:
            continue
        day = d.get("date", f.stem)
        px[day] = {c: (v[2], v[5], v[0]) for c, v in q.items() if STOCK.fullmatch(c)}
        if d.get("ix"):
            ix[day] = d["ix"][0]
    return px, ix


def _sector(data_dir: Path) -> dict:
    out = {}
    doc = (_load(data_dir / "sector-stocks.json", {}) or {}).get("data") or {}
    for sec, rows in doc.items():
        for r in rows:
            out.setdefault(r.get("code"), sec)
    return out


def _on_or_before(days: list[str], d: str) -> str | None:
    c = [x for x in days if x <= d]
    return c[-1] if c else None


def _after(days: list[str], d: str) -> str | None:
    c = [x for x in days if x > d]
    return c[0] if c else None


def compute(data_dir: Path) -> dict | None:
    files = sorted((data_dir / "holders").glob("20*.json"))
    weeks = [(f.stem, _load(f, {}) or {}) for f in files]
    weeks = [(d, x) for d, x in weeks if len(x) >= FULL_MARKET]
    if len(weeks) < 2:
        return None
    px, ix = _prices(data_dir)
    days = sorted(px)
    sector = _sector(data_dir)
    names = {}
    for d in days[-5:]:
        names.update({c: v[2] for c, v in px[d].items()})

    def close_on(d, c):
        t = _on_or_before(days, d)
        v = px.get(t, {}).get(c) if t else None
        return v[1] if v and v[1] else None

    # ---- 每週各股變化 ----
    wk = []   # [(日期, {代號: row})]
    for i in range(1, len(weeks)):
        (d0, a), (d1, b) = weeks[i - 1], weeks[i]
        lv0, lv1 = _load_lv(data_dir, d0), _load_lv(data_dir, d1)
        rows = {}
        for c, v in b.items():
            if not STOCK.fullmatch(c) or c not in a or c not in names:
                continue   # 只看上市櫃（興櫃沒有日線，跳過）
            u = a[c]
            if min(u[0], v[0]) < 10 or max(u[0], v[0]) > 10 * min(u[0], v[0]):
                continue   # 集保資料異常（例：3632 研勤 10/16 只剩 1 位股東、400 張以上 100%）
            sh0, sh1 = (lv0.get(c) or [None])[0], (lv1.get(c) or [None])[0]
            if sh0 and sh1 and abs(sh1 / sh0 - 1) > 0.01:
                continue   # 股本異動
            c0, c1 = close_on(d0, c), close_on(d1, c)
            if not c0 or not c1:
                continue   # 兩週沒有都有收盤價：新上市、停牌、下市（集保比例常因上市、公開收購而大跳）
            rows[c] = {
                "d400": round(v[2] - u[2], 2), "d1000": round(v[1] - u[1], 2), "dRetail": round(v[3] - u[3], 2),
                "dPeople": v[0] - u[0], "p400": v[2], "p1000": v[1], "people": v[0], "n1000": v[4] if len(v) > 4 else None,
                "chg": _r((c1 / c0 - 1) * 100), "close": c1,
            }
        wk.append((d1, d0, rows))

    def streak(idx, c, sign):
        n = 0
        for j in range(idx, -1, -1):
            r = wk[j][2].get(c)
            if r and r["d400"] * sign >= 1:
                n += 1
            else:
                break
        return n

    def tags(idx, c, r):
        t = []
        prev = wk[idx - 1][2].get(c) if idx > 0 else None
        if r["d400"] >= 1:
            n = streak(idx, c, 1)
            if n >= 2:
                t.append(f"連買{n}")
            if prev and prev["d400"] < 0:
                t.append("回頭車")
        if r["d400"] <= -1:
            n = streak(idx, c, -1)
            if n >= 2:
                t.append(f"連賣{n}")
            if prev and prev["d400"] > 0:
                t.append("下車")
        if r["d1000"] >= 0.3 and r["d1000"] > r["d400"]:
            t.append("中大戶升格")
        if r["d400"] < 0 and r["d1000"] <= -0.3 and r["d1000"] < r["d400"]:
            t.append("千張降級")
        return t

    def row_out(idx, c, r):
        return {"code": c, "name": names.get(c, ""), "sector": sector.get(c, ""), "tags": tags(idx, c, r),
                **{k: r[k] for k in ("d400", "d1000", "dRetail", "dPeople", "p400", "p1000", "people", "chg")}}

    last = len(wk) - 1
    d1, d0, rows = wk[last]
    ups = sorted(rows.items(), key=lambda kv: -kv[1]["d400"])
    up = [row_out(last, c, r) for c, r in ups[:TOP] if r["d400"] > 0]
    down = [row_out(last, c, r) for c, r in sorted(rows.items(), key=lambda kv: kv[1]["d400"]) if r["d400"] <= -1][:80]

    # ---- 換手：本週 |大戶Δ| ≥ 1 × 上週方向 ----
    prev_rows = wk[last - 1][2] if last > 0 else {}
    groups = {"續買": [], "回頭車": [], "下車": [], "續賣": []}
    for c, r in rows.items():
        p = prev_rows.get(c)
        if not p or abs(r["d400"]) < 1 or p["d400"] == 0:
            continue
        key = ("續買" if p["d400"] > 0 else "回頭車") if r["d400"] > 0 else ("下車" if p["d400"] > 0 else "續賣")
        groups[key].append({"code": c, "name": names.get(c, ""), "prev": p["d400"], "now": r["d400"], "chg": r["chg"]})
    swap = {}
    for k, xs in groups.items():
        xs.sort(key=lambda x: -abs(x["now"]))
        ch = [x["chg"] for x in xs if x["chg"] is not None]
        swap[k] = {"n": len(xs), "avg": _avg(ch), "med": _med(ch), "upN": sum(1 for x in ch if x > 0), "rows": xs}

    # ---- 成績單：第 i 週名單 → 下一週（下個交易日開盤 → 下一資料日收盤）----
    cards = []
    pool = []   # 大戶買組每檔紀錄（條件拆解用）
    for i in range(len(wk) - 1):
        dl, _, rs = wk[i]
        dn = wk[i + 1][0]
        ent = _after(days, dl)
        ex = _on_or_before(days, dn)
        if not ent or not ex or ex < ent:
            continue

        def ret(c):
            o = px.get(ent, {}).get(c)
            e = px.get(ex, {}).get(c)
            if not o or not e or not e[1]:
                return None
            buy = o[0] or o[1]
            return round((e[1] / buy - 1) * 100, 2) if buy else None
        srt = sorted(rs.items(), key=lambda kv: -kv[1]["d400"])
        big = [(rank + 1, c, r) for rank, (c, r) in enumerate(srt[:TOP])]
        small = srt[-TOP:]
        br = [ret(c) for _, c, _ in big]
        sr = [ret(c) for c, _ in small]
        i0 = ix.get(_on_or_before(days, dl))
        i1 = ix.get(ex)
        cards.append({"week": dl, "entry": ent, "exit": ex, "big": _avg(br), "small": _avg(sr), "bigMed": _med(br), "smallMed": _med(sr),
                      "bigUp": sum(1 for x in br if x is not None and x > 0), "bigN": sum(1 for x in br if x is not None),
                      "smallUp": sum(1 for x in sr if x is not None and x > 0), "smallN": sum(1 for x in sr if x is not None),
                      "taiex": _r((i1 / i0 - 1) * 100) if i0 and i1 else None,
                      "best": sorted([{"code": c, "name": names.get(c, ""), "ret": x} for (_, c, _), x in zip(big, br) if x is not None], key=lambda z: -z["ret"])[:3],
                      "worst": sorted([{"code": c, "name": names.get(c, ""), "ret": x} for (_, c, _), x in zip(big, br) if x is not None], key=lambda z: z["ret"])[:3]})
        for (rank, c, r), x in zip(big, br):
            if x is None:
                continue
            t = tags(i, c, r)
            pool.append({"week": dl, "rank": rank, "ret": x, "d1000": r["d1000"], "dPeople": r["dPeople"],
                         "upgrade": "中大戶升格" in t, "streak": any(s.startswith("連買") for s in t), "comeback": "回頭車" in t})

    conds = [
        ("榜單前 10 名", "第 11～50 名", lambda p: p["rank"] <= 10),
        ("千張同步（千張Δ ≥ +1pp）", "千張沒跟上", lambda p: p["d1000"] >= 1),
        ("中大戶升格", "其他", lambda p: p["upgrade"]),
        ("連買 2 週以上", "只買 1 週", lambda p: p["streak"]),
        ("回頭車（上週減、本週增）", "其他", lambda p: p["comeback"]),
        ("股東人數減少", "股東人數增加或不變", lambda p: p["dPeople"] < 0),
    ]
    split = []
    last_week = cards[-1]["week"] if cards else None
    for a_lab, b_lab, f in conds:
        def stat(xs):
            r = [p["ret"] for p in xs]
            return {"n": len(r), "avg": _avg(r), "up": sum(1 for x in r if x > 0), "down": sum(1 for x in r if x < 0)}
        cur = [p for p in pool if p["week"] == last_week]
        wins = n_w = 0
        for w in sorted({p["week"] for p in pool}):
            xa = [p["ret"] for p in pool if p["week"] == w and f(p)]
            xb = [p["ret"] for p in pool if p["week"] == w and not f(p)]
            if xa and xb:
                n_w += 1
                wins += int(st.mean(xa) > st.mean(xb))
        split.append({"a": a_lab, "b": b_lab, "curA": stat([p for p in cur if f(p)]), "curB": stat([p for p in cur if not f(p)]),
                      "allA": stat([p for p in pool if f(p)]), "allB": stat([p for p in pool if not f(p)]), "wins": wins, "weeks": n_w})

    done = [c for c in cards if c["big"] is not None and c["small"] is not None]
    down_w = [c for c in done if (c["taiex"] or 0) < 0]
    up_w = [c for c in done if (c["taiex"] or 0) > 0]
    summary = {
        "weeks": len(done),
        "bigWins": sum(1 for c in done if c["big"] > c["small"]),
        "bigAvg": _avg([c["big"] for c in done]), "smallAvg": _avg([c["small"] for c in done]), "taiexAvg": _avg([c["taiex"] for c in done]),
        "downWeeks": len(down_w), "bigWinsDown": sum(1 for c in down_w if c["big"] > c["small"]),
        "upWeeks": len(up_w), "smallWinsUp": sum(1 for c in up_w if c["small"] > c["big"]),
    }

    # ---- 個股特寫用：各分級位移（兩週都有分級資料才有）----
    lv0, lv1 = _load_lv(data_dir, d0), _load_lv(data_dir, d1)
    levels = {}
    for c in set(lv0) & set(lv1):
        if not STOCK.fullmatch(c):
            continue
        a, b = lv0[c], lv1[c]
        levels[c] = [[b[1][k] - a[1][k], round(b[2][k] - a[2][k], 2)] for k in range(15)]

    return {
        "week": d1, "prev": d0, "weeks": [w[0] for w in wk], "nStocks": len(rows),
        "up": up, "down": down, "swap": swap, "cards": cards, "split": split, "summary": summary,
        "levelNames": LEVELS, "levelsFrom": min((f.name[:10] for f in (data_dir / "holders_lv").glob("20*.json.gz")), default=None)
        if (data_dir / "holders_lv").exists() else None,
        "_levels": levels,
    }


def build(data_dir: Path, public_dir: Path):
    doc = compute(data_dir)
    out = public_dir / "chips"
    out.mkdir(parents=True, exist_ok=True)
    if not doc:
        (out / "lens.json").write_text(json.dumps({"week": None}), encoding="utf-8")
        print("  籌碼透視鏡：全市場資料不到 2 週")
        return
    levels = doc.pop("_levels")
    (out / "lens.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / "lens_levels.json").write_text(json.dumps(levels, separators=(",", ":")), encoding="utf-8")
    print(f"  籌碼透視鏡：{doc['week']}（比 {doc['prev']}）增 {len(doc['up'])}、減 {len(doc['down'])}、成績單 {len(doc['cards'])} 週、分級 {len(levels)} 檔")


if __name__ == "__main__":
    import sys
    root = Path(__file__).resolve().parent.parent
    d = compute(root / "data")
    if not d:
        sys.exit("沒有資料")
    d.pop("_levels")
    print(json.dumps({k: d[k] for k in ("week", "prev", "weeks", "nStocks", "summary")}, ensure_ascii=False, indent=1))
    for c in d["cards"]:
        print(c["week"], c["entry"], c["exit"], c["big"], c["small"], c["taiex"])
    for r in d["up"][:10]:
        print(r)
    for s in d["split"]:
        print(s)
    print({k: (v["n"], v["avg"]) for k, v in d["swap"].items()})
