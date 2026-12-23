#!/usr/bin/env python3
"""
大型低當沖比股創 60 日新高（sw_nh_lowdt，小量試行，2026-12-17 使用者同意）：每天收盤資料＋當沖資料到齊後更新紙上持倉 → Telegram

規則（研究 scripts/research_nh_lowdt.py、docs/research/sw_nh_lowdt.md；信號照 signal() 用官方每日行情重寫）：
  t 收盤：普通股（4 碼、非 0 開頭）、收盤 ≥ 10 元、20 日平均成交金額 ≥ 10 億、還原收盤 ≥ 近 60 日最高（含當天）、
          當天當沖比（現股當沖股數 ÷ 成交股數，data/strategy/daytrade.json）< 20%；當沖比低的排前
  t+1 開盤買（開盤漲停買不到 → 換下一檔）；10 格等權、最多同時 10 檔，滿了不推新的
  出場：抱滿 20 個交易日（買進那天算第 1 天），第 21 天 09:00 開盤賣（2026-12-23 使用者決定，docs/research/entry_timing_live.md 第 2 節；
        原本第 20 天收盤賣），開盤跌停賣不掉順延；停損＝進場價 × 0.88，到第 20 天收盤都有效，盤中碰到就出、跳空跌破用開盤價；
        賣出當天開盤空出來的格子當天開盤就補
  成本：bt/costs.py 的 stock_swing（買賣各一半）
推播：每個交易日晚上一則（有訊號推做多名單、沒有寫「0 檔」和原因；出場前一天提醒）；
      盤中停損即時推由 flow_live.py 呼叫本檔的 StopWatch（永豐報價，只看報價、不下單）
狀態：data/strategy/nh_lowdt_live.json（紙上持倉、待成交、成交紀錄、淨值；網站讀）
用法：python scripts/nh_lowdt_live.py [--dry-run] [--no-push] [--start 2026-12-17]（--start：從那天開始重播）
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE = DATA / "strategy" / "nh_lowdt_live.json"
TPE = timezone(timedelta(hours=8))
N, H, HI, VAL, DTR, PMIN, STOP = 10, 20, 60, 1e9, 0.20, 10.0, 0.12
CST = costs.cost("stock_swing")
BT = ("回測（2014～2026，研究 sw_nh_lowdt）：夏普 0.98（−12% 停損版 0.94）、每筆 +3.35%（停損版 +2.69%）、勝率 54%、"
      "最大回撤 −41.4%（停損版 −31.6%）、一年約 61 筆、持有 20 天。條件是看過全期掃描才挑的，樣本外不乾淨，真正的樣本外靠這次試行；"
      "只有現在還掛牌的股票 → 有存活者偏差。紙上試行、不會下單")
RULE = (f"✅ 進場條件：普通股、收盤 ≥ {PMIN:g} 元、20 日均成交 ≥ {VAL / 1e8:g} 億、還原收盤創 {HI} 日新高（含今天）、"
        f"今天當沖比 < {DTR * 100:.0f}%（推上新高的是留倉資金），當沖比低的優先；明天開盤買（開盤漲停跳過、換下一檔）、"
        f"抱滿 {H} 個交易日、第 {H + 1} 天 09:00 開盤賣；停損＝進場價 × {1 - STOP:.2f}（盤中碰到就出）；10 格等權、滿 10 檔不買新的")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _tick(p: float) -> float:
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5


def limit_up(prev: float) -> float:
    raw = prev * 1.1
    t = _tick(raw)
    return round(math.floor(raw / t + 1e-6) * t, 2)


def limit_down(prev: float) -> float:
    raw = prev * 0.9
    t = _tick(raw)
    return round(math.ceil(raw / t - 1e-6) * t, 2)


_HOL = None


def next_td(d: str) -> str:
    global _HOL
    if _HOL is None:
        _HOL = set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))
    x = date.fromisoformat(d) + timedelta(days=1)
    while x.weekday() >= 5 or x.isoformat() in _HOL:
        x += timedelta(days=1)
    return x.isoformat()


def add_td(d: str, n: int) -> str:
    for _ in range(n):
        d = next_td(d)
    return d


def fmt(d: str) -> str:
    return f"{d[5:].replace('-', '/')}（{'一二三四五六日'[date.fromisoformat(d).weekday()]}）"


def dailies() -> list[tuple[str, dict]]:
    out = []
    for f in sorted((DATA / "daily").glob("20*.json")):
        j = _load(f, {}) or {}
        if j.get("q") and not j.get("partial"):
            out.append((f.stem, j))
    return out


def adj_series(days: list[tuple[str, dict]]) -> dict:
    """{代號: {日期: (還原收盤, 成交金額)}}：用官方漲跌接（除權息不會跳）"""
    out: dict[str, dict] = {}
    lvl: dict[str, float] = {}
    for d, j in days:
        for c, v in j["q"].items():
            if not (len(c) == 4 and c.isdigit() and c[0] != "0") or not v[5]:
                continue
            close, chg = v[5], v[6] or 0
            prev = close - chg
            a = lvl.get(c)
            if a is None or prev <= 0 or abs(close / prev - 1) >= 0.105:
                a = close if a is None else a
            else:
                a = a * close / prev
            lvl[c] = a
            out.setdefault(c, {})[d] = (a, v[8] or 0)
    return out


def dt_day(d: str):
    x = ((_load(DATA / "strategy" / "daytrade.json", {}) or {}).get("days") or {}).get(d) or {}
    if "tw" not in x or "tp" not in x:
        return None
    return {**x["tw"], **x["tp"]}


def signal(d: str, q: dict, px: dict, dkeys: list[str]) -> tuple[list[dict] | None, dict]:
    """第 d 天收盤的候選（依當沖比由低到高）；當沖資料沒到回 None"""
    dt = dt_day(d)
    i = dkeys.index(d)
    why = {"nh": 0, "dtHigh": 0, "hist": i + 1}
    if dt is None:
        return None, why
    if i + 1 < HI:
        return [], why
    win60, win20 = dkeys[i - HI + 1:i + 1], dkeys[i - 19:i + 1]
    rows = []
    for c, s in px.items():
        v = q.get(c)
        if d not in s or not v or not v[5] or v[5] < PMIN or not v[7]:
            continue
        a = [s[x][0] for x in win60 if x in s]
        vals = [s[x][1] for x in win20 if x in s]
        if len(a) < HI or len(vals) < 20:
            continue
        if st.mean(vals) < VAL or s[d][0] < max(a) - 1e-9:
            continue
        why["nh"] += 1
        r = min(1.0, dt.get(c, 0) / (v[7] * 1000))
        if r >= DTR:
            why["dtHigh"] += 1
            continue
        rows.append({"code": c, "name": v[0], "close": v[5], "dtr": round(r * 100, 1), "val20": round(st.mean(vals) / 1e8, 1)})
    rows.sort(key=lambda r: r["dtr"])
    return rows, why


def step(state: dict, d: str, q: dict, ti: int, sig) -> dict:
    """第 d 天：開盤買前一天的單 → 盤中停損、收盤到期賣、估值 → 收盤訊號"""
    ev = {"date": d, "filled": [], "sold": [], "skipped": []}
    for c in list(state["hold"]):   # 到期（第 21 天）開盤先賣 → 空出來的格子開盤就能補
        p = state["hold"][c]
        if p.get("exitRule") != "open21":   # 上線前買的：改新規則（買進價不改）
            p["exit"], p["exitRule"] = add_td(p["date"], H), "open21"
        v = q.get(c)
        if d < p["exit"] or not v or not v[5] or not v[2]:
            continue
        o, prev = v[2], v[5] - (v[6] or 0)
        if p["lastc"] and prev > 0 and abs(prev / p["lastc"] - 1) > 0.001:
            p["entryAdj"] = round((p.get("entryAdj") or p["entry"]) * prev / p["lastc"], 2)
        if prev > 0 and o <= limit_down(prev) + 1e-6:
            ev.setdefault("held", []).append(c)   # 開盤跌停賣不掉，明天開盤再賣
            continue
        val = p["val"] * o / prev
        cash_in = val * (1 - CST / 2)
        state["cash"] += cash_in
        t = {"code": c, "name": p["name"], "in": p["date"], "out": d, "days": ti - p["ti"] + 1, "entry": p["entry"],
             "exitPx": round(o, 2), "ret": round((cash_in / p["cost"] - 1) * 100, 2), "why": f"持有 {H} 天（第 {H + 1} 天開盤賣）"}
        state["trades"].append(t)
        ev["sold"].append(t)
        del state["hold"][c]
    pend = state.get("pending") or {}
    if pend.get("for") == d and pend.get("buy"):
        tot = state["cash"] + sum(p["val"] for p in state["hold"].values())
        for c in pend["buy"]:
            if len(state["hold"]) >= N:
                break
            if c in state["hold"]:
                continue
            v = q.get(c)
            nm = (v or [c])[0]
            if not v or not v[2] or not v[5]:
                ev["skipped"].append({"code": c, "name": nm, "why": "停牌或沒成交"})
                continue
            prev = v[5] - (v[6] or 0)
            if prev > 0 and v[2] >= limit_up(prev) - 1e-6:
                ev["skipped"].append({"code": c, "name": nm, "why": "開盤漲停買不到"})
                continue
            amt = min(state["cash"], tot / N)
            if amt <= tot * 0.005:
                break
            state["cash"] -= amt
            p = {"name": nm, "date": d, "ti": ti, "entry": v[2], "stop": round(v[2] * (1 - STOP), 2), "exit": add_td(d, H), "exitRule": "open21",
                 "cost": amt, "val": amt * (1 - CST / 2), "ref": v[2], "lastc": None}
            state["hold"][c] = p
            ev["filled"].append({"code": c, "name": nm, "open": v[2], "stop": p["stop"], "exit": p["exit"]})
    state["pending"] = {}
    for c in list(state["hold"]):
        p = state["hold"][c]
        v = q.get(c)
        if not v or not v[5] or not v[2]:
            continue   # 停牌：不動
        o, lo, cl = v[2], v[4], v[5]
        prev = cl - (v[6] or 0)
        if p["lastc"]:   # 不是進場當天：以昨收為基準；除權息（官方昨收≠我們記的收盤）→ 停損價跟著調
            f = prev / p["lastc"] if p["lastc"] > 0 else 1
            if abs(f - 1) > 0.001:
                p["stop"] = round(p["stop"] * f, 2)
                p["entryAdj"] = round((p.get("entryAdj") or p["entry"]) * f, 2)
            p["ref"] = prev
        exitp, why = None, None
        if p["lastc"] and o <= p["stop"]:
            exitp, why = o, "停損（跳空）"
        elif lo and lo <= p["stop"]:
            exitp, why = p["stop"], "停損"
        if exitp is not None and prev > 0 and exitp <= limit_down(prev) + 1e-6 and cl <= limit_down(prev) + 1e-6:
            exitp, why = None, None   # 跌停鎖死賣不掉
        if exitp is not None:
            val = p["val"] * exitp / p["ref"]
            cash_in = val * (1 - CST / 2)
            state["cash"] += cash_in
            t = {"code": c, "name": p["name"], "in": p["date"], "out": d, "days": ti - p["ti"] + 1, "entry": p["entry"],
                 "exitPx": round(exitp, 2), "ret": round((cash_in / p["cost"] - 1) * 100, 2), "why": why}
            state["trades"].append(t)
            ev["sold"].append(t)
            del state["hold"][c]
            continue
        p["val"] *= cl / p["ref"]
        p["ref"] = p["lastc"] = cl
        p["close"] = cl
    nav = state["cash"] + sum(p["val"] for p in state["hold"].values())
    state["nav"].append([d, round(nav, 6)])
    ev["nav"] = nav
    rows, why = sig
    ev["rows"], ev["why"] = rows, why
    ev["free"] = N - len(state["hold"])
    ev["next"] = next_td(d)
    if rows and ev["free"] > 0:
        state["pending"] = {"for": ev["next"], "buy": [r["code"] for r in rows if r["code"] not in state["hold"]]}
    state["lastSignal"] = {"date": d, "rows": rows, "free": ev["free"], "why": why}
    return ev


def view(state: dict, ti: int):
    """網站用欄位（網站 #427 的格式）：asof、next、cand、pos（list）、trades；內部持倉在 hold"""
    ls = state.get("lastSignal") or {}
    state["asof"] = state.get("lastRun")
    state["next"] = next_td(state["lastRun"]) if state.get("lastRun") else None
    state["cand"] = [{"code": r["code"], "name": r["name"], "close": r["close"], "valueYi": r["val20"], "dtRatio": r["dtr"],
                      "buy": k < (ls.get("free") or 0)} for k, r in enumerate(ls.get("rows") or [])]
    state["candWhy"] = ls.get("why")
    state["pos"] = [{"code": c, "name": p["name"], "entryDate": p["date"], "entry": p["entry"], "stop": p["stop"], "expire": p["exit"],
                     "last": p.get("close", p["entry"]), "ret": round((p["val"] / p["cost"] - 1) * 100, 2), "day": ti - p["ti"] + 1}
                    for c, p in sorted(state["hold"].items(), key=lambda kv: kv[1]["date"])]


