#!/usr/bin/env python3
"""
漲停隔日：依「開盤區間」看各種籌碼樣態（一家主鎖 vs 分散）的走勢，並用 1 分 K 看路徑（開低會不會先拉高再出貨？）

樣本：research_limitup_lock.rows()（2022～2026/11 收盤鎖漲停、成交 ≥ 1 億，富邦買超前 15 分點）
籌碼樣態（買超前 15 名裡最大一家佔比 top1）：一家主鎖 ≥ 50%（再細分 ≥ 70%）、中間 20～50%、分散 < 20%
開盤區間（隔日開盤相對漲停日收盤）：< −3%、−3～0、0～2、2～4、4～6、6～9、開漲停附近 ≥ 9%
日線：黑K、開→收、開後最高、開後最低、收→收、樣態
1 分 K（data/research/intraday_1m，2025 起約 4 成樣本有）：
  最高點時間（開盤後幾分鐘）、「先拉高再出貨」＝開盤後先漲 ≥ 1.5% 才跌破開盤且收 < 開、
  開盤後 30 分鐘最高、09:30 → 收盤
每格附歷史案例（日期、股票、主鎖分點與佔比、隔日開高低收）
輸出 data/research/limitup_open.json；用法：python scripts/research_limitup_open.py
"""
from __future__ import annotations

import gzip
import json
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_limitup_lock as R  # noqa: E402

DATA = R.DATA
GAPS = [(-99, -3, "開低 <−3%"), (-3, 0, "開低 −3～0%"), (0, 2, "開平 0～2%"), (2, 4, "開高 2～4%"),
        (4, 6, "開高 4～6%"), (6, 9, "開高 6～9%"), (9, 99, "開漲停附近 ≥9%")]
GROUPS = [("一家主鎖≥70%", 0.7, 1.01), ("主鎖50～70%", 0.5, 0.7), ("中間20～50%", 0.2, 0.5), ("分散<20%", 0, 0.2)]


def names() -> dict:
    out = {}
    for f in sorted((DATA / "daily").glob("20*.json"))[-5:]:
        for c, v in json.loads(f.read_text(encoding="utf-8")).get("q", {}).items():
            out[c] = v[0]
    return out


def bars() -> dict:
    out = {}
    for f in sorted((DATA / "research" / "intraday_1m").glob("*.json.gz")):
        for k, v in json.loads(gzip.decompress(f.read_bytes())).items():
            if v and v[1]:
                out[k] = (v[0], {b[0]: b[1:] for b in v[1]})
    return out


def path_stats(pc: float, m: dict):
    """1 分 K（bp 相對漲停日收盤）：(最高點分鐘, 先拉高再出貨?, 開後 30 分最高 %, 09:30→收 %)"""
    ks = sorted(k for k in m if k <= 265)
    if len(ks) < 100:
        return None
    o = m[ks[0]][0]
    p = lambda bp: (1 + bp / 1e4)  # noqa: E731
    hi_t = max(ks, key=lambda k: m[k][1])
    c = m[ks[-1]][3]
    up_first = False
    peak = o
    for k in ks:
        peak = max(peak, m[k][1])
        if m[k][2] < o:   # 跌破開盤
            break
    up_first = (p(peak) / p(o) - 1) * 100 >= 1.5 and c < o and any(m[k][2] < o for k in ks)
    hi30 = (p(max(m[k][1] for k in ks if k < 30)) / p(o) - 1) * 100
    k930 = max(k for k in ks if k <= 30)
    r930 = (p(c) / p(m[k930][3]) - 1) * 100
    return hi_t, up_first, hi30, r930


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
    B = bars()
    nm = names()
    for r in rs:
        d = px[r["code"]]
        i = idx[r["code"]][r["d"]]
        r["d1"] = d[i + 1][0]
        r["lo"] = (d[i + 1][3] / d[i + 1][1] - 1) * 100
        r["name"] = nm.get(r["code"], "")
        r["path"] = path_stats(*B[f"{r['d1']}|{r['code']}"]) if f"{r['d1']}|{r['code']}" in B else None
    out = {}
    for glab, g0, g1 in GROUPS:
        print(f"\n■ {glab}")
        out[glab] = {}
        for a, b, lab in GAPS:
            sub = [r for r in rs if g0 <= r["top1"] < g1 and a <= r["gap"] < b]
            if len(sub) < 15:
                continue
            n = len(sub)
            pat = Counter(r["pat"] for r in sub)
            ps = [r["path"] for r in sub if r["path"]]
            line = (f"  {lab:10s} n{n:>5} 黑K {sum(r['black'] for r in sub) / n * 100:3.0f}% 開→收 {st.mean(r['o2c'] for r in sub):+.2f}%（扣同日 {st.mean(r['ex'] for r in sub):+.2f}）"
                    f" 開後最高 {st.mean(r['hi'] for r in sub):+.1f}% 開後最低 {st.mean(r['lo'] for r in sub):+.1f}% 收→收 {st.mean(r['c2c'] for r in sub):+.2f}%｜"
                    + " ".join(f"{k}{v * 100 // n}%" for k, v in pat.most_common(4)))
            print(line)
            info = {"n": n, "black": round(sum(r["black"] for r in sub) / n * 100), "o2c": round(st.mean(r["o2c"] for r in sub), 2),
                    "ex": round(st.mean(r["ex"] for r in sub), 2), "pat": dict(pat)}
            if len(ps) >= 15:
                hit = [x for x in ps]
                early = sum(1 for x in hit if x[0] < 30) / len(hit) * 100
                upf = sum(1 for x in hit if x[1]) / len(hit) * 100
                print(f"  {'':10s} 1分K n{len(hit)}：最高點在開盤 30 分內 {early:.0f}%、先拉高≥1.5%再跌破開盤收黑 {upf:.0f}%、"
                      f"開後 30 分最高 {st.mean(x[2] for x in hit):+.1f}%、09:30→收 {st.mean(x[3] for x in hit):+.2f}%")
                info.update({"pathN": len(hit), "hiIn30": round(early), "pullThenDump": round(upf), "r930": round(st.mean(x[3] for x in hit), 2)})
            # 案例：最近的 3 筆（優先有 1 分 K）
            cases = sorted(sub, key=lambda r: (r["path"] is not None, r["d"]), reverse=True)[:3]
            info["cases"] = []
            for r in cases:
                top = r.get("topName", "")
                c = (f"{r['d']} {r['name']}{r['code']} 主鎖 {top}（佔 {r['top1'] * 100:.0f}%、主要買超 {r['nMajor']} 家）→ {r['d1']} "
                     f"開 {r['gap']:+.1f}% 高 {r['gap'] + r['hi'] * (1 + r['gap'] / 100):+.1f}% 收 {r['c2c']:+.1f}%（開→收 {r['o2c']:+.1f}%，{r['pat']}"
                     + (f"，最高在 {9 + (r['path'][0]) // 60}:{(r['path'][0]) % 60:02d}" if r["path"] else "") + "）")
                print(f"  {'':10s} 例：{c}")
                info["cases"].append(c)
            out[glab][lab] = info
    (DATA / "research" / "limitup_open.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
