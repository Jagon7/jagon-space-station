#!/usr/bin/env python3
"""
漲停隔日黑K：哪些分點鎖的隔天容易黑K、哪些通常續強？＋把「同一人」的分點合併後重算集中度

同一人（使用者提供：大量鎖漲停時高機率是同一個人）：凱基-台北、凱基-城中、統一（總）、統一-城中、國票-敦北法人、國票-安和、
  富邦證券（總）、群益金鼎（總）、群益金鼎-館前 → 合併成「隔日沖大戶」一個買方
樣本：research_limitup_lock.rows()（2022～2026/11 收盤鎖漲停、成交 ≥ 1 億，富邦買超前 15 分點）
主鎖＝合併後買超最大的買方；佔比＝它佔前 15 大買超合計
① 合併後的集中度 × 開盤區間（同 research_limitup_open.py）
② 各分點當主鎖（佔 ≥ 30%）時的隔日表現：黑K、開→收（扣同日）、跳空、收→收；分 2022-24／2025-26 兩段看是否穩定
③ 隔日沖大戶 vs 其他主鎖
每格附歷史案例；輸出 data/research/limitup_broker.json；用法：python scripts/research_limitup_broker.py
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_limitup_lock as R  # noqa: E402
import research_limitup_open as O  # noqa: E402

DATA = R.DATA
BIG = "隔日沖大戶"
SAME = {"凱基-台北", "凱基-城中", "統一", "統一-城中", "國票-敦北法人", "國票-安和", "富邦證券", "群益金鼎", "群益金鼎-館前"}
MAIN_MIN = 0.3


def merged(buyers):
    """[(名稱, 買超)] → 合併同一人後 [(名稱, 買超)]（大到小）"""
    agg = defaultdict(float)
    for n, v in buyers:
        agg[BIG if n in SAME else n] += v
    return sorted(agg.items(), key=lambda x: -x[1])


def stat(rs):
    n = len(rs)
    if not n:
        return None
    return {"n": n, "black": round(sum(r["black"] for r in rs) / n * 100), "o2c": round(st.mean(r["o2c"] for r in rs), 2),
            "ex": round(st.mean(r["ex"] for r in rs), 2), "gap": round(st.mean(r["gap"] for r in rs), 2),
            "c2c": round(st.mean(r["c2c"] for r in rs), 2)}


def fmt(s):
    return f"n{s['n']:>4} 黑K {s['black']:>3}% 開→收 {s['o2c']:+.2f}%（扣同日 {s['ex']:+.2f}） 跳空 {s['gap']:+.2f}% 收→收 {s['c2c']:+.2f}%" if s else "—"


def case(r):
    return (f"{r['d']} {r['name']}{r['code']} 主鎖 {r['mTop']}（佔 {r['mTop1'] * 100:.0f}%）→ {r['d1']} 開 {r['gap']:+.1f}% 收 {r['c2c']:+.1f}%"
            f"（開→收 {r['o2c']:+.1f}%，{r['pat']}）")


def main():
    rs = [r for r in R.rows() if r["streak"] >= 1]
    byd = defaultdict(list)
    for r in rs:
        byd[r["d"]].append(r)
    for g in byd.values():
        for r in g:
            o = [x["o2c"] for x in g if x is not r]
            r["ex"] = r["o2c"] - st.mean(o) if len(o) >= 2 else 0.0
    px = R.load_px()
    idx = {c: {x[0]: i for i, x in enumerate(d)} for c, d in px.items()}
    nm = O.names()
    for r in rs:
        m = merged(r["buyers"])
        tot = sum(v for _, v in m)
        r["mTop"], r["mTop1"] = m[0][0], m[0][1] / tot
        r["bigShare"] = sum(v for n, v in m if n == BIG) / tot
        d = px[r["code"]]
        r["d1"] = d[idx[r["code"]][r["d"]] + 1][0]
        r["name"] = nm.get(r["code"], "")
    out = {}

    # ① 合併後集中度 × 開盤區間
    print("■ ① 合併「隔日沖大戶」後：主鎖佔比 × 開盤區間（黑K／開→收扣同日）")
    groups = [("主鎖≥70%", 0.7, 1.01), ("50～70%", 0.5, 0.7), ("20～50%", 0.2, 0.5), ("<20%", 0, 0.2)]
    out["merged"] = {}
    print("  " + "開盤".ljust(12) + "".join(g[0].ljust(30) for g in groups))
    for a, b, lab in O.GAPS:
        cells = []
        for glab, g0, g1 in groups:
            s = stat([r for r in rs if g0 <= r["mTop1"] < g1 and a <= r["gap"] < b])
            out["merged"].setdefault(glab, {})[lab] = s
            cells.append((f"n{s['n']} {s['black']}% {s['ex']:+.2f}" if s and s["n"] >= 15 else "—").ljust(30))
        print("  " + lab.ljust(12) + "".join(cells))
    for glab, g0, g1 in groups:
        print(f"  {glab} 全部：{fmt(stat([r for r in rs if g0 <= r['mTop1'] < g1]))}")
    # 合併前 vs 合併後：有多少樣本的集中度被改判
    moved = sum(1 for r in rs if r["mTop1"] >= 0.5 > r["top1"])
    print(f"  合併後才變成「主鎖 ≥50%」的樣本：{moved} 筆")

    # ③ 隔日沖大戶當主鎖 vs 其他
    print("\n■ ③ 主鎖是誰（佔 ≥ 30%）")
    big = [r for r in rs if r["mTop"] == BIG and r["mTop1"] >= MAIN_MIN]
    oth = [r for r in rs if r["mTop"] != BIG and r["mTop1"] >= MAIN_MIN]
    out["big"] = {"big": stat(big), "other": stat(oth)}
    print(f"  隔日沖大戶主鎖：{fmt(stat(big))}")
    print(f"  其他分點主鎖  ：{fmt(stat(oth))}")
    for a, b, lab in O.GAPS:
        sb = stat([r for r in big if a <= r["gap"] < b])
        so = stat([r for r in oth if a <= r["gap"] < b])
        if sb and sb["n"] >= 15:
            print(f"   {lab:10s} 大戶 {fmt(sb)}\n   {'':10s} 其他 {fmt(so)}")
    print("  大戶佔買超比例（不論是不是主鎖）：")
    for lo, hi in ((0, 0.01), (0.01, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)):
        print(f"   {lo * 100:.0f}～{hi * 100:.0f}%：{fmt(stat([r for r in rs if lo <= r['bigShare'] < hi]))}")

    # ② 各分點當主鎖
    print("\n■ ② 各分點當主鎖（佔 ≥ 30%，合併後；n ≥ 40）：依扣同日開→收排序")
    by = defaultdict(list)
    for r in rs:
        if r["mTop1"] >= MAIN_MIN:
            by[r["mTop"]].append(r)
    table = []
    for b, xs in by.items():
        if len(xs) < 40:
            continue
        s = stat(xs)
        s1 = stat([r for r in xs if r["d"] < "2025"])
        s2 = stat([r for r in xs if r["d"] >= "2025"])
        table.append((b, s, s1, s2, xs))
    table.sort(key=lambda t: t[1]["ex"])
    out["brokers"] = []
    for b, s, s1, s2, xs in table:
        stable = s1 and s2 and s1["n"] >= 15 and s2["n"] >= 15 and (s1["ex"] > 0) == (s2["ex"] > 0)
        tag = "（兩段同向）" if stable else ""
        print(f"  {b:12s} {fmt(s)}｜2022-24 {fmt(s1) if s1 else '—'}｜2025-26 {fmt(s2) if s2 else '—'} {tag}")
        ex_cases = sorted(xs, key=lambda r: r["d"], reverse=True)
        black_c = [case(r) for r in ex_cases if r["black"]][:2]
        up_c = [case(r) for r in ex_cases if not r["black"]][:1]
        for c in black_c + up_c:
            print(f"     例：{c}")
        out["brokers"].append({"broker": b, "all": s, "p1": s1, "p2": s2, "stable": bool(stable), "cases": black_c + up_c})
    (DATA / "research" / "limitup_broker.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
