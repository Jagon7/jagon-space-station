#!/usr/bin/env python3
"""
當沖空單進場時間與 85g 篩選條件（2026-12-19 使用者提問；只測試，不改任何上線規則）

A 延後進場（第 9 項）：上線當沖空單策略（85g、空族群弱勢、高當沖比開高走低、漲停隔日黑K）同一批訊號，
  比較「09:00 開盤空」和「09:05／09:10／09:20 才空」：
  - 1 分 K（data/research/intraday_1m，2020-03 起，只有熱門股 → 只比有 1 分 K 的那幾筆，同一批交易比較）
  - 延後進場價＝該分鐘那根 K 的開盤（分鐘序 5／10／20；前一根收完才決定＝已算決策延遲）
  - 停損一律昨收 +7.5%：進場前就碰過停損價的不空（記「已噴出」）；進場後碰到就停損；否則收盤回補（日線收盤）
  - 開盤後資訊：09:00→09:10 自己的走勢（開盤後漲 ≥ 1%／−1～+1%／跌 ≤ −1%）分組，看「等 09:10 再決定」能不能挑掉壞的
B 85g 篩選（第 8 項）：現行＝成交值前 30 名、5 日漲 ≥ 8%（前一天漲停不做）、離 20 日線 < 20%、隔天開高 0～3%
  比較：不看 5 日漲幅（只看成交值前 N 名）、5 日漲 4／8／12%、前 10／30／50／100 名、含前一天漲停、不限離 20 日線
成本 0.23%（research_scorecard DT_COST）；樣本分段 2020-22、2023-24、2025+（A）；B 用 research_scorecard 的 PARTS
資料：yahoo_adj（只有 Actions 有）、intraday_1m、data/strategy/daytrade_params.json（上線參數）
輸出：data/research/dt_timing.json、docs/research/dt_timing.md
用法：python scripts/research_dt_timing.py [A] [B]
"""
from __future__ import annotations

import glob
import gzip
import json
import statistics as st
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_scorecard as S  # noqa: E402

OUT = S.DATA / "research" / "dt_timing.json"
DOC = ROOT / "docs" / "research" / "dt_timing.md"
ENTRY = [0, 5, 10, 20]          # 分鐘序（0＝09:00）
STOP = 7.5
PARTS_A = (("2020-22", "2020", "2023"), ("2023-24", "2023", "2025"), ("2025+", "2025", "2100"))
NAMES = {"g85": "85g 開高走低", "gWeak": "空族群弱勢", "dtFade": "高當沖比＋開高走低", "luLock": "漲停隔日黑K（一家主鎖）"}


def signals(P) -> dict:
    out = {"g85": S.sig_g85(P), "gWeak": S.sig_gweak(P)}
    s, since = S.sig_dtfade(P)
    out["dtFade"] = [x for x in s if not since or x[0] >= since]
    s, since = S.sig_lulock(P)
    out["luLock"] = [x for x in s if not since or x[0] >= since]
    return out


def load_1m(need: set) -> dict:
    """{(日期, 代號): (pc, bars)}；bars＝[[分鐘序, 開, 高, 低, 收, 量]]，價格是對前一天收盤 pc 的萬分比"""
    out = {}
    for f in sorted(glob.glob(str(S.DATA / "research" / "intraday_1m" / "*.json.gz"))):
        doc = json.loads(gzip.decompress(Path(f).read_bytes()))
        for k, v in doc.items():
            if not v or not v[1]:
                continue
            d, c = k.split("|")
            if (d, c) in need:
                out[(d, c)] = (v[0], v[1])
    return out


