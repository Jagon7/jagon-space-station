#!/usr/bin/env python3
"""
85g 開高走低：候選太多（每天 30～40 檔），照 85g 本人的打法（對帳單：334 個交易日裡 326 天只做 1 檔）每天只挑 1～3 檔，要怎麼挑？

候選（同線上 build_85g，參數讀 daytrade_params.json g85）：前一天成交金額前 top 名、前一天漲停或前 5 日漲 ≥ run5%；
隔天開高 gapLo～gapHi% 才做；開盤空、收盤補、漲到昨收 +7.5% 停損（所有策略一律）；成本 0.23%
排序（都是前一天收盤後就知道，08:30 推播前可以算）：
  value 成交金額大→小、p5 近 5 日漲幅大→小、prev 昨天漲幅（漲停優先）、streak 連續漲停天數、ext 收盤離 20 日均線、
  volr 昨天量 ÷ 20 日均量、dt 昨天當沖比（data/research/dt_hist）、small 成交金額小→大
每種排序取每天前 1／2／3 檔（照排序往下，開盤落在區間的才算；最多 k 檔），比每筆淨報酬、勝率、逐年
資料：data/research/yahoo_adj（原始日線 2022 起）、dt_hist
輸出 data/research/85g_pick.json；用法：python scripts/research_85g_pick.py
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import DT_STOP, limit_up  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
COST = 0.23
FROM = "2022-01-01"


def params():
    P = (json.loads((DATA / "strategy" / "daytrade_params.json").read_text(encoding="utf-8")).get("current") or {}).get("g85") or {}
    return {"top": 50, "gapLo": 1.0, "gapHi": 3.0, "run5": 8.0, **P}


def load():
    px = {}
    for f in glob.glob(str(DATA / "research" / "yahoo_adj" / "*.json")):
        j = json.loads(Path(f).read_text(encoding="utf-8"))
        if len(j["code"]) == 4 and j["code"].isdigit() and j["code"][0] != "0":
            px[j["code"]] = j["d"]
    dt = {}
    for f in glob.glob(str(DATA / "research" / "dt_hist" / "20*.json")):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v.get("tw") or v.get("tp"):
                dt[d] = {**(v.get("tw") or {}), **(v.get("tp") or {})}
    return px, dt


def events(px, dt, P):
    """每個（訊號日 t, 股票）：t 收盤後的特徵 ＋ t+1 的結果"""
    byday = defaultdict(list)   # t → [(code, i)]
    for c, d in px.items():
        for i in range(25, len(d) - 1):
            if d[i][0] >= FROM and d[i][4] and d[i][5]:
                byday[d[i][0]].append((c, i))
    out = []
    for t, xs in byday.items():
        xs.sort(key=lambda ci: -(px[ci[0]][ci[1]][4] * px[ci[0]][ci[1]][5]))
        for rank, (c, i) in enumerate(xs[:int(P["top"])], 1):
            d = px[c]
            cl, pc, c5 = d[i][4], d[i - 1][4], d[i - 5][4]
            if not pc or not c5:
                continue
            prev = (cl / pc - 1) * 100
            p5 = (cl / c5 - 1) * 100
            if not (prev >= 9.5 or p5 >= P["run5"]):
                continue
            o1, h1, l1, c1 = d[i + 1][1:5]
            if not o1:
                continue
            gap = (o1 / cl - 1) * 100
            stop = cl * (1 + DT_STOP / 100)
            if o1 >= stop:
                ret, stopped = None, False
            elif h1 >= stop:
                ret, stopped = -(stop / o1 - 1) * 100, True
            else:
                ret, stopped = -(c1 / o1 - 1) * 100, False
            streak, j = 0, i
            while j >= 1 and d[j - 1][4] and abs(d[j][4] - limit_up(d[j - 1][4])) < 0.001 + 1e-6 * d[j][4]:
                streak += 1
                j -= 1
            ma20 = st.mean(x[4] for x in d[i - 19:i + 1])
            v20 = st.mean(x[5] for x in d[i - 20:i]) or 1
            dtr = (dt.get(t) or {}).get(c)
            out.append({"t": t, "d1": d[i + 1][0], "code": c, "rank": rank, "value": cl * d[i][5], "prev": prev, "p5": p5,
                        "streak": streak, "ext": (cl / ma20 - 1) * 100, "volr": d[i][5] / v20,
                        "dt": dtr / d[i][5] * 100 if dtr else None, "gap": gap, "ret": ret, "stopped": stopped})
    return out


SORTS = {
    "value（成交大）": lambda e: -e["value"],
    "small（成交小）": lambda e: e["value"],
    "p5（5 日漲多）": lambda e: -e["p5"],
    "prev（昨漲多）": lambda e: -e["prev"],
    "streak（連板多）": lambda e: (-e["streak"], -e["p5"]),
    "ext（離月線遠）": lambda e: -e["ext"],
    "volr（爆量）": lambda e: -e["volr"],
    "dt（當沖比高）": lambda e: -(e["dt"] or -1),
}


def main():
    P = params()
    px, dt = load()
    ev = events(px, dt, P)
    trig = [e for e in ev if e["ret"] is not None and P["gapLo"] <= e["gap"] < P["gapHi"]]
    years = sorted({e["d1"][:4] for e in ev})
    ndays = len({e["d1"] for e in ev})

    def fmt(xs):
        r = [x["ret"] - COST for x in xs]
        if not r:
            return {"n": 0}
        yr = {y: round(st.mean([x["ret"] - COST for x in xs if x["d1"][:4] == y] or [0]), 2) for y in years}
        return {"n": len(r), "net": round(st.mean(r), 2), "win": round(sum(v > 0 for v in r) / len(r) * 100), "perDay": round(len(r) / ndays, 2),
                "stop": round(sum(x["stopped"] for x in xs) / len(xs) * 100), "years": yr}

    out = {"params": P, "from": FROM, "days": ndays, "all": fmt(trig), "pick": {}}
    a = out["all"]
    print(f"參數 {P}｜{ndays} 天｜候選每天約 {len(ev) / ndays:.1f} 檔、開在區間 {len(trig) / ndays:.1f} 檔")
    print(f"全部照做：n{a['n']} 每筆淨 {a['net']:+.2f}% 勝 {a['win']}% 停損 {a['stop']}%｜" + " ".join(f"{y}:{v:+.2f}" for y, v in a["years"].items()))
    byd = defaultdict(list)
    for e in trig:
        byd[e["d1"]].append(e)
    for name, key in SORTS.items():
        for k in (1, 2, 3):
            xs = [e for d, es in byd.items() for e in sorted(es, key=key)[:k]]
            r = fmt(xs)
            out["pick"][f"{name}|{k}"] = r
            print(f"  {name:12s} 前 {k}：n{r['n']:>5} 淨 {r['net']:+.2f}% 勝 {r['win']}% 停損 {r['stop']}%｜" + " ".join(f"{y}:{v:+.2f}" for y, v in r["years"].items()))
    # 單一特徵分組（看方向）
    print("■ 單一特徵分組（開在區間的全部）")
    for name, k, edges in (("p5", "p5", [-99, 10, 15, 20, 30, 999]), ("prev", "prev", [-99, 3, 7, 9.5, 99]), ("streak", "streak", [0, 1, 2, 3, 99]),
                           ("ext", "ext", [-99, 10, 20, 30, 999]), ("volr", "volr", [0, 1, 2, 3, 999]), ("rank", "rank", [1, 6, 11, 21, 31, 51]),
                           ("dt", "dt", [0, 30, 40, 50, 60, 101])):
        row = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            r = fmt([e for e in trig if e[k] is not None and lo <= e[k] < hi])
            if r["n"]:
                row.append(f"{lo:g}～{hi:g}: n{r['n']} {r['net']:+.2f}%")
        print(f"  {name:6s} " + "｜".join(row))
    (DATA / "research" / "85g_pick.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
