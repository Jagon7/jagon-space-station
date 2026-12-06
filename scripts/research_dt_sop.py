#!/usr/bin/env python3
"""
當沖策略回報 SOP：每個策略的基準數字＋10 個優化點實測＋和每日紀錄（daytrade_journal）逐筆比對
  策略：g85、dtFade、gWeak、luLock（日線：開盤空、收盤補）、exhaust（1 分 K 盤中）
  口徑同 research_scorecard.py（每筆 1 單位、本金＝每天筆數 p90、不複利、成本 0.23%、停損昨收 +7.5%）
輸出 data/research/dt_sop.json；用法：python3 scripts/research_dt_sop.py [g85 dtFade gWeak exhaust]
"""
from __future__ import annotations

import copy
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as S  # noqa: E402

OUT = S.DATA / "research" / "dt_sop.json"
EX_LAST = S.EX_LAST   # 早盤力竭：進場時間（開盤後分鐘）< 30＝09:30 前（使用者 2026-12-06 指定）
P0 = S.params()
TW = S._twii()
TWS = sorted(TW)


def bull(t):
    """訊號日（含）加權收盤在 20 日均線上"""
    k = [x for x in TWS if x <= t][-20:]
    return len(k) == 20 and TW[k[-1]] > st.mean(TW[x] for x in k)


def sim(sigs, gap=None, stop=("prev", 7.5), cost=S.DT_COST, keep=None, top=None):
    """sigs：[(t, c, i, lo, hi)]；gap 覆蓋開高區間；stop：("prev"|"entry", %) 或 ("none", 0)；keep(t, c, i) 篩選；top 每天只做成交值前 N"""
    byday = defaultdict(list)
    for t, c, i, lo, hi in sigs:
        if keep and not keep(t, c, i):
            continue
        d = S.px()[c]
        if i + 1 >= len(d):
            continue
        cl = d[i][4]
        o1, h1, l1, c1 = d[i + 1][1:5]
        if abs(c1 / cl - 1) > 0.11:
            continue
        g = round((o1 / cl - 1) * 100, 2)
        lo, hi = gap if gap else (lo, hi)
        if g <= -9.5 or g >= S.DT_STOP or not (lo <= g < hi):
            continue
        mode, x = stop
        sp = cl * (1 + x / 100) if mode == "prev" else o1 * (1 + x / 100) if mode == "entry" else None
        hit = sp is not None and h1 >= sp
        r = -((sp if hit else c1) / o1 - 1) * 100 - cost
        byday[d[i + 1][0]].append((cl * d[i][5], c, r, hit, g))
    trades, byd = [], defaultdict(list)
    for d1, xs in byday.items():
        xs.sort(reverse=True)
        for _, c, r, hit, g in (xs[:top] if top else xs):
            trades.append({"in": d1, "out": d1, "ret": r / 100, "hold": 0, "code": c, "stopped": hit, "gap": g})
            byd[d1].append(r)
    return trades, byd


def summ(trades, byd):
    if not trades:
        return {"n": 0}
    r = S._dt_rep(list(trades), byd, "")
    t = r["trades"]
    return {"n": t["n"], "avg": round(t["avg"], 2), "med": round(t["med"], 2), "win": round(t["win"]), "payoff": round(t["payoff"], 2),
            "sharpe": round(r["sharpe"], 2) if r["sharpe"] is not None else None, "mdd": round(r["mdd"], 1), "mddAt": r["mddAt"],
            "mddDays": r["mddDays"], "lossStreak": t["lossStreak"], "perYearPct": round(r["perYearPct"], 1), "perYear": round(r["perYear"]),
            "cap": r["perDay"]["p90"], "perDay": {k: round(v, 1) for k, v in r["perDay"].items()}, "stopRate": round(r["stopRate"]),
            "yearly": {y: round(v) for y, v in r["yearly"].items()},
            "yearAvg": {y: round(st.mean(x["ret"] for x in trades if x["in"][:4] == y) * 100, 2) for y in sorted({x["in"][:4] for x in trades})},
            "yearN": {y: sum(1 for x in trades if x["in"][:4] == y) for y in sorted({x["in"][:4] for x in trades})},
            "best": [[x["in"], x["code"], round(x["ret"] * 100, 1)] for x in sorted(trades, key=lambda x: -x["ret"])[:3]],
            "worst": [[x["in"], x["code"], round(x["ret"] * 100, 1)] for x in sorted(trades, key=lambda x: x["ret"])[:3]]}


