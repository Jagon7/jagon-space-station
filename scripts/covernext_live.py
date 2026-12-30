#!/usr/bin/env python3
"""
上線（只推播、記錄，不下單）：融券最後回補日隔天放空（dt_covernext，報告 docs/research/dt_covernext.md，規格 docs/research/dt_covernext_live.md）
2026-12-27 使用者：先說「可以上測試觀察，網頁及推播」，同日把它列入上線的當沖策略。
規則：今天是停券預告的「最後回補日」、有個股期、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元 → 下一個交易日開盤空、收盤補；
      成交大的優先，最多 10 檔；開盤漲停或跌停不空；停損＝股票碰到昨收 +7.5%。減資的停券不算（同回測）。
要回答的問題：回測用股票價格，實際只能用個股期。所以每筆同時記「股票價」和「個股期買賣價」（盤中 covernext_intraday.py 記），滿 30 筆比較。
流程（dt-evening.yml）：
  fetch  證交所 OpenAPI BFI84U、櫃買 margin/term 停券預告 → data/strategy/cover_term.json（累積；抓不到就沿用舊的並在推播寫明）
  fill   收盤後結算今天 → covernext_live.json 的 trades、summary；--push 推當天損益（有交易才推）
  build  依今天收盤算明天名單 → covernext_live.json 的 cand、excluded、upcoming、lists
  alert  前一晚推名單，0 檔也推並寫原因；每個交易日一次
用法：python scripts/covernext_live.py fetch|fill|build|alert [--push] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean

from bt import costs
from build_strategy import DT_STOP, next_trading_day, tick

# 不從 blackk2_live 拿共用函式：盤中環境只裝 shioaji、requests，2026-12-30 就是因為那支後來多用了 numpy，盤中程式整天沒啟動
DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
TPE = timezone(timedelta(hours=8))

OUT = DATA / "strategy" / "covernext_live.json"
TERM = DATA / "strategy" / "cover_term.json"
FILLS = DATA / "strategy" / "covernext_fills.json"
STATE = DATA / "notify" / "covernext-sent.json"
NAME, COLOR = "融券最後回補日隔天放空", "#0369A1"
START = "2026-12-28"
TOP, MIN_VAL, MIN_PX = 10, 5e7, 10.0
COST = costs.cost("stock_daytrade")     # 股票口徑，和回測相同（來回 0.23%）
COST_FUT = 0.001                        # 個股期來回約略值（研究報告優化點 9 用 0.10%）
REVIEW_N, GAP_MAX = 30, -0.36           # 滿 30 筆比較；期貨平均比股票少賺超過 0.36% 就不能做（報告第 7 節）
STOCK = re.compile(r"[1-9]\d{3}$")
BT = "回測 2015 年起 3,505 筆（用股票價格）：夏普 1.84、每筆 +0.36%（扣成本）、勝率 56%、最大回撤 −11.8%；進出各多付 0.1% 滑價夏普剩 0.85，各多付 0.2% 就虧"
COND = ("✅ 進場條件：今天是融券最後回補日、有個股期、近 20 日平均成交 ≥ 5000 萬、收盤 ≥ 10 元；成交大的優先，最多 10 檔。"
        "明天開盤漲停或跌停的不空；停損是股票碰到昨收 +7.5%；沒停損就收盤回補")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _w(p: Path, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")


def _q(d: str) -> dict:
    return (_load(DATA / "daily" / f"{d}.json", {}) or {}).get("q") or {}


def _holidays() -> set:
    return set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))


def _tick_floor(p: float) -> float:
    t = tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def limit_up(ref: float) -> float:
    return _tick_floor(ref * 1.1)


def limit_down(ref: float) -> float:
    dn = ref * 0.9
    t = tick(dn)
    return round(math.ceil(dn / t - 1e-6) * t, 2)


def roc(s) -> str | None:
    """1151229 或 115/12/29 → 2026-12-29"""
    m = re.match(r"(\d{3})\D?(\d{2})\D?(\d{2})$", str(s).strip())
    return f"{int(m[1]) + 1911}-{m[2]}-{m[3]}" if m else None


def md(d: str) -> str:
    return f"{int(d[5:7])}/{int(d[8:10])}"


# ------------------------------------------------------------------ 停券預告
def fetch_tw():
    import requests
    j = requests.get("https://openapi.twse.com.tw/v1/exchangeReport/BFI84U", timeout=60).json()
    if not isinstance(j, list) or not j:
        return None
    return [[r["Code"].strip(), r["Name"].strip(), roc(r["StartDate"]), roc(r["EndDate"]) or "", r["Reason"].strip()] for r in j]


def fetch_tp(today):
    import fetch_strategy as FS
    j = FS.get_json("https://www.tpex.org.tw/www/zh-tw/margin/term",
                    {"startDate": f"{today - timedelta(days=7):%Y/%m/%d}", "endDate": f"{today + timedelta(days=60):%Y/%m/%d}", "response": "json"})
    ts = [t for t in (j or {}).get("tables") or [] if "data" in t]
    if not ts:
        return None
    return [[str(r[0]).strip(), str(r[1]).strip(), roc(r[2]), roc(r[3]) or "", str(r[4]).strip()] for r in ts[0]["data"] or []]


def merge(old: list, new: list, today: str) -> list:
    """今天以後的以新抓到的為準（公司可能改期或取消），以前的留著"""
    keep = {(r[0], r[2]): r for r in old if r[2] < today}
    keep.update({(r[0], r[2]): r for r in new if r[2] and STOCK.match(r[0])})
    return sorted(keep.values(), key=lambda r: (r[2], r[0]))


def fetch(dry: bool) -> int:
    now = datetime.now(TPE)
    doc = _load(TERM, None) or {"note": "停券預告 [代號, 名稱, 最後回補日, 停券迄日, 原因]；tw＝證交所 BFI84U、tp＝櫃買 margin/term"}
    for mk, name, f in (("tw", "證交所", fetch_tw), ("tp", "櫃買", lambda: fetch_tp(now.date()))):
        try:
            rows = f()
        except Exception as e:  # noqa: BLE001
            print(f"{name}停券預告抓取失敗：{type(e).__name__}")
            rows = None
        cur = doc.setdefault(mk, {"fetchedAt": None, "rows": []})
        if rows is None:
            print(f"{name}停券預告：沒抓到，沿用 {cur['fetchedAt']} 的")
            continue
        doc[mk] = {"fetchedAt": now.isoformat(timespec="minutes"), "rows": merge(cur["rows"], rows, now.date().isoformat())}
        print(f"{name}停券預告：抓到 {len(rows)} 列，累計普通股 {len(doc[mk]['rows'])} 筆")
    if not dry:
        _w(TERM, doc)
    return 0


# ------------------------------------------------------------------ 名單
def _stale(term: dict, now: datetime) -> list[str]:
    """超過 24 小時沒更新的市場"""
    out = []
    for mk, name in (("tw", "上市"), ("tp", "上櫃")):
        at = (term.get(mk) or {}).get("fetchedAt")
        if not at or now - datetime.fromisoformat(at) > timedelta(hours=24):
            out.append(f"{name}停券預告今天沒更新（最後一次 {at[5:16].replace('T', ' ') if at else '從來沒抓到'}）")
    return out


def pick(T: str, term: dict, days: list[str], sf: set, load=_q) -> tuple[list, list]:
    """T＝最後回補日（今天，已收盤）→ (明天名單, 不做的和原因)"""
    rows = {r[0]: (r, mk) for mk in ("tw", "tp") for r in (term.get(mk) or {}).get("rows") or [] if r[2] == T}
    if not rows:
        return [], []
    qs = [load(d) for d in days[-20:]]
    m5 = ((_load(DATA / "daily" / f"{days[-6]}.json", {}) or {}).get("m") or {}) if len(days) >= 6 else {}
    cand, out = [], []
    for code, (r, mk) in rows.items():
        q = qs[-1].get(code)
        base = {"code": code, "name": r[1], "why": r[4], "until": r[3], "market": "上市" if mk == "tw" else "上櫃"}
        if "減資" in r[4]:
            out.append({**base, "skip": "減資的停券不算"})
        elif code not in sf:
            out.append({**base, "skip": "沒有個股期"})
        elif not q or not q[5]:
            out.append({**base, "skip": "今天沒有收盤價"})
        else:
            close = float(q[5])
            val = sum(float((x.get(code) or [0] * 9)[8] or 0) for x in qs) / len(qs)
            if val < MIN_VAL:
                out.append({**base, "skip": f"20 日均成交 {val / 1e8:.2f} 億，不到 5000 萬"})
            elif close < MIN_PX:
                out.append({**base, "skip": f"收盤 {close:g} 元，不到 10 元"})
            else:
                m = m5.get(code)
                cand.append({**base, "close": close, "valYi": round(val / 1e8, 2), "stop": _tick_floor(close * (1 + DT_STOP / 100)),
                             "lu": limit_up(close), "ld": limit_down(close),
                             "shortRatio": round(m[2] / m[0] * 100, 1) if m and m[0] else None})
    cand.sort(key=lambda x: -x["valYi"])
    for x in cand[TOP:]:
        out.append({**{k: x[k] for k in ("code", "name", "why", "until", "market")}, "skip": f"成交排在第 {TOP} 名之後"})
    cand = cand[:TOP]
    for i, x in enumerate(cand, 1):
        x["rank"] = i
    return cand, out


def build(dry: bool) -> int:
    days = sorted(f.stem for f in (DATA / "daily").glob("20*.json"))
    T, hol, term = days[-1], _holidays(), _load(TERM, {}) or {}
    sf = set((_load(DATA / "strategy" / "stockfutures.json", {}) or {}).get("codes") or [])
    nxt = next_trading_day(T, hol)
    cand, out = pick(T, term, days, sf)
    nos = set((((_load(DATA / "strategy" / "daytrade.json", {}) or {}).get("days") or {}).get(T) or {}).get("x") or [])
    for x in cand:
        x["noDaytrade"] = x["code"] in nos      # 現股隔天暫停先賣後買（所以只能用個股期）
    up = sorted(({"code": r[0], "name": r[1], "last": r[2], "short": next_trading_day(r[2], hol), "why": r[4]}
                 for mk in ("tw", "tp") for r in (term.get(mk) or {}).get("rows") or []
                 if r[2] > T and r[0] in sf and "減資" not in r[4]), key=lambda x: (x["last"], x["code"]))
    now = datetime.now(TPE)
    doc = _load(OUT, None) or {"trades": []}
    lists = {**doc.get("lists", {}), nxt: cand}
    doc.update({"asof": T, "next": nxt, "updatedAt": now.isoformat(timespec="minutes"), "start": START, "cand": cand, "excluded": out,
                "upcoming": up, "stale": _stale(term, now), "lists": {k: lists[k] for k in sorted(lists)[-10:]}, "cond": COND, "backtest": BT})
    doc.setdefault("summary", summary(doc["trades"]))
    print(f"{NAME}：{T} 是最後回補日 → {nxt} 名單 {len(cand)} 檔：" + "、".join(f"{x['name']}{x['code']}" for x in cand) +
          f"｜不做 {len(out)} 檔：" + "、".join(f"{x['name']}（{x['skip']}）" for x in out) + f"｜之後預告 {len(up)} 檔")
    if not dry:
        _w(OUT, doc)
    return 0


def _msg(title, sub):
    from line_flex import Msg
    site = os.environ.get("SITE_URL", "").rstrip("/")
    return Msg(title, sub, accent=COLOR, url=f"{site}/covernext/" if site else None, button="看紀錄")


def alert(dry: bool) -> int:
    doc = _load(OUT, {}) or {}
    nxt = doc.get("next")
    if not nxt or nxt < START or nxt != (datetime.now(TPE).date() + timedelta(days=1)).isoformat():
        print(f"名單是 {nxt} 的，明天不是那一天，不發")
        if not (dry and nxt):
            return 0
    st = _load(STATE, {}) or {}
    st.setdefault("sent", [])
    if nxt in st["sent"] and not dry:
        print("今天的名單已發過")
        return 0
    c = doc["cand"]
    m = _msg(f"📉 明天當沖空：{NAME} {len(c)} 檔", f"{md(nxt)} 當沖空・依 {md(doc['asof'])} 收盤・只推播、不下單")
    m.line("程式只推播和記錄，不會下單。明早 09:00 開盤後推定案，碰停損即時推，收盤後推損益", color="#64748B", bold=True)
    for s in doc.get("stale") or []:
        m.line(f"⚠️ {s}，名單可能不完整", color="#DC2626", bold=True)
    if c:
        m.line(COND, bold=True)
        m.section("做空（個股期）", f"{len(c)} 檔")
        for x in c:
            m.plan(x["name"], x["code"], "空（個股期）", "09:00 開盤", "限價掛個股期當下買價", "13:30 收盤後", "限價掛個股期當下賣價",
                   f"股票碰到 {x['stop']:g}（昨收 {x['close']:g} +7.5%）",
                   why=f"{x['why']}・20 日均成交 {x['valYi']:g} 億" + (f"・5 天前券資比 {x['shortRatio']:g}%" if x.get("shortRatio") is not None else ""), color=COLOR)
        m.note("個股期今晚沒有明早的價格，實際限價以明早 09:00 推播為準")
    elif doc.get("excluded"):
        m.line(f"0 檔：今天有 {len(doc['excluded'])} 檔是最後回補日，但都不符合條件", color="#64748B")
    else:
        m.line("0 檔：今天沒有股票是融券最後回補日", color="#64748B")
    if doc.get("excluded"):
        m.section("不做", f"{len(doc['excluded'])} 檔")
        for x in doc["excluded"][:10]:
            m.stock(x["name"], x["code"], x["why"], x["skip"], color="#64748B")
    if doc.get("upcoming"):
        m.section("接下來的預告（有個股期）", f"{len(doc['upcoming'])} 檔")
        for x in doc["upcoming"][:8]:
            m.stock(x["name"], x["code"], x["why"], f"{md(x['short'])} 放空", color="#64748B")
    m.note(BT)
    m.note("還不知道：用個股期能不能賺到一樣多，正在逐筆記錄期貨買賣價，滿 30 筆比較")
    print(m.text())
    if dry:
        return 0
    import notify
    if notify.send_telegram(m):
        st["sent"] = sorted(set(st["sent"]) | {nxt})[-60:]
        _w(STATE, st)
    return 0


# ------------------------------------------------------------------ 結算
def gross(entry, exit_):
    """空單毛報酬 %"""
    return round(-(exit_ / entry - 1) * 100, 3)


def settle(x: dict, f: dict, q: list | None, date: str) -> dict:
    """x＝名單那一檔；f＝盤中紀錄（可能是空的）；q＝當天官方日線"""
    t = {"date": date, **{k: x.get(k) for k in ("code", "name", "why", "market", "rank", "close", "stop", "valYi", "shortRatio", "noDaytrade")},
         "open": None, "exit": None, "exitWhy": None, "ret": None, "fut": f.get("contract"), "futIn": None, "futOut": None, "futGross": None, "futRet": None,
         "gapPct": None, "futVol": f.get("futVol"), "stopAt": f.get("stopAt"), "futWhy": f.get("futWhy") or "", "note": ""}
    if not q or not q[2] or not q[5]:
        return {**t, "note": "當天沒有成交，沒做"}
    o, h, c = float(q[2]), float(q[3]), float(q[5])
    t["open"], t["gap"] = o, round((o / x["close"] - 1) * 100, 2)
    if o >= x["lu"] - 1e-6 or o <= x["ld"] + 1e-6:
        return {**t, "note": "開盤漲停或跌停，沒做"}
    if o >= x["stop"] - 1e-6:   # 回測這種情況也做、不停損直接看收盤；實務上一進場就在停損價之上 → 不做，另外標明
        return {**t, "note": "開盤已超過停損價，沒做"}
    hit = h >= x["stop"] - 1e-6
    if hit:
        t.update(exit=x["stop"], exitWhy="停損")
    elif c >= x["lu"] - 1e-6:
        return {**t, "exitWhy": "鎖漲停", "pending": True, "note": "收盤鎖漲停補不回，等隔天開盤價"}
    else:
        t.update(exit=c, exitWhy="收盤")
    t["ret"] = round(gross(o, t["exit"]) - COST * 100, 2)
    a, b = f.get("futIn"), f.get("futStop") if hit else f.get("futOut")
    t["futIn"], t["futOut"] = a, b
    if a and b:
        t["futGross"] = gross(a, b)
        t["futRet"] = round(t["futGross"] - COST_FUT * 100, 2)
        t["gapPct"] = round(t["futGross"] - gross(o, t["exit"]), 2)
        t["basisIn"], t["basisOut"] = round((a / o - 1) * 100, 2), round((b / t["exit"] - 1) * 100, 2)
        if f.get("backfill"):
            t["note"] = "個股期價格是收盤後用逐筆成交補的"
    elif not t["futWhy"]:
        t["futWhy"] = "沒有記到期貨買賣價"
    return t


def _stat(ts):
    r = [t["ret"] for t in ts if t.get("ret") is not None]
    p = [t for t in ts if t.get("gapPct") is not None]
    return {"n": len(r), "avg": round(mean(r), 2) if r else None, "win": round(sum(v > 0 for v in r) / len(r) * 100) if r else None,
            "nFut": len(p), "futAvg": round(mean(t["futRet"] for t in p), 2) if p else None,
            "futWin": round(sum(t["futRet"] > 0 for t in p) / len(p) * 100) if p else None,
            "stockAvgPaired": round(mean(t["ret"] for t in p), 2) if p else None,
            "gapAvg": round(mean(t["gapPct"] for t in p), 2) if p else None,
            "basisIn": round(mean(t["basisIn"] for t in p), 2) if p else None, "basisOut": round(mean(t["basisOut"] for t in p), 2) if p else None}


def summary(trades: list) -> dict:
    s = _stat(trades)
    done = s["nFut"] >= REVIEW_N
    s.update({"since": START, "reviewN": REVIEW_N, "gapMax": GAP_MAX, "stops": sum(t.get("exitWhy") == "停損" for t in trades),
              "big": _stat([t for t in trades if (t.get("valYi") or 0) >= 10]), "highShort": _stat([t for t in trades if (t.get("shortRatio") or 0) >= 5]),
              "review": (f"已滿 {REVIEW_N} 筆：用個股期平均每筆比用股票價{'少' if s['gapAvg'] < 0 else '多'}賺 {abs(s['gapAvg']):.2f}%，"
                         + ("超過 0.36%，照事前寫的標準不能做" if s["gapAvg"] < GAP_MAX else "沒有超過 0.36%，可以進一步評估")) if done
              else f"有記到個股期買賣價的 {s['nFut']} 筆，滿 {REVIEW_N} 筆才比較"})
    return s


def fill(push: bool, dry: bool) -> int:
    doc = _load(OUT, None)
    if not doc:
        print("還沒有名單檔")
        return 0
    trades, fl, hol, new = doc["trades"], _load(FILLS, {}) or {}, _holidays(), []
    for t in trades:
        if t.get("pending"):
            nd = next_trading_day(t["date"], hol)
            q = _q(nd).get(t["code"])
            if q and q[2]:
                t.update(exit=float(q[2]), exitWhy="鎖漲停，隔天開盤補", ret=round(gross(t["open"], float(q[2])) - COST * 100, 2), note=f"{md(nd)} 開盤補",
                         futWhy="鎖漲停，沒有記隔天的期貨價")
                t.pop("pending")
    have = {(t["date"], t["code"]) for t in trades}
    for d, rows in sorted((doc.get("lists") or {}).items()):
        q = _q(d) if d >= START else {}
        if not q:
            continue
        rec = (fl.get("rows") or {}) if fl.get("date") == d else {}
        for x in rows:
            if (d, x["code"]) not in have:
                new.append(settle(x, rec.get(x["code"]) or {"futWhy": "盤中程式沒有紀錄"}, q.get(x["code"]), d))
    trades.extend(new)
    trades.sort(key=lambda t: (t["date"], t.get("rank") or 99))
    s = doc["summary"] = summary(trades)
    doc["updatedAt"] = datetime.now(TPE).isoformat(timespec="minutes")
    print(f"{NAME} 紙上紀錄：新增 {len(new)} 筆、累計 {s['n']} 筆；{s['review']}")
    if dry:
        return 0
    _w(OUT, doc)
    if push and new:
        push_pnl(new, s)
    return 0


def pnl_msg(new: list, s: dict):
    d = new[-1]["date"]
    ok = [t for t in new if t["ret"] is not None]
    m = _msg(f"📉 當沖空紙上損益：{NAME}（{md(d)}）", f"做 {len(ok)} 筆" + (f"・用股票價平均 {mean(t['ret'] for t in ok):+.2f}%" if ok else ""))
    for t in new:
        if t["ret"] is None:
            m.stock(t["name"], t["code"], "—", "等隔天" if t.get("pending") else "沒做", sub=t["note"], color="#64748B")
            continue
        fut = f"個股期 {t['futIn']:g} → {t['futOut']:g}，{t['futRet']:+.2f}%" if t["futRet"] is not None else f"個股期：不知道（{t['futWhy']}）"
        m.stock(t["name"], t["code"], f"股票 {t['open']:g} → {t['exit']:g}", f"{t['ret']:+.2f}%", up=t["ret"] > 0, sub=f"{t['exitWhy']}・{fut}")
    if s["n"]:
        m.line(f"累計 {s['n']} 筆：用股票價每筆 {s['avg']:+.2f}%、勝率 {s['win']}%" +
               (f"；用個股期 {s['nFut']} 筆、每筆 {s['futAvg']:+.2f}%，比股票價 {s['gapAvg']:+.2f}%" if s["nFut"] else ""), bold=True)
    m.line(s["review"], color="#64748B")
    m.note("股票價扣 0.23% 成本（和回測相同），個股期扣約 0.10%")
    return m


def push_pnl(new, s):
    import notify
    m = pnl_msg(new, s)
    print(m.text())
    notify.send_telegram(m)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "fill", "build", "alert"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args()
    return fill(a.push, a.dry_run) if a.cmd == "fill" else {"fetch": fetch, "build": build, "alert": alert}[a.cmd](a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
