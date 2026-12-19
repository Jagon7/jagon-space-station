#!/usr/bin/env python3
"""
當沖空單「最佳放空時間」掃描（2026-12-19 使用者：各當沖策略的最佳放空時間各是幾點？只測試，不改上線規則）

策略：85g、空族群弱勢、高當沖比開高走低、漲停隔日黑K（訊號同 research_dt_timing.py，上線參數）
進場：第 m 分鐘那根 1 分 K 的開盤價，m＝0（09:00 開盤，只當參考）、1～60（09:01～10:00）
  只用 m 之前已收完的 K 棒（算進決策延遲）；進場前已碰到停損價（昨收 +7.5%）就不空
出場：碰到停損價出場，否則日線收盤回補；成本 0.23%（S.DT_COST）
樣本內 < 2025-01-01 ≤ 樣本外
「穩」的定義（看結果前先寫死）：每個 m 取前後 ±2 分鐘（共 5 個點）的每筆平均，樣本內、樣本外各算一次，
  取兩段中較小的那個；這個值最大的 m＝建議時點（不是只看單一分鐘，避免挑到雜訊）
夏普／DD：每筆投入固定 1 單位，每天損益＝當天各筆報酬加總，本金＝最多同一天筆數（strat_metrics.from_daily_pnl，沒交易的日子給 0）
輸出：data/research/dt_besttime.json、docs/research/dt_besttime.md
用法：python scripts/research_dt_besttime.py
"""
from __future__ import annotations

import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_dt_timing as TM  # noqa: E402
import research_scorecard as S  # noqa: E402
import strat_metrics as SM  # noqa: E402

OUT = S.DATA / "research" / "dt_besttime.json"
DOC = ROOT / "docs" / "research" / "dt_besttime.md"
MS = list(range(0, 61))
CUT = "2025-01-01"
WIN = 2


def rows_all():
    P = S.params()
    sig = TM.signals(P)
    px = S.px()
    need = {}
    for k, sigs in sig.items():
        for t, c, i, lo, hi in sigs:
            d = px[c]
            if i + 1 >= len(d) or d[i + 1][0] < "2020-03" or S.short(d, i, lo, hi) is None:
                continue
            need.setdefault((d[i + 1][0], c), []).append((k, i))
    M = TM.load_1m(set(need))
    days = sorted(r[0] for r in px.get("2330", [])) or sorted({d for (d, _) in need})   # 交易日曆（沒交易的日子給 0）
    out = []
    for (day, c), lst in need.items():
        if (day, c) not in M:
            continue
        _, bars = M[(day, c)]
        if not bars or bars[0][0] != 0:
            continue
        for k, i in lst:
            d = px[c]
            pc, (o1, h1, l1, c1) = d[i][4], d[i + 1][1:5]
            b0 = 1 + bars[0][1] / 10000
            Pp = lambda x: o1 * (1 + x / 10000) / b0  # noqa: E731
            stop = pc * (1 + TM.STOP / 100)
            for m in MS:
                pre = [b for b in bars if b[0] < m]
                nb = [b for b in bars if b[0] >= m]
                if not nb or nb[0][0] > m + 2:
                    continue
                if any(Pp(b[2]) >= stop for b in pre):
                    continue
                ent = o1 if m == 0 else Pp(nb[0][1])
                if ent >= stop:
                    continue
                hit = any(Pp(b[2]) >= stop for b in nb)
                ret = -((stop if hit else c1) / ent - 1) * 100 - S.DT_COST
                out.append((k, day, c, m, ret, hit))
    return out, days


