#!/usr/bin/env python3
"""
核實：「中華電（2412）沒來由地相對大盤走強＝主力資金躲進防禦股 → 大盤之後下跌」（Sunnia 文章：2026/10/8 那週 2412 長紅過前高，大盤隔週跌破、一個多月跌 28%）
資料：data/research/yahoo_adj（還原日線，2011 起）、data/research/yahoo/_TWII.json（加權指數）
訊號（第 t 天收盤可知）：
  A 相對強弱：2412 近 20 日報酬 − 加權近 20 日報酬 ≥ X（3／5／8%），且加權在近一年高點 5% 以內（位階偏高）
  B 文章版：2412 收盤創近 250 日新高（過前高）、當週（近 5 日）漲 ≥ 3%（長紅），加權近 20 日漲不到 +2%（指數漲不動），加權在近一年高點 5% 以內
  C 防禦籃子：2412＋3045＋4904（電信三雄）平均同 A
  事件：同一訊號 40 個交易日內只算第一次
看：加權之後 20／60／120 日報酬、60 日內最大跌幅、60 日內跌 ≥ 10% 的機率；和「加權在近一年高點 5% 以內的所有日子」對照
輸出 data/research/cht_signal.json；用法：python scripts/research_cht_signal.py
"""
from __future__ import annotations

import json
import os
import statistics as st
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))


def load_adj(code):
    j = json.loads((DATA / "research" / "yahoo_adj" / f"{code}.json").read_text(encoding="utf-8"))
    return {r[0]: r[6] for r in j["d"] if r[6]}


def main():
    tw = {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    S = {c: load_adj(c) for c in ("2412", "3045", "4904")}
    days = [d for d in sorted(tw) if all(d in S[c] for c in S)]
    T = [tw[d] for d in days]
    P = {c: [S[c][d] for d in days] for c in S}
    n = len(days)
    out = {}

    def fwd(i):
        r = {h: (T[i + h] / T[i] - 1) * 100 for h in (20, 60, 120) if i + h < n}
        if i + 60 < n:
            r["dd60"] = (min(T[i + 1:i + 61]) / T[i] - 1) * 100
        return r

    def near_high(i):
        return T[i] >= max(T[max(0, i - 250):i + 1]) * 0.95

    base = [fwd(i) for i in range(250, n - 60) if near_high(i)]

    def summ(evs):
        if not evs:
            return None
        f = lambda k: [e[k] for e in evs if k in e]  # noqa: E731
        return {"n": len(evs), **{f"r{h}": round(st.mean(f(h)), 2) for h in (20, 60, 120) if f(h)},
                "dd60": round(st.mean(f("dd60")), 2), "p10": round(sum(x <= -10 for x in f("dd60")) / len(f("dd60")) * 100)}

    out["base"] = summ(base)
    print(f"{days[250]}～{days[-1]}；對照（加權在一年高點 5% 內的所有日子）：{out['base']}")

    def run(name, cond):
        evs, last, dates = [], -99, []
        for i in range(250, n - 20):
            if cond(i) and i - last > 40:
                last = i
                evs.append(fwd(i))
                dates.append(days[i])
        s = summ(evs)
        out[name] = {**(s or {}), "dates": dates}
        print(f"{name}：{s}\n   {dates}")

    r20 = lambda x, i, k=20: x[i] / x[i - k] - 1  # noqa: E731
    for X in (0.03, 0.05, 0.08):
        run(f"A 2412 相對加權 20 日強 ≥ {X:.0%}＋高位階", lambda i, X=X: near_high(i) and r20(P["2412"], i) - r20(T, i) >= X)
        run(f"C 電信三雄相對強 ≥ {X:.0%}＋高位階", lambda i, X=X: near_high(i) and st.mean(r20(P[c], i) for c in P) - r20(T, i) >= X)
    run("B 文章版：2412 創 250 日新高＋週漲 ≥ 3%＋加權 20 日 < +2%＋高位階",
        lambda i: near_high(i) and P["2412"][i] >= max(P["2412"][i - 250:i]) and r20(P["2412"], i, 5) >= 0.03 and r20(T, i) < 0.02)
    run("B' 2412 創 250 日新高＋週漲 ≥ 3%（不限大盤）",
        lambda i: P["2412"][i] >= max(P["2412"][i - 250:i]) and r20(P["2412"], i, 5) >= 0.03)
    (DATA / "research" / "cht_signal.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
