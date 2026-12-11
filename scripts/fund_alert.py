#!/usr/bin/env python3
"""
營收／自結／法說「開很好」通知 → Telegram（新公布、符合條件、沒推過的才推）

  --revenue  月營收（data/fund/revenue/<YYYY-MM>.json，fetch_fundamentals.py）
             ✅ 條件：當月營收年增 ≥ 30%、年增率比前 3 個月平均高 ≥ 10 個百分點（加速）、月增 ≥ 0%、
                     創近 36 個月（有資料期間）新高、近 20 日均成交 ≥ 3,000 萬
  --self     自結損益（data/fund/selfreport/<YYYY-MM>.json、<YYYY>Q<n>.json）
             ✅ 條件：當期稅前淨利 > 0，而且比去年同期自結（沒有就用季報）年增 ≥ 30% 或轉虧為盈；近 20 日均成交 ≥ 3,000 萬
             附「估計稅前 EPS」＝當期稅前 ÷ 股數（股數＝最近一季母公司淨利 ÷ EPS 推回）
  --conf     法說會新聞（data/intel/confnews.json，fetch_intel.py；鉅亨網〈XX法說〉報導）
             ✅ 條件：同一家公司當天的法說報導，正面字（成長、創新高、上修、供不應求、看旺…）減負面字（下滑、保守、下修…）≥ 4，
             而且標題本身不是負面；最近 2 天的報導
其他來源（都併進同一張卡、同一個去重 key）：
  - 營收「⚡ 早鳥」：月營收表還沒收到的，用公開資訊觀測站重大訊息主旨（data/announcements.json）或新聞標題
    （鉅亨 data/intel/news.json＋Google 新聞 RSS）的「X 月營收 N 億」套同一套條件；標題沒金額 → 同一小段有年增 ≥ 30% 且創新高才算
  - 自結「📰 新聞先報」：標題只有一家公司、有「自結」，年增 ≥ 30%（沒寫年增就要轉盈／創新高），沒有負面字
  - 法說：鉅亨／Google 新聞標題有「法說」的單一公司，標題正面字 − 負面字 ≥ 2 且沒有負面字；
    每家都附公開資訊觀測站法說會主題與中文簡報連結（data/fund/events.json）
  - 已符合的公司，卡片附最多 2 則相關新聞標題
第一次執行（狀態檔不存在）只記錄、不推，避免一次推一大堆舊資料。
狀態：data/notify/fund-alerted-<rev|self|conf>.json；用法：python scripts/fund_alert.py [--revenue] [--self] [--conf] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics as st
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE_DIR = DATA / "notify"   # fund-alerted-rev.json／-self.json／-conf.json（分開存：營收自結在 fetch.yml、法說在 fetch-intel.yml，避免互相覆蓋）
TPE = timezone(timedelta(hours=8))
REV_ACC = 0.10   # 年增率要比前 3 個月平均年增率高 10 個百分點以上（成長加速＝超乎預期）
REV_YOY, REV_LOOK, SELF_YOY, MIN_VAL, CONF_SCORE = 0.30, 36, 0.30, 3e7, 4
POS = ("創新高", "新高", "創高", "看好", "看旺", "樂觀", "上修", "調升", "上調", "成長", "強勁", "暢旺", "爆發", "翻倍", "供不應求",
       "滿載", "擴產", "優於預期", "超預期", "雙位數", "倍增", "大幅成長", "增溫", "回溫", "轉盈", "漲價", "放量", "新動能", "亮眼", "大爆發")
NEG = ("下滑", "衰退", "保守", "下修", "調降", "疲弱", "不如預期", "低於預期", "虧損", "轉虧", "淡季", "庫存調整", "減少", "趨緩",
       "壓力", "審慎", "不確定", "放緩", "砍單", "降價", "下降")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def liquidity() -> dict:
    """{代號: 近 20 個交易日平均成交金額}"""
    fs = sorted((DATA / "daily").glob("20*.json"))[-20:]
    acc: dict = {}
    for f in fs:
        q = (_load(f, {}) or {}).get("q") or {}
        for c, v in q.items():
            if v and len(v) > 8 and v[8]:
                acc.setdefault(c, []).append(v[8])
    return {c: st.mean(v) for c, v in acc.items()}


def yi(x: float) -> str:
    """千元 → 億"""
    return f"{x / 1e5:,.1f} 億" if abs(x) >= 1e5 else f"{x / 10:,.0f} 萬"


# ------------------------------------------------------------------ 月營收
def rev_hist() -> dict:
    fs = sorted((DATA / "fund" / "revenue").glob("20??-??.json"))
    return {f.stem: _load(f, {}) or {} for f in fs[-(REV_LOOK + 13):]}


def _ym_add(m: str, k: int) -> str:
    y, mo = int(m[:4]), int(m[5:]) + k
    while mo < 1:
        y, mo = y - 1, mo + 12
    while mo > 12:
        y, mo = y + 1, mo - 12
    return f"{y}-{mo:02d}"


def rev_eval(c: str, m: str, rev: float, ly: float | None, hist: dict, liq: dict) -> dict | None:
    """營收條件（千元）：年增 ≥ 30%、比前 3 個月平均年增高 ≥ 10 個百分點、月增 ≥ 0、創近 36 個月新高、流動性"""
    if ly is None:
        ly = (hist.get(_ym_add(m, -12), {}).get(c) or [None] * 4)[3]
    if not rev or not ly or ly <= 0 or rev <= 0:
        return None
    yoy = rev / ly - 1
    if yoy < REV_YOY or liq.get(c, 0) < MIN_VAL:
        return None
    prev = (hist.get(_ym_add(m, -1), {}).get(c) or [None] * 4)[3]
    mom = rev / prev - 1 if prev else None
    if mom is None or mom < 0:
        return None
    before = [x for x in sorted(hist) if x < m][-REV_LOOK:]
    past = [hist[x][c][3] for x in before if c in hist[x] and hist[x][c][3]]
    if len(past) < 12 or rev <= max(past):
        return None
    py = [hist[x][c][3] / hist[x][c][4] - 1 for x in before[-3:] if c in hist[x] and hist[x][c][3] and hist[x][c][4] and hist[x][c][4] > 0]
    acc = yoy - st.mean(py) if len(py) == 3 else None
    if acc is None or acc < REV_ACC:
        return None
    return {"yoy": yoy, "mom": mom, "acc": acc, "n": len(past)}


def revenue_hits(liq: dict, hist: dict | None = None) -> list[dict]:
    hist = hist if hist is not None else rev_hist()
    if not hist:
        return []
    m = max(hist)
    out = []
    for c, v in hist[m].items():
        e = rev_eval(c, m, v[3], v[4], hist, liq)
        if not e:
            continue
        cum = v[5] / v[6] - 1 if v[5] and v[6] and v[6] > 0 else None
        out.append({"key": f"rev:{m}:{c}", "code": c, "name": v[0], "ind": v[1], "month": m, "rev": v[3], **e,
                    "cum": cum, "note": (v[7] or "").strip(), "liq": liq.get(c, 0), "src": "公開資訊觀測站月營收"})
    out.sort(key=lambda r: -r["yoy"])
    return out


# ------------------------------------------------------------------ 新聞（鉅亨＋Google 新聞）與重大訊息（公開資訊觀測站）
GN_Q = {"rev": ("營收 創新高", "月營收 年增", "營收 雙增"), "self": ("自結 獲利", "自結 EPS", "自結 淨利"),
        "conf": ("法說會", "法說 展望", "法說 成長")}
_NEWS: dict = {}


def _names():
    import fetch_intel as FI
    names = FI.stock_names()
    return FI, sorted(((n, c) for n, c in names.items() if len(n) >= 2), key=lambda kv: -len(kv[0])), {c: n for n, c in names.items()}


def news(kind: str, today: str, days: int = 3, gn: bool = True) -> list[dict]:
    """最近 days 天、標題含關鍵字的個股新聞 [{date, codes, title, src, url}]：鉅亨（data/intel/news.json）＋ Google 新聞 RSS"""
    if kind in _NEWS:
        return _NEWS[kind]
    key = {"rev": "營收", "self": "自結", "conf": "法說"}[kind]
    FI, by_len, _ = _names()
    cut = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    out, seen = [], set()
    for x in (_load(DATA / "intel" / "news.json", {}) or {}).get("items") or []:
        d = datetime.fromtimestamp(x[1], TPE).date().isoformat()
        if d >= cut and key in x[3]:
            out.append({"date": d, "codes": x[2], "title": x[3], "src": "鉅亨", "url": f"https://news.cnyes.com/news/id/{x[0]}"})
            seen.add(re.sub(r"\W", "", x[3])[:20])
    if gn:
        import html
        import time
        for q in GN_Q[kind]:
            try:
                r = FI.S.get("https://news.google.com/rss/search", params={"q": f"{q} when:{days}d", "hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"}, timeout=30)
            except Exception:  # noqa: BLE001
                continue
            for it in re.findall(r"<item>(.*?)</item>", r.text, re.S):
                title = html.unescape((re.search(r"<title>(.*?)</title>", it, re.S) or [None, ""])[1])
                head, _, src = title.rpartition(" - ")
                head = head or title
                pub = (re.search(r"<pubDate>(.*?)</pubDate>", it) or [None, ""])[1]
                try:
                    d = datetime.strptime(pub[5:25], "%d %b %Y %H:%M:%S").replace(tzinfo=timezone.utc).astimezone(TPE).date().isoformat()
                except ValueError:
                    continue
                sig = re.sub(r"\W", "", head)[:20]
                if d < cut or key not in head or sig in seen:
                    continue
                codes = sorted(FI.names_in(head, by_len))
                if not codes:
                    continue
                seen.add(sig)
                out.append({"date": d, "codes": codes, "title": head, "src": src or "Google 新聞",
                            "url": html.unescape((re.search(r"<link>(.*?)</link>", it, re.S) or [None, ""])[1])})
            time.sleep(1)
    _NEWS[kind] = out
    return out


def mops_ann(key: str) -> list[dict]:
    """公開資訊觀測站重大訊息（data/announcements.json，fetch_data.py：當天上市＋上櫃）主旨含 key 的"""
    d = _load(DATA / "announcements.json", {}) or {}
    return [x for x in d.get("data") or [] if key in (x.get("content") or "")]


def news_for(kind: str, today: str, code: str, n: int = 2) -> list[str]:
    return [f"{x['title']}（{x['src']}）" for x in news(kind, today) if code in x["codes"] and len(x["codes"]) <= 2][:n]


NUM_YI = re.compile(r"([\d,]+(?:\.\d+)?)\s*(億|萬)")
YOY_T = re.compile(r"年增(?:逾|近|約|達)?\s*([\d.]+)\s*(%|％|成|倍)")


def _yoy_title(t: str) -> float | None:
    m = YOY_T.search(t)
    if m:
        v = float(m.group(1))
        return v / 100 if m.group(2) in "%％" else v / 10 if m.group(2) == "成" else v
    return 1.0 if "翻倍" in t else None


def _month_of(t: str, today: str) -> str | None:
    """標題的單月營收月份（「前 11 月」「1-11 月」這種累計不算）"""
    m = re.search(r"(?<![前\d\-－~～])(\d{1,2})月(?:份)?(?:合併)?(?:自結)?(?:營收|營業收入)", t)
    if not m or not 1 <= int(m.group(1)) <= 12:
        return None
    mo, y = int(m.group(1)), int(today[:4])
    if mo > int(today[5:7]):
        y -= 1
    return f"{y}-{mo:02d}"


def rev_early_hits(liq: dict, today: str, hist: dict, have: set) -> list[dict]:
    """公開資訊觀測站月營收表還沒收到的：重大訊息主旨或新聞標題有「X 月營收 N 億」→ 用同一套條件；
    標題沒有金額 → 年增 ≥ 30% 而且「創新高」才算（較寬鬆，卡片標示）"""
    _, _, name = _names()
    out, done = [], set(have)
    cands = []
    for x in mops_ann("營收"):
        ro = re.search(r"(\d{2,3})年(\d{1,2})月", x["content"])
        m = f"{int(ro.group(1)) + 1911}-{int(ro.group(2)):02d}" if ro else None
        cands.append((x["code"], m, x["content"], "公開資訊觀測站重大訊息", None, 1))
    for x in news("rev", today):
        if len(x["codes"]) > 2:
            continue
        m = _month_of(x["title"], today)
        for c in x["codes"]:
            nm = name.get(c, "")
            # 兩家的標題：股名要在「X 月營收」前面最近
            if len(x["codes"]) == 2 and nm and m:
                pos = x["title"].find(f"{int(m[5:])}月")
                other = [name.get(o, "") for o in x["codes"] if o != c]
                if not (0 <= x["title"].find(nm) < pos) or any(0 <= x["title"].find(o) < pos and x["title"].find(o) > x["title"].find(nm) for o in other if o):
                    continue
            cands.append((c, m, x["title"], x["src"], x.get("url"), len(x["codes"])))
    for c, m, text, src, url, nc in cands:
        if not m or m in hist and c in hist[m] or (c, m) in done:
            continue
        seg = text[text.find(f"{int(m[5:])}月"):] if f"{int(m[5:])}月" in text else text
        a = NUM_YI.search(seg)
        rev = (float(a.group(1).replace(",", "")) * (1e5 if a.group(2) == "億" else 10)) if a else None
        if rev and "前" not in seg[:a.start()][-6:]:
            e = rev_eval(c, m, rev, None, hist, liq)
            if not e:
                continue
            weak = False
        else:
            # 沒有金額：只看「X 月營收」同一小段（空白、逗號、／ 分開）裡的年增，避免把累計年增或別家的年增算進來
            segs = [g for g in re.split(r"[\s，,、／/｜|;；：:]+", text) if f"{int(m[5:])}月" in g and "營收" in g]
            y = _yoy_title(segs[0]) if segs and not re.search(r"前\d|累計|\d-\d", segs[0]) else None
            if y is None or nc != 1 or y < REV_YOY or not re.search(r"新高|創高|登峰|登頂|改寫", text) or liq.get(c, 0) < MIN_VAL:
                continue
            e, rev, weak = {"yoy": y, "mom": None, "acc": None, "n": None}, None, True
        done.add((c, m))
        out.append({"key": f"rev:{m}:{c}", "code": c, "name": name.get(c, c), "ind": "", "month": m, "rev": rev, **e, "cum": None,
                    "note": text[:60], "liq": liq.get(c, 0), "src": src, "weak": weak, "url": url})
    return out


# ------------------------------------------------------------------ 自結
def shares() -> dict:
    """{代號: 股數}，由最近一季母公司淨利（千元）÷ EPS 推回"""
    out = {}
    for f in sorted((DATA / "fund" / "income").glob("20??Q?.json"))[-4:]:
        for c, v in (_load(f, {}) or {}).items():
            ni, eps = v[6], v[7]
            if ni and eps and abs(eps) >= 0.05:
                out[c] = ni * 1000 / eps
    return out


def self_hits(liq: dict) -> list[dict]:
    d = DATA / "fund" / "selfreport"
    fs = sorted(d.glob("20*.json"))
    if not fs:
        return []
    sh = shares()
    out = []
    # 最近兩個月份檔＋最近一個季檔（公司常晚報）
    pick = [f for f in fs if "Q" not in f.stem][-2:] + [f for f in fs if "Q" in f.stem][-1:]
    for f in pick:
        per = f.stem
        ly_per = f"{int(per[:4]) - 1}{per[4:]}"
        cur, ly = _load(f, {}) or {}, _load(d / f"{ly_per}.json", {}) or {}
        inc_ly = _load(DATA / "fund" / "income" / f"{ly_per}.json", {}) or {} if "Q" in per else {}
        inc_ly_prev = {}
        if "Q" in per and per[-1] != "1":
            inc_ly_prev = _load(DATA / "fund" / "income" / f"{int(per[:4]) - 1}Q{int(per[-1]) - 1}.json", {}) or {}
        for c, v in cur.items():
            pt = v[4]
            if pt is None or pt <= 0:
                continue
            base, src = None, ""
            if c in ly and ly[c][4] is not None:
                base, src = ly[c][4], "去年同期自結"
            elif c in inc_ly and inc_ly[c][5] is not None:   # 季報是年初累計 → 單季＝本季累計－上季累計
                prev = (inc_ly_prev.get(c) or [None] * 6)[5] if per[-1] != "1" else 0
                if prev is not None:
                    base, src = inc_ly[c][5] - prev, "去年同季季報"
            if base is None:
                continue
            turn = base <= 0
            yoy = None if turn else pt / base - 1
            if not turn and yoy < SELF_YOY:
                continue
            if liq.get(c, 0) < MIN_VAL:
                continue
            eps = pt * 1000 / sh[c] if sh.get(c) else None
            out.append({"key": f"self:{per}:{c}", "code": c, "name": v[0], "per": per, "pt": pt, "base": base, "yoy": yoy, "turn": turn,
                        "op": v[2], "cumPt": v[5], "eps": eps, "src": src, "note": (v[6] or "").strip()})
    out.sort(key=lambda r: (not r["turn"], -(r["yoy"] or 0)))
    return out


def self_news_hits(liq: dict, today: str, have: set) -> list[dict]:
    """自結：新聞標題（單一公司）有「自結」而且年增 ≥ 30%／轉盈／創新高、沒有負面字；公開資訊觀測站自結表還沒收到的"""
    _, _, name = _names()
    out, done = [], set()
    for x in news("self", today):
        if len(x["codes"]) != 1:
            continue
        c, t = x["codes"][0], x["title"]
        y = _yoy_title(t)
        good = (y >= SELF_YOY) if y is not None else bool(re.search(r"轉盈|轉虧為盈|新高|創高", t))
        if not good or any(w in t for w in NEG) or liq.get(c, 0) < MIN_VAL:
            continue
        mo = re.search(r"(\d{1,2})月", t)
        ym = None
        if mo and 1 <= int(mo.group(1)) <= 12 and not re.search(r"前\s*$", t[:mo.start()]):
            ym = f"{int(today[:4]) - (int(mo.group(1)) > int(today[5:7]))}-{int(mo.group(1)):02d}"
        k = f"self:{ym}:{c}" if ym else f"self:news:{x['date'][:7]}:{c}"
        if k in done or any(h.endswith(f":{c}") for h in have):
            continue
        done.add(k)
        out.append({"key": k, "code": c, "name": name.get(c, c), "title": t, "src": x["src"], "date": x["date"], "yoy": y,
                    "mops": [a["content"] for a in mops_ann("自結") if a["code"] == c][:1]})
    return out


# ------------------------------------------------------------------ 法說
def score(text: str) -> tuple[int, int]:
    return sum(text.count(w) for w in POS), sum(text.count(w) for w in NEG)


def conf_hits(today: str) -> list[dict]:
    items = (_load(DATA / "intel" / "confnews.json", {}) or {}).get("items") or []
    cut = (date.fromisoformat(today) - timedelta(days=2)).isoformat()
    by: dict = {}
    for it in items:
        if not it.get("code") or (it.get("date") or "") < cut:
            continue
        by.setdefault((it["code"], it["date"]), []).append(it)
    out = []
    for (c, d), its in by.items():
        txt = " ".join((i.get("title") or "") + " " + " ".join(i.get("points") or []) for i in its)
        p, n = score(txt)
        tp, tn = score(" ".join(i.get("title") or "" for i in its))
        if p - n < CONF_SCORE or tn > tp:
            continue
        pts = []
        for i in its:
            for x in i.get("points") or []:
                xp, xn = score(x)
                if xp > xn and x not in pts:
                    pts.append(x)
        pts.sort(key=lambda x: -(score(x)[0] - score(x)[1]))
        out.append({"key": f"conf:{d}:{c}", "code": c, "name": its[0].get("name") or c, "date": d, "pos": p, "neg": n,
                    "titles": [i["title"] for i in its if i.get("title")][:3], "points": pts[:3],
                    "url": next((i["url"] for i in its if i.get("url")), None)})
    # 其他媒體（鉅亨個股新聞、Google 新聞）：標題有「法說」的單一公司，標題正面字 − 負面字 ≥ 2、沒有負面字
    got = {(r["code"], r["date"]) for r in out}
    nb: dict = {}
    for x in news("conf", today, days=2):
        if len(x["codes"]) != 1:
            continue
        nb.setdefault((x["codes"][0], x["date"]), []).append(x)
    _, _, name = _names()
    for (c, d), xs in nb.items():
        if (c, d) in got or any(r["code"] == c for r in out):
            continue
        p, n = score(" ".join(x["title"] for x in xs))
        if p - n < 2 or n:
            continue
        out.append({"key": f"conf:{d}:{c}", "code": c, "name": name.get(c, c), "date": d, "pos": p, "neg": n,
                    "titles": [f"{x['title']}（{x['src']}）" for x in xs][:3], "points": [], "url": xs[0].get("url")})
    # 公開資訊觀測站法說會資料：主題、中文簡報
    ev = {}
    for row in (_load(DATA / "fund" / "events.json", {}) or {}).get("conf") or []:
        if isinstance(row, list) and len(row) > 7:
            ev.setdefault(row[1], []).append(row)
    for r in out:
        rows = [x for x in ev.get(r["code"], []) if x[0] <= r["date"]]
        if rows:
            x = max(rows, key=lambda x: x[0])
            r["mops"] = {"date": x[0], "msg": (x[6] or "")[:80], "pdf": x[7]}
    out.sort(key=lambda r: -(r["pos"] - r["neg"]))
    return out


# ------------------------------------------------------------------ 字卡
def pct(x) -> str:
    return "—" if x is None else f"{x * 100:+.0f}%"


def card_rev(rows: list[dict], dry: bool):
    from line_flex import Msg
    ms = sorted({r["month"] for r in rows})
    m = Msg(("【測試】" if dry else "") + f"📈 營收開很好（{'、'.join(f'{x[:4]}/{int(x[5:])}' for x in ms)} 月）", f"{len(rows)} 家新公布", accent="#DC2626")
    m.line(f"✅ 條件：月營收年增 ≥ {REV_YOY:.0%}、年增率比前 3 個月平均高 ≥ {REV_ACC * 100:.0f} 個百分點（成長加速）、月增 ≥ 0、"
           "創近 3 年（有資料期間）新高、近 20 日均成交 ≥ 3,000 萬", bold=True)
    for r in rows[:25]:
        if r.get("weak"):
            sub = f"⚡ 早鳥（{r['src']}標題，沒有金額，只確認年增 ≥ 30% 且創新高）：{r['note']}"
        elif r.get("src", "").startswith("公開資訊觀測站月營收"):
            sub = (f"{yi(r['rev'])}・前 3 月年增平均 {pct(r['yoy'] - r['acc'])}・創 {r['n'] + 1} 個月新高・累計年增 {pct(r['cum'])}・{r['ind']}"
                   + (f"・{r['note'][:40]}" if r["note"] else ""))
        else:
            sub = f"⚡ 早鳥（{r['src']}，月營收表還沒收到）{yi(r['rev'])}・前 3 月年增平均 {pct(r['yoy'] - r['acc'])}・創 {r['n'] + 1} 個月新高：{r['note'][:40]}"
        nw = r.get("news") or []
        if nw:
            sub += "｜📰 " + nw[0][:60]
        m.stock(r["name"], r["code"], f"年增 {pct(r['yoy'])}", f"月增 {pct(r['mom'])}" if r.get("mom") is not None else "", up=True, sub=sub)
    if len(rows) > 25:
        m.line(f"另有 {len(rows) - 25} 家：" + "、".join(r["name"] for r in rows[25:60]), color="#64748B")
    m.note("資料：公開資訊觀測站月營收＋重大訊息、鉅亨與 Google 新聞標題（⚡ 早鳥＝月營收表還沒收到，用標題數字算，可能四捨五入）。只是公布值篩選，不代表股價會漲")
    return m


def card_self(rows: list[dict], dry: bool):
    from line_flex import Msg
    nws = [r for r in rows if r.get("title")]
    rows = [r for r in rows if not r.get("title")]
    m = Msg(("【測試】" if dry else "") + "💰 自結獲利開很好", f"{len(rows) + len(nws)} 家新公布", accent="#DC2626")
    m.line(f"✅ 條件：當期稅前淨利 > 0，比去年同期（自結，沒有就用季報）年增 ≥ {SELF_YOY:.0%} 或轉虧為盈；近 20 日均成交 ≥ 3,000 萬", bold=True)
    for r in rows[:25]:
        per = r["per"].replace("-", "/") if "Q" in r["per"] else f"{r['per'][:4]}/{int(r['per'][5:])} 月"
        m.stock(r["name"], r["code"], "轉虧為盈" if r["turn"] else f"稅前年增 {pct(r['yoy'])}", per, up=True,
                sub=f"稅前 {yi(r['pt'])}（去年 {yi(r['base'])}，{r['src']}）" + (f"・估稅前 EPS {r['eps']:.2f} 元" if r["eps"] is not None else "")
                + (f"・{r['note'][:40]}" if r["note"] else "") + (f"｜📰 {r['news'][0][:50]}" if r.get("news") else ""))
    if nws:
        m.section("📰 新聞先報（公開資訊觀測站自結表還沒收到）")
        m.line("條件：標題只有一家公司、有「自結」，年增 ≥ 30% 或轉盈或創新高，而且沒有負面字", color="#64748B")
        for r in nws[:15]:
            m.stock(r["name"], r["code"], f"年增 {pct(r['yoy'])}" if r["yoy"] is not None else "", r["date"][5:].replace("-", "/"), up=True,
                    sub=f"{r['title'][:70]}（{r['src']}）" + (f"・重大訊息：{r['mops'][0][:30]}" if r["mops"] else ""))
    m.note("資料：公開資訊觀測站自結損益（未經會計師核閱）、重大訊息、鉅亨與 Google 新聞標題。EPS 是用最近一季淨利 ÷ EPS 推回股數估的")
    return m


def card_conf(rows: list[dict], dry: bool):
    from line_flex import Msg
    m = Msg(("【測試】" if dry else "") + "🎤 法說講很好", f"{len(rows)} 家", accent="#DC2626")
    m.line(f"✅ 條件：當天法說報導正面字（成長、創新高、上修、供不應求、看旺…）減負面字（下滑、保守、下修…）≥ {CONF_SCORE}，標題不是負面", bold=True)
    for r in rows[:10]:
        m.section(f"{r['name']} {r['code']}・{r['date'][5:].replace('-', '/')}（正 {r['pos']}／負 {r['neg']}）")
        for t in r["titles"][:2]:
            m.line(t, bold=True)
        for x in r["points"][:2]:
            m.line("・" + re.sub(r"\s+", "", x)[:110], color="#475569")
        if r.get("mops"):
            mp = r["mops"]
            m.line(f"・公開資訊觀測站：{mp['date'][5:].replace('-', '/')} {mp['msg']}" + (f"（簡報 {mp['pdf']}）" if mp.get("pdf") else ""), color="#64748B")
    m.note("資料：鉅亨網法說報導＋鉅亨／Google 新聞標題（關鍵字計分，不是 AI 判讀；口頭展望不等於實際營收）、公開資訊觀測站法說會資料")
    return m


def conf_bad_hits(today: str) -> list[dict]:
    """公告雷達（build_fund_radar）判讀「差」的法說：近一年法說樂觀程度後 15%，或比上一次法說掉 ≥ 0.3；只看近 2 天"""
    import build_fund_radar as R
    cut = (date.fromisoformat(today) - timedelta(days=2)).isoformat()
    rows = [r for r in R.conf_rows(today, rev_hist()) if r["verdict"] == "差" and r["date"] >= cut]
    for r in rows:
        r["key"] = f"confbad:{r['date']}:{r['code']}"
    return rows


def card_conf_bad(rows: list[dict], dry: bool):
    from line_flex import Msg
    m = Msg(("【測試】" if dry else "") + "🥶 法說講得差", f"{len(rows)} 家", accent="#16A34A")
    m.line("✅ 條件：法說樂觀程度（正面字 − 負面字）在近一年法說後 15%，或比同一家上一次法說掉 ≥ 0.3", bold=True)
    for r in rows[:10]:
        prev = f"上次 {r['prev']['date'][5:].replace('-', '/')} {r['prev']['tone']:.2f} → 這次 {r['tone']:.2f}" if r.get("prev") and r["prev"]["tone"] is not None and r["tone"] is not None else f"樂觀程度 {r['tone']:.2f}" if r["tone"] is not None else "樂觀程度 不知道"
        m.stock(r["name"], r["code"], f"負面 {r['neg']}／正面 {r['pos']}", r["date"][5:].replace("-", "/"), up=False,
                sub=prev + (f"・新的負面字：{'、'.join(r['newNeg'])}" if r.get("newNeg") else "") + (f"・月營收年增 {pct(r['revYoy'])}" if r.get("revYoy") is not None else ""))
        for x in r.get("bad", [])[:1]:
            m.line("－ " + x[:100], color="#475569")
    m.note("關鍵字計分，不是逐字稿語意判讀；網頁：公告雷達")
    return m


def merge(cards: list, dry: bool):
    """多個字卡併成一張「📣 公告雷達」"""
    from line_flex import Msg
    if len(cards) == 1:
        return cards[0]
    m = Msg(("【測試】" if dry else "") + "📣 公告雷達", "、".join(c.title.replace("【測試】", "") for c in cards), accent="#DC2626")
    for c in cards:
        m.section(c.title.replace("【測試】", ""), c.subtitle)
        m.items += c.items
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--revenue", action="store_true")
    ap.add_argument("--self", action="store_true")
    ap.add_argument("--conf", action="store_true")
    ap.add_argument("--dry-run", action="store_true", help="只印出，不推、不存狀態")
    ap.add_argument("--all", action="store_true", help="--dry-run 時連推過的也印")
    a = ap.parse_args()
    if not (a.revenue or a.self or a.conf):
        a.revenue = a.self = a.conf = True
    today = datetime.now(TPE).date().isoformat()
    liq = liquidity()
    jobs = []
    if a.revenue:
        hist = rev_hist()
        rows = revenue_hits(liq, hist)
        rows = rev_early_hits(liq, today, hist, {(r["code"], r["month"]) for r in rows}) + rows
        for r in rows:
            r["news"] = news_for("rev", today, r["code"])
        jobs.append(("rev", rows, card_rev))
    if a.self:
        rows = self_hits(liq)
        for r in rows:
            r["news"] = news_for("self", today, r["code"])
        rows += self_news_hits(liq, today, {r["key"] for r in rows})
        jobs.append(("self", rows, card_self))
    if a.conf:
        jobs.append(("conf", conf_hits(today), card_conf))
        try:
            jobs.append(("confbad", conf_bad_hits(today), card_conf_bad))
        except Exception as ex:  # noqa: BLE001
            print(f"法說講得差：失敗 {ex}")
    cards, commit = [], []
    for kind, rows, mk in jobs:
        sp = STATE_DIR / f"fund-alerted-{kind}.json"
        first = not sp.exists()
        sent = (_load(sp, {}) or {}).get("sent", {})
        new = [r for r in rows if a.all or r["key"] not in sent]
        print(f"{kind}：符合 {len(rows)}，新的 {len(new)}")
        ok = True
        if new and first and not a.dry_run:
            print(f"  第一次執行：只記錄 {len(new)} 筆，不推")
        elif new:
            cards.append(mk(new, a.dry_run))
        commit.append((sp, sent, new, bool(new and first)))
    ok = True
    if cards:
        m = merge(cards, a.dry_run)
        print(m.text())
        if not a.dry_run:
            import notify
            ok = bool(notify.send_telegram(m))
            if not ok:
                print("  Telegram 送不出去，下次再推")
    if a.dry_run:
        return 0
    cut = (date.fromisoformat(today) - timedelta(days=500)).isoformat()
    for sp, sent, new, first_run in commit:
        if ok or first_run:
            for r in new:
                sent[r["key"]] = today
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps({"sent": {k: v for k, v in sent.items() if v >= cut}}, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
