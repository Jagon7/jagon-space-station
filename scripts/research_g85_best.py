#!/usr/bin/env python3
"""
85g 最佳篩選（2026-12-19 使用者：「給我最好的，檔數不一定要多，但勝率高、回撤少」；只測試，不改上線參數）

現行：成交值前 30 名、5 日漲 ≥ 8%、前一天漲停不做、離 20 日線 < 20%、隔天開高 0～3%（data/strategy/daytrade_params.json）
候選（看結果前寫死，全部組合 900 種）：
  成交值前 N 名：10／20／30／50／100
  5 日漲幅 ≥：4／8／12 %
  離 20 日線 <：15／20／不限
  隔天開高：0～3／1～3／0～2／0～1.5 %
  額外條件：無／昨量縮（量 < 前 5 日均量）／昨收黑K（收 < 開）／昨上影 ≥ 2%（佔昨收前一天收盤）／昨漲 ≥ 5%
  前一天漲停一律不做（同現行）
回測：日線（data/research/yahoo_adj，2012 起），開盤空、收盤補、停損昨收 +7.5%、成本 0.23%（research_scorecard.short／_dt_rep，同策略總表口徑）
樣本內 2012～2022、樣本外 2023 起
選法（看結果前寫死）：樣本內每年 ≥ 20 筆、勝率 ≥ 現行樣本內勝率 的組合裡，挑「樣本內 年化報酬 ÷ |最大回撤|」最大者；樣本外只驗證
另外用 1 分 K（2020-03 起，熱門股）檢查 09:01／09:05 進場（使用者已同意改成 09:01～09:05 放空）
輸出：data/research/g85_best.json、docs/research/g85_best.md
用法：python scripts/research_g85_best.py
"""
from __future__ import annotations

import itertools
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import research_dt_timing as TM  # noqa: E402
import research_scorecard as S  # noqa: E402

OUT = S.DATA / "research" / "g85_best.json"
DOC = ROOT / "docs" / "research" / "g85_best.md"
CUT = "2023-01-01"
TOPS = (10, 20, 30, 50, 100)
RUN5 = (4, 8, 12)
EXT = (15, 20, 99)
GAPS = ((0, 3), (1, 3), (0, 2), (0, 1.5))
EXTRA = {"無": lambda f: True, "昨量縮": lambda f: f["vr"] is not None and f["vr"] < 1,
         "昨收黑K": lambda f: f["black"], "昨上影 ≥ 2%": lambda f: f["up"] >= 2, "昨漲 ≥ 5%": lambda f: f["prev"] >= 5}


def pool():
    px = S.px()
    out = []
    for t, xs in S.by_day().items():
        xs = sorted(xs, key=lambda ci: -(px[ci[0]][ci[1]][4] * px[ci[0]][ci[1]][5]))[:max(TOPS)]
        for rank, (c, i) in enumerate(xs, 1):
            d = px[c]
            if i + 1 >= len(d):
                continue
            o, h, cl, v, pc, c5 = d[i][1], d[i][2], d[i][4], d[i][5], d[i - 1][4], d[i - 5][4]
            prev, p5 = (cl / pc - 1) * 100, (cl / c5 - 1) * 100
            if abs(prev) > 11 or prev >= 9.5 or p5 < min(RUN5):
                continue
            r = S.short(d, i, -99, 99)
            if r is None:
                continue
            v5 = [x[5] for x in d[i - 5:i] if x[5]]
            out.append({"t": t, "c": c, "i": i, "d1": d[i + 1][0], "rank": rank, "prev": prev, "p5": p5,
                        "ext": (cl / st.mean(x[4] for x in d[i - 19:i + 1]) - 1) * 100,
                        "gap": (d[i + 1][1] / cl - 1) * 100, "vr": v / st.mean(v5) if v5 else None,
                        "black": cl < o, "up": (h - max(o, cl)) / pc * 100, "ret": r[0], "stop": r[1]})
    return out


def rep(rows, name):
    trades, byd = [], defaultdict(list)
    for r in rows:
        trades.append({"in": r["d1"], "out": r["d1"], "ret": r["ret"] / 100, "hold": 0, "code": r["c"], "stopped": r["stop"]})
        byd[r["d1"]].append(r["ret"])
    return S._dt_rep(trades, byd, name)