def card(state: dict, ev: dict, dry: bool):
    from line_flex import Msg
    d, d1 = ev["date"], ev["next"]
    nav0 = 1.0
    m = Msg(("【測試】" if dry else "") + "📈 大型低當沖比新高（試行）",
            f"{d[5:].replace('-', '/')} 收盤・試行淨值 {(ev['nav'] / nav0 - 1) * 100:+.1f}%（{state['start'][5:].replace('-', '/')} 起）", accent="#0EA5E9")
    rows, free = ev["rows"], ev["free"]
    buys = [r for r in (rows or []) if r["code"] not in state["hold"]]
    exits = [(c, p) for c, p in state["hold"].items() if p["exit"] <= d1]
    m.section(f"📋 {fmt(d1)} 要做")
    if buys and free > 0:
        m.line(f"做多 {min(free, len(buys))} 檔（開盤買）", bold=True)
        for k, r in enumerate(buys[:free + 3]):
            ex = add_td(d1, H)
            lab = "" if k < free else "備位・"
            m.plan(r["name"], r["code"], "做多" if k < free else "備位", f"{fmt(d1)} 開盤", "市價（開盤漲停跳過）",
                   f"{fmt(ex)} 09:00 開盤（第 {H + 1} 天）", "市價", f"進場價 × {1 - STOP:.2f}（以今天收盤估 {r['close'] * (1 - STOP):.2f}）",
                   why=f"{lab}當沖比 {r['dtr']:.0f}%・日均 {r['val20']:g} 億・收盤 {r['close']:g}")
        if len(buys) > free:
            m.line("前面的開盤漲停買不到，才依序買備位", color="#64748B")
    else:
        why = ev["why"]
        if rows is None:
            reason = "今天的當沖資料還沒公布，今天不出名單"
        elif free <= 0:
            reason = f"已持有 {N} 檔（滿了），不買新的"
        elif why.get("hist", 99) < HI:
            reason = f"每日行情只有 {why['hist']} 天，不夠算 {HI} 日新高"
        elif why["nh"] == 0:
            reason = f"今天沒有大型股（日均 ≥ {VAL / 1e8:g} 億）創 {HI} 日新高"
        else:
            reason = f"大型股創新高 {why['nh']} 檔，但當沖比都 ≥ {DTR * 100:.0f}%（{why['dtHigh']} 檔）"
        m.line(f"新進場 0 檔：{reason}", bold=True)
    m.line(RULE, bold=False)
    if exits:
        m.section(f"🔔 出場提醒：{fmt(d1)} 09:00 開盤賣")
        for c, p in exits:
            r = p["val"] / p["cost"] - 1
            m.plan(p["name"], c, "賣出（多單出場）", f"{fmt(p['date'])} 已買", f"{p['entry']:g}", f"{fmt(d1)} 09:00 開盤", "市價（開盤跌停賣不掉就隔天開盤）",
                   "到期開盤直接賣", why=f"抱滿 {H} 天、第 {H + 1} 天開盤賣・目前 {r * 100:+.1f}%")
    if ev["sold"] or ev["filled"] or ev["skipped"]:
        m.section("今天成交（紙上）")
        for t in ev["filled"]:
            m.stock(t["name"], t["code"], "買進", f"開盤 {t['open']:g}", sub=f"停損 {t['stop']:g}・{fmt(t['exit'])} 開盤賣")
        for t in ev["sold"]:
            m.stock(t["name"], t["code"], f"{t['ret']:+.1f}%", t["why"], up=t["ret"] > 0, sub=f"{t['in'][5:]} 買 {t['entry']:g} → 賣 {t['exitPx']:g}")
        for t in ev["skipped"]:
            m.line(f"⏭ {t['name']} {t['code']}：{t['why']}", color="#64748B")
    m.section(f"持倉（{len(state['hold'])}/{N}）")
    if not state["hold"]:
        m.line("空手")
    for c, p in sorted(state["hold"].items(), key=lambda kv: kv[1]["date"]):
        r = p["val"] / p["cost"] - 1
        held = ev["ti"] - p["ti"] + 1
        m.stock(p["name"], c, f"{r * 100:+.1f}%", f"{held}/{H} 天", up=r > 0,
                sub=f"{p['date'][5:].replace('-', '/')} 買 {p['entry']:g}・停損 {p['stop']:g}・{fmt(p['exit'])} 開盤賣")
    tr = state["trades"]
    if tr:
        m.kv("試行累計", f"{len(tr)} 筆・勝率 {sum(t['ret'] > 0 for t in tr) / len(tr) * 100:.0f}%・每筆平均 {st.mean(t['ret'] for t in tr):+.1f}%")
    m.note(BT)
    return m


