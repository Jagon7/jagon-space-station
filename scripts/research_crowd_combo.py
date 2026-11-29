#!/usr/bin/env python3
"""
散戶擁擠 × 早盤力竭反轉：合併優化（取代「高週轉＋漲停」）
候選（第 t 天收盤可知，成交 ≥ 1 億普通股）：週轉率前 TR 名、當沖比 ≥ DT%（散戶擁擠）；當天型態另外分組（收漲未漲停＋收紅 K＝原研究最佳組）
第 t+1 天的打法（停損一律昨收 +7.5%、13:25 回補、成本 0.23%）：
  O   開盤空（只在開高 1～3% 時；原散戶擁擠規則）
  X   早盤力竭反轉（research_intraday2 ①：前 60 分鐘拉高 ≥ 2%、最高 +3～+9%，跌破前一根 5 分 K 低點空，停損當天高點）
  O+X 開高 1～3% 就開盤空；其他開盤的等力竭反轉訊號
  O|X 開高 1～3% 開盤空，若沒停損且之後又出現力竭反轉訊號不加碼（同一檔一天一筆）——即 O+X
資料：1 分 K（data/research/intraday_1m，2025/6 起；③ 策略日清單已含 週轉前 50＋當沖比 ≥ 50% 的 t+1）；日線版 O 另外 2014 起
輸出 data/research/crowd_combo.json
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_crowd_short as cs  # noqa: E402
import research_intraday as ri  # noqa: E402
import research_intraday2 as R  # noqa: E402


def main():
    rows = cs.rows_all()
    byd = defaultdict(list)
    for r in rows:
        if r["turn"] is not None:
            byd[r["d"]].append(r)
    for d, xs in byd.items():
        xs.sort(key=lambda r: -r["turn"])
        for k, r in enumerate(xs, 1):
            r["trank"] = k
    cand = {(r["n"], r["code"]): r for r in rows if r.get("trank")}
    bars = ri.load_bars()
    out = {}

    def sets():
        yield "週轉前20", lambda r: r["trank"] <= 20
        yield "週轉前50＋當沖比≥50", lambda r: r["trank"] <= 50 and (r["dt"] or 0) >= 50
        yield "週轉前50＋當沖比≥60", lambda r: r["trank"] <= 50 and (r["dt"] or 0) >= 60
        yield "週轉前50＋當沖比≥60＋收漲未漲停＋收紅K（原散戶擁擠）", lambda r: r["trank"] <= 50 and (r["dt"] or 0) >= 60 and r["ret"] >= 0 and not r["limit"] and not r["black"]
        yield "週轉前20 或 週轉前50＋當沖比≥50（力竭清單 A＋B）", lambda r: r["trank"] <= 20 or (r["trank"] <= 50 and (r["dt"] or 0) >= 50)
        yield "  同上＋當沖比≥30", lambda r: (r["trank"] <= 20 or (r["trank"] <= 50 and (r["dt"] or 0) >= 50)) and (r["dt"] or 0) >= 30
        yield "  同上＋當沖比≥30＋今天沒漲停", lambda r: (r["trank"] <= 20 or (r["trank"] <= 50 and (r["dt"] or 0) >= 50)) and (r["dt"] or 0) >= 30 and not r["limit"]

    print("■ 1 分 K（2025/6 起）：同一批候選，隔天三種打法")
    for name, f in sets():
        evO, evX, evOX, evOd = [], [], [], []
        for d, stocks in bars.items():
            for c, s in stocks.items():
                r = cand.get((d, c))
                if not r or not f(r):
                    continue
                m, pc = s["m"], s["pc"]
                if 0 not in m:
                    continue
                gap = m[0][0] / 100
                o = R.short_from(m, 0) if 1 <= gap < 3 else None
                x = R.exhaust(m, pc, "none")
                xr = R.short_from(m, x[0], stop_bp=x[1]) if x else None
                if o:
                    evO.append({"d": d, "r": o[0]})
                if xr:
                    evX.append({"d": d, "r": xr[0]})
                if o:
                    evOX.append({"d": d, "r": o[0]})
                elif xr:
                    evOX.append({"d": d, "r": xr[0]})
                # 日線版 O 的報酬（對照 1 分 K 是否一致）
                if 1 <= r["gap"] < 3 and r["r"] is not None:
                    evOd.append({"d": d, "r": r["r"]})
        res = {"O": ri.report(f"{name}｜O 開高 1～3% 開盤空", evO), "X": ri.report(f"{name}｜X 力竭反轉", evX),
               "OX": ri.report(f"{name}｜O+X 合併", evOX)}
        out[name] = res
        days = len({e["d"] for e in evOX})
        print(f"    （O+X 每天約 {len(evOX) / max(days, 1):.1f} 筆、{days} 天有單）")

    print("\n■ 日線 2014 起：原散戶擁擠（O）各候選集合，對照 1 分 K 期間是否同樣好")
    for name, f in sets():
        ev = [{"d": r["n"], "r": r["r"]} for r in cand.values() if f(r) and r["r"] is not None and 1 <= r["gap"] < 3]
        parts = {}
        for lab, a, b in (("2014-18", "2014", "2019"), ("2019-22", "2019", "2023"), ("2023-25/5", "2023", "2025-06"), ("2025/6+", "2025-06", "2100")):
            xs = [e["r"] for e in ev if a <= e["d"] < b]
            if xs:
                parts[lab] = (round(sum(xs) / len(xs), 3), len(xs))
        out.setdefault("daily", {})[name] = parts
        print(f"  {name}：" + "｜".join(f"{k} {v[0]:+.2f}%（{v[1]}）" for k, v in parts.items()))
    (ri.DATA / "research" / "crowd_combo.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
