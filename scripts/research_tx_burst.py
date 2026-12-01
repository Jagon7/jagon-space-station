#!/usr/bin/env python3
"""
台指期盤中「短時間急殺／急拉 → 順勢突破」研究（例：2026/12/1 11:00 起急殺）

訊號（09:15～12:30，每個方向一天只取第一次）：
  急殺：收盤價比「最近 W 分鐘最高價」低 ≥ k × ATR20，且創今天日盤新低（往下突破）→ 下一根開盤做空
  急拉：鏡像（比最近 W 分鐘最低高 ≥ k × ATR 且創今天新高）→ 做多
  ATR20＝前 20 天日盤振幅平均
出場：停損 s × ATR（進場後跟著最有利價移動＝移動停損），13:30 平倉
加碼：每再往有利方向走 a × ATR 加 1 口（最多 3 口），全部共用移動停損
先看「訊號後 15／30／60 分鐘、到收盤」的平均延續（ATR 單位），再看交易損益（扣 3 點／口）
分段：2020-22／2023-24／2025+（2020-22 挑參數，後兩段驗證）
輸出 data/research/tx_burst.json；用法：python scripts/research_tx_burst.py
"""
from __future__ import annotations

import itertools
import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_regime as rr  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
START, LAST_ENTRY, EXIT = 30, 225, 285   # 09:15、12:30、13:30
COST = 3.0


def part_of(d: str) -> str:
    return "2020-22" if d < "2023" else "2023-24" if d < "2025" else "2025+"


def burst(bars: dict, atr: float, W: int, k: float, need_new: bool, side: int):
    """回傳第一個訊號分鐘 m（side −1＝急殺、+1＝急拉）或 None"""
    ms = sorted(bars)
    lo_day = hi_day = None
    for m in ms:
        o, h, lo, c = bars[m][:4]
        if m >= START and m <= LAST_ENTRY:
            win = [bars[x] for x in range(m - W + 1, m + 1) if x in bars]
            if side < 0:
                ref = max(x[1] for x in win)
                if ref - c >= k * atr and (not need_new or lo < lo_day):
                    return m
            else:
                ref = min(x[2] for x in win)
                if c - ref >= k * atr and (not need_new or h > hi_day):
                    return m
        lo_day = lo if lo_day is None else min(lo_day, lo)
        hi_day = h if hi_day is None else max(hi_day, h)
    return None


def trade(bars: dict, m0: int, d: int, atr: float, s: float, a: float, maxlots: int):
    """m0 收盤成立 → m0+1 開盤進場；移動停損 s×ATR；每走 a×ATR 加 1 口；回傳 (總點數, 口數, 出場分鐘)"""
    ms = [m for m in sorted(bars) if m > m0 and m <= EXIT]
    if not ms:
        return None
    e = bars[ms[0]][0]
    lots, best = [e], e
    stop = e - d * s * atr
    nxt = e + d * a * atr if a else None
    for m in ms:
        o, h, lo, c = bars[m][:4]
        adv, bad = (h, lo) if d > 0 else (lo, h)
        # 先檢查停損（保守）
        if (bad - stop) * d <= 0:
            px = o if (o - stop) * d <= 0 else stop
            return sum((px - x) * d for x in lots) - COST * len(lots), len(lots), m
        while nxt is not None and len(lots) < maxlots and (adv - nxt) * d >= 0:
            lots.append(nxt)
            nxt += d * a * atr
        best = max(best, adv) if d > 0 else min(best, adv)
        stop = best - d * s * atr if (best - d * s * atr - stop) * d > 0 else stop
        if m == ms[-1] or m >= EXIT:
            return sum((c - x) * d for x in lots) - COST * len(lots), len(lots), m
    return None


