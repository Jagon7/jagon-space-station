#!/usr/bin/env python3
"""
動能輪動（試行）：每天收盤後更新紙上投組，每週二收盤做換股檢查 → Telegram

規則（回測 scripts/research_momo_rotation.py；買高賣更高、換到動能更強的）：
  股池：普通股（4 碼、不含 0 開頭 ETF）、收盤 ≥ 10 元、20 日平均成交金額 ≥ 1 億
  資格：最近 5 個交易日內收盤創 250 日新高，而且收盤在 50 日線上
  排名：近 20 個交易日漲幅（還原權息）
  持股 5 檔等權；收盤決定 → 隔天開盤成交（開盤漲停買不到 → 換下一檔）
  賣出：持有滿 20 個交易日；或每週二收盤檢查時掉出前 20 名（週二休市就用那週下一個交易日）
  補進：有空位、而且加權指數和櫃買指數都在 60 日線（季線）上才買新股；跌破不強制出清，持股照上面規則出場
  成本：手續費 0.1425% × 6 折（買賣各一次）＋證交稅 0.3%
  波動控制（2026-12-12 使用者決定加入，docs/research/momo_rotation.md）：
    股票部位＝min(100%, 40% ÷ 策略近 63 個交易日年化波動)；每週最後一個交易日收盤算、差 ≥ 5 個百分點才調，隔天開盤調整
    沒放股票的部分放現金。紙上投組本身（state.nav）照原規則滿倉記帳，波動控制後的淨值另記在 state.vol.nav
    試行剛開始、自己的報酬不到 63 天 → 前面用回測（同一套規則）的每日報酬補（state.vol.seed）
    回測：年化 +39%、夏普 1.20、最大回撤 −39%（原版 +44%／1.19／−54%）
回測（2012/1～2026/12，大台股、還原權息；Yahoo 只有現在還掛牌的股票 → 有存活者偏差）：
  週二檢查：年化 +44%、最大回撤 −54%、夏普 1.19；但檢查日不同（10 種起點）年化 +29～+52%、中位 +37%，夏普中位 1.04，
  最大回撤 −38～−57%（中位 −46%）；同一批合格股票隨機挑約 +16% → 先試行、記帳，累積實際結果
資料：價格用 data/research/yahoo_adj（本機）或 data/research/momo_px.json.gz（精簡快取，Actions 用 actions/cache 保存）打底，
      之後用 data/daily 官方漲跌接上（除權息不會跳）；加權＝data/research/yahoo/_TWII.json＋每日行情的指數；櫃買＝otc_index.json
狀態：data/strategy/momo_rotation_live.json（紙上投組、待成交單、成交紀錄、淨值）
用法：python scripts/momo_rotation_live.py [--dry-run] [--no-push] [--start 2026-09-01]（--start：從那天開始重播，用來檢查）
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import statistics as st
import sys
from datetime import date, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE = DATA / "strategy" / "momo_rotation_live.json"
CACHE = DATA / "research" / "momo_px.json.gz"
TPE = timezone(timedelta(hours=8))
N, H, K, LIQ, PMIN, NHW, NHR, MA_LEN, R_LEN, MKT_MA = 5, 20, 20, 1e8, 10.0, 250, 5, 50, 20, 60
CHECK_WD = 1   # 週二
FEE, TAX = 0.001425 * 0.6, 0.003
KEEP = NHW + NHR + 60   # 快取保留天數
VOL_TGT, VOL_N, VOL_THR = 0.40, 63, 0.05   # 波動控制：目標年化波動、回看天數、調整門檻
SEED = Path(__file__).resolve().parent / "momo_vol_seed.json"   # 回測（試行規則）2026-09-03～12-03 每日報酬，補試行前的波動


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


_HOL = None


def next_td(d: str) -> str:
    """下一個交易日（data/calendar.json 的休市日＋週末）"""
    global _HOL
    if _HOL is None:
        _HOL = set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))
    x = date.fromisoformat(d) + timedelta(days=1)
    while x.weekday() >= 5 or x.isoformat() in _HOL:
        x += timedelta(days=1)
    return x.isoformat()


def _wk(d: str) -> str:
    c = date.fromisoformat(d).isocalendar()
    return f"{c[0]}-W{c[1]:02d}"


def fmt(d: str) -> str:
    return f"{d[5:].replace('-', '/')}（{'一二三四五六日'[date.fromisoformat(d).weekday()]}）"


def dailies() -> list[tuple[str, dict]]:
    out = []
    for f in sorted((DATA / "daily").glob("20*.json")):
        j = _load(f, {}) or {}
        if j.get("q") and not j.get("partial"):
            out.append((f.stem, j))
    return out


def series(days: list[tuple[str, dict]], keep: int = KEEP) -> dict:
    """{代號: [(日期, 還原收盤, 成交金額)]}，打底＋官方漲跌接上"""
    codes = {c for c in days[-1][1]["q"] if len(c) == 4 and c.isdigit() and c[0] != "0"}
    ydir = DATA / "research" / "yahoo_adj"
    use_y = ydir.exists() and any(ydir.glob("*.json"))
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(gzip.decompress(CACHE.read_bytes()))
        except (OSError, ValueError):
            cache = {}
    d0 = days[max(0, len(days) - 20)][0]   # 這天之後一律用官方行情接（Yahoo 最近幾天常缺或不準）
    out = {}
    for c in codes:
        base = []
        if use_y and (ydir / f"{c}.json").exists():
            j = _load(ydir / f"{c}.json", {}) or {}
            base = [(r[0], r[6], r[4] * (r[5] or 0)) for r in j.get("d", []) if all(r[1:5]) and r[6] and r[0] < d0][-keep:]
        elif c in cache:
            base = [tuple(r) for r in cache[c] if r[0] < d0]
        if not base:
            continue
        last, lvl = base[-1][0], base[-1][1]
        s = list(base)
        for d, j in days:
            if d <= last:
                continue
            v = j["q"].get(c)
            if not v or not v[5]:
                continue
            close, chg = v[5], v[6] or 0
            prev = close - chg
            if prev > 0 and abs(close / prev - 1) < 0.105:
                lvl = lvl * close / prev
            s.append((d, lvl, v[8] or 0))
        out[c] = s[-keep:]
    # 今天沒成交的股票也要留在快取（以前只存今天有行情的 → 某天沒成交就永遠消失，2026-12-23 修）
    keepc = {c: [tuple(r) for r in v] for c, v in cache.items() if c not in out and v and v[-1][0] >= days[max(0, len(days) - 60)][0]}
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_bytes(gzip.compress(json.dumps({c: [[d, round(a, 4), round(v)] for d, a, v in s] for c, s in {**keepc, **out}.items()},
                                                   separators=(",", ":")).encode()))
    except OSError:
        pass
    return out


def market(days: list[tuple[str, dict]]) -> dict:
    """{日期: (加權, 加權 MA60, 櫃買, 櫃買 MA60)}"""
    tw = {r[0]: r[4] for r in (_load(DATA / "research" / "yahoo" / "_TWII.json", {}) or {}).get("d", []) if r[4]}
    for d, j in days:
        ix = j.get("ix")
        if isinstance(ix, list) and ix and ix[0]:
            tw[d] = ix[0]
    otc = {r[0]: r[4] for r in (_load(DATA / "research" / "otc_index.json", []) or [])}
    out = {}
    for name, ser in (("tw", tw), ("otc", otc)):
        ks = sorted(ser)
        for i, d in enumerate(ks):
            if i >= MKT_MA - 1:
                out.setdefault(d, {})[name] = (ser[d], st.mean(ser[x] for x in ks[i - MKT_MA + 1:i + 1]))
    return out


def rank(px: dict, q: dict, d: str) -> list[dict]:
    """第 d 天收盤：資格內依 20 日漲幅排序"""
    rows = []
    for c, s in px.items():
        if not s or s[-1][0] < d:
            continue
        i = next((k for k in range(len(s) - 1, -1, -1) if s[k][0] == d), None)
        if i is None or i < NHW + NHR or i < R_LEN:
            continue
        v = q.get(c)
        if not v or not v[5] or v[5] < PMIN:
            continue
        cl = [x[1] for x in s[:i + 1]]
        val20 = st.mean(x[2] for x in s[i - 19:i + 1])
        if val20 < LIQ or cl[-1] <= st.mean(cl[-MA_LEN:]):
            continue
        nh = any(cl[-1 - k] > max(cl[-1 - k - NHW:-1 - k]) for k in range(NHR))
        if not nh:
            continue
        rows.append({"code": c, "name": v[0], "r20": cl[-1] / cl[-1 - R_LEN] - 1, "close": v[5], "val20": val20,
                     "newHighToday": cl[-1] > max(cl[-1 - NHW:-1])})
    rows.sort(key=lambda r: -r["r20"])
    for k, r in enumerate(rows, 1):
        r["rank"] = k
    return rows


def step(state: dict, d: str, q: dict, ti: int, px: dict, mk: dict) -> dict:
    """處理第 d 天：開盤成交前一天的單 → 收盤估值 → 收盤決定明天的單；回傳這天發生的事"""
    ev = {"date": d, "filled": [], "sold": [], "skipped": []}
    pend = state.get("pending") or {}
    # 1 開盤：先賣後買
    for o in pend.get("sell", []):
        p = state["pos"].pop(o["code"], None)
        v = q.get(o["code"])
        if not p:
            continue
        if v and v[2] and v[5]:
            prev = v[5] - (v[6] or 0)
            val = p["val"] * (v[2] / prev if prev > 0 else 1)
        else:
            val = p["val"]   # 停牌：用昨收估
        cash_in = val * (1 - FEE - TAX)
        state["cash"] += cash_in
        ret = cash_in / p["cost"] - 1
        t = {"code": o["code"], "name": p["name"], "in": p["date"], "out": d, "days": ti - p["ti"], "ret": round(ret * 100, 2), "why": o["why"]}
        state["trades"].append(t)
        ev["sold"].append(t)
    total = state["cash"] + sum(p["val"] for p in state["pos"].values())
    slots = N - len(state["pos"])
    for o in pend.get("buy", []):
        if slots <= 0:
            break
        c = o["code"]
        v = q.get(c)
        if c in state["pos"] or not v or not v[2] or not v[5]:
            continue
        prev = v[5] - (v[6] or 0)
        if prev > 0 and v[2] >= prev * 1.095:
            ev["skipped"].append({"code": c, "name": v[0], "why": "開盤漲停"})
            continue
        amt = min(state["cash"], total / N)
        if amt <= total * 0.01:
            break
        state["cash"] -= amt
        state["pos"][c] = {"name": v[0], "date": d, "ti": ti, "open": v[2], "cost": amt, "val": amt * (1 - FEE) * v[5] / v[2]}
        ev["filled"].append({"code": c, "name": v[0], "open": v[2]})
        slots -= 1
    # 2 收盤估值（買進當天已用收盤估過）
    new = {x["code"] for x in ev["filled"]}
    for c, p in state["pos"].items():
        v = q.get(c)
        if c in new or not v or not v[5]:
            continue
        prev = v[5] - (v[6] or 0)
        if prev > 0:
            p["val"] *= v[5] / prev
    nav = state["cash"] + sum(p["val"] for p in state["pos"].values())
    state["nav"].append([d, round(nav, 5)])
    # 3 收盤決定
    rows = rank(px, q, d)
    top = {r["code"] for r in rows[:K]}
    dd = date.fromisoformat(d)
    wk = f"{dd.isocalendar()[0]}-W{dd.isocalendar()[1]:02d}"
    check = dd.weekday() >= CHECK_WD and state.get("checkWeek") != wk
    if check:
        state["checkWeek"] = wk
    m = mk.get(d, {})
    tw, ot = m.get("tw"), m.get("otc")
    if ot is None:   # 櫃買還沒更新：用最近一天
        last = max((x for x in mk if x <= d and "otc" in mk[x]), default=None)
        ot = mk[last]["otc"] if last else None
        ev["otcStale"] = last
    bull = bool(tw and ot and tw[0] > tw[1] and ot[0] > ot[1])
    sells = []
    for c, p in state["pos"].items():
        held = ti - p["ti"]
        if held >= H:
            sells.append({"code": c, "why": f"持有滿 {H} 天"})
        elif check and c not in top:
            r = next((x["rank"] for x in rows if x["code"] == c), None)
            sells.append({"code": c, "why": f"週檢查掉出前 {K}（{'第 ' + str(r) + ' 名' if r else '已不符合資格'}）"})
    free = N - len(state["pos"]) + len(sells)
    buys = []
    if free > 0 and bull:
        sold = {s["code"] for s in sells}
        buys = [{"code": r["code"]} for r in rows if r["code"] not in state["pos"] or r["code"] in sold]
        buys = [b for b in buys if b["code"] not in state["pos"]][:free + 5]
    state["pending"] = {"date": d, "sell": sells, "buy": buys, "free": free}
    # 4 預告：再下一個交易日開盤可能要做的事（提早一天準備）
    d1 = next_td(d)
    d2 = next_td(d1)
    sold = {x["code"] for x in sells}
    rk = {r["code"]: r["rank"] for r in rows}
    exp = [c for c, p in state["pos"].items() if c not in sold and ti - p["ti"] == H - 1]
    chk1 = date.fromisoformat(d1).weekday() >= CHECK_WD and state.get("checkWeek") != _wk(d1)
    drop = [{"code": c, "rank": rk.get(c)} for c in state["pos"] if chk1 and c not in sold and c not in exp and c not in top]
    nfree = len(exp) + len(drop) + max(0, free - len(buys))
    taken = {b["code"] for b in buys[:free]}
    cand = [{"code": r["code"], "rank": r["rank"]} for r in rows if r["code"] not in state["pos"] and r["code"] not in taken][:nfree + 3] if bull and nfree else []
    ev["pre"] = {"d1": d1, "d2": d2, "chk": chk1, "exp": exp, "drop": drop, "cand": cand, "nfree": nfree}
    ev.update({"check": check, "bull": bull, "tw": tw, "otc": ot, "rows": rows[:K], "sells": sells, "buys": buys, "free": free, "nav": nav})
    return ev


def last_wd(d: str) -> bool:
    """這週最後一個交易日？"""
    return _wk(next_td(d)) != _wk(d)


def vol_est(state: dict) -> tuple[float | None, float]:
    """(策略近 63 日年化波動, 建議股票部位)"""
    v = state.get("vol") or {}
    nav = [x[1] for x in state["nav"]]
    rets = [x[1] for x in v.get("seed", [])] + [nav[i] / (nav[i - 1] if i else 1.0) - 1 for i in range(len(nav))]
    if len(rets) < VOL_N:
        return None, v.get("w", 1.0)
    sd = st.pstdev(rets[-VOL_N:]) * 245 ** 0.5
    return sd, (min(1.0, VOL_TGT / sd) if sd > 0 else 1.0)


def vol_step(state: dict, d: str, ev: dict):
    """波動控制：先用今天的部位算淨值，週末最後一個交易日收盤決定下週部位"""
    v = state.setdefault("vol", {})
    if "seed" not in v:
        sd = _load(SEED, []) or []
        v.update(seed=[x for x in sd if x[0] < state["start"]][-(VOL_N - 1):], w=1.0, nav=[], adj=[])
    nav = state["nav"]
    r = nav[-1][1] / (nav[-2][1] if len(nav) > 1 else 1.0) - 1
    w = v["w"]
    val = (v["nav"][-1][1] if v["nav"] else 1.0) * (1 + w * r)
    sd, nw = vol_est(state)
    ev["vol"] = {"w": w, "sd": sd, "nw": nw, "adj": False}
    if last_wd(d) and sd is not None and abs(nw - w) >= VOL_THR:
        val *= 1 - abs(nw - w) * (FEE + (FEE + TAX)) / 2   # 調整的那部分付半邊成本（和回測一樣）
        v["w"] = nw
        v["adj"].append([d, round(w, 3), round(nw, 3), round(sd, 4)])
        ev["vol"]["adj"] = True
    v["nav"].append([d, round(val, 5)])
    ev["vol"]["nav"] = val


def card(state: dict, ev: dict, q: dict, dry: bool):
    from line_flex import Msg
    d = ev["date"]
    nxt = "下一個交易日開盤"
    pre = ev.get("pre") or {}
    d1, d2 = pre.get("d1"), pre.get("d2")
    nxt = fmt(d1) + " 開盤" if d1 else nxt
    title = ("【測試】" if dry else "") + ("🚀 動能輪動（試行）週檢查" if ev["check"] else "🚀 動能輪動（試行）")
    nav0 = state["nav"][0][1] if state["nav"] else 1
    vo = ev.get("vol") or {}
    m = Msg(title, f"{d[5:].replace('-', '/')} 收盤・淨值（含波動控制）{vo.get('nav', 1) * 100 - 100:+.1f}%・滿倉版 {ev['nav'] / nav0 * 100 - 100:+.1f}%"
                   f"（{state['nav'][0][0][5:].replace('-', '/')} 起）", accent="#7C3AED")
    m.line("✅ 規則：最近 5 天創一年新高、站上 50 日線、20 日均成交 ≥ 1 億的股票，依 20 日漲幅排名，持有前 5 名；"
           f"持有滿 {H} 天或每週二檢查掉出前 {K} 名就賣；加權和櫃買都在季線上才買新股（跌破不強制賣）；收盤決定、{nxt}成交；"
           f"波動控制：股票部位＝40% ÷ 策略近 63 日年化波動（最多 100%），每週最後一個交易日收盤調整", bold=True)
    if vo:
        w_now = (state.get("vol") or {}).get("w", 1.0)
        sdtxt = f"近 63 日年化波動 {vo['sd'] * 100:.0f}%" if vo.get("sd") is not None else "波動資料不足"
        held = len(state["pos"])
        now_txt = f"目前持有 {held} 檔、實際股票部位約 {held * w_now / N * 100:.0f}%" if held else "目前空手（實際股票部位 0%）"
        m.kv("波動控制", f"部位上限 {w_now * 100:.0f}%（{sdtxt}；每檔買進金額＝淨值 × {w_now * 100:.0f}% ÷ {N}）；{now_txt}",
             color="#DC2626" if vo.get("adj") else None)
    tw, ot = ev["tw"], ev["otc"]
    if tw and ot:
        f = lambda x: f"{x[0]:,.0f}（季線 {x[1]:,.0f}，{'上' if x[0] > x[1] else '下'}）"  # noqa: E731
        m.kv("大盤", f"加權 {f(tw)}・櫃買 {f(ot)}" + ("" if not ev.get("otcStale") else f"（櫃買用 {ev['otcStale'][5:]} 的資料）"),
             color="#16A34A" if ev["bull"] else "#DC2626")
        m.kv("狀態", "多頭：可以買新股" if ev["bull"] else "非多頭：不買新股，持股照規則出場")
    todo = [f"賣 {(q.get(x['code']) or [x['code']])[0]}" for x in ev["sells"]]
    if ev["bull"] and ev["free"] > 0:
        todo += [f"買 {(q.get(b['code']) or [b['code']])[0]}" for b in ev["buys"][:ev["free"]]]
    if vo.get("adj"):
        todo.append(f"波動控制：股票部位 {vo['w'] * 100:.0f}% → {vo['nw'] * 100:.0f}%（每檔持股{'減' if vo['nw'] < vo['w'] else '加'}到淨值 × {vo['nw'] * 100:.0f}% ÷ {N}）")
    m.section(f"📋 {nxt}要做")
    if todo:
        m.line("、".join(todo), bold=True)
    else:
        m.line("不用動", color="#64748B")
    if ev["sold"] or ev["filled"] or ev["skipped"]:
        m.section("今天開盤成交")
        for t in ev["sold"]:
            m.stock(t["name"], t["code"], f"賣 {t['ret']:+.1f}%", f"{t['days']} 天", up=t["ret"] > 0, sub=t["why"])
        for t in ev["filled"]:
            m.stock(t["name"], t["code"], "買進", f"開盤 {t['open']:g}")
        for t in ev["skipped"]:
            m.line(f"⏭ {t['name']} {t['code']}：{t['why']}，改買下一檔", color="#64748B")
    m.section(f"持股（{len(state['pos'])}/{N}）")
    rk = {r["code"]: r["rank"] for r in ev["rows"]}
    sell_codes = {s["code"]: s["why"] for s in ev["sells"]}
    if not state["pos"]:
        m.line("空手")
    for c, p in sorted(state["pos"].items(), key=lambda kv: kv[1]["date"]):
        ret = p["val"] / p["cost"] - 1
        held = ev["ti"] - p["ti"]
        sub = f"{p['date'][5:].replace('-', '/')} 買・第 {held} 天・排名 {rk.get(c, f'{K} 名外')}"
        if c in sell_codes:
            sub += f"・{nxt}賣：{sell_codes[c]}"
        m.stock(p["name"], c, f"{ret * 100:+.1f}%", f"{held}/{H} 天", up=ret > 0, sub=sub)
    if ev["buys"] and ev["free"] > 0:
        m.section(f"{nxt}買進（{ev['free']} 檔）")
        for k, b in enumerate(ev["buys"]):
            r = next((x for x in ev["rows"] if x["code"] == b["code"]), None)
            v = q.get(b["code"]) or [""]
            lab = "買" if k < ev["free"] else "備位"
            m.stock(v[0], b["code"], f"20 日 {r['r20'] * 100:+.0f}%" if r else "", lab,
                    sub=(f"收盤 {r['close']:g}・日均 {r['val20'] / 1e8:.1f} 億" + ("・今天創新高" if r["newHighToday"] else "")) if r else "")
        m.line("開盤漲停買不到就換備位；每檔資金＝總淨值 ÷ 5", color="#64748B")
    elif ev["free"] > 0 and not ev["bull"]:
        m.line(f"有 {ev['free']} 個空位，但大盤不是多頭 → 不買", color="#64748B")
    if pre.get("volchk"):
        m.section(f"🔔 預告：{fmt(d1)} 收盤調整波動控制部位")
        m.line(f"・照今天的資料估：股票部位 {pre['volchk'][0] * 100:.0f}% → {pre['volchk'][1] * 100:.0f}%，{fmt(d2)} 開盤調整")
    if pre.get("exp") or pre.get("drop") or pre.get("chk"):
        m.section(f"🔔 預告：{fmt(d2)} 開盤可能要做")
        for c in pre["exp"]:
            m.line(f"・{state['pos'][c]['name']} {c}：{fmt(d1)} 收盤持有滿 {H} 天 → {fmt(d2)} 開盤賣（確定）")
        if pre.get("chk"):
            m.line(f"・{fmt(d1)} 收盤週檢查" + ("：目前掉出前 20 名的持股，明天收盤還在 20 名外就賣" if pre["drop"] else "：目前持股都在前 20 名內"))
            for x in pre["drop"]:
                m.line(f"　{state['pos'][x['code']]['name']} {x['code']}（今天{'第 ' + str(x['rank']) + ' 名' if x['rank'] else '已不符合資格'}）")
        if pre["cand"]:
            m.line(f"・可能補進（依今天排名，明天收盤確認，空位約 {pre['nfree']} 個）：" + "、".join(
                f"{(q.get(x['code']) or [x['code']])[0]}" for x in pre["cand"]))
        elif pre["nfree"] and not ev["bull"]:
            m.line("・大盤不是多頭，空出來的位置先不補", color="#64748B")
    if ev["check"]:
        m.section(f"本週動能前 {K} 名")
        m.line("、".join(f"{r['rank']}.{r['name']}{r['r20'] * 100:+.0f}%" for r in ev["rows"]) or "沒有符合資格的股票")
    tr = state["trades"]
    if tr:
        m.kv("試行累計", f"{len(tr)} 筆・勝率 {sum(t['ret'] > 0 for t in tr) / len(tr) * 100:.0f}%・每筆平均 {st.mean(t['ret'] for t in tr):+.1f}%")
    m.note("加 40% 波動控制回測：年化 +39%、最大回撤 −39%、夏普 1.20（不控制 +44%／−54%／1.19）。"
           "回測 2012～2026：週二檢查年化 +44%、最大回撤 −54%、夏普 1.19；檢查日改週一～週五年化 +29～+44%（中位 +39%）、回撤 −38～−54%；"
           "同一批股票隨機挑約 +16%。平均抱 10 天、9 成是週檢查掉出前 20 換掉；單筆勝率 4 成多，靠少數大賺撐起來；不設停損（回測加固定／移動停損都變差）；"
           "有存活者偏差，實際會比較差。紙上試行、不會下單")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="不推播、不存檔")
    ap.add_argument("--no-push", action="store_true")
    ap.add_argument("--start", help="從這天開始重播（覆蓋狀態，配合 --dry-run 檢查）")
    ap.add_argument("--until", help="重播到這天為止（配合 --start --dry-run）")
    ap.add_argument("--missing", action="store_true", help="印出快取缺的代號（逗號分隔，給 fetch_yahoo_adj.py 補）")
    a = ap.parse_args()
    if a.missing:
        try:
            have = set(json.loads(gzip.decompress(CACHE.read_bytes())))
        except (OSError, ValueError):
            have = set()
        d = dailies()[-1][1]["q"]
        print(",".join(sorted(c for c in d if len(c) == 4 and c.isdigit() and c[0] != "0" and c not in have)))
        return 0
    days = dailies()
    if a.until:
        days = [x for x in days if x[0] <= a.until]
    if not days:
        print("沒有每日行情")
        return 1
    state = _load(STATE, None)
    if a.start or not state:
        start = a.start or days[-1][0]
        state = {"start": start, "cash": 1.0, "pos": {}, "pending": {}, "trades": [], "nav": [], "lastRun": None, "checkWeek": None}
        todo = [x for x in days if x[0] >= start]
    else:
        todo = [x for x in days if x[0] > (state.get("lastRun") or "")]
    if not todo:
        print(f"{days[-1][0]} 已處理過")
        return 0
    px = series(days, KEEP + len(todo))   # 重播較長期間時多留歷史，最早那天也有一年新高可算
    mk = market(days)
    idx = {d: i for i, (d, _) in enumerate(days)}
    ev = None
    for d, j in todo:
        ev = step(state, d, j["q"], idx[d], px, mk)
        ev["ti"] = idx[d]
        vol_step(state, d, ev)
        state["lastRun"] = d
        print(f"{d}：淨值 {ev['nav']:.4f}，持股 {len(state['pos'])}，賣 {[s['code'] for s in ev['sells']]}，買 {[b['code'] for b in ev['buys'][:ev['free']]]}"
              f"{'（週檢查）' if ev['check'] else ''}{'' if ev['bull'] else '（非多頭）'}")
    first = len(state["nav"]) == len(todo)
    pre = ev.get("pre") or {}
    if pre.get("d1") and last_wd(pre["d1"]) and not last_wd(ev["date"]):   # 明天是週末前最後一天 → 預告部位
        sd, nw = vol_est(state)
        w = (state.get("vol") or {}).get("w", 1.0)
        if sd is not None and abs(nw - w) >= VOL_THR:
            pre["volchk"] = (w, nw)
    act = (ev["check"] or ev["sold"] or ev["filled"] or ev["sells"] or (ev["buys"] and ev["free"] > 0) or first
           or (ev.get("vol") or {}).get("adj") or pre.get("volchk")
           or pre.get("exp") or pre.get("drop") or (pre.get("chk") and (state["pos"] or ev["bull"])))
    if act:
        m = card(state, ev, days[-1][1]["q"], a.dry_run)
        print(m.text())
        if not (a.dry_run or a.no_push):
            import notify
            notify.send_telegram(m)
    if not a.dry_run:
        state["trades"] = state["trades"][-500:]
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    sys.exit(rc)