def short(s):
    if not s.get("n"):
        return "無交易"
    return f"{s['n']} 筆、每筆 {s['avg']:+.2f}%、勝率 {s['win']}%、夏普 {s['sharpe']}、DD {s['mdd']}%、每年 {s['perYearPct']:+.0f}% 本金"


def journal_check(key, trades):
    """每日紀錄（實際推播的名單收盤後復盤）和回測逐筆比對"""
    j = json.loads((S.DATA / "strategy" / "daytrade_journal.json").read_text(encoding="utf-8"))
    jr = {}
    for d, v in j.items():
        for x in ((v.get("result") or {}).get(key) or []):
            if x.get("trig"):
                jr[(d, x["code"])] = x["net"]
    if not jr:
        return {"n": 0}
    lo = min(d for d, _ in jr)
    bt = {(x["in"], x["code"]): x["ret"] * 100 for x in trades if x["in"] >= lo}
    both = sorted(set(bt) & set(jr))
    return {"from": lo, "to": max(d for d, _ in jr), "journal": len(jr), "backtest": len(bt), "both": len(both),
            "onlyJournal": sorted(f"{d} {c}" for d, c in set(jr) - set(bt))[:10], "onlyBacktest": sorted(f"{d} {c}" for d, c in set(bt) - set(jr))[:10],
            "avgJournal": round(st.mean(jr.values()), 2), "avgBacktest": round(st.mean(bt.values()), 2) if bt else None,
            "bothJournal": round(st.mean(jr[k] for k in both), 2) if both else None, "bothBacktest": round(st.mean(bt[k] for k in both), 2) if both else None,
            "diff03": sum(1 for k in both if abs(jr[k] - bt[k]) > 0.3)}


def generic(name, sigs, base_gap):
    """每個日線策略都測的項目"""
    out = {}
    tr, byd = sim(sigs)
    out["base"] = summ(tr, byd)
    out["_trades"] = tr
    stp = [x for x in tr if x["stopped"]]
    out["stopDetail"] = {"n": len(stp), "avgStopped": round(st.mean(x["ret"] for x in stp) * 100, 2) if stp else None,
                         "avgOther": round(st.mean(x["ret"] for x in tr if not x["stopped"]) * 100, 2)}
    T = {}
    T["停損"] = {lab: short(summ(*sim(sigs, stop=s))) for lab, s in
                (("昨收+5%", ("prev", 5)), ("昨收+7.5%（現行）", ("prev", 7.5)), ("昨收+9%", ("prev", 9.0)),
                 ("進場+3%", ("entry", 3)), ("進場+5%", ("entry", 5)), ("不停損", ("none", 0)))}
    gaps = [(-99, 99), (0, 99), (1, 3), (0, 3), (2, 5), (0, 5), (-99, 3)]
    T["開高區間"] = {f"{'不限' if a <= -99 else a}～{'不限' if b >= 99 else b}%" + ("（現行）" if (a, b) == base_gap else ""): short(summ(*sim(sigs, gap=(a, b))))
                  for a, b in dict.fromkeys(gaps + [base_gap])}
    T["大盤濾網"] = {"加權在 20 日線上": short(summ(*sim(sigs, keep=lambda t, c, i: bull(t)))),
                 "加權在 20 日線下": short(summ(*sim(sigs, keep=lambda t, c, i: not bull(t))))}
    T["成本壓力"] = {f"成本 {c}%": short(summ(*sim(sigs, cost=c))) for c in (0.46, 0.60)}
    T["每天只做前 N 檔（成交值大的先）"] = {f"前 {n} 檔": short(summ(*sim(sigs, top=n))) for n in (1, 3, 5)}
    T["分段"] = {lab: short(summ(*sim(sigs, keep=lambda t, c, i, a=a, b=b: a <= t < b))) for lab, a, b in
               (("2012-18", "2012", "2019"), ("2019-22", "2019", "2023"), ("2023-24", "2023", "2025"), ("2025+", "2025", "2100"),
                ("2025-12 起", "2025-12", "2100"), ("2026-06 起", "2026-06", "2100"))}
    out["tests"] = T
    out["journal"] = journal_check(name, tr)
    return out


