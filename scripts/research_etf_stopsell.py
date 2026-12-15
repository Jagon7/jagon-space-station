#!/usr/bin/env python3
"""
主動式 ETF「停損賣壓」會不會延續到明天？（2026-12-15 使用者要求：結合最近幾天的停損賣壓與剩餘張數，預估明天是否會繼續賣）

事先寫死（看結果前）：
  事件（同 build_active_dd.live_sells）：某檔主動式 ETF 某天對某股「超出整檔贖回比例」的減碼 ≥ 50 張，且 DD ≤ −30%
    整檔贖回基準：各持股股數變化比例的中位數（≤ 1）
    DD＝收盤 ÷ 平均成本 − 1；平均成本從第一份快照起重播（加碼用當天收盤加權平均，減碼成本不變，出清重算）
    → 第一份快照前就有的部位，成本用第一天收盤代替（偏差：DD 偏淺，會少抓到一些事件）
  特徵（事件當天已知道）：這波連續減碼天數 streak（每天超額減碼 ≥ 10 張算一天）、這波累計賣掉佔波段起點部位 %、
        剩餘張數、剩餘張數 ÷ 該股近 20 日日均成交張數（剩餘天量）、DD
  目標：下一份快照（下一個交易日）是否繼續減碼 ≥ 50 張（含出清）；該股隔天 開→收、昨收→收 報酬（扣大盤）
  樣本內＝事件日期排序前 60%，之後樣本外；分組門檻用樣本內
資料：data/etf/holdings/<代號>.json（每日持股快照）、data/etf/active_cost.json（主動式 ETF 清單）、data/daily（個股日線）
輸出：data/research/etf_stopsell.json、docs/research/etf_stopsell.md
用法：python scripts/research_etf_stopsell.py
"""
from __future__ import annotations

import json
import os
import statistics as st
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "etf_stopsell.json"
DOC = ROOT / "docs" / "research" / "etf_stopsell.md"
SELL_LOTS, STREAK_LOTS, WARN = 50, 10, -30.0
IS_FRAC = 0.6


