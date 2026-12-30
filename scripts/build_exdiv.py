"""
除權息黑K監控 → public/data/exdiv.json
  upcoming 未來 14 天要除息的股票：現金股利、殖利率、近 20 日均成交金額、有沒有個股期、總公司分點近 30 天淨買超、能不能現沖先賣
           符合＝殖利率 ≥ 4%、日均成交 ≥ 5000 萬、總公司淨買超 ≥ 2%（data/strategy/exdiv_hq.json，fetch_strategy.py 每天抓）
           有個股期的最好放空（除息前後融券常暫停）
           r20＝到最新收盤的 20 個交易日漲幅（已扣除權息）；dt＝除息日當沖空的判斷：yes 做、no 因子不符合、None 基本條件不符
  active   除息日已過、還在持有期（除息日起 4 個交易日）的部位：除息日開盤放空到最新收盤的報酬
  done     近期已出場（持滿 4 天）的結果
  backtest data/strategy/exdiv_bt.json（scripts/backtest_exdiv.py 產生的 5 年回測）
"""
from __future__ import annotations

import json
import statistics as st
from datetime import date, datetime, timedelta
from pathlib import Path

from build_strategy import TPE, _load, next_trading_day

MIN_YIELD, MIN_VAL, HOLD, AHEAD = 4.0, 5e7, 4, 14
HQ_MIN = 2.0  # 總公司分點近 30 天淨買超占成交比重（%）
WEAK_MKT = -1.0  # 除息前一天加權漲跌 ≤ 這個值（%）就不做

# 除息日當沖空（個股期，09:00 空、收盤前補）。2026-12-31 使用者決定：基本條件之外，除息前 20 天漲 ≥ 4% 或總公司買超 ≥ 2%，符合一個才做
EXDAY = {"yMin": 3.0, "yMax": 20.0, "minVal": 0.5, "minPx": 10.0, "top": 10, "r20Min": 4.0, "hqMin": 2.0}


def run_up(days: list, code: str, n: int = 20) -> float | None:
    """最近 n 個交易日漲幅 %：每天用「收盤 ÷（收盤 − 漲跌）」相乘，除權息日的漲跌是對參考價算的，所以股利不會算成下跌；
    資料缺 3 天以上或不夠長回 None"""
    if len(days) < n:
        return None
    x, miss = 1.0, 0
    for _, q in days[-n:]:
        v = q.get(code)
        if not v or not v[5] or v[6] is None or v[5] - v[6] <= 0:
            miss += 1
            continue
        x *= v[5] / (v[5] - v[6])
    return None if miss >= 3 else (x - 1) * 100


def exday_judge(u: dict) -> str | None:
    if not (u.get("y") and EXDAY["yMin"] <= u["y"] < EXDAY["yMax"] and u.get("sf") and (u.get("valYi") or 0) >= EXDAY["minVal"]
            and (u.get("close") or 0) >= EXDAY["minPx"] and u["code"][0] != "0"):
        return None
    return "yes" if (u.get("r20") is not None and u["r20"] >= EXDAY["r20Min"]) or (u.get("hq") is not None and u["hq"] >= EXDAY["hqMin"]) else "no"