def variants(fn, key, grid):
    """策略自己的參數：改一個參數、其他照現行"""
    res = {}
    for k, vals in grid.items():
        for v in vals:
            P = copy.deepcopy(P0)
            P[key][k] = v
            s = fn(P)
            s = s[0] if isinstance(s, tuple) else s
            cur = P0[key].get(k) == v
            res[f"{k}={v}" + ("（現行）" if cur else "")] = short(summ(*sim(s)))
    return res


def run_g85():
    sigs = S.sig_g85(P0)
    p = P0["g85"]
    out = generic("g85", sigs, (p["gapLo"], p["gapHi"]))
    out["tests"]["策略參數（成交值前幾名、5 日漲幅、排除昨漲停、離月線上限）"] = variants(
        S.sig_g85, "g85", {"top": [30, 50, 100], "run5": [6.0, 8.0, 10.0, 15.0], "noLimit": [0, 1], "extMax": [15.0, 20.0, 99.0]})
    return out


def run_dtfade():
    sigs, _ = S.sig_dtfade(P0)
    p = P0["dtFade"]
    out = generic("dtFade", sigs, (p["gapMin"], p["gapMax"]))
    out["tests"]["策略參數（當沖比、成交值、當天漲跌）"] = variants(
        S.sig_dtfade, "dtFade", {"dtMin": [60.0, 70.0, 80.0], "minVal": [1.0, 3.0, 5.0], "minRet": [-2.0, 0.0, 2.0]})
    return out


def run_gweak():
    P0.setdefault("gWeak", {})
    sigs = S.sig_gweak(P0)
    p = P0["gWeak"]
    out = generic("gWeak", sigs, (p.get("gapMin", 0.0), p.get("gapMax", 99.0)))
    out["tests"]["策略參數（相關係數、每天前幾檔、當天最低漲幅）"] = variants(
        S.sig_gweak, "gWeak", {"corr": [0.3, 0.5, 0.7], "top": [5, 10, 20], "rMin": [0.0, 0.02, 0.04]})
    return out


def run_lulock():
    sigs, _ = S.sig_lulock(P0)
    p = P0["luLock"]
    out = generic("luLock", sigs, (p["gapMin"], p["gapMax"]))
    out["tests"]["策略參數（主鎖佔買超門檻）"] = variants(lambda P: S.sig_lulock(P), "luLock", {"top1": [0.5, 0.6, 0.7, 0.8, 0.9]})
    return out


