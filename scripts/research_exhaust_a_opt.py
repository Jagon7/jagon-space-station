#!/usr/bin/env python3
"""
藍燈（散戶擁擠＋力竭反轉）10 個優化點補測（2026-12-20 使用者：只推藍燈；優化點不能有「未測」）

輸入：data/research/exhaust_ab.json 的逐筆（research_exhaust_ab.py，在 Actions 跑出來）、intraday_1m、index1m、futures/day、industry/moneydj.json
補測（看結果前寫死）：
  1 只做週轉前 20（vs 前 50）
  2 前一天漲幅：只做 ≥ 3%、只做 ≥ 6%
  3 事前大盤濾網：台指期 08:45 開盤相對前一天日盤收盤（含夜盤、美股）漲 ≥ +0.5% 不做／只做 ≤ 0
  4 盤中大盤濾網：加權 09:00 → 訊號那分鐘漲 ≥ +0.3% 不做／只做 ≤ 0（訊號時就知道）
  5 同族群上限：同一天同一個 MoneyDJ 細產業只做最早的 1 檔
  6 量能（委買賣沒有資料，改測 1 分 K 量）：連續創高那幾根 5 分 K 量遞減（mono）／最後一根 ≤ 最大那根 60%（ratio）
  7 分批進場：一半在訊號後下一分鐘、一半再晚 5 分鐘（第二批進場前已停損就不進）
  8 停損：昨收 +5%、+9%（vs +7.5% 規定）
樣本內 < 2024-01-01 ≤ 樣本外；成本 0.23%；夏普／DD 用 strat_metrics.from_daily_pnl（本金＝9 成日子夠用的筆數）
輸出：data/research/exhaust_a_opt.json、docs/research/exhaust_a_opt.md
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
import research_intraday as ri  # noqa: E402
import research_intraday2 as r2  # noqa: E402
import strat_metrics as SM  # noqa: E402

DATA = ROOT / "data"
CUT = "2024-01-01"
OUT = DATA / "research" / "exhaust_a_opt.json"
DOC = ROOT / "docs" / "research" / "exhaust_a_opt.md"


def days_all():
    out = set()
    for f in glob.glob(str(DATA / "market" / "index1m" / "*.json")):
        out |= set(json.loads(Path(f).read_text(encoding="utf-8")))
    return sorted(out)


def idx1m():
    out = {}
    for f in sorted(glob.glob(str(DATA / "market" / "index1m" / "*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v and v.get("t"):
                out[d] = v["t"]
    return out


def fut_gap():
    rows = []
    for f in sorted(glob.glob(str(DATA / "futures" / "day" / "*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v and v.get("bars"):
                rows.append((d, v.get("contract"), v["bars"][0][1], v["bars"][-1][4]))
    rows.sort()
    out = {}
    for a, b in zip(rows, rows[1:]):
        if a[1] == b[1] and a[3]:
            out[b[0]] = (b[2] / a[3] - 1) * 100
    return out


def industry():
    j = json.loads((DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))
    out = {}
    for ind in j["industries"].values():
        for lk, leaf in (ind.get("leaves") or {}).items():
            for c in leaf.get("codes", []):
                out.setdefault(c, lk)
    return out


def metrics(rs, days):
    if not rs:
        return None
    byd = defaultdict(list)
    for r in rs:
        byd[r["d"]].append(r["ret"])
    per = sorted(len(v) for v in byd.values())
    cap = per[int(len(per) * 0.9)]
    first = min(byd)
    pnl = {d: sum(byd.get(d, [])) for d in days if d >= first}
    trades = [{"in": r["d"], "out": r["d"], "ret": r["ret"] / 100, "hold": 0} for r in rs]
    m = SM.from_daily_pnl(pnl, 100.0 * cap, trades)
    return {"sharpe": m["sharpe"], "mdd": m["mdd"], "mddDays": m["mddDays"], "perYearPct": m["perYearPct"], "cap": cap}


def g(rs):
    if not rs:
        return {"n": 0}
    x = [r["ret"] for r in rs]
    return {"n": len(x), "avg": st.mean(x), "win": sum(v > 0 for v in x) / len(x) * 100}


def main():
    ab = json.loads((DATA / "research" / "exhaust_ab.json").read_text(encoding="utf-8"))
    A = [r for r in ab["rows"] if r["tier"] == "A"]
    days = days_all()
    IX, FG, IND = idx1m(), fut_gap(), industry()
    need = {(r["d"], r["c"]) for r in A}
    bars = {}
    for f in sorted(glob.glob(str(DATA / "research" / "intraday_1m" / "*.json.gz"))):
        import gzip
        for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items():
            if v:
                d, c = k.split("|")
                if (d, c) in need:
                    bars[(d, c)] = {"pc": v[0], "m": {b[0]: b[1:] for b in v[1]}}
    for r in A:
        r["fut"] = FG.get(r["d"])
        t = IX.get(r["d"])
        r["ixs"] = (t[r["t"] - 1] / t[0] - 1) * 100 if t and len(t) >= r["t"] and t[0] and t[r["t"] - 1] else None
        r["ind"] = IND.get(r["c"])
        s = bars.get((r["d"], r["c"]))
        r["vmono"] = r["vratio"] = None
        r["split"] = r["s5"] = r["s9"] = None
        if s:
            m = s["m"]
            r["vmono"] = bool(r2.exhaust(m, s["pc"], "mono"))
            r["vratio"] = bool(r2.exhaust(m, s["pc"], "ratio"))
            x2 = r2.short_from(m, r["t"] + 5, stop_bp=750)
            first_stopped_before = any(m[k][1] >= 750 for k in m if r["t"] <= k < r["t"] + 5)
            r["split"] = r["ret"] if (x2 is None or first_stopped_before) else (r["ret"] + x2[0]) / 2
            for nm, bp in (("s5", 500), ("s9", 900)):
                y = r2.short_from(m, r["t"], stop_bp=bp)
                r[nm] = y[0] if y else None
    # 同族群上限：同一天同細產業只留最早訊號
    seen, keep_ind = set(), set()
    for r in sorted(A, key=lambda r: (r["d"], r["t"])):
        k = (r["d"], r["ind"] or r["c"])
        if k not in seen:
            seen.add(k)
            keep_ind.add((r["d"], r["c"]))
    V = {
        "現行（藍燈全部）": lambda r: True,
        "1 只做週轉前 20": lambda r: r["rank"] <= 20,
        "2a 只做前一天漲 ≥ 3%": lambda r: r["prev"] >= 3,
        "2b 只做前一天漲 ≥ 6%": lambda r: r["prev"] >= 6,
        "3a 台指期開盤漲 ≥ 0.5% 不做": lambda r: r["fut"] is None or r["fut"] < 0.5,
        "3b 只做台指期開盤 ≤ 0": lambda r: r["fut"] is not None and r["fut"] <= 0,
        "4a 訊號時加權漲 ≥ 0.3% 不做": lambda r: r["ixs"] is None or r["ixs"] < 0.3,
        "4b 只做訊號時加權 ≤ 0": lambda r: r["ixs"] is not None and r["ixs"] <= 0,
        "5 同族群一天只做 1 檔": lambda r: (r["d"], r["c"]) in keep_ind,
        "6a 量能：創高段量遞減": lambda r: r["vmono"] is True,
        "6b 量能：最後一根 ≤ 最大 60%": lambda r: r["vratio"] is True,
    }
    res = {}
    for name, f in V.items():
        X = [r for r in A if f(r)]
        res[name] = {"IS": g([r for r in X if r["d"] < CUT]), "OOS": g([r for r in X if r["d"] >= CUT]), "m": metrics(X, days)}
    for name, key in (("7 分批進場（一半晚 5 分鐘）", "split"), ("8a 停損昨收 +5%", "s5"), ("8b 停損昨收 +9%", "s9")):
        X = [{**r, "ret": r[key]} for r in A if r[key] is not None]
        res[name] = {"IS": g([r for r in X if r["d"] < CUT]), "OOS": g([r for r in X if r["d"] >= CUT]), "m": metrics(X, days)}
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    f2 = lambda x, p=2: "—" if x is None else f"{x:+.{p}f}"  # noqa: E731
    s = lambda v: f"{v['n']}／{f2(v.get('avg'))}%／{f2(v.get('win'), 0)}%" if v.get("n") else "—"  # noqa: E731
    L = ["# 藍燈（散戶擁擠＋力竭反轉）優化點補測", "",
         f"> `scripts/research_exhaust_a_opt.py`・逐筆來自 research_exhaust_ab.py・樣本內 < {CUT} ≤ 樣本外・成本 0.23%・委買賣沒有資料，改測 1 分 K 量能", "",
         "| 變體 | 樣本內 筆數／每筆／勝率 | 樣本外 筆數／每筆／勝率 | 全期夏普 | DD | 最長回撤天 | 年化（佔本金） | 本金（筆） |", "|---|---|---|---|---|---|---|---|"]
    for name, v in res.items():
        m = v["m"] or {}
        L.append(f"| {name} | {s(v['IS'])} | {s(v['OOS'])} | {f2(m.get('sharpe'))} | {f2(m.get('mdd'), 1)}% | {m.get('mddDays', '—')} | {f2(m.get('perYearPct'), 1)}% | {m.get('cap', '—')} |")
    DOC.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
