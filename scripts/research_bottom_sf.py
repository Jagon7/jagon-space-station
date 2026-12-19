#!/usr/bin/env python3
"""
抄底訊號日買哪些個股期？高 beta＋量大 vs 9 檔固定權值股 vs 0050／台指（2026-12-19 使用者同意測；只測試）

訊號日：data/research/dip_instruments.json（research_dip_instruments.py；兩個有效組合「深跌＋美股大漲」「深跌＋VIX 回落＋止跌」，另列「接刀」對照）
股池：現在有個股期貨的股票（data/strategy/stockfutures.json）→ 有後見偏差（以前不一定有個股期）、只有現在還掛牌的股票（存活者偏差）
訊號日收盤時已知的排序（不用未來資料）：
  beta60＝近 60 個交易日個股還原日報酬對加權指數日報酬的迴歸斜率；val20＝近 20 日均成交金額
  版本：A 成交金額前 50 名裡 beta 最高 5 檔（本提案）；B 成交金額前 5 名；C 9 檔固定權值股（原研究）；D 成交金額前 50 名裡 beta 最低 5 檔（對照）
報酬：訊號日收盤買（還原收盤）→ 5／10／20 個交易日後收盤，等權平均；扣個股期來回成本約 0.1%（推測值：手續費＋期交稅＋滑價，未用 bt/costs，因為沒有個股期項目）
另算：持有期間最低點（個股期保證金約名目 13.5%，跌超過約 −7% 會被追繳，推測）
輸出：data/research/bottom_sf.json、docs/research/bottom_sf.md
用法：python scripts/research_bottom_sf.py
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "bottom_sf.json"
DOC = ROOT / "docs" / "research" / "bottom_sf.md"
NINE = ["2330", "2454", "2317", "2308", "2382", "2303", "3711", "3008", "2603"]
COST = 0.1
HOLD = (5, 10, 20)


def load():
    tw = {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    days = sorted(tw)
    di = {d: i for i, d in enumerate(days)}
    sf = set(json.loads((DATA / "strategy" / "stockfutures.json").read_text(encoding="utf-8"))["codes"]) | set(NINE)
    A, VAL = {}, {}
    for f in glob.glob(str(DATA / "research" / "yahoo_adj" / "*.json")):
        j = json.loads(Path(f).read_text(encoding="utf-8"))
        c = j["code"]
        if c not in sf:
            continue
        a = np.full(len(days), np.nan)
        v = np.full(len(days), np.nan)
        for r in j["d"]:
            t = di.get(r[0])
            if t is not None and r[4] and r[6]:
                a[t], v[t] = r[6], (r[5] or 0) * r[4]
        A[c], VAL[c] = a, v
    T = np.array([tw[d] for d in days])
    return days, di, T, A, VAL


def pick(t, T, A, VAL):
    """訊號日 t（收盤）已知的資料 → 各版本的代號清單"""
    rt = np.diff(np.log(T[t - 60:t + 1]))
    rows = []
    for c, a in A.items():
        if t < 61 or np.isnan(a[t - 60:t + 1]).any():
            continue
        val20 = np.nanmean(VAL[c][t - 19:t + 1])
        rs = np.diff(np.log(a[t - 60:t + 1]))
        beta = np.cov(rs, rt)[0, 1] / np.var(rt, ddof=1)
        rows.append((c, beta, val20))
    top50 = sorted(rows, key=lambda x: -x[2])[:50]
    return {"A 量大前 50 裡 beta 最高 5 檔": [x[0] for x in sorted(top50, key=lambda x: -x[1])[:5]],
            "B 成交金額前 5 名": [x[0] for x in top50[:5]],
            "C 9 檔固定權值股": [c for c in NINE if c in A and not np.isnan(A[c][t])],
            "D 量大前 50 裡 beta 最低 5 檔（對照）": [x[0] for x in sorted(top50, key=lambda x: x[1])[:5]]}, \
        {x[0]: round(float(x[1]), 2) for x in top50}


def stats(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "avg": st.mean(xs), "med": st.median(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100, "worst": min(xs)}


def main():
    days, di, T, A, VAL = load()
    sig = json.loads((DATA / "research" / "dip_instruments.json").read_text(encoding="utf-8"))["signals"]
    res = {"cost": COST, "groups": {}}
    for g, rows in sig.items():
        evs = []
        for r in rows:
            t = di.get(r["date"])
            if t is None or t + max(HOLD) >= len(days):
                continue
            picks, betas = pick(t, T, A, VAL)
            ev = {"date": r["date"], "picks": picks, "tw": {}}
            for h in HOLD:
                ev["tw"][h] = (T[t + h] / T[t] - 1) * 100
                for name, cs in picks.items():
                    rr = [(A[c][t + h] / A[c][t] - 1) * 100 - COST for c in cs if not np.isnan(A[c][t + h])]
                    low = [(np.nanmin(A[c][t + 1:t + h + 1]) / A[c][t] - 1) * 100 for c in cs]
                    ev.setdefault(name, {})[h] = {"ret": st.mean(rr) if rr else None, "low": min(low) if low else None}
            evs.append(ev)
        out = {"n": len(evs), "dates": [e["date"] for e in evs], "tw": {h: stats([e["tw"][h] for e in evs]) for h in HOLD}}
        for name in (evs[0]["picks"] if evs else {}):
            out[name] = {h: {**stats([e[name][h]["ret"] for e in evs]),
                             "lowAvg": st.mean([e[name][h]["low"] for e in evs if e[name][h]["low"] is not None]) if evs else None}
                         for h in HOLD}
        out["recent"] = [{"date": e["date"], "A": e["picks"]["A 量大前 50 裡 beta 最高 5 檔"],
                          "A20": e["A 量大前 50 裡 beta 最高 5 檔"][20]["ret"], "tw20": e["tw"][20]} for e in evs[-6:]]
        res["groups"][g] = out
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    f = lambda x: "—" if x is None else f"{x:+.1f}%"  # noqa: E731
    L = ["# 抄底訊號日買哪些個股期（只測試）", "", f"> `scripts/research_bottom_sf.py`・訊號日收盤買、還原收盤計算、每筆扣 {COST}%（推測成本）・股池＝現在有個股期的股票（後見＋存活者偏差）", ""]
    for g, o in res["groups"].items():
        L += [f"## {g}（{o['n']} 次）", "", "| 版本 | 5 天 | 10 天 | 20 天：平均／中位／勝率／最差 | 20 天內平均最大跌幅 |", "|---|---|---|---|---|",
              f"| 加權指數（對照） | {f(o['tw'][5].get('avg'))} | {f(o['tw'][10].get('avg'))} | {f(o['tw'][20].get('avg'))}／{f(o['tw'][20].get('med'))}／{o['tw'][20].get('win', 0):.0f}%／{f(o['tw'][20].get('worst'))} | — |"]
        for name in [k for k in o if k[:2] in ("A ", "B ", "C ", "D ")]:
            v = o[name]
            L.append(f"| {name} | {f(v[5].get('avg'))} | {f(v[10].get('avg'))} | {f(v[20].get('avg'))}／{f(v[20].get('med'))}／{v[20].get('win', 0):.0f}%／{f(v[20].get('worst'))} | {f(v[20].get('lowAvg'))} |")
        L += ["", "最近幾次 A 版選到的股票：" + "；".join(f"{r['date']} {'、'.join(r['A'])}（20 天 {f(r['A20'])}，加權 {f(r['tw20'])}）" for r in o["recent"]), ""]
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