def run_exhaust():
    """1 分 K：自己重算（要保留 A／B 分組、開盤跳空、進場時間）"""
    import research_crowd_short as cs
    import research_intraday as ri
    import research_intraday2 as r2
    byd = defaultdict(list)
    for r in cs.rows_all():
        if r["d"] >= "2023-12" and r["turn"] and r["dt"] is not None:
            byd[r["d"]].append(r)
    tier = {}
    for d, xs in byd.items():
        xs.sort(key=lambda r: -r["turn"])
        for k, r in enumerate(xs, 1):
            a = k <= 50 and r["dt"] >= 60 and 0 < r["ret"] < 9.5 and not r["black"]
            b = k <= 20 and r["dt"] >= 30
            if a or b:
                tier[(r["n"], r["code"])] = "A" if a else "B"
    ev = []
    for d, stocks in ri.load_bars().items():
        for c, s in stocks.items():
            if (d, c) not in tier:
                continue
            m = s["m"]
            if not m:
                continue
            x = r2.exhaust(m, s["pc"], "none")
            if not x:
                continue
            res = {bp: r2.short_from(m, x[0], stop_bp=bp) for bp in (500, 750, 900)}
            ev.append({"d": d, "c": c, "tier": tier[(d, c)], "open": m[min(m)][0] / 100, "t": x[0], "res": res})

    def go(keep=lambda e: e["open"] < 3 and e["t"] < EX_LAST, bp=750, cost=0.0, top=None):
        day = defaultdict(list)
        for e in ev:
            if not keep(e) or e["res"][bp] is None:
                continue
            day[e["d"]].append((e["t"], e["c"], e["res"][bp][0] - cost, e["res"][bp][1]))
        trades, b = [], defaultdict(list)
        for d, xs in day.items():
            xs.sort()
            for _, c, r, hit in (xs[:top] if top else xs):
                trades.append({"in": d, "out": d, "ret": r / 100, "hold": 0, "code": c, "stopped": hit})
                b[d].append(r)
        return trades, b

    out = {}
    tr, b = go()
    out["base"] = summ(tr, b)
    out["_trades"] = tr
    stp = [x for x in tr if x["stopped"]]
    out["stopDetail"] = {"n": len(stp), "avgStopped": round(st.mean(x["ret"] for x in stp) * 100, 2) if stp else None,
                         "avgOther": round(st.mean(x["ret"] for x in tr if not x["stopped"]) * 100, 2)}
    T = {}
    T["候選分組"] = {"A 散戶擁擠＋B 高週轉（現行）": short(summ(*go())), "只做 A": short(summ(*go(lambda e: e["open"] < 3 and e["t"] < EX_LAST and e["tier"] == "A"))),
                 "只做 B": short(summ(*go(lambda e: e["open"] < 3 and e["t"] < EX_LAST and e["tier"] == "B")))}
    T["開盤跳空上限"] = {f"開高 < {g}%" + ("（現行）" if g == 3 else ""): short(summ(*go(lambda e, g=g: e["open"] < g and e["t"] < EX_LAST))) for g in (1, 2, 3, 5, 99)}
    T["停損"] = {f"昨收 +{bp / 100:g}%" + ("（現行）" if bp == 750 else ""): short(summ(*go(bp=bp))) for bp in (500, 750, 900)}
    T["進場時間"] = {lab: short(summ(*go(lambda e, a=a, z=z: e["open"] < 3 and a <= e["t"] < z))) for lab, a, z in
                 (("09:00～09:30（現行，12/06 起）", 0, 30), ("09:30～10:00", 30, 60), ("10:00 後", 60, 999), ("09:00～10:00 全部（12/06 前）", 0, 999))}
    T["大盤濾網"] = {"前一天加權在 20 日線上": short(summ(*go(lambda e: e["open"] < 3 and e["t"] < EX_LAST and bull(prev_day(e["d"]))))),
                 "前一天加權在 20 日線下": short(summ(*go(lambda e: e["open"] < 3 and e["t"] < EX_LAST and not bull(prev_day(e["d"])))))}
    T["成本壓力"] = {f"總成本 {0.23 + c:.2f}%": short(summ(*go(cost=c))) for c in (0.23, 0.37)}
    T["每天只做前 N 檔（先出訊號的先）"] = {f"前 {n} 檔": short(summ(*go(top=n))) for n in (1, 3, 5)}
    T["分段"] = {lab: short(summ(*go(lambda e, a=a, z=z: e["open"] < 3 and e["t"] < EX_LAST and a <= e["d"] < z))) for lab, a, z in
               (("2024", "2024", "2025"), ("2025", "2025", "2026"), ("2026", "2026", "2100"), ("2026-06 起", "2026-06", "2100"))}
    out["tests"] = T
    out["journal"] = {"n": 0, "note": "早盤力竭沒有逐筆的實盤紀錄檔（盤中推播沒有存復盤）"}
    return out


def prev_day(d):
    k = [x for x in TWS if x < d]
    return k[-1] if k else d


def main():
    want = sys.argv[1:] or ["g85", "dtFade", "gWeak", "luLock", "exhaust"]
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    fns = {"g85": run_g85, "dtFade": run_dtfade, "gWeak": run_gweak, "luLock": run_lulock, "exhaust": run_exhaust}
    for k in want:
        r = fns[k]()
        r.pop("_trades", None)
        r["params"] = P0.get(k)
        res[k] = r
        print(f"\n■ {k}：{short(r['base'])}；停損 {r['stopDetail']}")
        for g, v in r["tests"].items():
            print(f"  [{g}]")
            for a, b in v.items():
                print(f"    {a}：{b}")
        print("  實盤比對", r["journal"])
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
