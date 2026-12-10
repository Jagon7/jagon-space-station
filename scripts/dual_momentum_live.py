#!/usr/bin/env python3
"""
雙動能（試行）：Antonacci《雙動能投資》GEM ＋ 台股個股動能，每天收盤後更新訊號、推薦標的與紙上投組 → Telegram

規則（回測 scripts/research_dual_momentum.py、research_dual_momentum_stocks.py --final）：
  1. 資產雙動能（每月最後一個交易日收盤）：比 0050 與 00646（S&P 500）過去 12 個月還原報酬，
     較強的 > 美國國庫券 12 個月報酬（^IRX 一年平均）→ 抱較強的；否則 → 00679B（美債 20 年）
  2. 訊號是 0050（台股）→ 買台股個股動能前 10 檔；訊號是 00646／00679B → 個股全賣、整筆資金買那檔 ETF
  3. 個股：普通股（4 碼）、收盤 ≥ 10 元、20 日平均成交金額 ≥ 1 億、過去 12 個月還原報酬 > 0（個股的絕對動能），
     依過去 6 個月（126 個交易日）還原報酬排名（相對動能）
  4. 每週最後一個交易日、每月最後一個交易日收盤檢查：持股掉出前 20 名 → 賣；空位補排名最高、還沒持有的
     收盤決定 → 下一個交易日開盤成交（開盤漲停買不到 → 換下一檔）；每檔資金＝現金 ÷ 空位數；不設停損（回測停損都變差）
  成本：股票手續費 0.1425%×6 折（買賣各一次）＋證交稅 0.3%；ETF 證交稅 0.1%
回測（2012/1～2026/12；台股個股有存活者偏差）：
  資產雙動能 年化 +16.7%、夏普 0.84、最大回撤 −28%；組合 年化 +20.8%、夏普 0.73、最大回撤 −52%；0050 買進持有 +18.0%／0.97／−34%
資料：個股價格同 momo_rotation_live.series（yahoo_adj 或 momo_px.json.gz 打底，data/daily 接上）；
      ETF／^IRX：data/research/dm_live.json（fetch_dm_assets.py --live），最近幾天用 data/daily 收盤接上
狀態：data/strategy/dual_momentum_live.json；網頁：build_views.build_dual_momentum → public/data/dual_momentum.json
用法：python scripts/dual_momentum_live.py [--dry-run] [--no-push] [--start 2026-11-02] [--until …]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import momo_rotation_live as ML  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE = DATA / "strategy" / "dual_momentum_live.json"
ASSETS = DATA / "research" / "dm_live.json"
N, K, LIQ, PMIN, R_LEN, ABS_LEN = 10, 20, 1e8, 10.0, 126, 252
FEE, TAX, ETF_TAX = 0.001425 * 0.6, 0.003, 0.001
ETF = {"TW": ("0050", "0050.TW"), "US": ("00646", "00646.TW"), "BOND": ("00679B", "00679B.TWO")}
LABEL = {"TW": "台股（買個股動能前 10）", "US": "美股 00646", "BOND": "美債 00679B"}
KEEP = ABS_LEN + 80


def is_week_end(d: str) -> bool:
    return ML._wk(ML.next_td(d)) != ML._wk(d)


def is_month_end(d: str) -> bool:
    return ML.next_td(d)[:7] != d[:7]


def asset_series(days: list[tuple[str, dict]]) -> dict:
    """{TW/US/BOND: {日期: 還原收盤}, IRX: {日期: 殖利率%}}；Yahoo 打底，最近 10 天用每日行情漲跌接上"""
    raw = ML._load(ASSETS, {}) or {}
    d0 = days[max(0, len(days) - 10)][0]
    out = {}
    for k, (code, sym) in ETF.items():
        base = {r[0]: r[2] for r in raw.get(sym, []) if r[0] < d0}
        if not base:
            continue
        last = max(base)
        lvl = base[last]
        for d, j in days:
            if d <= last:
                continue
            v = j["q"].get(code)
            if not v or not v[5]:
                continue
            prev = v[5] - (v[6] or 0)
            if prev > 0 and abs(v[5] / prev - 1) < 0.105:
                lvl *= v[5] / prev
            base[d] = lvl
        out[k] = base
    out["IRX"] = {r[0]: r[2] for r in raw.get("^IRX", [])}
    return out


def gem_at(A: dict, d: str) -> dict | None:
    """第 d 天收盤的資產雙動能：12 個月（往前 252 個交易日）報酬、國庫券、訊號"""
    tw = A.get("TW") or {}
    ks = sorted(x for x in tw if x <= d)
    if len(ks) <= ABS_LEN or ks[-1] != d:
        return None
    p = ks[-1 - ABS_LEN]
    r = {}
    for k in ("TW", "US", "BOND"):
        s = A.get(k) or {}
        a = s.get(d) or s.get(max((x for x in s if x <= d), default=""), None)
        b = s.get(p) or s.get(max((x for x in s if x <= p), default=""), None)
        if a and b:
            r[k] = a / b - 1
    irx = [v for x, v in A.get("IRX", {}).items() if p < x <= d and v is not None]
    if "TW" not in r or "US" not in r or not irx:
        return None
    tb = st.mean(irx) / 100
    best = "TW" if r["TW"] >= r["US"] else "US"
    sig = best if r[best] > tb else "BOND"
    return {"date": d, "from": p, "r": {k: round(v, 4) for k, v in r.items()}, "tbill": round(tb, 4), "best": best, "sig": sig,
            "spread": round(r["TW"] - r["US"], 4), "edge": round(r[best] - tb, 4)}


def rank(px: dict, q: dict, d: str) -> list[dict]:
    rows = []
    for c, s in px.items():
        if not s or s[-1][0] != d or len(s) <= ABS_LEN:
            continue
        v = q.get(c)
        if not v or not v[5] or v[5] < PMIN:
            continue
        cl = [x[1] for x in s]
        val20 = st.mean(x[2] for x in s[-20:])
        if val20 < LIQ:
            continue
        r12 = cl[-1] / cl[-1 - ABS_LEN] - 1
        if r12 <= 0:
            continue
        rows.append({"code": c, "name": v[0], "r6": round(cl[-1] / cl[-1 - R_LEN] - 1, 4), "r12": round(r12, 4),
                     "r1": round(cl[-1] / cl[-22] - 1, 4), "close": v[5], "val20": round(val20)})
    rows.sort(key=lambda r: -r["r6"])
    for k, r in enumerate(rows, 1):
        r["rank"] = k
    return rows


def _fill_px(v) -> float | None:
    return v[2] if v and v[2] else None


def step(state: dict, d: str, q: dict, ti: int, px: dict, A: dict) -> dict:
    ev = {"date": d, "filled": [], "sold": [], "skipped": [], "etfIn": None, "etfOut": None}
    pend = state.get("pending") or {}
    # 1 開盤：先賣（個股、ETF）後買
    for o in pend.get("sell", []):
        p = state["pos"].pop(o["code"], None)
        if not p:
            continue
        v = q.get(o["code"])
        op = _fill_px(v)
        prev = (v[5] - (v[6] or 0)) if v and v[5] else None
        val = p["val"] * (op / prev) if op and prev else p["val"]
        cash_in = val * (1 - FEE - TAX)
        state["cash"] += cash_in
        t = {"code": o["code"], "name": p["name"], "in": p["date"], "out": d, "days": ti - p["ti"], "ret": round((cash_in / p["cost"] - 1) * 100, 2), "why": o["why"]}
        state["trades"].append(t)
        ev["sold"].append(t)
    e = state.get("etf")
    if pend.get("etfSell") and e:
        v = q.get(e["code"])
        op = _fill_px(v)
        prev = (v[5] - (v[6] or 0)) if v and v[5] else None
        val = e["val"] * (op / prev) if op and prev else e["val"]
        cash_in = val * (1 - FEE - ETF_TAX)
        state["cash"] += cash_in
        t = {"code": e["code"], "name": e["name"], "in": e["date"], "out": d, "days": ti - e["ti"], "ret": round((cash_in / e["cost"] - 1) * 100, 2), "why": "資產雙動能換檔", "etf": True}
        state["trades"].append(t)
        ev["etfOut"] = t
        state["etf"] = None
    if pend.get("etfBuy") and not state.get("etf"):
        code = pend["etfBuy"]
        v = q.get(code)
        op = _fill_px(v)
        if op and state["cash"] > 0:
            amt = state["cash"]
            state["cash"] = 0.0
            state["etf"] = {"code": code, "name": v[0], "date": d, "ti": ti, "open": op, "cost": amt, "val": amt * (1 - FEE) * v[5] / op}
            ev["etfIn"] = {"code": code, "name": v[0], "open": op}
    slots = N - len(state["pos"])
    for o in pend.get("buy", []):
        if slots <= 0 or state["cash"] <= 1e-6:
            break
        c = o["code"]
        v = q.get(c)
        if c in state["pos"] or not v or not v[2] or not v[5]:
            continue
        prev = v[5] - (v[6] or 0)
        if prev > 0 and v[2] >= prev * 1.095:
            ev["skipped"].append({"code": c, "name": v[0], "why": "開盤漲停"})
            continue
        amt = state["cash"] / slots
        state["cash"] -= amt
        state["pos"][c] = {"name": v[0], "date": d, "ti": ti, "open": v[2], "cost": amt, "val": amt * (1 - FEE) * v[5] / v[2]}
        ev["filled"].append({"code": c, "name": v[0], "open": v[2]})
        slots -= 1
    # 2 收盤估值
    new = {x["code"] for x in ev["filled"]}
    for c, p in state["pos"].items():
        v = q.get(c)
        if c in new or not v or not v[5]:
            continue
        prev = v[5] - (v[6] or 0)
        if prev > 0:
            p["val"] *= v[5] / prev
    e = state.get("etf")
    if e and not ev["etfIn"]:
        v = q.get(e["code"])
        if v and v[5]:
            prev = v[5] - (v[6] or 0)
            if prev > 0:
                e["val"] *= v[5] / prev
    nav = state["cash"] + sum(p["val"] for p in state["pos"].values()) + (e["val"] if e else 0)
    state["nav"].append([d, round(nav, 5)])
    # 3 收盤：訊號、排名、決定明天的單
    g = gem_at(A, d)
    me, we = is_month_end(d), is_week_end(d)
    if g and (me or not state.get("gem")):
        if me:
            state.setdefault("gemHist", []).append([d, g["sig"], g["r"].get("TW"), g["r"].get("US"), g["r"].get("BOND"), g["tbill"]])
        state["gem"] = {**g, "provisional": not me}
    sig = (state.get("gem") or {}).get("sig")
    rows = rank(px, q, d)
    top = {r["code"] for r in rows[:K]}
    check = me or we
    sells, buys, etf_sell, etf_buy = [], [], False, None
    if check and sig:
        if sig == "TW":
            if state.get("etf"):
                etf_sell = True
            rk = {r["code"]: r["rank"] for r in rows}
            for c in state["pos"]:
                if c not in top:
                    sells.append({"code": c, "why": f"掉出前 {K}（{'第 ' + str(rk[c]) + ' 名' if c in rk else '已不符合資格'}）"})
            free = N - len(state["pos"]) + len(sells)
            buys = [{"code": r["code"]} for r in rows if r["code"] not in state["pos"]][:free + 5] if free > 0 else []
        else:
            sells = [{"code": c, "why": f"資產雙動能轉為{LABEL[sig]}"} for c in state["pos"]]
            want = ETF[sig][0]
            if state.get("etf") and state["etf"]["code"] != want:
                etf_sell = True
            if not state.get("etf") or etf_sell:
                etf_buy = want
    if etf_sell and sig == "TW" and not buys:
        buys = [{"code": r["code"]} for r in rows if r["code"] not in state["pos"]][:N + 5]
    free = N - len(state["pos"]) + len(sells) if sig == "TW" else 0
    state["pending"] = {"date": d, "sell": sells, "buy": buys, "etfSell": etf_sell, "etfBuy": etf_buy, "free": free}
    # 4 預告：下一個交易日是不是檢查日（提早一天通知）
    d1 = ML.next_td(d)
    pre = None
    if not check and (is_week_end(d1) or is_month_end(d1)):
        pre = {"d1": d1, "month": is_month_end(d1),
               "drop": [{"code": c, "rank": next((r["rank"] for r in rows if r["code"] == c), None)} for c in state["pos"] if c not in top] if sig == "TW" else [],
               "cand": [r["code"] for r in rows if r["code"] not in state["pos"]][:6] if sig == "TW" else [],
               "gemNow": g}
    state["view"] = {"date": d, "gemNow": g, "rows": rows[:30], "nRows": len(rows), "check": check, "monthEnd": me, "pre": pre}
    ev.update({"check": check, "monthEnd": me, "gem": state.get("gem"), "gemNow": g, "rows": rows[:K], "sells": sells, "buys": buys,
               "etfSell": etf_sell, "etfBuy": etf_buy, "free": free, "nav": nav, "pre": pre, "ti": ti})
    return ev


def pct(x, nd=1) -> str:
    return "—" if x is None else f"{x * 100:+.{nd}f}%"


def card(state: dict, ev: dict, q: dict, dry: bool):
    from line_flex import Msg
    d = ev["date"]
    d1 = ML.next_td(d)
    nxt = ML.fmt(d1) + " 開盤"
    kind = "月底檢查" if ev["monthEnd"] else "週檢查" if ev["check"] else "預告" if ev["pre"] else "成交回報"
    nav0 = state["nav"][0][1] if state["nav"] else 1
    m = Msg(("【測試】" if dry else "") + f"🧭 雙動能（試行）{kind}",
            f"{d[5:].replace('-', '/')} 收盤・紙上投組 {ev['nav'] / nav0 * 100 - 100:+.1f}%（{state['nav'][0][0][5:].replace('-', '/')} 起）", accent="#0EA5E9")
    m.line("✅ 進場條件：每月最後一個交易日比 0050 和 00646（S&P500）近 12 個月報酬，較強的贏過美國國庫券 → 抱它，否則抱 00679B 美債；"
           "抱台股時買「近 12 個月漲、近 6 個月漲最多」的前 10 檔（股價 ≥ 10、日均成交 ≥ 1 億），每週最後一個交易日檢查，掉出前 20 名就換；"
           f"收盤決定、{nxt}成交", bold=True)
    g, gn = ev.get("gem"), ev.get("gemNow")
    if g:
        m.kv("資產訊號", f"{LABEL[g['sig']]}（" + ("試行起始日先用當天計算，下次月底確認" if g.get("provisional") else f"{g['date'][5:].replace('-', '/')} 月底決定") + "）", color="#16A34A" if g["sig"] == "TW" else "#F59E0B")
    if gn:
        m.kv("近 12 個月", f"0050 {pct(gn['r'].get('TW'))}・00646 {pct(gn['r'].get('US'))}・00679B {pct(gn['r'].get('BOND'))}・國庫券 {pct(gn['tbill'])}")
        if gn["sig"] != (g or {}).get("sig"):
            m.line(f"⚠ 如果今天就是月底，訊號會變成「{LABEL[gn['sig']]}」（月底才確認）", color="#DC2626", bold=True)
    todo = [f"賣 {(q.get(x['code']) or [x['code']])[0]}" for x in ev["sells"]]
    e = state.get("etf")
    if ev["etfSell"] and e:
        todo.append(f"賣 {e['name']} {e['code']}")
    if ev["etfBuy"]:
        todo.append(f"全部資金買 {(q.get(ev['etfBuy']) or [ev['etfBuy']])[0]} {ev['etfBuy']}")
    if ev["buys"] and ev["free"] > 0:
        todo += [f"買 {(q.get(b['code']) or [b['code']])[0]}" for b in ev["buys"][:ev["free"]]]
    if ev["check"]:
        m.section(f"📋 {nxt}要做")
        if todo:
            m.line("、".join(todo), bold=True)
        else:
            m.line("不用動", color="#64748B")
    if ev["sold"] or ev["filled"] or ev["skipped"] or ev["etfIn"] or ev["etfOut"]:
        m.section("今天開盤成交")
        for t in ev["sold"] + ([ev["etfOut"]] if ev["etfOut"] else []):
            m.stock(t["name"], t["code"], f"賣 {t['ret']:+.1f}%", f"{t['days']} 天", up=t["ret"] > 0, sub=t["why"])
        for t in ev["filled"] + ([ev["etfIn"]] if ev["etfIn"] else []):
            m.stock(t["name"], t["code"], "買進", f"開盤 {t['open']:g}")
        for t in ev["skipped"]:
            m.line(f"⏭ {t['name']} {t['code']}：{t['why']}，改買下一檔", color="#64748B")
    m.section("持有")
    rk = {r["code"]: r["rank"] for r in ev["rows"]}
    sell_codes = {s["code"]: s["why"] for s in ev["sells"]}
    if e:
        ret = e["val"] / e["cost"] - 1
        m.stock(e["name"], e["code"], f"{ret * 100:+.1f}%", f"{ev['ti'] - e['ti']} 天", up=ret > 0, sub=f"{e['date'][5:].replace('-', '/')} 買・資產雙動能")
    for c, p in sorted(state["pos"].items(), key=lambda kv: kv[1]["date"]):
        ret = p["val"] / p["cost"] - 1
        sub = f"{p['date'][5:].replace('-', '/')} 買・排名 {rk.get(c, f'{K} 名外')}" + (f"・{nxt}賣：{sell_codes[c]}" if c in sell_codes else "")
        m.stock(p["name"], c, f"{ret * 100:+.1f}%", f"{ev['ti'] - p['ti']} 天", up=ret > 0, sub=sub)
    if not e and not state["pos"]:
        m.line("空手")
    if ev["check"] and ev["buys"] and ev["free"] > 0:
        m.section(f"{nxt}買進（{ev['free']} 檔，其餘備位）")
        for k, b in enumerate(ev["buys"]):
            r = next((x for x in ev["rows"] if x["code"] == b["code"]), None)
            v = q.get(b["code"]) or [""]
            m.stock(v[0], b["code"], f"6 個月 {pct(r['r6'], 0)}" if r else "", "買" if k < ev["free"] else "備位",
                    sub=f"12 個月 {pct(r['r12'], 0)}・收盤 {r['close']:g}・日均 {r['val20'] / 1e8:.1f} 億" if r else "")
        m.line("開盤漲停買不到就換備位；每檔資金＝現金 ÷ 空位數", color="#64748B")
    pre = ev.get("pre")
    if pre:
        m.section(f"🔔 預告：{ML.fmt(pre['d1'])} 收盤{'月底＋' if pre['month'] else ''}週檢查，隔天開盤成交")
        if pre["month"] and pre.get("gemNow"):
            m.line(f"・資產訊號用明天收盤確認，以今天算是「{LABEL[pre['gemNow']['sig']]}」")
        if pre["drop"]:
            m.line("・目前掉出前 20 名的持股（明天收盤還在 20 名外就賣）：" + "、".join(
                f"{state['pos'][x['code']]['name']}（{'第 ' + str(x['rank']) + ' 名' if x['rank'] else '已不符合'}）" for x in pre["drop"]))
        elif state["pos"]:
            m.line("・目前持股都在前 20 名內")
        if pre["cand"] and (pre["drop"] or len(state["pos"]) < N):
            m.line("・可能補進（依今天排名）：" + "、".join((q.get(c) or [c])[0] for c in pre["cand"]))
    if ev["check"]:
        m.section(f"本週個股動能前 {K} 名（6 個月漲幅）")
        m.line("、".join(f"{r['rank']}.{r['name']}{r['r6'] * 100:+.0f}%" for r in ev["rows"]) or "沒有符合的股票")
    tr = [t for t in state["trades"] if not t.get("etf")]
    if tr:
        m.kv("試行累計", f"{len(tr)} 筆・勝率 {sum(t['ret'] > 0 for t in tr) / len(tr) * 100:.0f}%・每筆平均 {st.mean(t['ret'] for t in tr):+.1f}%")
    m.note("回測 2012～2026：資產雙動能 年化 +16.7%、夏普 0.84、回撤 −28%；組合（加個股）年化 +20.8%、夏普 0.73、回撤 −52%；"
           "0050 買進持有 +18.0%／0.97／−34%（雙動能沒有贏過 0050，主要是少跌）。個股有存活者偏差。紙上試行、不會下單")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--start")
    ap.add_argument("--until")
    a = ap.parse_args()
    days = ML.dailies()
    if a.until:
        days = [x for x in days if x[0] <= a.until]
    if not days:
        print("沒有每日行情")
        return 1
    state = ML._load(STATE, None)
    if a.start or not state:
        start = a.start or days[-1][0]
        state = {"start": start, "cash": 1.0, "pos": {}, "etf": None, "pending": {}, "trades": [], "nav": [], "gem": None, "gemHist": [], "lastRun": None}
        todo = [x for x in days if x[0] >= start]
    else:
        todo = [x for x in days if x[0] > (state.get("lastRun") or "")]
    if not todo:
        print(f"{days[-1][0]} 已處理過")
        return 0
    px = ML.series(days, max(ML.KEEP, KEEP) + len(todo))
    A = asset_series(days)
    idx = {d: i for i, (d, _) in enumerate(days)}
    ev = None
    first = not state["nav"]
    for d, j in todo:
        # 只用到 d 為止的價格
        pxd = {c: [x for x in s if x[0] <= d][-(KEEP + 5):] for c, s in px.items()} if len(todo) > 1 else px
        ev = step(state, d, j["q"], idx[d], pxd, A)
        state["lastRun"] = d
        print(f"{d}：淨值 {ev['nav']:.4f}，訊號 {(ev['gem'] or {}).get('sig')}，ETF {(state.get('etf') or {}).get('code')}，持股 {len(state['pos'])}，"
              f"賣 {[s['code'] for s in ev['sells']]}，買 {[b['code'] for b in ev['buys'][:ev['free']]]}{'（檢查日）' if ev['check'] else ''}")
    act = ev["check"] or ev["pre"] or ev["sold"] or ev["filled"] or ev["etfIn"] or ev["etfOut"] or first
    if act:
        m = card(state, ev, days[-1][1]["q"], a.dry_run)
        print(m.text())
        if not (a.dry_run or a.no_push):
            import notify
            notify.send_telegram(m)
    if not a.dry_run:
        state["trades"] = state["trades"][-500:]
        state["nav"] = state["nav"][-2000:]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.exit(rc)