def build(data_dir: Path, public_dir: Path):
    ev = (_load(data_dir / "fund" / "events.json", {}) or {}).get("exdiv", [])
    days, mkt = [], {}   # mkt＝{日期: 加權漲跌 %}
    for f in sorted((data_dir / "daily").glob("20*.json"))[-60:]:
        doc = _load(f, {})
        if doc.get("q"):
            mkt[doc.get("date", f.stem)] = (doc.get("ix") or [None, None])[1]
            days.append((doc.get("date", f.stem), doc["q"]))
    if not days:
        return
    dates = [d for d, _ in days]
    pos = {d: i for i, d in enumerate(dates)}
    last, q = days[-1]
    holidays = set((_load(data_dir / "calendar.json", {}) or {}).get("holidays", []))
    nxt = next_trading_day(last, holidays)
    sf = set((_load(data_dir / "strategy" / "stockfutures.json", {}) or {}).get("codes", []))
    dtd = (_load(data_dir / "strategy" / "daytrade.json", {}) or {}).get("days", {})
    nox = set((dtd.get(last) or {}).get("x", []))
    insti = {}
    for f in sorted((data_dir / "insti").glob("20*.json"))[-10:]:
        insti[f.stem] = _load(f, {}) or {}

    def avgval(code):
        v = [(qq.get(code) or [0] * 9)[8] or 0 for _, qq in days[-20:]]
        return st.mean(v) if v else 0

    hqs = (_load(data_dir / "strategy" / "exdiv_hq.json", {}) or {}).get("stocks", {})

    def dealer10(code):
        return sum((d.get(code) or [0] * 6)[4] for d in insti.values())

    upcoming, active, done = [], [], []
    horizon = (date.fromisoformat(last) + timedelta(days=AHEAD)).isoformat()
    seen = set()
    for r in sorted(ev, key=lambda r: r[0]):
        d, code, name, mk, kind, cash = r[0], r[1], r[2], r[3], r[4], r[5]
        if not cash or not (len(code) == 4 and code.isdigit()) or (d, code) in seen:
            continue
        seen.add((d, code))
        qq = q.get(code)
        if d > last and d <= horizon and qq:
            px = qq[5]
            y = cash / px * 100 if px else None
            val = avgval(code)
            h = hqs.get(code) or {}
            hq = h.get("hq")
            ok = y is not None and y >= MIN_YIELD and val >= MIN_VAL and hq is not None and hq >= HQ_MIN
            upcoming.append({"hq": hq, "fx": h.get("fx"), "hqTop": h.get("top", [])[:4], "hqLots": h.get("hqLots"), "date": d, "code": code, "name": name, "mk": mk, "kind": kind, "cash": round(cash, 3), "close": px,
                             "y": round(y, 2) if y else None, "valYi": round(val / 1e8, 2), "sf": code in sf, "dealer": dealer10(code),
                             "noShort": code in nox, "ok": ok, "tomorrow": d == nxt,
                             # 殖利率、成交都過，只差總公司分點資料沒抓到（2026-12-30 富邦分點 410）→ 無法判斷，推播要寫明，不當成不符合
                             "hqMissing": hq is None and y is not None and y >= MIN_YIELD and val >= MIN_VAL})
            r20 = run_up(days, code)
            upcoming[-1]["r20"] = round(r20, 2) if r20 is not None else None
            upcoming[-1]["dt"] = exday_judge(upcoming[-1])
        elif d <= last and d in pos:
            i = pos[d]
            o = (days[i][1].get(code) or [None] * 9)[2]
            if not o:
                continue
            px0 = (days[i - 1][1].get(code) or [None] * 9)[5] if i > 0 else None
            y = cash / px0 * 100 if px0 else None
            if y is None or y < MIN_YIELD or avgval(code) < MIN_VAL:
                continue
            k = min(len(dates) - 1, i + HOLD - 1)
            cl = (days[k][1].get(code) or [None] * 9)[5]
            if not cl:
                continue
            row = {"date": d, "code": code, "name": name, "y": round(y, 2), "sf": code in sf, "entry": o, "last": cl,
                   "ret": round(-(cl / o - 1) * 100, 2), "day": k - i + 1,
                   "blacks": sum(1 for j in range(i, k + 1) if (days[j][1].get(code) or [0] * 9)[5] < (days[j][1].get(code) or [0] * 9)[2])}
            (done if k - i + 1 >= HOLD else active).append(row)
    # 持有中的部位：預計回補日＝除息日起第 4 個交易日
    for a in active:
        d = a["date"]
        for _ in range(HOLD - 1):
            d = next_trading_day(d, holidays)
        a["exit"] = d
    # 因子分數低於門檻的（推播、網頁名單都不列）：明天除息的、持有中的；兩週內其他的要到前一天才算得準，先不判斷
    # 除息前一天加權跌 ≥ 1% 也不做（2026-12-13 使用者同意，夏普 1.85 → 2.22；2026-12-29 才發現推播程式漏了這條）
    ctx: dict = {}
    for x in [u for u in upcoming if u["ok"] and u["tomorrow"]] + active:
        try:
            import strat_score as SS
            if x["date"] not in ctx:
                ctx[x["date"]] = SS.Ctx(x["date"])
            b = max((d for d in dates if d < x["date"]), default=None)
            x["weakMkt"] = mkt.get(b) is not None and mkt[b] <= WEAK_MKT
            x["low"] = x["weakMkt"] or (SS.score("exdiv", x["code"], ctx[x["date"]]) or {}).get("status") == "no"
        except Exception as e:  # noqa: BLE001
            print(f"除權息黑K {x['code']} 評分失敗，不排除：{e}")
    upcoming.sort(key=lambda x: (x["date"], -(x["y"] or 0)))
    done.sort(key=lambda x: x["date"], reverse=True)
    bt = _load(data_dir / "strategy" / "exdiv_bt.json", {}) or {}
    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": last, "next": nxt, "minYield": MIN_YIELD, "hold": HOLD,
           "hqMin": HQ_MIN, "exday": EXDAY, "upcoming": upcoming, "active": active, "done": done[:60], "backtest": bt}
    (public_dir / "exdiv.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"除權息黑K：未來 {AHEAD} 天 {len(upcoming)} 檔（符合 {sum(u['ok'] for u in upcoming)}）、持有中 {len(active)}、近期出場 {len(done)}")
