#!/usr/bin/env python3
"""
散戶擁擠＋早盤力竭反轉：藍燈 A（散戶擁擠）與白燈 B（高週轉）分開回測（2026-12-20 使用者：「分開測」）

候選（前一天收盤就知道，同 build_exhaust.py／research_scorecard.exhaust_trades）：
  A 散戶擁擠：週轉率前 50、當沖比 ≥ 60%、收漲沒漲停（0 < 漲幅 < 9.5%）、收紅 K
  B 高週轉：週轉率前 20、當沖比 ≥ 30%，而且不符合 A（白燈＝只有 B）
訊號（同上線）：開高 < 3%；09:45 前 5 分 K 拉高 ≥ 2%、最高 +3～+9%、連續創高 ≥ 2 根後，第一根收盤跌破前一根低點
  → 下一分鐘開盤空（決策延遲 1 分鐘）；停損昨收 +7.5%；13:25 回補；成本 0.23%
資料：intraday_1m（2020-03 起；2020-03～2023-12 是只替候選補的）、yahoo_adj（當沖比、週轉）、index1m（加權 1 分）
樣本內 2020-03～2023-12、樣本外 2024 起（事前定好）
另外做破壞與重建要用的拆解：開高、前一天漲幅、當沖比、週轉名次、訊號時間、大盤當天方向、對照組（候選不等訊號、09:45 直接空／開盤空）、
  去掉最好 5% 的交易、滑價 +0.3%、跳空穿過停損、同天筆數
輸出：data/research/exhaust_ab.json、docs/research/exhaust_ab.md、docs/research/exhaust_ab.svg
用法：python scripts/research_exhaust_ab.py
"""
from __future__ import annotations

import glob
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import research_scorecard as S  # noqa: E402

OUT = S.DATA / "research" / "exhaust_ab.json"
DOC = ROOT / "docs" / "research" / "exhaust_ab.md"
SVG = ROOT / "docs" / "research" / "exhaust_ab.svg"
CUT = "2024-01-01"


