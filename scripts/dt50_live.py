#!/usr/bin/env python3
"""
當沖三策略上線推播（只推播、不下單）：隔夜強日內弱（H1）、人氣王收紅（HOT）、當沖比暴增（V1X）
2026-12-27 使用者決定上線（網頁＋推播）；規則照研究 docs/research/dt50_live.md，選股直接用 scripts/research_dt50_live.py 的 load()／signals()（同一套算法），不改規則。
紙上紀錄照舊由 dt50-paper.yml（23:10，research_dt50_live.py run）用 1 分 K 重播記在 data/strategy/dt50_paper.json；這支只負責推播與給盤中用的名單。
流程：
  晚上（dt-evening，19:00～22:20）：build → data/strategy/dt50_today.json（隔天 flow_live 用的名單；每次重算，暫停先賣後買公布後會剔除）
                                    alert → 當沖量公布（dtReady）後一則，或最後一次（≥ 22:15）也發：三個策略各一段（前 10～20 檔、停損、✅ 進場條件），0 檔寫原因
  隔天 09:01（flow_live → dt_open_live.DT50；H1 2026-12-28 起改 entry_new_live：09:00:45 推、看進場分數、09:01 放空，舊版只記錄）：H1、HOT 照名次往下扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的取前 10 檔推定案；
                                    09:05 記進場價（最晚 09:07，之前碰停損不做）；碰昨收 +7.5% 即時推停損
  隔天 09:01～09:45（flow_live → dt50_intraday.V1XWatch）：V1X 同樣扣完取前 10 檔當候選，09:45 前出現力竭（5 分 K 收破前一根低點）即時推放空
  收盤後（dt50-paper.yml 23:10 之後）：pnl --push → 推當天三個策略的逐筆紙上損益（照研究紀錄）
用法：python scripts/dt50_live.py build [--dry-run]｜alert [--dry-run]｜pnl [--push] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import DT_STOP, next_trading_day, tick  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
TODAY = DATA / "strategy" / "dt50_today.json"
PAPER = DATA / "strategy" / "dt50_paper.json"
STATE = DATA / "notify" / "dt50-sent.json"
KEYS = ("H1", "HOT", "V1X")
# 顯示名稱（使用者 2026-12-27：週轉率、等力竭寫在條件裡，不放名字）；改名只改這裡
NAMES = {"H1": "隔夜強日內弱", "HOT": "人氣王收紅", "V1X": "當沖比暴增"}
try:   # 名稱和網站對齊（scripts/site_names.py，改名只改那裡）
    from site_names import LIVE as _SN
    NAMES = {k: _SN[f"dt50_{k}"][0] for k in NAMES}
except Exception:  # noqa: BLE001
    pass
COLOR = {"H1": "#7C3AED", "HOT": "#DB2777", "V1X": "#0891B2"}
TOP, SHOW = 10, 20
GAP = (0.0, 5.0)        # 開盤位階（開盤 ÷ 參考價 − 1）0～+5%（含）
START = "2026-12-28"
H1_BT = ("新版回測（09:01 放空＋進場分數，扣成本＋滑價共 0.33%）：2024 起夏普 2.01（舊版 09:05 是 0.98）、照真實滑價 1.32（舊版 0.47）；"
         "滑價超過 0.3% 就沒賺頭；2024 起的資料策略本身看過，要看之後的實際紀錄")
COND = {"H1": "✅ 進場條件：成交 > 5000 萬、收盤 ≥ 10 元的股票裡，近 60 日「平均隔夜報酬 − 平均日內報酬」Z > 1、今天收紅K 沒收漲停；"
              "明早照 Z 往下扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的，取前 10 檔，再拿掉進場分數最差的三成（不遞補；前一天大盤越弱、個股明早開得越高，分數越高）；09:01 放空（最晚 09:03），之前碰停損不做；停損昨收 +7.5%；沒停損收盤回補",
        "HOT": "✅ 進場條件：今天成交值全市場前 10 名、漲 ≥ 3%、收紅K 沒收漲停、週轉率（成交股數 ÷ 發行股數）≥ 10%；"
               "明早扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的，09:05 放空（最晚 09:07），09:05 前已碰停損不做；停損昨收 +7.5%；沒停損收盤回補",
        "V1X": "✅ 進場條件：今天當沖比比自己前 20 日平均高 ≥ 15 個百分點、收紅K 沒收漲停；明早扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的取前 10 檔當候選；"
               "要等力竭才空：09:45 前盤中最高比開盤高 ≥ 2%（昨收的 2%）、最高漲幅 +3%～+9%，且 5 分 K 收盤跌破前一根最低 → 下一分鐘放空（盤中即時推）；"
               "沒出現就不做；停損昨收 +7.5%；沒停損收盤回補"}
BT = {"H1": H1_BT,
      "HOT": "回測 2020-06 起：夏普 1.58（2024 起 1.18）、每筆 +0.65%、勝率 60%、最大回撤 −5%；週轉率條件是看過 2020 年後資料才加的，2026 年平均一天約 0.2 檔，很多天 0 檔",
      "V1X": "回測 2020-06 起：夏普 1.41（2024 起 2.00）、每筆 +0.41%、勝率 58%、最大回撤 −12%；2022、2023 每筆是虧的；等力竭是看過 2020 年後資料才加的"}


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _w(p: Path, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")


def _holidays() -> set:
    return set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))


def _tick_floor(p: float) -> float:
    t = tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def _limit(ref: float) -> tuple[float, float]:
    dn = ref * 0.9
    t = tick(dn)
    return _tick_floor(ref * 1.1), round(math.ceil(dn / t - 1e-6) * t, 2)


def build(dry: bool) -> int:
    import numpy as np
    import research_dt50_live as R
    M = R.load()
    t = len(M["days"]) - 1
    T = M["days"][t]
    nxt = next_trading_day(T, _holidays())
    disp = {x["code"] for x in ((_load(DATA / "disposition.json", {}) or {}).get("data") or [])
            if (x.get("endDate") or "") >= nxt and (x.get("startDate") or nxt) <= nxt}
    dtd = ((_load(DATA / "strategy" / "daytrade.json", {}) or {}).get("days") or {}).get(T) or {}
    nos, dt_ok = set(dtd.get("x") or []), ("tw" in dtd and "tp" in dtd)
    exd = {r[1] for r in ((_load(DATA / "fund" / "events.json", {}) or {}).get("exdiv") or []) if r and r[0] == nxt}
    sig = R.signals(M, t, {})
    doc = {"date": nxt, "asof": T, "dtReady": dt_ok, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"),
           "names": NAMES, "cond": COND, "backtest": BT, "top": TOP, "gap": list(GAP), "twr": M["twr"][t],
           "note": "只推播、不下單。H1／HOT：開盤後照名次扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 取前 10 檔；H1 再拿掉進場分數最差的三成、09:01 放空，HOT 09:05 放空；"
                   "V1X：同樣扣完取前 10 檔候選，09:45 前力竭才空。block＝前一晚已知不能做的原因（dtReady=false 時暫停先賣後買還沒公布）"}
    for k in KEYS:
        v = sig.get(k)
        if v is None:
            doc[k] = None
            doc[k + "Why"] = {"V1X": "今天的當沖量還沒公布，算不出當沖比", "HOT": "沒有發行股數資料"}.get(k, "資料不夠")
            print(f"{NAMES[k]}：{doc[k + 'Why']}")
            continue
        out = []
        for i, (j, s) in enumerate(v, 1):
            c = M["codes"][j]
            close = float(M["C"][t, j])
            lu, ld = _limit(close)
            b = ("處置中" if c in disp else "暫停先賣後買" if c in nos else "除權息日" if c in exd else
                 "不能融資融券" if not np.isfinite(M["MB"][max(0, t - 9):t + 1, j]).any() else "")
            r = {"code": c, "name": M["names"].get(c, ""), "rank": i, "z": round(s, 3), "close": round(close, 2),
                 "stop": _tick_floor(close * (1 + DT_STOP / 100)), "lu": lu, "ld": ld, "block": b,
                 "valYi": round(float(M["VAL"][t, j]) / 1e8, 2), "gapMin": GAP[0], "gapMax": GAP[1]}
            if k == "HOT":
                r["turn"] = round(float(M["turn"][t, j]) * 100, 1)
                r["chg"] = round(float(M["r1"][t, j]) * 100, 2)
            if k == "V1X":
                r["dtrJump"] = round(s * 100, 1)
            out.append(r)
        doc[k] = out
        print(f"{NAMES[k]}：{T} 收盤 → {nxt}，{len(out)} 檔：" + "、".join(f"{r['name']}{r['code']}{'（' + r['block'] + '）' if r['block'] else ''}" for r in out[:12]))
    if not dry:
        _w(TODAY, doc)
    return 0


def _send(m):
    import notify
    return notify.send_telegram(m)


def _excluded(day: str) -> set:
    try:
        import entry_score
        return entry_score.excluded("H1", day)
    except Exception as e:  # noqa: BLE001
        print(f"進場分數讀不到，不排除：{e}")
        return set()


def alert(dry: bool) -> int:
    """前一晚一則：當沖量公布（V1X 才算得出、暫停先賣後買也到了）後發；最後一次（≥ 22:15）沒等到也發並寫明。明天是交易日才發"""
    doc = _load(TODAY, {}) or {}
    nxt = doc.get("date")
    now = datetime.now(TPE)
    if not nxt or nxt != (now.date() + timedelta(days=1)).isoformat():
        print(f"名單是 {nxt} 的，明天不是那一天，不發")
        return 0
    if nxt < START:
        print(f"{START} 起")
        return 0
    if not doc.get("dtReady") and (now.hour, now.minute) < (22, 15) and not dry:
        print("當沖量還沒公布，晚一點再發")
        return 0
    st = _load(STATE, {}) or {}
    st.setdefault("sent", [])
    if nxt in st["sent"] and not dry:
        print("今天的名單已發過")
        return 0
    from line_flex import Msg
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    m = Msg(f"📉 明天當沖空：{'、'.join(NAMES[k] for k in KEYS)}", f"{md(nxt)}・依 {md(doc['asof'])} 收盤・只推播、不下單", accent="#7C3AED")
    m.line("明早 09:00:45 推隔夜強日內弱定案（09:01 放空）、09:01 推人氣王收紅定案（09:05 放空）；當沖比暴增要等盤中力竭，出現才即時推；碰停損即時推；收盤後推紙上損益", color="#64748B", bold=True)
    if not doc.get("dtReady"):
        m.line("⏰ 今晚當沖量到 22:15 還沒公布：暫停先賣後買還沒剔除（明早定案時會扣掉）；當沖比暴增明天沒有名單", color="#D97706")
    w = doc.get("twr")
    if w is not None:
        m.line(f"今天加權 {w:+.2f}%" + ("（收跌：回測「前一天加權收跌」的日子隔夜強日內弱較好）" if w < 0 else ""), color="#64748B")
    for k in KEYS:
        rows = doc.get(k)
        if rows is None:
            m.section(NAMES[k], "0 檔")
            m.line(f"0 檔：{doc.get(k + 'Why') or '資料不夠'}", color="#64748B")
            continue
        no = _excluded(nxt) if k == "H1" else set()
        first = [r for r in rows if not r.get("block")]   # 先照名次分前 10 檔和候補，再拿掉分數不到門檻的（明早也是這樣，不遞補）
        top, more = ([r for r in L if r["code"] not in no] for L in (first[:TOP], first[TOP:]))
        rows, nlow = [r for r in rows if r["code"] not in no], sum(r["code"] in no for r in rows)
        ok = [r for r in rows if not r.get("block")]
        m.section(NAMES[k] + ("（候選，要等力竭）" if k == "V1X" else "（候選，09:00:45 定案）" if k == "H1" else ""),
                  f"{len(rows)} 檔" + (f"・不能做 {len(rows) - len(ok)}" if len(ok) < len(rows) else ""))
        m.line(COND[k], bold=True)
        if k == "H1":
            m.line((f"已排除 {nlow} 檔：明天不管怎麼開，進場分數都不到門檻。" if nlow else "") +
                   "進場分數要用 09:00 的開盤價才算得完，明早不到門檻的會直接拿掉", color="#64748B")
        if not rows and nlow:
            m.line("0 檔：候選的進場分數都不到門檻", color="#64748B")
        elif not rows:
            m.line({"H1": "0 檔：今天沒有收紅、Z > 1 的股票", "HOT": "0 檔：成交值前 10 名裡沒有漲 ≥ 3%、收紅、週轉率 ≥ 10% 的（這個策略很多天是 0 檔，正常）",
                    "V1X": "0 檔：今天沒有當沖比比前 20 日平均高 ≥ 15 個百分點、收紅的股票"}[k], color="#64748B")
        for r in top:
            why = [f"Z {r['z']:+.2f}" if k == "H1" else f"成交 {r['valYi']:g} 億・漲 {r.get('chg', 0):+.1f}%・週轉 {r.get('turn', 0):g}%" if k == "HOT"
                   else f"當沖比 +{r.get('dtrJump', 0):g} 個百分點", f"第 {r['rank']} 名"]
            m.plan(r["name"], r["code"], "空（當沖）", "09:01（最晚 09:03，看進場分數）" if k == "H1" else "09:05（最晚 09:07）" if k == "HOT" else "等力竭（09:45 前）",
                   "限價掛當下成交價（開盤要在 0～+5%）" if k != "V1X" else "推播後下一分鐘賣出（開盤要在 0～+5%）",
                   "收盤", "收盤回補", f"{r['stop']:g}（昨收 {r['close']:g} +7.5%）", why="・".join(why), color=COLOR[k])
        if more:
            m.line("候補（前 10 檔有人開盤不符時，照順序往下取）：" + "、".join(f"{r['name']}{r['code']}" for r in more[:SHOW - TOP]) + ("…" if len(more) > SHOW - TOP else ""), color="#64748B")
        bad = [r for r in rows if r.get("block")]
        if bad:
            m.line("不能做：" + "、".join(f"{r['name']}（{r['block']}）" for r in bad[:10]) + ("…" if len(bad) > 10 else ""), color="#64748B")
        m.note(BT[k])
    m.note("每檔本金 1/10；明早照名次取前 10 檔、不遞補。有沒有券、實際成交價：不下單量不到，不知道")
    print(m.text())
    if dry:
        return 0
    if _send(m):
        st["sent"] = sorted(set(st["sent"]) | {nxt})[-60:]
        _w(STATE, st)
    return 0


def _new_vs_old(m, d: str):
    """換新進場規則的三個策略：新版逐筆、舊版同一天平均（dtentry_paper.py）"""
    doc = _load(DATA / "strategy" / "dtentry_paper.json", {}) or {}
    x, su = (doc.get("days") or {}).get(d), doc.get("summary") or {}
    if not x:
        m.line("漲停隔日黑K、隔夜強日內弱、85g：今天的新舊版比較沒記到（原因看執行紀錄）", color="#D97706")
        return
    f = lambda r: "0 筆" if not r["n"] else f"{r['n']} 筆、平均 {r['avg']:+.2f}%"  # noqa: E731
    av = lambda L: {"n": len(L), "avg": sum(r["ret"] for r in L) / len(L) if L else None}  # noqa: E731
    for k, s in su.items():
        v = x[k]
        m.section(s["name"] + "（新版）", f(av(v["new"])))
        for r in v["new"]:
            m.stock(r["name"], r["code"], f"空 {r['px']:g}（{r['at']}）→ {r['outPx']:g}", f"{r['ret']:+.2f}%", up=r["ret"] > 0, sub=r["why"])
        if not v["ran"]:
            m.line("0 筆：盤中沒有名單或沒有股票符合", color="#64748B")
        m.line(f"今天舊版 {f(av(v['old']))}" + (f"；被進場分數擋掉的 {f(av(v['cut']))}" if v["cut"] else "") + f"｜累計：新版 {f(s['new'])}；舊版 {f(s['old'])}", color="#64748B")
    if x.get("missing"):
        m.note("新舊比較缺：" + "、".join(x["missing"][:6]))


def pnl(push: bool, dry: bool) -> int:
    """收盤後（dt50-paper 記完）：推當天三個策略的逐筆紙上損益（研究紀錄 dt50_paper.json，同一套重播）"""
    doc = _load(PAPER, {}) or {}
    days = doc.get("days") or {}
    if not days:
        print("還沒有紀錄")
        return 0
    d = max(days)
    if d < START:
        print(f"{START} 起")
        return 0
    st = _load(STATE, {}) or {}
    st.setdefault("pnl", [])
    if d in st["pnl"] and not dry:
        print(f"{d} 損益已推過")
        return 0
    rec = days[d]
    from line_flex import Msg
    md = lambda x: f"{int(x[5:7])}/{int(x[8:10])}"  # noqa: E731
    tr = [r for r in doc.get("trades") or [] if r.get("d") == d and r.get("k") in KEYS]
    m = Msg("📉 當沖空紙上損益", f"{md(d)}・只推播、不下單", accent="#7C3AED")
    summ = (doc.get("summary") or {}).get("strategies") or {}
    _new_vs_old(m, d)
    for k in KEYS[1:]:   # 隔夜強日內弱看上面的新舊並排
        rows = [r for r in tr if r["k"] == k]
        s = (rec.get("s") or {}).get(k) or {}
        m.section(NAMES[k], f"{len(rows)} 筆" + (f"・平均 {sum(r['ret'] for r in rows) / len(rows):+.2f}%" if rows else ""))
        for r in sorted(rows, key=lambda r: r.get("rank", 0)):
            m.stock(r["name"], r["code"], f"空 {r['px']:g}（{r.get('at', '09:05')}）→ {r['outPx']:g}", f"{r['ret']:+.2f}%", up=r["ret"] > 0,
                    sub=f"{r.get('why', '')}" + (f"・估計滑價 {r['quoteSlip']:.2f}%" if r.get("quoteSlip") is not None else ""))
        if not rows:
            drop = s.get("dropped") or {}
            m.line("0 筆：" + (s.get("why") or "沒有記錄") + (("（" + "、".join(f"{a} {b}" for a, b in drop.items()) + "）") if drop else ""), color="#64748B")
        a = (summ.get(k) or {}).get("all") or {}
        if a.get("n"):
            m.line(f"累計（{START} 起）：{a['n']} 筆、每筆 {a.get('avg', 0):+.2f}%、勝率 {a.get('win', 0):g}%", color="#64748B")
    if rec.get("missing"):
        m.note("缺資料（5 個交易日內自動補）：" + "、".join(str(x) for x in rec["missing"][:6]))
    m.note("報酬已扣當沖成本 0.23%＋滑價 0.10%；停損用停損價；收盤鎖漲停可能補不回。券源、實際成交價：不知道")
    print(m.text())
    if dry or not push:
        return 0
    if _send(m):
        st["pnl"] = sorted(set(st["pnl"]) | {d})[-60:]
        _w(STATE, st)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "alert", "pnl"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args()
    return {"build": lambda: build(a.dry_run), "alert": lambda: alert(a.dry_run), "pnl": lambda: pnl(a.push, a.dry_run)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
