#!/usr/bin/env python3
"""
雙動能（試行）・波動控制版：台股個股動能前 10 ＋ 25% 目標波動，空出的資金抱資產雙動能（GEM）的 ETF
每天收盤後更新訊號、推薦標的與紙上投組 → Telegram

規則（回測 scripts/research_dual_momentum_stocks.py --final 的 volgem 版本）：
  1. 股票部位（不看大盤）：普通股（4 碼）、收盤 ≥ 10 元、20 日平均成交金額 ≥ 1 億、過去 12 個月還原報酬 > 0，
     依過去 6 個月（126 個交易日）還原報酬排名；每週／每月最後一個交易日收盤檢查，持股掉出前 20 名 → 賣，
     空位補排名最高、還沒持有的；下一個交易日開盤成交（開盤漲停買不到 → 換下一檔）；不設停損
  2. 股票比例 w（每週最後一個交易日收盤決定）：w = min(100%, 25% ÷ 股票部位近 63 個交易日年化波動)，
     和現在差 ≥ 5 個百分點才調整（所有股票等比例加減碼），每檔 ≈ w ÷ 10
  3. 沒投入的 1−w：資產雙動能（每月最後一個交易日：0050 與 00646 近 12 個月報酬較強的 > 美國國庫券）
     訊號是美股 → 買 00646；訊號是債券 → 買 00679B；訊號是台股 → 放現金
  成本：股票手續費 0.1425%×6 折＋證交稅 0.3%；ETF 證交稅 0.1%；比例調整扣 |Δw|×0.235%
回測（2012/1～2026/12；個股有存活者偏差）：年化 +23.2%、夏普 0.91、最大回撤 −39.7%、平均股票比例 71%；
  不控波動 +27.5%／0.80／−61%；隨機挑股＋同樣波動控制 +8.2%；0050 買進持有 +18.0%／0.97／−34%
股票部位的紙上淨值從試行起始日往前 90 個交易日重播（用來算波動），整體投組從起始日開始算
資料：個股價格同 momo_rotation_live.series；ETF／^IRX：data/research/dm_live.json（fetch_dm_assets.py --live）
狀態：data/strategy/dual_momentum_live.json；網頁：build_dual_momentum → public/data/dual_momentum.json
用法：python scripts/dual_momentum_live.py [--dry-run] [--no-push] [--start 2026-12-10] [--until …]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import momo_rotation_live as ML  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE = DATA / "strategy" / "dual_momentum_live.json"
ASSETS = DATA / "research" / "dm_live.json"
N, K, LIQ, PMIN, R_LEN, ABS_LEN = 10, 20, 1e8, 10.0, 126, 252
TARGET, VOL_N, THR, WARM = 0.25, 63, 0.05, 90
FEE, TAX, ETF_TAX = 0.001425 * 0.6, 0.003, 0.001
W_COST = 0.00235
ETF = {"TW": ("0050", "0050.TW"), "US": ("00646", "00646.TW"), "BOND": ("00679B", "00679B.TWO")}
IDLE = {"TW": None, "US": "00646", "BOND": "00679B"}
IDLE_NAME = {None: "現金", "00646": "元大S&P500 00646", "00679B": "元大美債20年 00679B"}
LABEL = {"TW": "台股", "US": "美股 00646", "BOND": "美債 00679B"}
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


def _chg(v) -> float | None:
    """當天收盤漲跌幅"""
    if not v or not v[5]:
        return None
    prev = v[5] - (v[6] or 0)
    return v[5] / prev - 1 if prev > 0 else None


# ------------------------------------------------------------------ 股票部位（100% 投入的紙上帳，用來算波動與選股）
def sleeve_step(sl: dict, d: str, q: dict, ti: int, px: dict) -> dict:
    ev = {"filled": [], "sold": [], "skipped": []}
    pend = sl.get("pending") or {}
    for o in pend.get("sell", []):
        p = sl["pos"].pop(o["code"], None)
        if not p:
            continue
        v = q.get(o["code"])
        op = v[2] if v and v[2] else None
        prev = (v[5] - (v[6] or 0)) if v and v[5] else None
        val = p["val"] * (op / prev) if op and prev else p["val"]
        cash_in = val * (1 - FEE - TAX)
        sl["cash"] += cash_in
        t = {"code": o["code"], "name": p["name"], "in": p["date"], "out": d, "days": ti - p["ti"], "ret": round((cash_in / p["cost"] - 1) * 100, 2), "why": o["why"]}
        sl["trades"].append(t)
        ev["sold"].append(t)
    slots = N - len(sl["pos"])
    for o in pend.get("buy", []):
        if slots <= 0 or sl["cash"] <= 1e-6:
            break
        c = o["code"]
        v = q.get(c)
        if c in sl["pos"] or not v or not v[2] or not v[5]:
            continue
        prev = v[5] - (v[6] or 0)
        if prev > 0 and v[2] >= prev * 1.095:
            ev["skipped"].append({"code": c, "name": v[0], "why": "開盤漲停"})
            continue
        amt = sl["cash"] / slots
        sl["cash"] -= amt
        sl["pos"][c] = {"name": v[0], "date": d, "ti": ti, "open": v[2], "cost": amt, "val": amt * (1 - FEE) * v[5] / v[2]}
        ev["filled"].append({"code": c, "name": v[0], "open": v[2]})
        slots -= 1
    new = {x["code"] for x in ev["filled"]}
    for c, p in sl["pos"].items():
        g = _chg(q.get(c))
        if c not in new and g is not None:
            p["val"] *= 1 + g
    nav = sl["cash"] + sum(p["val"] for p in sl["pos"].values())
    sl["nav"].append([d, round(nav, 6)])
    rows = rank(px, q, d)
    top = {r["code"] for r in rows[:K]}
    check = is_month_end(d) or is_week_end(d) or not sl.get("init")
    sl["init"] = True
    sells, buys = [], []
    if check:
        rk = {r["code"]: r["rank"] for r in rows}
        sells = [{"code": c, "why": f"掉出前 {K}（{'第 ' + str(rk[c]) + ' 名' if c in rk else '已不符合資格'}）"} for c in sl["pos"] if c not in top]
        free = N - len(sl["pos"]) + len(sells)
        buys = [{"code": r["code"]} for r in rows if r["code"] not in sl["pos"]][:free + 5] if free > 0 else []
    free = N - len(sl["pos"]) + len(sells)
    sl["pending"] = {"date": d, "sell": sells, "buy": buys, "free": free}
    ev.update({"check": check, "rows": rows, "top": top, "sells": sells, "buys": buys, "free": free, "nav": nav})
    return ev


def vol_of(sl: dict) -> float | None:
    v = [x[1] for x in sl["nav"][-(VOL_N + 1):]]
    if len(v) < VOL_N + 1:
        return None
    r = [v[i] / v[i - 1] - 1 for i in range(1, len(v))]
    return st.pstdev(r) * math.sqrt(245)


def want_w(vol: float | None) -> float | None:
    return None if not vol else min(1.0, TARGET / vol)


# ------------------------------------------------------------------ 整體投組
def step(state: dict, d: str, q: dict, ti: int, px: dict, A: dict) -> dict:
    sl = state["sleeve"]
    ev = sleeve_step(sl, d, q, ti, px)
    ev.update({"date": d, "ti": ti, "wChg": None, "idleChg": None})
    pend = state.get("pending") or {}
    # 1 開盤：股票比例、閒置資產換檔
    if pend.get("w") is not None and pend["w"] != state["w"]:
        state["navP"] *= 1 - abs(pend["w"] - state["w"]) * W_COST
        ev["wChg"] = [state["w"], pend["w"]]
        state["w"] = pend["w"]
    if "idle" in pend and pend["idle"] != state["idle"]:
        if state["idle"] or pend["idle"]:
            state["navP"] *= 1 - (1 - state["w"]) * ((FEE + ETF_TAX) * (state["idle"] is not None) + FEE * (pend["idle"] is not None))
        ev["idleChg"] = [state["idle"], pend["idle"]]
        state["idle"] = pend["idle"]
        state["idleSince"] = d
    # 2 收盤估值：w × 股票部位報酬 ＋ (1−w) × 閒置資產報酬
    sn = sl["nav"]
    rs = sn[-1][1] / sn[-2][1] - 1 if len(sn) > 1 and sn[-2][1] > 0 else 0.0
    ri = (_chg(q.get(state["idle"])) or 0.0) if state["idle"] else 0.0
    state["navP"] *= 1 + state["w"] * rs + (1 - state["w"]) * ri
    state["nav"].append([d, round(state["navP"], 6)])
    # 3 收盤：GEM（月底）、波動與股票比例（週末）
    g = gem_at(A, d)
    me, we = is_month_end(d), is_week_end(d)
    first = not state.get("gem")
    if g and (me or first):
        if me:
            state.setdefault("gemHist", []).append([d, g["sig"], g["r"].get("TW"), g["r"].get("US"), g["r"].get("BOND"), g["tbill"]])
        state["gem"] = {**g, "provisional": not me}
    vol = vol_of(sl)
    ww = want_w(vol)
    npend = {"date": d}
    if (we or me) and ww is not None:
        if not state.get("wSet") or abs(ww - state["w"]) >= THR:
            npend["w"] = round(ww, 4)
            state["wSet"] = True
    sig = (state.get("gem") or {}).get("sig")
    if sig and (me or first) and IDLE[sig] != state["idle"]:
        npend["idle"] = IDLE[sig]
    state["pending"] = npend
    state["vol"] = None if vol is None else round(vol, 4)
    # 4 預告：下一個交易日是檢查日
    d1 = ML.next_td(d)
    pre = None
    if not ev["check"] and (is_week_end(d1) or is_month_end(d1)):
        pre = {"d1": d1, "month": is_month_end(d1),
               "drop": [{"code": c, "rank": next((r["rank"] for r in ev["rows"] if r["code"] == c), None)} for c in sl["pos"] if c not in ev["top"]],
               "cand": [r["code"] for r in ev["rows"] if r["code"] not in sl["pos"]][:6], "gemNow": g,
               "w": None if ww is None else round(ww, 4), "wChange": ww is not None and abs(ww - state["w"]) >= THR}
    state["view"] = {"date": d, "gemNow": g, "rows": ev["rows"][:30], "nRows": len(ev["rows"]), "check": ev["check"], "monthEnd": me, "pre": pre,
                     "vol": state["vol"], "wWant": None if ww is None else round(ww, 4)}
    ev.update({"monthEnd": me, "weekEnd": we, "gem": state.get("gem"), "gemNow": g, "rows": ev["rows"][:K], "pre": pre, "vol": vol, "wWant": ww,
               "pend": npend, "navP": state["navP"]})
    return ev


def pct(x, nd=1) -> str:
    return "—" if x is None else f"{x * 100:+.{nd}f}%"


def wp(x) -> str:
    return f"{x * 100:.0f}%"


def card(state: dict, ev: dict, q: dict, dry: bool):
    from line_flex import Msg
    d = ev["date"]
    d1 = ML.next_td(d)
    nxt = ML.fmt(d1) + " 開盤"
    sl = state["sleeve"]
    kind = "月底檢查" if ev["monthEnd"] else "週檢查" if ev["check"] else "預告" if ev["pre"] else "成交回報"
    nav0 = state["nav"][0][1] if state["nav"] else 1
    m = Msg(("【測試】" if dry else "") + f"🧭 雙動能・波動控制（試行）{kind}",
            f"{d[5:].replace('-', '/')} 收盤・紙上投組 {ev['navP'] / nav0 * 100 - 100:+.1f}%（{state['nav'][0][0][5:].replace('-', '/')} 起）", accent="#0EA5E9")
    m.line("✅ 進場條件：股票買「近 12 個月漲、近 6 個月漲最多」的前 10 檔（股價 ≥ 10、日均成交 ≥ 1 億），每週最後一個交易日檢查，掉出前 20 名就換；"
           "股票比例＝25% ÷ 股票近 3 個月年化波動（最多 100%，差 5 個百分點以上才調）；沒投入的錢看資產雙動能：美股 → 00646、債券 → 00679B、台股 → 現金；"
           f"收盤決定、{nxt}成交", bold=True)
    w, idle = state["w"], state["idle"]
    pend = ev["pend"]
    nw, ni = pend.get("w", w), pend.get("idle", idle)
    m.kv("現在配置", f"股票 {wp(w)}（每檔約 {w * 10:.1f}%）・{IDLE_NAME[idle]} {wp(1 - w)}")
    m.kv("股票波動", ("—（資料不足）" if ev["vol"] is None else f"近 63 日年化 {ev['vol'] * 100:.0f}% → 目標比例 {wp(ev['wWant'])}"))
    g, gn = ev.get("gem"), ev.get("gemNow")
    if g:
        m.kv("資產訊號", f"{LABEL[g['sig']]} → 閒置資金放{IDLE_NAME[IDLE[g['sig']]]}（" + ("試行起始日先用當天計算，月底確認" if g.get("provisional") else f"{g['date'][5:].replace('-', '/')} 月底決定") + "）",
             color="#16A34A" if g["sig"] == "TW" else "#F59E0B")
    if gn:
        m.kv("近 12 個月", f"0050 {pct(gn['r'].get('TW'))}・00646 {pct(gn['r'].get('US'))}・00679B {pct(gn['r'].get('BOND'))}・國庫券 {pct(gn['tbill'])}")
        if g and gn["sig"] != g["sig"]:
            m.line(f"⚠ 如果今天就是月底，資產訊號會變成「{LABEL[gn['sig']]}」（月底才確認）", color="#DC2626", bold=True)
    todo = []
    if w == 0 and nw > 0:
        keep = [c for c in sl["pos"] if c not in {x["code"] for x in ev["sells"]}]
        todo.append(f"開始建倉：股票 {wp(nw)}，" + "、".join(sl["pos"][c]["name"] for c in keep) + f" 各約 {nw * 10:.1f}%")
    elif nw != w:
        todo.append(f"股票從 {wp(w)} {'加碼' if nw > w else '減碼'}到 {wp(nw)}（每檔 {w * 10:.1f}% → {nw * 10:.1f}%）")
    if ni != idle:
        todo.append(f"閒置資金從{IDLE_NAME[idle]}換成{IDLE_NAME[ni]}")
    elif nw != w and idle:
        todo.append(f"{IDLE_NAME[idle]}調到 {wp(1 - nw)}")
    if w > 0:
        todo += [f"賣 {(q.get(x['code']) or [x['code']])[0]}" for x in ev["sells"]]
    if ev["buys"] and ev["free"] > 0:
        todo += [f"買 {(q.get(b['code']) or [b['code']])[0]}（{nw * 10:.1f}%）" for b in ev["buys"][:ev["free"]]] if nw > 0 else []
    if ev["check"] or todo:
        m.section(f"📋 {nxt}要做")
        m.line("、".join(todo) if todo else "不用動", bold=bool(todo), color="#0F172A" if todo else "#64748B")
    if ev["sold"] or ev["filled"] or ev["skipped"] or ev["wChg"] or ev["idleChg"]:
        m.section("今天開盤成交")
        if ev["wChg"]:
            m.line(f"股票比例 {wp(ev['wChg'][0])} → {wp(ev['wChg'][1])}")
        if ev["idleChg"]:
            m.line(f"閒置資金 {IDLE_NAME[ev['idleChg'][0]]} → {IDLE_NAME[ev['idleChg'][1]]}")
        for t in ev["sold"]:
            m.stock(t["name"], t["code"], f"賣 {t['ret']:+.1f}%", f"{t['days']} 天", up=t["ret"] > 0, sub=t["why"])
        for t in ev["filled"]:
            m.stock(t["name"], t["code"], "買進", f"開盤 {t['open']:g}")
        for t in ev["skipped"]:
            m.line(f"⏭ {t['name']} {t['code']}：{t['why']}，改買下一檔", color="#64748B")
    m.section(f"股票持有（各約 {w * 10:.1f}%）")
    rk = {r["code"]: r["rank"] for r in ev["rows"]}
    sell_codes = {s["code"]: s["why"] for s in ev["sells"]}
    for c, p in sorted(sl["pos"].items(), key=lambda kv: kv[1]["date"]):
        ret = p["val"] / p["cost"] - 1
        sub = f"{p['date'][5:].replace('-', '/')} 買・排名 {rk.get(c, f'{K} 名外')}" + (f"・{nxt}賣：{sell_codes[c]}" if c in sell_codes else "")
        m.stock(p["name"], c, f"{ret * 100:+.1f}%", f"{ev['ti'] - p['ti']} 天", up=ret > 0, sub=sub)
    if not sl["pos"]:
        m.line("還沒有持股")
    if ev["check"] and ev["buys"] and ev["free"] > 0:
        m.section(f"{nxt}買進（{ev['free']} 檔，其餘備位）")
        for k, b in enumerate(ev["buys"]):
            r = next((x for x in ev["rows"] if x["code"] == b["code"]), None)
            v = q.get(b["code"]) or [""]
            m.stock(v[0], b["code"], f"6 個月 {pct(r['r6'], 0)}" if r else "", "買" if k < ev["free"] else "備位",
                    sub=f"12 個月 {pct(r['r12'], 0)}・收盤 {r['close']:g}・日均 {r['val20'] / 1e8:.1f} 億" if r else "")
        m.line(f"開盤漲停買不到就換備位；每檔約占總資金 {nw * 10:.1f}%", color="#64748B")
    pre = ev.get("pre")
    if pre:
        m.section(f"🔔 預告：{ML.fmt(pre['d1'])} 收盤{'月底＋' if pre['month'] else ''}週檢查，隔天開盤成交")
        if pre.get("w") is not None:
            m.line(f"・股票比例以今天算是 {wp(pre['w'])}（現在 {wp(w)}）" + ("，會調整" if pre["wChange"] else "，差不到 5 個百分點不調"))
        if pre["month"] and pre.get("gemNow"):
            m.line(f"・資產訊號用明天收盤確認，以今天算是「{LABEL[pre['gemNow']['sig']]}」→ 閒置資金放{IDLE_NAME[IDLE[pre['gemNow']['sig']]]}")
        if pre["drop"]:
            m.line("・目前掉出前 20 名的持股（明天收盤還在 20 名外就賣）：" + "、".join(
                f"{sl['pos'][x['code']]['name']}（{'第 ' + str(x['rank']) + ' 名' if x['rank'] else '已不符合'}）" for x in pre["drop"]))
        elif sl["pos"]:
            m.line("・目前持股都在前 20 名內")
        if pre["cand"] and (pre["drop"] or len(sl["pos"]) < N):
            m.line("・可能補進（依今天排名）：" + "、".join((q.get(c) or [c])[0] for c in pre["cand"]))
    if ev["check"]:
        m.section(f"本週個股動能前 {K} 名（6 個月漲幅）")
        m.line("、".join(f"{r['rank']}.{r['name']}{r['r6'] * 100:+.0f}%" for r in ev["rows"]) or "沒有符合的股票")
    tr = [t for t in sl["trades"] if t["out"] >= state["start"]]
    if tr:
        m.kv("試行累計", f"{len(tr)} 筆・勝率 {sum(t['ret'] > 0 for t in tr) / len(tr) * 100:.0f}%・每筆平均 {st.mean(t['ret'] for t in tr):+.1f}%")
    m.note("回測 2012～2026：年化 +23.2%、夏普 0.91、最大回撤 −40%、平均股票比例 71%；隨機挑股＋同樣波動控制只有 +8.2%；"
           "0050 買進持有 +18.0%／0.97／−34%。2025、2026 兩年輸 0050。個股有存活者偏差。紙上試行、不會下單")
    return m


def new_state(start: str) -> dict:
    return {"version": "vol25", "start": start, "w": 0.0, "idle": None, "idleSince": None, "navP": 1.0, "nav": [], "pending": {}, "gem": None, "gemHist": [],
            "vol": None, "wSet": False, "lastRun": None, "sleeve": {"cash": 1.0, "pos": {}, "pending": {}, "trades": [], "nav": []}}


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
    idx = {d: i for i, (d, _) in enumerate(days)}
    state = ML._load(STATE, None)
    warm = []
    if a.start or not state or state.get("version") != "vol25":
        start = a.start or (state or {}).get("start") or days[-1][0]
        start = next((d for d, _ in days if d >= start), days[-1][0])
        state = new_state(start)
        i0 = idx[start]
        warm = days[max(0, i0 - WARM):i0]
        todo = days[i0:]
        print(f"新開始 {start}：股票部位往前重播 {len(warm)} 天（{warm[0][0] if warm else '—'} 起）")
    else:
        todo = [x for x in days if x[0] > (state.get("lastRun") or "")]
    if not todo:
        print(f"{days[-1][0]} 已處理過")
        return 0
    px = ML.series(days, max(ML.KEEP, KEEP) + len(todo) + len(warm))
    A = asset_series(days)
    multi = len(todo) + len(warm) > 1

    def upto(d):
        return {c: [x for x in s if x[0] <= d][-(KEEP + 5):] for c, s in px.items()} if multi else px
    for d, j in warm:
        sleeve_step(state["sleeve"], d, j["q"], idx[d], upto(d))
    ev = None
    first = not state["nav"]
    for d, j in todo:
        ev = step(state, d, j["q"], idx[d], upto(d), A)
        state["lastRun"] = d
        print(f"{d}：淨值 {ev['navP']:.4f}，股票 {state['w']:.0%}（波動 {state['vol']}），閒置 {state['idle']}，持股 {len(state['sleeve']['pos'])}，"
              f"賣 {[s['code'] for s in ev['sells']]}，買 {[b['code'] for b in ev['buys'][:ev['free']]]}，下單 {ev['pend']}{'（檢查日）' if ev['check'] else ''}")
    act = ev["check"] or ev["pre"] or ev["sold"] or ev["filled"] or ev["wChg"] or ev["idleChg"] or len(ev["pend"]) > 1 or first
    if act:
        m = card(state, ev, days[-1][1]["q"], a.dry_run)
        print(m.text())
        if not (a.dry_run or a.no_push):
            import notify
            notify.send_telegram(m)
    if not a.dry_run:
        sl = state["sleeve"]
        sl["trades"] = sl["trades"][-500:]
        sl["nav"] = sl["nav"][-400:]
        state["nav"] = state["nav"][-2000:]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.exit(rc)