def main():
    day = rr.load_dir(DATA / "futures" / "day")
    dates = sorted(d for d, b in day.items() if len(b) >= 250)
    hist, atr = [], {}
    for d in dates:
        b = day[d]
        if len(hist) >= 20:
            atr[d] = st.mean(hist[-20:])
        hist.append(max(x[1] for x in b.values()) - min(x[2] for x in b.values()))
    dates = [d for d in dates if d in atr]
    print(f"{dates[0]}～{dates[-1]}，{len(dates)} 天")

    # ---------- ① 延續性：訊號後的走勢（ATR 單位，順訊號方向為正）----------
    out = {"follow": [], "trade": []}
    print("■ 急殺／急拉後的延續（順方向為正，ATR 單位）")
    for W, k, need in itertools.product((5, 10, 15, 30), (0.15, 0.2, 0.25, 0.3, 0.4), (True, False)):
        for side in (-1, 1):
            fw = defaultdict(lambda: defaultdict(list))
            for d in dates:
                b = day[d]
                m = burst(b, atr[d], W, k, need, side)
                if m is None:
                    continue
                c0 = b[m][3]
                for h_, lab in ((15, "15m"), (30, "30m"), (60, "60m"), (999, "close")):
                    t = min(m + h_, EXIT)
                    t = max(x for x in b if x <= t)
                    fw[part_of(d)][lab].append((b[t][3] - c0) * side / atr[d])
            row = {"W": W, "k": k, "newHL": need, "side": "急殺" if side < 0 else "急拉",
                   "parts": {p: {"n": len(v["close"]), **{lab: round(st.mean(x), 3) for lab, x in v.items()}} for p, v in sorted(fw.items())}}
            out["follow"].append(row)
    for side in ("急殺", "急拉"):
        rows = [r for r in out["follow"] if r["side"] == side and r["newHL"]]
        rows.sort(key=lambda r: -r["parts"].get("2020-22", {}).get("close", -9))
        print(f"  {side}（創新低／新高），依 2020-22 到收盤延續排序前 8：")
        for r in rows[:8]:
            print(f"    W{r['W']:>2} k{r['k']:.2f}：" + "｜".join(
                f"{p} n{v['n']} 15m {v['15m']:+.3f} 30m {v['30m']:+.3f} 60m {v['60m']:+.3f} 收 {v['close']:+.3f}" for p, v in r["parts"].items()))

    # ---------- ② 交易：移動停損＋加碼 ----------
    print("■ 交易（點／筆、扣 3 點／口）")
    grid = itertools.product((5, 10, 15, 30), (0.2, 0.25, 0.3, 0.4), (0.15, 0.25, 0.4), (0, 0.1, 0.2), (-1, 1, 0))
    for W, k, s, a, side in grid:
        per = defaultdict(list)
        for d in dates:
            b = day[d]
            for sd in ((-1, 1) if side == 0 else (side,)):
                m = burst(b, atr[d], W, k, True, sd)
                if m is None:
                    continue
                t = trade(b, m, sd, atr[d], s, a, 3 if a else 1)
                if t:
                    per[part_of(d)].append(t[0])
        if not per:
            continue
        out["trade"].append({"W": W, "k": k, "s": s, "a": a, "side": {-1: "急殺", 1: "急拉", 0: "雙向"}[side],
                             "parts": {p: {"n": len(v), "avg": round(st.mean(v), 1), "win": round(sum(x > 0 for x in v) / len(v) * 100),
                                           "perDay": round(sum(v) / sum(part_of(d) == p for d in dates), 2)} for p, v in sorted(per.items())}})
    ok = [r for r in out["trade"] if len(r["parts"]) == 3 and all(v["avg"] > 0 for v in r["parts"].values())]
    print(f"  三段都賺的設定：{len(ok)}／{len(out['trade'])}")
    for side in ("急殺", "急拉", "雙向"):
        rows = sorted((r for r in out["trade"] if r["side"] == side and len(r["parts"]) == 3), key=lambda r: -r["parts"]["2020-22"]["perDay"])
        print(f"  {side}，依 2020-22 每天點數排序前 10：")
        for r in rows[:10]:
            print(f"    W{r['W']:>2} k{r['k']:.2f} 停損{r['s']:.2f} 加碼{r['a']:.1f}：" + "｜".join(
                f"{p} n{v['n']} {v['avg']:+.1f}點 勝{v['win']}% {v['perDay']:+.2f}/天" for p, v in r["parts"].items()))
    (DATA / "research" / "tx_burst.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