def load_px():
    px, ix = {}, {}
    for f in sorted((DATA / "daily").glob("20*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        px[f.stem] = d.get("q") or {}
        if d.get("ix"):
            ix[f.stem] = d["ix"]
    return px, ix


def events() -> list:
    px, ix = load_px()
    days = sorted(px)
    etfs = json.loads((DATA / "etf" / "active_cost.json").read_text(encoding="utf-8"))["etfs"]
    out = []
    for code in sorted(etfs):
        snaps = json.loads((DATA / "etf" / "holdings" / f"{code}.json").read_text(encoding="utf-8")).get("snapshots") or []
        snaps = [s for s in snaps if s["date"] in px]
        if len(snaps) < 3:
            continue
        cost, streak, sold, start_sh = {}, defaultdict(int), defaultdict(float), {}
        prev = None
        for i, s in enumerate(snaps):
            h = {r[0]: (r[2] or 0) for r in s["h"] if " " not in r[0]}
            q = px[s["date"]]
            if prev is None:
                for c, sh in h.items():
                    if q.get(c) and q[c][5]:
                        cost[c] = q[c][5]
                prev = h
                continue
            ratios = sorted(h.get(c, 0) / sh for c, sh in prev.items() if sh)
            base = min(1.0, ratios[len(ratios) // 2]) if ratios else 1.0
            nxt = snaps[i + 1] if i + 1 < len(snaps) else None
            hn = {r[0]: (r[2] or 0) for r in nxt["h"] if " " not in r[0]} if nxt else None
            if hn is not None:
                rn = sorted(hn.get(c, 0) / sh for c, sh in h.items() if sh)
                base_n = min(1.0, rn[len(rn) // 2]) if rn else 1.0
            for c in set(prev) | set(h):
                sh0, sh1 = prev.get(c, 0), h.get(c, 0)
                cl = (q.get(c) or [None] * 6)[5]
                exc = (sh1 - sh0 * base) / 1000                       # 超額增減（張）
                if exc <= -STREAK_LOTS:
                    if streak[c] == 0:
                        start_sh[c] = sh0
                        sold[c] = 0.0
                    streak[c] += 1
                    sold[c] += -exc
                else:
                    streak[c], sold[c] = 0, 0.0
                cs = cost.get(c)                                      # 出清前的成本（下面會刪掉）
                if sh1 > sh0 and cl:                                  # 加碼：收盤價加權平均
                    old = cost.get(c, cl) if sh0 else cl
                    cost[c] = (sh0 * old + (sh1 - sh0) * cl) / sh1
                if sh1 == 0:
                    cost.pop(c, None)
                if exc > -SELL_LOTS or not cl or not cs:
                    continue
                dd = (cl / cs - 1) * 100
                if dd > WARN or hn is None:
                    continue
                cont = (hn.get(c, 0) - sh1 * base_n) / 1000 <= -SELL_LOTS if sh1 else False
                # 該股隔天報酬（扣大盤）
                j = days.index(s["date"])
                r_oc = r_cc = None
                if j + 1 < len(days):
                    q2 = px[days[j + 1]].get(c)
                    if q2 and q2[2] and q2[5] and cl:
                        mk = (ix.get(days[j + 1]) or [None, 0])[1] or 0
                        r_oc, r_cc = (q2[5] / q2[2] - 1) * 100, (q2[5] / cl - 1) * 100 - mk
                vols = [px[x].get(c, [0] * 8)[7] for x in days[max(0, j - 19):j + 1] if px[x].get(c)]
                adv = st.mean(vols) if vols else None
                out.append({"date": s["date"], "etf": code, "code": c, "name": (q.get(c) or [c])[0], "dd": dd, "sell": -exc,
                            "streak": streak[c], "cumPct": sold[c] / (start_sh[c] / 1000) * 100 if start_sh.get(c) else None,
                            "left": sh1 / 1000, "leftDays": (sh1 / 1000) / adv if adv else None, "out": sh1 == 0,
                            "cont": cont, "next": nxt["date"], "r_oc": r_oc, "r_cc": r_cc})
            prev = h
    return out


def grp(E, key, edges, labels):
    rows = []
    for (lo, hi), lab in zip(edges, labels):
        x = [e for e in E if e.get(key) is not None and lo <= e[key] < hi and not e["out"]]
        if x:
            rows.append((lab, len(x), sum(e["cont"] for e in x) / len(x) * 100,
                         st.mean([e["r_cc"] for e in x if e["r_cc"] is not None] or [0])))
    return rows


def main():
    E = events()
    E.sort(key=lambda e: e["date"])
    live = [e for e in E if not e["out"]]                               # 已出清的沒有「明天繼續賣」可言
    cut = sorted({e["date"] for e in E})[int(len({e["date"] for e in E}) * IS_FRAC)] if E else None
    IS, OOS = [e for e in live if e["date"] < cut], [e for e in live if e["date"] >= cut]
    base = lambda X: (sum(e["cont"] for e in X) / len(X) * 100) if X else None  # noqa: E731
    # 剩餘天量分組門檻用樣本內三分位
    ld = sorted(e["leftDays"] for e in IS if e["leftDays"] is not None)
    q1, q2 = (ld[len(ld) // 3], ld[2 * len(ld) // 3]) if len(ld) >= 6 else (1, 5)
    specs = [("streak", [(1, 2), (2, 3), (3, 99)], ["第 1 天", "第 2 天", "第 3 天以上"]),
             ("cumPct", [(0, 25), (25, 50), (50, 75), (75, 101)], ["賣 < 25%", "25～50%", "50～75%", "≥ 75%"]),
             ("leftDays", [(0, q1), (q1, q2), (q2, 1e9)], [f"剩餘 < {q1:.2f} 天成交量", f"{q1:.2f}～{q2:.2f} 天", f"≥ {q2:.2f} 天"]),
             ("dd", [(-999, -40), (-40, -30.0001)], ["DD ≤ −40%", "−40%～−30%"])]
    res = {"asOf": date.today().isoformat(), "n": len(E), "nLive": len(live), "nOut": len(E) - len(live), "cut": cut,
           "base": {"all": base(live), "IS": base(IS), "OOS": base(OOS), "nIS": len(IS), "nOOS": len(OOS)},
           "groups": {k: {"IS": grp(IS, k, ed, lb), "OOS": grp(OOS, k, ed, lb)} for k, ed, lb in specs},
           "ret": {"cont": st.mean([e["r_cc"] for e in live if e["cont"] and e["r_cc"] is not None] or [0]),
                   "stop": st.mean([e["r_cc"] for e in live if not e["cont"] and e["r_cc"] is not None] or [0]),
                   "oc": st.mean([e["r_oc"] for e in live if e["r_oc"] is not None] or [0])},
           "events": E}
    OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
    f = lambda v, d=0: "—" if v is None else f"{v:.{d}f}"  # noqa: E731
    L = ["# 主動式 ETF 停損賣壓會不會延續到明天", "",
         f"> `scripts/research_etf_stopsell.py`・{res['asOf']}・持股快照 {E[0]['date'] if E else '—'}～{E[-1]['date'] if E else '—'}・"
         f"事件 {len(E)} 筆（其中當天就出清 {len(E) - len(live)} 筆不算）・樣本內 < {cut} ≤ 樣本外", "",
         f"- 基準：隔天繼續減碼 ≥ {SELL_LOTS} 張的比例＝全部 {f(res['base']['all'])}%（樣本內 {f(res['base']['IS'])}%／{len(IS)} 筆、樣本外 {f(res['base']['OOS'])}%／{len(OOS)} 筆）",
         f"- 該股隔天昨收→收（扣大盤）：隔天繼續賣 {res['ret']['cont']:+.2f}%、沒繼續賣 {res['ret']['stop']:+.2f}%；隔天開→收平均 {res['ret']['oc']:+.2f}%",
         "- 成本從第一份快照起重播，之前就有的部位用第一天收盤當成本（DD 偏淺，會少抓事件）", ""]
    for k, v in res["groups"].items():
        L += [f"## 依 {k}", "", "| 分組 | 樣本內 筆數／續賣率／隔天報酬 | 樣本外 筆數／續賣率／隔天報酬 |", "|---|---|---|"]
        oos = {r[0]: r for r in v["OOS"]}
        for r in v["IS"]:
            o = oos.get(r[0])
            L.append(f"| {r[0]} | {r[1]}／{r[2]:.0f}%／{r[3]:+.2f}% | " + (f"{o[1]}／{o[2]:.0f}%／{o[3]:+.2f}%" if o else "—") + " |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