def brief(R):
    if not R or not R.get("trades"):
        return None
    t = R["trades"]
    return {"n": t["n"], "perYear": R.get("perYear"), "avg": t["avg"], "win": t["win"], "sharpe": R.get("sharpe"),
            "mdd": R.get("mdd"), "mddDays": R.get("mddDays"), "perYearPct": R.get("perYearPct"), "stopRate": R.get("stopRate"),
            "cap": (R.get("capital") or 0) / 100, "perDay": R.get("perDay"), "yearly": R.get("yearly"),
            "lossStreak": t.get("lossStreak"), "worst": t.get("worst"), "payoff": t.get("payoff")}


def onem(rows):
    """1 分 K：09:01／09:05 進場（2020-03 起有 1 分 K 的那幾筆）"""
    need = {(r["d1"], r["c"]) for r in rows if r["d1"] >= "2020-03"}
    M = TM.load_1m(need)
    px = S.px()
    res = {1: [], 5: []}
    for r in rows:
        k = (r["d1"], r["c"])
        if k not in M:
            continue
        bars = M[k][1]
        if not bars or bars[0][0] != 0:
            continue
        d = px[r["c"]]
        pc, (o1, h1, l1, c1) = d[r["i"]][4], d[r["i"] + 1][1:5]
        b0 = 1 + bars[0][1] / 10000
        P = lambda x: o1 * (1 + x / 10000) / b0  # noqa: E731
        stop = pc * (1 + TM.STOP / 100)
        for m in res:
            pre = [b for b in bars if b[0] < m]
            nb = [b for b in bars if b[0] >= m]
            if not nb or nb[0][0] > m + 2 or any(P(b[2]) >= stop for b in pre):
                continue
            ent = P(nb[0][1])
            if ent >= stop:
                continue
            hit = any(P(b[2]) >= stop for b in nb)
            res[m].append((r["d1"], -((stop if hit else c1) / ent - 1) * 100 - S.DT_COST))
    out = {}
    for m, xs in res.items():
        for seg, f in (("2020-03～2022", lambda d: d < CUT), ("2023+", lambda d: d >= CUT)):
            v = [x for d, x in xs if f(d)]
            out[f"{m}|{seg}"] = {"n": len(v), "avg": st.mean(v) if v else None, "win": sum(x > 0 for x in v) / len(v) * 100 if v else None}
    return out