def evaluate(sig_all: dict) -> dict:
    px = S.px()
    need = {}
    for k, sigs in sig_all.items():
        for t, c, i, lo, hi in sigs:
            d = px[c]
            if i + 1 >= len(d) or d[i + 1][0] < "2020-03":
                continue
            r = S.short(d, i, lo, hi)
            if r is None:
                continue
            need.setdefault((d[i + 1][0], c), []).append((k, i))
    M = load_1m(set(need))
    print(f"訊號（2020-03 起、有觸發）{len(need)} 筆，其中有 1 分 K {len(M)} 筆", flush=True)
    rows = []
    for (day, c), lst in need.items():
        if (day, c) not in M:
            continue
        pcm, bars = M[(day, c)]
        if not bars or bars[0][0] != 0:
            continue
        for k, i in lst:
            d = px[c]
            pc, (o1, h1, l1, c1) = d[i][4], d[i + 1][1:5]
            # 1 分 K 價格（萬分比）：對齊日線開盤（第一根 1 分 K 開盤＝日線開盤），避免 1 分 K 的 pc 和日線價格基準不同（還原、除權息）
            b0 = 1 + bars[0][1] / 10000
            P = lambda x: o1 * (1 + x / 10000) / b0  # noqa: E731
            stop = pc * (1 + STOP / 100)
            rec = {"k": k, "d": day, "c": c, "scale": (pcm * b0) / o1 - 1}
            o0 = o1
            for m in ENTRY:
                if m == 0:
                    ent, after = o1, bars
                    ran = False
                else:
                    pre = [b for b in bars if b[0] < m]
                    nb = [b for b in bars if b[0] >= m]
                    if not nb or nb[0][0] > m + 2:
                        rec[m] = None
                        continue
                    ran = any(P(b[2]) >= stop for b in pre)
                    ent, after = P(nb[0][1]), nb
                if ran or ent >= stop:
                    rec[m] = ("ran", None)
                    continue
                hit = any(P(b[2]) >= stop for b in after) if m else h1 >= stop
                ex = stop if hit else c1
                rec[m] = ("stop" if hit else "ok", -(ex / ent - 1) * 100 - S.DT_COST)
            b10 = [b for b in bars if b[0] < 10]
            rec["early"] = (P(b10[-1][4]) / o0 - 1) * 100 if b10 else None
            rows.append(rec)
    return rows


def stats(xs):
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    sd = st.pstdev(xs) if len(xs) > 1 else 0
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100,
            "t": st.mean(xs) / sd * len(xs) ** 0.5 if sd else None}


