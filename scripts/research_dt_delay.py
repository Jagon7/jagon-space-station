#!/usr/bin/env python3
"""
當沖空單「延後進場＋開盤後資訊過濾」（2026-12-19 使用者：開盤空實務上不可行，以延後空為基準，用開盤到進場之間的資訊決定進不進場；只測試，不改上線規則）

策略：85g、空族群弱勢、高當沖比開高走低、漲停隔日黑K（同 research_dt_timing.py 的訊號，上線參數）
進場：分鐘序 m＝5／10／20（09:05／09:10／09:20 那根 1 分 K 開盤；只用 m 之前已收完的 K 棒＝已算決策延遲）
停損昨收 +7.5%（進場前已碰到就不空）；收盤回補（日線收盤）；成本 0.23%
進場前已知的資訊（特徵）：
  own   個股 09:00 開盤 → 進場前最後一根收盤的漲跌 %
  run   個股 09:00 開盤 → 進場前最高點 %（開盤後先衝多高）
  gapN  個股進場前價格相對昨收 %（現在還開高多少）
  volR  個股開盤到進場前的成交量 ÷ 前 20 日日均量 %（開盤爆量程度）
  mkt   加權指數 09:00 → 進場前 %（data/market/index1m）
  fut   台指期 08:45 → 進場前 %（data/futures/day，含 08:45～09:00 的期貨先行）
沒有委買委賣資料 → 不知道（沒測）
過濾規則（看結果前先列好的候選，每條「符合就不空」）：
  own ≥ +1%、own ≥ +2%、own ≤ −1%、run ≥ 2%、gapN ≥ 3%、gapN < 0（已跌破昨收）、volR ≥ 10%、mkt ≥ +0.3%、mkt ≤ −0.3%、fut ≥ +0.3%、fut ≤ −0.3%
選法：只用樣本內（< 2025-01-01）挑「每筆改善最多、而且保留 ≥ 50% 筆數、總損益不減少」的一條；樣本外（2025 起）只驗證
輸出：data/research/dt_delay.json、docs/research/dt_delay.md
用法：python scripts/research_dt_delay.py
"""
from __future__ import annotations

import glob
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_dt_timing as TM  # noqa: E402
import research_scorecard as S  # noqa: E402

OUT = S.DATA / "research" / "dt_delay.json"
DOC = ROOT / "docs" / "research" / "dt_delay.md"
MS = (5, 10, 20)
CUT = "2025-01-01"
RULES = {
    "開盤後漲 ≥ 1% 不空": lambda f: f["own"] >= 1,
    "開盤後漲 ≥ 2% 不空": lambda f: f["own"] >= 2,
    "開盤後跌 ≤ −1% 不空（已經跌了）": lambda f: f["own"] <= -1,
    "開盤後最高衝 ≥ 2% 不空": lambda f: f["run"] >= 2,
    "現價仍開高 ≥ 3% 不空": lambda f: f["gapN"] >= 3,
    "現價已跌破昨收 不空": lambda f: f["gapN"] < 0,
    "開盤爆量（≥ 20 日均量 10%）不空": lambda f: f["volR"] is not None and f["volR"] >= 10,
    "加權開盤後漲 ≥ 0.3% 不空": lambda f: f["mkt"] is not None and f["mkt"] >= 0.3,
    "加權開盤後跌 ≤ −0.3% 不空": lambda f: f["mkt"] is not None and f["mkt"] <= -0.3,
    "台指期 08:45 起漲 ≥ 0.3% 不空": lambda f: f["fut"] is not None and f["fut"] >= 0.3,
    "台指期 08:45 起跌 ≤ −0.3% 不空": lambda f: f["fut"] is not None and f["fut"] <= -0.3,
}