def main():
    P = S.params()["g85"]
    POOL = pool()
    print(f"候選池 {len(POOL)} 筆", flush=True)
    res = []
    cur_key = None
    for top, r5, ext, gp, ex in itertools.product(TOPS, RUN5, EXT, GAPS, EXTRA):
        f = EXTRA[ex]
        rows = [r for r in POOL if r["rank"] <= top and r["p5"] >= r5 and r["ext"] < ext and gp[0] <= r["gap"] < gp[1] and f(r)]
        if len(rows) < 50:
            continue
        name = f"前 {top}、5 日漲 ≥ {r5}%、離 20 日線 < {'不限' if ext == 99 else str(ext) + '%'}、開高 {gp[0]}～{gp[1]}%、{ex}"
        IS = brief(rep([r for r in rows if r["d1"] < CUT], name))
        OS = brief(rep([r for r in rows if r["d1"] >= CUT], name))
        ALL = brief(rep(rows, name))
        if not IS or not OS:
            continue
        x = {"name": name, "top": top, "run5": r5, "ext": ext, "gap": gp, "extra": ex, "IS": IS, "OOS": OS, "all": ALL}
        x["score"] = IS["perYearPct"] / abs(IS["mdd"]) if IS["mdd"] else None
        if top == int(P["top"]) and r5 == P["run5"] and ext == P["extMax"] and tuple(gp) == (P["gapLo"], P["gapHi"]) and ex == "無":
            cur_key = name
        res.append(x)
    cur = next(x for x in res if x["name"] == cur_key)
    ok = [x for x in res if x["IS"]["perYear"] >= 20 and x["IS"]["win"] >= cur["IS"]["win"] and x["score"] is not None]
    ok.sort(key=lambda x: -x["score"])
    best = ok[0]
    for x in (cur, best):
        rows = [r for r in POOL if r["rank"] <= x["top"] and r["p5"] >= x["run5"] and r["ext"] < x["ext"] and x["gap"][0] <= r["gap"] < x["gap"][1] and EXTRA[x["extra"]](r)]
        x["onem"] = onem(rows)
        x["cases"] = sorted(({"d": r["d1"], "c": r["c"], "ret": r["ret"]} for r in rows if r["d1"] >= "2025"), key=lambda z: z["d"])[-10:]
    # 穩健度：最佳組合的鄰居（只改一個條件）樣本外表現
    res_sorted_win = sorted([x for x in res if x["IS"]["perYear"] >= 20], key=lambda x: -x["IS"]["win"])[:10]
    OUT.write_text(json.dumps({"cut": CUT, "current": cur, "best": best, "top10": ok[:10], "topWinIS": res_sorted_win, "nVariants": len(res), "nOk": len(ok)},
                              ensure_ascii=False, default=float), encoding="utf-8")

    f2 = lambda v, p=2: "—" if v is None else f"{v:+.{p}f}"  # noqa: E731
    row = lambda x, s: (f"{x[s]['n']} | {x[s]['perYear']:.0f} | {f2(x[s]['avg'])}% | {x[s]['win']:.1f}% | {f2(x[s]['sharpe'])} | "  # noqa: E731
                        f"{f2(x[s]['mdd'], 1)}% | {x[s]['mddDays']} | {f2(x[s]['perYearPct'], 1)}% | {x[s]['stopRate']:.1f}% | {x[s]['cap']:.0f}")
    hdr = "| 組合 | 段 | 筆數 | 每年筆數 | 每筆 | 勝率 | 夏普 | 最大回撤 | 最長回撤天 | 年化（佔本金） | 停損率 | 本金（檔） |\n|---|---|---|---|---|---|---|---|---|---|---|---|"
    L = ["# 85g 最佳篩選（勝率高、回撤少；只測試）", "",
         f"> `scripts/research_g85_best.py`・日線 2012 起・開盤空、收盤補・停損昨收 +7.5%・成本 {S.DT_COST}%・樣本內 < {CUT} ≤ 樣本外",
         f"> 900 種組合（看結果前寫死），有效 {len(res)} 種；選法：樣本內每年 ≥ 20 筆、勝率 ≥ 現行，挑樣本內「年化 ÷ |最大回撤|」最大；符合 {len(ok)} 種。", "",
         "## 現行 vs 最佳", "", hdr]
    for tag, x in (("現行", cur), ("最佳", best)):
        for s, sn in (("IS", "樣本內"), ("OOS", "樣本外"), ("all", "全期")):
            L.append(f"| {tag}：{x['name']} | {sn} | {row(x, s)} |")
    L += ["", "1 分 K 延後進場（2020-03 起有 1 分 K 的筆數）：", "", "| 組合 | 進場 | 2020-03～2022 筆數／每筆／勝率 | 2023+ 筆數／每筆／勝率 |", "|---|---|---|---|"]
    for tag, x in (("現行", cur), ("最佳", best)):
        for m in (1, 5):
            a, b = x["onem"][f"{m}|2020-03～2022"], x["onem"][f"{m}|2023+"]
            L.append(f"| {tag} | 09:{m:02d} | {a['n']}／{f2(a['avg'])}%／{f2(a['win'], 0)}% | {b['n']}／{f2(b['avg'])}%／{f2(b['win'], 0)}% |")
    L += ["", "## 樣本內排名前 10（看樣本外是否一樣好）", "", hdr]
    for x in ok[:10]:
        L.append(f"| {x['name']}（分數 {x['score']:.2f}） | 樣本內 | {row(x, 'IS')} |")
        L.append(f"| 〃 | 樣本外 | {row(x, 'OOS')} |")
    L += ["", "## 只看樣本內勝率最高 10 個（每年 ≥ 20 筆）", "", hdr]
    for x in res_sorted_win:
        L.append(f"| {x['name']} | 樣本內 | {row(x, 'IS')} |")
        L.append(f"| 〃 | 樣本外 | {row(x, 'OOS')} |")
    L += ["", "## 最佳組合逐年（佔本金 %）", "", " ".join(f"{y} {v:+.1f}" for y, v in (best['all']['yearly'] or {}).items()), "",
          "## 最佳組合 2025 起最近 10 筆", "", "| 日期 | 代號 | 每筆 % |", "|---|---|---|"]
    for c in best["cases"]:
        L.append(f"| {c['d']} | {c['c']} | {c['ret']:+.2f} |")
    DOC.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