def index_day():
    out = {}
    for f in sorted(glob.glob(str(S.DATA / "market" / "index1m" / "*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            t = (v or {}).get("t") or []
            if len(t) > 200 and t[0] and t[-1]:
                out[d] = (t[-1] / t[0] - 1) * 100
    return out


def collect():
    import research_crowd_short as cs
    import research_intraday as ri
    import research_intraday2 as r2
    byd = defaultdict(list)
    for r in cs.rows_all():
        if r["d"] >= S.EX_FROM and r["turn"] and r["dt"] is not None:
            byd[r["d"]].append(r)
    cand = {}
    for d, xs in byd.items():
        xs.sort(key=lambda r: -r["turn"])
        for k, r in enumerate(xs, 1):
            a = k <= 50 and r["dt"] >= 60 and 0 < r["ret"] < 9.5 and not r["black"]
            b = k <= 20 and r["dt"] >= 30
            if a or b:
                cand[(r["n"], r["code"])] = {"tier": "A" if a else "B", "rank": k, "dt": r["dt"], "prev": r["ret"]}
    IX = index_day()
    rows, base = [], []
    bars = ri.load_bars()
    for d, stocks in bars.items():
        for c, s in stocks.items():
            info = cand.get((d, c))
            if not info:
                continue
            m = s["m"]
            if not m:
                continue
            gap = m[min(m)][0]
            if gap >= 300:
                continue
            # 對照：候選不等訊號，09:45 直接空、09:00 開盤空
            for tag, t0 in (("at0945", 45), ("atOpen", 0)):
                r = r2.short_from(m, t0, stop_bp=750)
                if r is not None:
                    base.append({"d": d, "c": c, "tier": info["tier"], "kind": tag, "ret": r[0]})
            x = r2.exhaust(m, s["pc"], "none")
            if not x or x[0] >= S.EX_LAST:
                continue
            r = r2.short_from(m, x[0], stop_bp=750)
            if r is None:
                continue
            # 跳空穿過停損：觸價那根開盤已經 ≥ 停損價
            thru, extra = False, 0.0
            if r[1]:
                e = (m.get(x[0]) or [None])[0]
                for t in sorted(m):
                    if t >= x[0] and m[t][1] >= 750:
                        if m[t][0] > 750 and e is not None:
                            thru = True
                            extra = ((1 + 750 / 1e4) - (1 + m[t][0] / 1e4)) / (1 + e / 1e4) * 100
                        break
            rows.append({"d": d, "c": c, **info, "gap": gap / 100, "t": x[0], "ret": r[0], "stop": r[1], "thru": thru, "extra": extra,
                         "mkt": IX.get(d)})
    return rows, base


def rep(rs, name):
    if not rs:
        return None
    trades, byd = [], defaultdict(list)
    for r in rs:
        trades.append({"in": r["d"], "out": r["d"], "ret": r["ret"] / 100, "hold": 0, "code": r["c"], "stopped": r.get("stop", False)})
        byd[r["d"]].append(r["ret"])
    R = S._dt_rep(trades, byd, name)
    t = R["trades"]
    return {"n": t["n"], "avg": t["avg"], "med": t["med"], "win": t["win"], "sharpe": R["sharpe"], "mdd": R["mdd"], "mddDays": R["mddDays"],
            "perYearPct": R["perYearPct"], "perYear": R["perYear"], "cap": R["capital"] / 100, "perDay": R["perDay"], "stopRate": R["stopRate"],
            "yearly": R["yearly"], "payoff": t.get("payoff"), "lossStreak": t.get("lossStreak"), "worst": t.get("worst"), "best": t.get("best")}


def g(rs):
    if not rs:
        return {"n": 0, "avg": None, "win": None}
    x = [r["ret"] for r in rs]
    sd = st.pstdev(x) if len(x) > 1 else 0
    return {"n": len(x), "avg": st.mean(x), "win": sum(v > 0 for v in x) / len(x) * 100, "t": st.mean(x) / sd * len(x) ** 0.5 if sd else None}


def svg(series):
    W, H, P = 760, 300, 40
    allv = [v for s in series.values() for _, v in s] or [0]
    lo, hi = min(0, min(allv)), max(allv)
    ds = sorted({d for s in series.values() for d, _ in s})
    if not ds:
        return ""
    xi = {d: i for i, d in enumerate(ds)}
    X = lambda d: P + (W - 2 * P) * xi[d] / max(1, len(ds) - 1)  # noqa: E731
    Y = lambda v: H - P - (H - 2 * P) * (v - lo) / max(1e-9, hi - lo)  # noqa: E731
    col = {"A 散戶擁擠（藍燈）": "#0891B2", "B 高週轉（白燈）": "#64748B", "合併": "#F59E0B"}
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif" font-size="12">',
           f'<rect width="{W}" height="{H}" fill="white"/>',
           f'<line x1="{P}" y1="{Y(0):.1f}" x2="{W - P}" y2="{Y(0):.1f}" stroke="#ccc"/>',
           f'<text x="{P}" y="16">累積損益（每筆 % 加總，扣成本 0.23%）{ds[0]}～{ds[-1]}；虛線＝{CUT} 樣本外起點</text>']
    if CUT in xi or any(d >= CUT for d in ds):
        cx = X(min(d for d in ds if d >= CUT))
        out.append(f'<line x1="{cx:.1f}" y1="{P}" x2="{cx:.1f}" y2="{H - P}" stroke="#999" stroke-dasharray="4"/>')
    for k, (name, s) in enumerate(series.items()):
        pts = " ".join(f"{X(d):.1f},{Y(v):.1f}" for d, v in s)
        out.append(f'<polyline fill="none" stroke="{col.get(name, "#000")}" stroke-width="1.6" points="{pts}"/>')
        out.append(f'<text x="{W - P - 170}" y="{P + 16 * k}" fill="{col.get(name, "#000")}">{name}：{s[-1][1]:+.0f}</text>')
    out.append(f'<text x="{P - 30}" y="{Y(hi) + 4:.1f}">{hi:.0f}</text><text x="{P - 30}" y="{Y(lo) + 4:.1f}">{lo:.0f}</text></svg>')
    return "\n".join(out)


def main():
    rows, base = collect()
    A = [r for r in rows if r["tier"] == "A"]
    B = [r for r in rows if r["tier"] == "B"]
    res = {"cut": CUT, "n": len(rows)}
    for nm, X in (("A", A), ("B", B), ("all", rows)):
        res[nm] = {"full": rep(X, nm), "IS": rep([r for r in X if r["d"] < CUT], nm), "OOS": rep([r for r in X if r["d"] >= CUT], nm),
                   "since2506": g([r for r in X if r["d"] >= "2025-06"]),
                   "slip03": g([{**r, "ret": r["ret"] - 0.3} for r in X]),
                   "dropTop5": g(sorted(X, key=lambda r: r["ret"])[:int(len(X) * 0.95)]),
                   "thru": {"n": sum(r["thru"] for r in X), "extra": st.mean([r["extra"] for r in X if r["thru"]]) if any(r["thru"] for r in X) else None},
                   "maxPerDay": max(Counter_(X).values()) if X else 0}
        cuts = {
            "開高": [("< 0%", lambda r: r["gap"] < 0), ("0～1.5%", lambda r: 0 <= r["gap"] < 1.5), ("1.5～3%", lambda r: r["gap"] >= 1.5)],
            "前一天漲幅": [("< 3%", lambda r: r["prev"] < 3), ("3～6%", lambda r: 3 <= r["prev"] < 6), ("≥ 6%", lambda r: r["prev"] >= 6)],
            "當沖比": [("< 45%", lambda r: r["dt"] < 45), ("45～60%", lambda r: 45 <= r["dt"] < 60), ("≥ 60%", lambda r: r["dt"] >= 60)],
            "週轉名次": [("1～10", lambda r: r["rank"] <= 10), ("11～20", lambda r: 10 < r["rank"] <= 20), ("21～50", lambda r: r["rank"] > 20)],
            "訊號時間": [("≤ 09:20", lambda r: r["t"] <= 20), ("09:21～09:35", lambda r: 20 < r["t"] <= 35), ("09:36～09:45", lambda r: r["t"] > 35)],
            "大盤當天（事後，只拆 beta）": [("加權收跌", lambda r: r["mkt"] is not None and r["mkt"] < 0), ("加權收漲", lambda r: r["mkt"] is not None and r["mkt"] >= 0)],
        }
        res[nm]["cuts"] = {k: {lab: {"IS": g([r for r in X if f(r) and r["d"] < CUT]), "OOS": g([r for r in X if f(r) and r["d"] >= CUT])} for lab, f in v}
                           for k, v in cuts.items()}
        res[nm]["years"] = {y: g([r for r in X if r["d"][:4] == y]) for y in sorted({r["d"][:4] for r in X})}
        tierb = [b for b in base if nm == "all" or b["tier"] == nm]
        res[nm]["control"] = {k: {"IS": g([b for b in tierb if b["kind"] == k and b["d"] < CUT]), "OOS": g([b for b in tierb if b["kind"] == k and b["d"] >= CUT])}
                              for k in ("at0945", "atOpen")}
    res["overlapAB"] = "B 是只有 B（不符合 A）；A、B 不重複"
    res["rows"] = rows
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    cum = {}
    for name, X in (("A 散戶擁擠（藍燈）", A), ("B 高週轉（白燈）", B)):
        byd = defaultdict(float)
        for r in X:
            byd[r["d"]] += r["ret"]
        s, acc = [], 0.0
        for d in sorted(byd):
            acc += byd[d]
            s.append((d, acc))
        cum[name] = s
    SVG.write_text(svg(cum), encoding="utf-8")

    f2 = lambda x, p=2: "—" if x is None else f"{x:+.{p}f}"  # noqa: E731
    gs = lambda v: f"{v['n']}／{f2(v['avg'])}%／{f2(v['win'], 0)}%" if v and v.get("n") else "—"  # noqa: E731
    L = ["# 散戶擁擠＋力竭反轉：藍燈 A 與白燈 B 分開回測", "",
         f"> `scripts/research_exhaust_ab.py`・1 分 K 2020-03 起・樣本內 < {CUT} ≤ 樣本外・成本 {S.DT_COST}%・停損昨收 +7.5%・13:25 回補・訊號後下一分鐘開盤空", "",
         "![累積損益](exhaust_ab.svg)", "", "## 關鍵數值", "",
         "| 組 | 段 | 筆數 | 每筆 | 中位 | 勝率 | 夏普 | DD | 最長回撤天 | 年化（佔本金） | 本金（筆） | 停損率 |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for nm, lab in (("A", "A 散戶擁擠"), ("B", "B 高週轉（只有 B）"), ("all", "合併")):
        for s, sl in (("full", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            v = res[nm][s]
            if v:
                L.append(f"| {lab} | {sl} | {v['n']} | {f2(v['avg'])}% | {f2(v['med'])}% | {v['win']:.1f}% | {f2(v['sharpe'])} | {f2(v['mdd'], 1)}% | {v['mddDays']} | {f2(v['perYearPct'], 1)}% | {v['cap']:.0f} | {v['stopRate']:.1f}% |")
    L += ["", "## 壓力與對照（筆數／每筆／勝率）", "", "| 項目 | A | B | 合併 |", "|---|---|---|---|"]
    for k, lab in (("since2506", "2025-06 起"), ("slip03", "每筆再扣滑價 0.3%"), ("dropTop5", "去掉最好 5% 的交易")):
        L.append(f"| {lab} | {gs(res['A'][k])} | {gs(res['B'][k])} | {gs(res['all'][k])} |")
    for k, lab in (("at0945", "對照：候選不等訊號 09:45 直接空"), ("atOpen", "對照：候選開盤直接空")):
        for s in ("IS", "OOS"):
            L.append(f"| {lab}（{'樣本內' if s == 'IS' else '樣本外'}） | {gs(res['A']['control'][k][s])} | {gs(res['B']['control'][k][s])} | {gs(res['all']['control'][k][s])} |")
    L.append(f"| 跳空穿過停損（筆數／平均多虧） | {res['A']['thru']['n']}／{f2(res['A']['thru']['extra'])}% | {res['B']['thru']['n']}／{f2(res['B']['thru']['extra'])}% | {res['all']['thru']['n']}／{f2(res['all']['thru']['extra'])}% |")
    L.append(f"| 同一天最多幾筆 | {res['A']['maxPerDay']} | {res['B']['maxPerDay']} | {res['all']['maxPerDay']} |")
    L += ["", "## 拆解（樣本內／樣本外：筆數／每筆／勝率）", ""]
    for k in res["A"]["cuts"]:
        L += [f"### {k}", "", "| 分組 | A 樣本內 | A 樣本外 | B 樣本內 | B 樣本外 |", "|---|---|---|---|---|"]
        for lab in res["A"]["cuts"][k]:
            a, b = res["A"]["cuts"][k][lab], res["B"]["cuts"][k][lab]
            L.append(f"| {lab} | {gs(a['IS'])} | {gs(a['OOS'])} | {gs(b['IS'])} | {gs(b['OOS'])} |")
        L.append("")
    L += ["## 逐年（筆數／每筆／勝率）", "", "| 年 | A | B |", "|---|---|---|"]
    for y in sorted(set(res["A"]["years"]) | set(res["B"]["years"])):
        L.append(f"| {y} | {gs(res['A']['years'].get(y))} | {gs(res['B']['years'].get(y))} |")
    DOC.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


def Counter_(X):
    c = defaultdict(int)
    for r in X:
        c[r["d"]] += 1
    return c


if __name__ == "__main__":
    main()
