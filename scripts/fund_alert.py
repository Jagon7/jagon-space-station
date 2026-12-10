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
def revenue_hits(liq: dict) -> list[dict]:
    fs = sorted((DATA / "fund" / "revenue").glob("20??-??.json"))
    if not fs:
        return []
    hist = {f.stem: _load(f, {}) or {} for f in fs[-(REV_LOOK + 1):]}
    months = sorted(hist)
    m = months[-1]
    out = []
    for c, v in hist[m].items():
        rev, ly = v[3], v[4]
        if not rev or not ly or ly <= 0 or rev <= 0:
            continue
        yoy = rev / ly - 1
        if yoy < REV_YOY:
            continue
        pm = months[-2] if len(months) > 1 else None
        prev = (hist[pm].get(c) or [None] * 4)[3] if pm else None
        mom = rev / prev - 1 if prev else None
        if mom is None or mom < 0:
            continue
        past = [hist[x][c][3] for x in months[:-1] if c in hist[x] and hist[x][c][3]]
        if len(past) < 12 or rev <= max(past):
            continue
        if liq.get(c, 0) < MIN_VAL:
            continue
        py = [hist[x][c][3] / hist[x][c][4] - 1 for x in months[-4:-1] if c in hist[x] and hist[x][c][3] and hist[x][c][4] and hist[x][c][4] > 0]
        acc = yoy - st.mean(py) if len(py) == 3 else None
        if acc is None or acc < REV_ACC:
            continue
        cum = v[5] / v[6] - 1 if v[5] and v[6] and v[6] > 0 else None
        out.append({"key": f"rev:{m}:{c}", "code": c, "name": v[0], "ind": v[1], "month": m, "rev": rev, "yoy": yoy, "mom": mom,
                    "cum": cum, "acc": acc, "n": len(past), "note": (v[7] or "").strip(), "liq": liq.get(c, 0)})
    out.sort(key=lambda r: -r["yoy"])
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
    out.sort(key=lambda r: -(r["pos"] - r["neg"]))
    return out


# ------------------------------------------------------------------ 字卡
def pct(x) -> str:
    return "—" if x is None else f"{x * 100:+.0f}%"


def card_rev(rows: list[dict], dry: bool):
    from line_flex import Msg
    m = Msg(("【測試】" if dry else "") + f"📈 營收開很好（{rows[0]['month'][:4]}/{int(rows[0]['month'][5:])} 月）", f"{len(rows)} 家新公布", accent="#DC2626")
    m.line(f"✅ 條件：月營收年增 ≥ {REV_YOY:.0%}、年增率比前 3 個月平均高 ≥ {REV_ACC * 100:.0f} 個百分點（成長加速）、月增 ≥ 0、"
           "創近 3 年（有資料期間）新高、近 20 日均成交 ≥ 3,000 萬", bold=True)
    for r in rows[:25]:
        m.stock(r["name"], r["code"], f"年增 {pct(r['yoy'])}", f"月增 {pct(r['mom'])}", up=True,
                sub=f"{yi(r['rev'])}・前 3 月年增平均 {pct(r['yoy'] - r['acc'])}・創 {r['n'] + 1} 個月新高・累計年增 {pct(r['cum'])}・{r['ind']}" + (f"・{r['note'][:40]}" if r["note"] else ""))
    if len(rows) > 25:
        m.line(f"另有 {len(rows) - 25} 家：" + "、".join(r["name"] for r in rows[25:60]), color="#64748B")
    m.note("資料：公開資訊觀測站月營收。只是公布值篩選，不代表股價會漲")
    return m


def card_self(rows: list[dict], dry: bool):
    from line_flex import Msg
    m = Msg(("【測試】" if dry else "") + "💰 自結獲利開很好", f"{len(rows)} 家新公布", accent="#DC2626")
    m.line(f"✅ 條件：當期稅前淨利 > 0，比去年同期（自結，沒有就用季報）年增 ≥ {SELF_YOY:.0%} 或轉虧為盈；近 20 日均成交 ≥ 3,000 萬", bold=True)
    for r in rows[:25]:
        per = r["per"].replace("-", "/") if "Q" in r["per"] else f"{r['per'][:4]}/{int(r['per'][5:])} 月"
        m.stock(r["name"], r["code"], "轉虧為盈" if r["turn"] else f"稅前年增 {pct(r['yoy'])}", per, up=True,
                sub=f"稅前 {yi(r['pt'])}（去年 {yi(r['base'])}，{r['src']}）" + (f"・估稅前 EPS {r['eps']:.2f} 元" if r["eps"] is not None else "")
                + (f"・{r['note'][:40]}" if r["note"] else ""))
    m.note("資料：公開資訊觀測站自結損益（未經會計師核閱）。EPS 是用最近一季淨利 ÷ EPS 推回股數估的")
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
    m.note("資料：鉅亨網法說報導（關鍵字計分，不是 AI 判讀；口頭展望不等於實際營收）")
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
        jobs.append(("rev", revenue_hits(liq), card_rev))
    if a.self:
        jobs.append(("self", self_hits(liq), card_self))
    if a.conf:
        jobs.append(("conf", conf_hits(today), card_conf))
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
            m = mk(new, a.dry_run)
            print(m.text())
            if not a.dry_run:
                import notify
                ok = bool(notify.send_telegram(m))
                if not ok:
                    print("  Telegram 送不出去，下次再推")
        if a.dry_run:
            continue
        if ok:
            for r in new:
                sent[r["key"]] = today
        cut = (date.fromisoformat(today) - timedelta(days=500)).isoformat()
        sp.parent.mkdir(parents=True, exist_ok=True)
        sp.write_text(json.dumps({"sent": {k: v for k, v in sent.items() if v >= cut}}, ensure_ascii=False, indent=0), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