def part_a(rows) -> dict:
    res = {}
    for k in NAMES:
        R = [r for r in rows if r["k"] == k]
        sc = sorted(abs(r["scale"]) for r in R)
        cell = {"n": len(R), "scaleMed": sc[len(sc) // 2] * 100 if sc else None, "scaleP90": sc[int(len(sc) * 0.9)] * 100 if sc else None}
        for m in ENTRY:
            v = [r.get(m) for r in R]
            cell[f"m{m}"] = {"all": stats([x[1] for x in v if x and x[1] is not None]),
                             "ran": sum(1 for x in v if x and x[0] == "ran"),
                             "stop": sum(1 for x in v if x and x[0] == "stop"),
                             "parts": {pn: stats([r[m][1] for r in R if r.get(m) and r[m][1] is not None and a <= r["d"] < z])
                                       for pn, a, z in PARTS_A}}
        # 開盤後 10 分鐘自己的走勢分組
        grp = {}
        for gn, f in (("開盤後漲 ≥ 1%", lambda e: e >= 1), ("−1%～+1%", lambda e: -1 < e < 1), ("開盤後跌 ≤ −1%", lambda e: e <= -1)):
            G = [r for r in R if r["early"] is not None and f(r["early"])]
            grp[gn] = {"n": len(G),
                       "m0": stats([r[0][1] for r in G if r.get(0) and r[0][1] is not None]),
                       "m10": stats([r[10][1] for r in G if r.get(10) and r[10][1] is not None]),
                       "parts_m10": {pn: stats([r[10][1] for r in G if r.get(10) and r[10][1] is not None and a <= r["d"] < z])
                                     for pn, a, z in PARTS_A}}
        cell["early"] = grp
        res[k] = cell
    return res


def part_b(P) -> list:
    base = dict(P["g85"])
    variants = [("現行（前 30、5 日漲 ≥ 8%、前一天漲停不做、離 20 日線 < 20%）", {})]
    for top in (10, 30, 50, 100):
        variants.append((f"只看成交值前 {top} 名（不看 5 日漲幅）", {"top": top, "run5": -99}))
    for r5 in (4, 12):
        variants.append((f"5 日漲 ≥ {r5}%", {"run5": r5}))
    for top in (10, 50, 100):
        variants.append((f"前 {top} 名、5 日漲 ≥ 8%", {"top": top}))
    variants.append(("含前一天漲停", {"noLimit": 0}))
    variants.append(("不限離 20 日線", {"extMax": 99}))
    out = []
    for name, ch in variants:
        Q = {**P, "g85": {**base, **ch}}
        rep = S.daytrade_report(S.sig_g85(Q), name)
        t = rep.get("trades") or {}
        out.append({"name": name, "params": Q["g85"], "sharpe": rep.get("sharpe"), "avg": t.get("avg"), "win": t.get("win"),
                    "n": t.get("n"), "perYear": rep.get("perYear"), "mdd": rep.get("mdd"), "perYearPct": rep.get("perYearPct"),
                    "parts": {p: v.get("sharpe") for p, v in (rep.get("parts") or {}).items()}})
        print(f"  {name}：夏普 {rep.get('sharpe')}、每筆 {t.get('avg')}、{t.get('n')} 筆", flush=True)
    return out


def f2(x, p=2, sign=True):
    return "—" if x is None else (f"{x:+.{p}f}" if sign else f"{x:.{p}f}")


def report(res):
    L = ["# 當沖空單進場時間與 85g 篩選條件（只測試，不改上線規則）", "",
         f"> `scripts/research_dt_timing.py`・{S.all_days()[-1]}・成本 {S.DT_COST}%・停損昨收 +7.5%・收盤回補", ""]
    if "A" in res:
        L += ["## A 延後進場（1 分 K，2020-03 起，只比有 1 分 K 的同一批交易）", "",
              "- 延後進場價＝該分鐘 K 棒開盤；進場前已漲到昨收 +7.5% 的不空（「已噴出」）。",
              "- 每筆＝扣成本後的報酬 %；t＝每筆平均 ÷ 標準誤（未按日分群，偏樂觀）。", ""]
        for k, cell in res["A"].items():
            L += [f"### {NAMES[k]}（{cell['n']} 筆有 1 分 K）", "",
                  f"- 1 分 K 原始開盤 vs 日線開盤 價差：中位 {f2(cell.get('scaleMed'), 2, False)}%、90 分位 {f2(cell.get('scaleP90'), 2, False)}%（已對齊）", "",
                  "| 進場 | 筆數 | 每筆 | 勝率 | t | 停損筆數 | 已噴出 | 2020-22 | 2023-24 | 2025+ |", "|---|---|---|---|---|---|---|---|---|---|"]
            for m in ENTRY:
                v = cell[f"m{m}"]
                a = v["all"]
                L.append(f"| 09:{m:02d} | {a.get('n', 0)} | {f2(a.get('avg'))}% | {f2(a.get('win'), 0, False)}% | {f2(a.get('t'), 1)} | {v['stop']} | {v['ran']} | "
                         + " | ".join(f"{f2(p.get('avg'))}%（{p.get('n', 0)}）" for p in v["parts"].values()) + " |")
            L += ["", "開盤後 10 分鐘自己的走勢（09:00→09:09 收盤）：", "",
                  "| 分組 | 筆數 | 09:00 開盤空：每筆／勝率 | 09:10 再空：每筆／勝率 | 09:10 再空 分段 2020-22／2023-24／2025+ |", "|---|---|---|---|---|"]
            for gn, g in cell["early"].items():
                L.append(f"| {gn} | {g['n']} | {f2(g['m0'].get('avg'))}%／{f2(g['m0'].get('win'), 0, False)}% | {f2(g['m10'].get('avg'))}%／{f2(g['m10'].get('win'), 0, False)}% | "
                         + "／".join(f"{f2(p.get('avg'))}%（{p.get('n', 0)}）" for p in g["parts_m10"].values()) + " |")
            L.append("")
    if "B" in res:
        L += ["## B 85g 篩選條件（日線，2012 起；隔天開高 0～3% 開盤空）", "",
              "| 版本 | 夏普 | 每筆 | 勝率 | 筆數 | 每年筆數 | 最大回撤 | 每年報酬（佔本金） | 分段夏普 |", "|---|---|---|---|---|---|---|---|---|"]
        for v in res["B"]:
            L.append(f"| {v['name']} | {f2(v['sharpe'], 2, False)} | {f2(v['avg'])}% | {f2(v['win'], 0, False)}% | {v['n']} | {f2(v['perYear'], 0, False)} | "
                     f"{f2(v['mdd'], 1)}% | {f2(v['perYearPct'], 1)}% | " + "／".join(f"{p} {f2(s, 2, False)}" for p, s in v["parts"].items()) + " |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


def main():
    want = set(sys.argv[1:]) or {"A", "B"}
    P = S.params()
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    if "A" in want:
        res["A"] = part_a(evaluate(signals(P)))
    if "B" in want:
        res["B"] = part_b(P)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False, default=float), encoding="utf-8")
    report(res)


if __name__ == "__main__":
    main()