def agg(xs):
    if not xs:
        return {"n": 0, "avg": None, "sum": 0.0, "win": None}
    return {"n": len(xs), "avg": st.mean(xs), "sum": sum(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100}


def metrics(rows, days):
    """rows：[(day, ret%, hit)]；每筆 1 單位，本金＝最多同一天筆數"""
    if not rows:
        return None
    by = {}
    for d, r, _ in rows:
        by.setdefault(d, []).append(r / 100)
    cap = max(len(v) for v in by.values())
    pnl = {d: sum(by.get(d, [])) for d in days if days[0] <= d}
    trades = [{"in": d, "out": d, "ret": r / 100, "hold": 0} for d, r, _ in rows]
    m = SM.from_daily_pnl(pnl, float(cap), trades)
    m["cap"] = cap
    m["avgPerDay"] = st.mean(len(v) for v in by.values())
    m["stopRate"] = sum(h for _, _, h in rows) / len(rows) * 100
    return m


def main():
    R, days = rows_all()
    res = {"cut": CUT, "win": WIN, "strats": {}}
    for k in TM.NAMES:
        cells = {}
        for m in MS:
            X = [r for r in R if r[0] == k and r[3] == m]
            if not X:
                continue
            cells[m] = {"IS": agg([r[4] for r in X if r[1] < CUT]), "OOS": agg([r[4] for r in X if r[1] >= CUT])}
        if not cells:
            continue
        sm = {}
        for m in cells:
            if m == 0:
                continue
            nb = [cells[j] for j in range(m - WIN, m + WIN + 1) if j in cells and j > 0]
            a = [c["IS"]["avg"] for c in nb if c["IS"]["avg"] is not None]
            b = [c["OOS"]["avg"] for c in nb if c["OOS"]["avg"] is not None]
            if a and b:
                sm[m] = {"IS": st.mean(a), "OOS": st.mean(b), "score": min(st.mean(a), st.mean(b))}
        best = max(sm, key=lambda m: sm[m]["score"]) if sm else None
        bestIS = max((m for m in cells if m > 0 and cells[m]["IS"]["avg"] is not None), key=lambda m: cells[m]["IS"]["avg"], default=None)
        full = {}
        for m in sorted({0, 1, 5, 10, 15, 20, 30, 45, 60, best or 0, bestIS or 0}):
            X = [(r[1], r[4], r[5]) for r in R if r[0] == k and r[3] == m]
            full[m] = {"all": metrics(X, [d for d in days if d >= "2020-03"]),
                       "IS": metrics([x for x in X if x[0] < CUT], [d for d in days if "2020-03" <= d < CUT]),
                       "OOS": metrics([x for x in X if x[0] >= CUT], [d for d in days if d >= CUT])}
        res["strats"][k] = {"cells": cells, "smooth": sm, "best": best, "bestISraw": bestIS, "full": full}
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")

    f2 = lambda x, p=2: "—" if x is None else f"{x:+.{p}f}"  # noqa: E731
    hm = lambda m: f"{9 + m // 60:02d}:{m % 60:02d}"  # noqa: E731
    L = ["# 當沖空單：各策略最佳放空時間（只測試）", "",
         f"> `scripts/research_dt_besttime.py`・1 分 K 2020-03 起（熱門股）・樣本內 < {CUT} ≤ 樣本外・成本 {S.DT_COST}%・停損昨收 +7.5%（進場前已碰到不空）・收盤回補",
         f"> 進場＝該分鐘 1 分 K 開盤價（只用之前收完的 K 棒）。「穩」＝前後 ±{WIN} 分鐘平均後，樣本內、樣本外取較小值，最大者為建議時點（看結果前寫死）。", ""]
    for k, name in TM.NAMES.items():
        s = res["strats"].get(k)
        if not s:
            continue
        b = s["best"]
        L += [f"## {name}", "", f"**建議時點：{hm(b)}**（前後 ±{WIN} 分鐘平均：樣本內 {f2(s['smooth'][b]['IS'])}%／樣本外 {f2(s['smooth'][b]['OOS'])}%）・"
              f"只看樣本內最好的單一分鐘：{hm(s['bestISraw'])}" if b is not None else "沒有結果", "",
              "| 進場 | 全期 夏普 | 全期 DD % | 年化（佔本金）% | 本金（最多同日筆數） | 平均每天筆數 | 停損率 % | 樣本內 筆數／每筆／勝率 | 樣本外 筆數／每筆／勝率 | 樣本內 夏普 | 樣本外 夏普 |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for m, v in sorted(s["full"].items(), key=lambda x: int(x[0])):
            a, i, o = v["all"], v["IS"], v["OOS"]
            if not a:
                continue
            ci, co = s["cells"][m]["IS"], s["cells"][m]["OOS"]
            tag = "（開盤，參考）" if m == 0 else ("（建議）" if m == b else "")
            L.append(f"| {hm(m)}{tag} | {f2(a['sharpe'])} | {f2(a['mdd'], 1)} | {f2(a['perYearPct'], 1)} | {a['cap']} | {a['avgPerDay']:.1f} | {a['stopRate']:.1f} | "
                     f"{ci['n']}／{f2(ci['avg'])}%／{f2(ci['win'], 0)}% | {co['n']}／{f2(co['avg'])}%／{f2(co['win'], 0)}% | "
                     f"{f2(i['sharpe']) if i else '—'} | {f2(o['sharpe']) if o else '—'} |")
        L += ["", "逐分鐘每筆（樣本內／樣本外）：", "", "| 進場 | 樣本內 每筆 | 樣本外 每筆 | 前後平均 較小值 |", "|---|---|---|---|"]
        for m in sorted(s["cells"]):
            c = s["cells"][m]
            L.append(f"| {hm(m)} | {f2(c['IS']['avg'])}% | {f2(c['OOS']['avg'])}% | {f2(s['smooth'].get(m, {}).get('score'))}% |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