def load_index():
    out = {}
    for f in sorted(glob.glob(str(S.DATA / "market" / "index1m" / "*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v and v.get("t"):
                out[d] = v["t"]
    return out


def load_fut():
    out = {}
    for f in sorted(glob.glob(str(S.DATA / "futures" / "day" / "*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v and v.get("bars"):
                out[d] = {b[0]: b for b in v["bars"]}
    return out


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
    IX, FU = load_index(), load_fut()
    ixd = sorted(IX)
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
            v20 = st.mean(r[5] for r in d[i - 19:i + 1]) if i >= 19 else None
            for m in MS:
                pre = [b for b in bars if b[0] < m]
                nb = [b for b in bars if b[0] >= m]
                if not pre or not nb or nb[0][0] > m + 2:
                    continue
                if any(Pp(b[2]) >= stop for b in pre):
                    continue           # 進場前已噴到停損價：不空
                ent = Pp(nb[0][1])
                if ent >= stop:
                    continue
                hit = any(Pp(b[2]) >= stop for b in nb)
                ret = -((stop if hit else c1) / ent - 1) * 100 - S.DT_COST
                last = Pp(pre[-1][4])
                vol = sum(b[5] for b in pre) * 1000     # 1 分 K 量是張
                mk = None
                t = IX.get(day)
                if t and len(t) > m and t[0] and t[m - 1]:
                    mk = (t[m - 1] / t[0] - 1) * 100
                fu = None
                fb = FU.get(day)
                if fb and 0 in fb and (15 + m - 1) in fb:
                    fu = (fb[15 + m - 1][4] / fb[0][1] - 1) * 100
                out.append({"k": k, "d": day, "c": c, "m": m, "ret": ret, "stop": hit,
                            "own": (last / o1 - 1) * 100, "run": (max(Pp(b[2]) for b in pre) / o1 - 1) * 100,
                            "gapN": (last / pc - 1) * 100, "volR": vol / v20 * 100 if v20 else None, "mkt": mk, "fut": fu})
    return out


def agg(xs):
    if not xs:
        return {"n": 0, "avg": None, "sum": 0.0, "win": None, "t": None}
    sd = st.pstdev(xs) if len(xs) > 1 else 0
    return {"n": len(xs), "avg": st.mean(xs), "sum": sum(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100,
            "t": st.mean(xs) / sd * len(xs) ** 0.5 if sd else None}


def main():
    R = rows_all()
    res = {"cut": CUT, "cells": {}}
    for k in TM.NAMES:
        for m in MS:
            X = [r for r in R if r["k"] == k and r["m"] == m]
            if not X:
                continue
            IS, OS = [r for r in X if r["d"] < CUT], [r for r in X if r["d"] >= CUT]
            base = {"IS": agg([r["ret"] for r in IS]), "OOS": agg([r["ret"] for r in OS])}
            rules = {}
            for name, f in RULES.items():
                keepI = [r["ret"] for r in IS if not f(r)]
                keepO = [r["ret"] for r in OS if not f(r)]
                dropI = [r["ret"] for r in IS if f(r)]
                rules[name] = {"IS": agg(keepI), "OOS": agg(keepO), "droppedIS": agg(dropI), "droppedOOS": agg([r["ret"] for r in OS if f(r)])}
            # 樣本內挑：保留 ≥ 50%、總損益不減、每筆改善最多
            best, bv = None, 0.0
            for name, v in rules.items():
                a, b0 = v["IS"], base["IS"]
                if a["n"] >= 0.5 * b0["n"] and a["sum"] >= b0["sum"] and a["avg"] is not None and b0["avg"] is not None and a["avg"] - b0["avg"] > bv:
                    best, bv = name, a["avg"] - b0["avg"]
            res["cells"][f"{k}|{m}"] = {"k": k, "m": m, "base": base, "rules": rules, "best": best}
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    f2 = lambda x, p=2: "—" if x is None else f"{x:+.{p}f}"  # noqa: E731
    L = ["# 當沖空單：延後進場＋開盤後資訊過濾（只測試）", "",
         f"> `scripts/research_dt_delay.py`・1 分 K 2020-03 起（熱門股）・樣本內 < {CUT} ≤ 樣本外・成本 {S.DT_COST}%・停損昨收 +7.5%（進場前已碰到不空）・收盤回補",
         "> 每格：筆數／每筆／勝率／總損益（每筆 % 加總）。規則只用樣本內挑（保留 ≥ 50% 筆數、總損益不減、每筆改善最多），樣本外只驗證。沒有委買委賣資料。", ""]
    for k, name in TM.NAMES.items():
        L += [f"## {name}", "", "| 進場 | 樣本內：筆數／每筆／勝率／總損益 | 樣本外：筆數／每筆／勝率／總損益 | 樣本內挑出的過濾 | 過濾後 樣本內 | 過濾後 樣本外 |", "|---|---|---|---|---|---|"]
        for m in MS:
            cell = res["cells"].get(f"{k}|{m}")
            if not cell:
                continue
            b = cell["base"]
            s = lambda a: f"{a['n']}／{f2(a['avg'])}%／{f2(a['win'], 0)}%／{f2(a['sum'], 0)}" if a["n"] else "—"  # noqa: E731
            bt = cell["best"]
            L.append(f"| 09:{m:02d} | {s(b['IS'])} | {s(b['OOS'])} | {bt or '沒有一條符合'} | "
                     + (f"{s(cell['rules'][bt]['IS'])} | {s(cell['rules'][bt]['OOS'])} |" if bt else "— | — |"))
        cell = res["cells"].get(f"{k}|10")
        if cell:
            L += ["", "09:10 進場，各條過濾（被濾掉的那批，樣本內／樣本外每筆；負的＝濾掉是對的）：", "",
                  "| 規則 | 被濾掉 樣本內：筆數／每筆 | 被濾掉 樣本外：筆數／每筆 | 保留 樣本外：每筆／總損益 |", "|---|---|---|---|"]
            for rn, v in cell["rules"].items():
                L.append(f"| {rn} | {v['droppedIS']['n']}／{f2(v['droppedIS']['avg'])}% | {v['droppedOOS']['n']}／{f2(v['droppedOOS']['avg'])}% | "
                         f"{f2(v['OOS']['avg'])}%／{f2(v['OOS']['sum'], 0)} |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
