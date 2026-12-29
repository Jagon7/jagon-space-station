#!/usr/bin/env python3
"""
連跌後開低搶反彈・開盤前掛單版（試行）：收盤後產生明天的掛單名單 → 前一晚 Telegram（notify.py --dt-eve 一起發）

研究：scripts/research_dt_margincall_pre.py（docs/research/dt_margincall_pre.md，2014～2026，9 項門檻全過）
  反彈在開盤頭幾分鐘就開始（1 分 K：開盤價進場 vs 09:03 進場差 1%），所以不能開盤後才看、才買：
  前一天晚上給名單 → 開盤前（08:30～08:59）掛限價買＝參考價 × 0.96 → 開盤價 ≤ 限價才用開盤價成交 → 收盤賣
  開跌停的不做（08:59 試撮在跌停價就刪單；開跌停的回測每筆大虧）；09:00 沒成交的單刪掉，不在盤中追
名單：普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元、近 3 個交易日跌 ≥ 12%（用官方漲跌接，除權息不會誤判）、跌最多的 5 檔；
      處置中（data/disposition.json）的不列（不能現股當沖）
分級：融資餘額近 3 天減少 ≥ 15%（斷頭賣壓已經出來）→ 🅰（2022-03 起 26 筆每筆 +3.9%、勝率 65%；其他 +0～1%）
輸出 data/strategy/margincall_pre.json {asof, next, ready, params, cand: [...]}
用法：python scripts/margincall_pre.py build；python scripts/margincall_pre.py alert [--dry]（notify.py 呼叫 alert()）
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import TPE, _load, next_trading_day, tick  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "strategy" / "margincall_pre.json"
P = {"drop": 12.0, "lim": 4.0, "n": 5, "minValue": 5e7, "minPx": 10.0, "marginA": -15.0}
BT = {"sharpe": 0.98, "avg": 1.5, "win": 55, "perYear": 27, "doc": "docs/research/dt_margincall_pre.md"}


def floor_tick(p: float) -> float:
    t = tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def build() -> dict:
    files = sorted((DATA / "daily").glob("20*.json"))
    docs = []
    for f in reversed(files):
        j = _load(f, {}) or {}
        if j.get("q") and not j.get("partial"):
            docs.append(j)
        if len(docs) >= 21:
            break
    docs.reverse()
    if len(docs) < 21:
        print("data/daily 不到 21 天，不產生")
        return {}
    d0 = docs[-1]["date"]
    holidays = set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))
    nxt = next_trading_day(d0, holidays)
    disp = {x["code"] for x in ((_load(DATA / "disposition.json", {}) or {}).get("data") or []) if (x.get("endDate") or "") >= nxt}
    q = docs[-1]["q"]
    cand = []
    for c, x in q.items():
        if not (len(c) == 4 and c.isdigit() and c[0] != "0"):
            continue
        close = x[5]
        if not close or close < P["minPx"]:
            continue
        vals = [(d["q"].get(c) or [None] * 9)[8] or 0 for d in docs[-20:]]
        if sum(vals) / 20 < P["minValue"]:
            continue
        r = 1.0
        ok = True
        for d in docs[-3:]:
            y = d["q"].get(c)
            if not y or not y[5] or y[6] is None or y[5] - y[6] <= 0:
                ok = False
                break
            r *= y[5] / (y[5] - y[6])
        if not ok:
            continue
        drop = (r - 1) * 100
        if drop > -P["drop"]:
            continue
        m_now = (docs[-1].get("m") or {}).get(c)
        m_old = (docs[-4].get("m") or {}).get(c)
        db3 = round((m_now[0] / m_old[0] - 1) * 100, 1) if m_now and m_old and m_old[0] else None
        cand.append({"code": c, "name": x[0], "close": close, "drop3": round(drop, 1), "valueYi": round(sum(vals) / 20 / 1e8, 2),
                     "limit": floor_tick(close * (1 - P["lim"] / 100)), "marginChg3": db3,
                     "tier": "A" if db3 is not None and db3 <= P["marginA"] else "B", "disp": c in disp})
    cand.sort(key=lambda z: z["drop3"])
    pick = [z for z in cand if not z["disp"]][: P["n"]]
    out = {"asof": d0, "next": nxt, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "ready": True,
           "params": P, "backtest": BT, "cand": pick, "skipped": [z for z in cand if z["disp"]][:10], "nAll": len(cand)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{d0} → {nxt}：近 3 日跌 ≥ {P['drop']:g}% 的股池股票 {len(cand)} 檔，名單 {len(pick)} 檔：" +
          "、".join(f"{z['name']} {z['drop3']:+.1f}%" for z in pick))
    return out


def card(doc: dict):
    from line_flex import Msg
    cand = doc.get("cand") or []
    nx = doc.get("next", "")
    try:   # 因子評分（strat_score.py，2026-12-12）：前一晚 VIX、昨天量比；< 0 分不做（回測 < 0 分每筆 −0.17%）。VIX 要明早才知道
        import strat_score as SS
        ctx = SS.Ctx(nx)
        for z in cand:
            z["_score"] = SS.score("mcpre", z["code"], ctx)
    except Exception as e:  # noqa: BLE001
        print(f"連跌開低評分失敗：{e}")
    n0 = len(cand)   # 2026-12-29 使用者：低於門檻的不列名單（名單檔照留全部，盤中照樣記錄）
    cand = [z for z in cand if (z.get("_score") or {}).get("status") != "no"]
    m = Msg(f"🟢 連跌開低搶反彈：明天掛單 {len(cand)} 檔（試行）", f"{nx[5:].replace('-', '/')} 開盤前・依 {doc.get('asof', '')[5:].replace('-', '/')} 收盤",
            accent="#16A34A")
    if not cand:
        m.line(f"0 檔：{n0} 檔候選的分數都低於門檻，明天不做" if n0 else "今天收盤沒有近 3 日跌 ≥ 12% 的股池股票，明天不做", color="#64748B")
        return m
    m.line("✅ 進場條件：明天 08:30～08:59 掛「限價買」＝右欄價格（昨收 −4%）→ 開盤價 ≤ 限價才會用開盤價成交；"
           "08:59 看試撮：在跌停價 → 刪單（開跌停的不做）；09:00 開盤沒成交 → 刪單，不追；成交的 13:25 前賣出（當沖）", bold=True)
    m.line("🅰 ＝融資餘額近 3 天減少 ≥ 15%（斷頭賣壓已經出來，2022 起每筆 +3.9%、勝率 65%）；其他每筆約 +0～1%", color="#0F172A")
    if n0 > len(cand):
        m.line(f"另有 {n0 - len(cand)} 檔分數低於門檻，已排除", color="#64748B")
    sg = lambda n: "0" if n == 0 else f"{n:+d}".replace("-", "−")  # noqa: E731
    for z in sorted(cand, key=lambda z: (-(z.get("_score") or {}).get("hi", 0), z["tier"] != "A", z["drop3"])):
        mc = "—" if z.get("marginChg3") is None else f"{z['marginChg3']:+.0f}%"
        r = z.get("_score") or {}
        sc = (f"{sg(r['score'])} 分" + ("⏳" if r["missing"] else "")) if r else ""
        if r:
            from preopen_live import ev_text
            sc = "・".join(x for x in (sc, ev_text("mcpre", r["score"])) if x)
        note = ("・".join(r["parts"]) if r.get("parts") else "") + (f"；明早 VIX ≥ 24.6 加 1、≤ 15.7 減 1（{sg(r['lo'])}～{sg(r['hi'])} 分）" if r.get("missing") else "")
        if r.get("status") == "maybe":
            note += "；⏳ 明早可能掉到門檻以下，08:58 會通知刪單"
        m.plan(("🅰 " if z["tier"] == "A" else "") + z["name"], z["code"], "多（當沖）", "08:30～08:59 掛單", f"買 {z['limit']:g}（昨收 −4%）", "13:25 前", "市價賣出",
               "不設停損（回測 −5% 停損較差）", score=sc, color="#16A34A",
               why="・".join(x for x in (f"近 3 日 {z['drop3']:+.1f}%・融資 3 日 {mc}", note) if x))
    m.note("順位分數＝前一晚 VIX（≥ 24.6 +1、≤ 15.7 −1）、昨天量比（≤ 0.84 +1、≥ 1.73 −1）；≥ 0 分才做。回測：≥ 0 分每筆 +2.45%／+1.75%（樣本內／外）、"
           "< 0 分 +0.04%／−0.55%")
    if doc.get("skipped"):
        m.line("處置中不列（不能現股當沖）：" + "、".join(f"{z['name']}" for z in doc["skipped"]), color="#64748B")
    bt = doc.get("backtest") or BT
    m.note(f"回測 2014～2026：每筆平均 +{bt['avg']:.1f}%、勝率 {bt['win']}%、夏普 {bt['sharpe']:.2f}、一年約 {bt['perYear']} 筆（扣成本）；"
           "明天是除權息日的參考價會變，限價請用券商顯示的參考價 × 0.96；只查行情，不會下單")
    return m


def alert(dry: bool = False) -> int:
    doc = _load(OUT, {}) or {}
    if not doc.get("ready"):
        print("連跌開低：沒有名單")
        return 0
    m = card(doc)
    if dry:
        print(m.text())
        return 0
    import notify
    return notify.send_telegram(m)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build":
        build()
    elif cmd == "alert":
        alert("--dry" in sys.argv)