class StopWatch:
    """盤中停損即時推（flow_live.py 用）：持倉＋今天開盤要買的，價格 ≤ 停損就推一次 Telegram；只看報價、不下單。
    實際出場以晚上 nh_lowdt_live.py 用當天最低價重算為準"""

    def __init__(self, pos: dict, buys: list[str], send=None, log=print):
        self.pos = {c: dict(p) for c, p in pos.items()}
        self.buys = [c for c in buys if c not in self.pos]
        self.send, self.log = send, log
        self.lock = threading.Lock()
        self.first: dict[str, float] = {}
        self.hit: dict[str, tuple] = {}
        self.sent: set = set()

    @classmethod
    def load(cls, today: str, **kw):
        s = _load(STATE, None)
        if not s:
            return None
        hold = s.get("hold") if "hold" in s else (s.get("pos") if isinstance(s.get("pos"), dict) else {})
        hold = {c: p for c, p in (hold or {}).items() if not (p.get("exitRule") == "open21" and p.get("exit", "9") <= today)}   # 今天開盤就賣的不盯停損
        pend = s.get("pending") or {}
        buys = (pend.get("buy") or [])[:max(0, N - len(hold))] if pend.get("for") == today else []
        if not hold and not buys:
            return None
        return cls(hold, buys, **kw)

    def codes(self):
        return list(self.pos) + self.buys

    def set_ref(self, ref: dict):
        """永豐參考價（除權息日已調整）：和我們記的昨收不同 → 停損價等比例調"""
        for c, p in self.pos.items():
            r, lc = ref.get(c), p.get("lastc")
            if r and lc and abs(r / lc - 1) > 0.001:
                p["stop"] = round(p["stop"] * r / lc, 2)

    def feed(self, code: str, tm: datetime, price: float):
        if not price or tm.hour < 9 or (tm.hour, tm.minute) >= (13, 30):
            return
        with self.lock:
            first = code not in self.first
            if first:
                self.first[code] = price
                if code in self.buys and code not in self.pos:   # 今天開盤買：開盤價定停損
                    self.pos[code] = {"name": "", "entry": price, "stop": round(price * (1 - STOP), 2), "new": True}
            p = self.pos.get(code)
            if p and code not in self.hit and price <= p["stop"]:
                self.hit[code] = (price, tm.strftime("%H:%M:%S"), first and not p.get("new"))

    def check(self, now: datetime, names: dict | None = None):
        from line_flex import Msg
        with self.lock:
            new = [(c, h) for c, h in self.hit.items() if c not in self.sent]
            self.sent.update(c for c, _ in new)
        if not new:
            return
        m = Msg("🛑 大型低當沖比新高（試行）停損", f"{now:%m/%d %H:%M}・盤中即時", accent="#DC2626")
        for c, (px, tm, gap) in new:
            p = self.pos[c]
            nm = p.get("name") or (names or {}).get(c, "")
            m.stock(nm, c, "賣出（多單停損）", f"現價 {px:g}", up=False,
                    sub=f"{tm} {'開盤跳空跌破停損' if gap else '盤中碰到停損'}・停損價 {p['stop']:g}・進場 {p['entry']:g}")
        m.note("停損＝進場價 × 0.88；晚上用當天最低價重算紙上持倉。紙上試行、不會下單")
        self.log(m.text())
        if self.send:
            try:
                self.send(m)
            except Exception as e:  # noqa: BLE001
                self.log(f"停損推播失敗：{e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="不推播、不存檔")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--start", help="從這天開始重播（覆蓋狀態，配合 --dry-run 檢查）")
    a = ap.parse_args()
    days = dailies()
    if not days:
        print("沒有每日行情")
        return 1
    state = _load(STATE, None)
    if a.start or not state:
        start = a.start or days[-1][0]
        state = {"start": start, "cash": 1.0, "hold": {}, "pending": {}, "trades": [], "nav": [], "lastRun": None,
                 "params": {"N": N, "H": H, "hi": HI, "val": VAL, "dtr": DTR, "pmin": PMIN, "stop": STOP}, "backtest": BT}
        todo = [x for x in days if x[0] >= start]
    else:
        if "hold" not in state:   # 舊格式：持倉放在 pos（dict）
            state["hold"] = state.get("pos") if isinstance(state.get("pos"), dict) else {}
        todo = [x for x in days if x[0] > (state.get("lastRun") or "")]
    if not todo:
        print(f"{days[-1][0]} 已處理過")
        return 0
    late = datetime.now(TPE).hour >= 22
    if dt_day(todo[-1][0]) is None and not late and not a.start:
        print(f"{todo[-1][0]} 當沖資料還沒到，等 22:25 備援再跑")
        todo = todo[:-1]
        if not todo:
            return 0
    px = adj_series(days)
    dkeys = [d for d, _ in days]
    idx = {d: i for i, d in enumerate(dkeys)}
    ev = None
    for d, j in todo:
        ev = step(state, d, j["q"], idx[d], signal(d, j["q"], px, dkeys))
        ev["ti"] = idx[d]
        state["lastRun"] = d
        rows = ev["rows"]
        print(f"{d}：淨值 {ev['nav']:.4f}，持倉 {len(state['hold'])}，訊號 {'當沖資料沒到' if rows is None else len(rows)}，"
              f"買 {[t['code'] for t in ev['filled']]}，賣 {[t['code'] for t in ev['sold']]}")
    m = card(state, ev, a.dry_run)
    print(m.text())
    if not (a.dry_run or a.no_push):
        import notify
        notify.send_telegram(m)
    if not a.dry_run:
        state["trades"] = state["trades"][-500:]
        state["updatedAt"] = datetime.now(TPE).isoformat(timespec="seconds")
        view(state, ev["ti"])
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.exit(rc)
