#!/usr/bin/env python3
"""
漲停隔日黑K：鎖漲停的人（買超分點）越分散／越多、鎖的張數佔隔日量越大 → 隔日越容易黑K？是先拉高再黑K還是別的樣態？

資料：
  data/research/limitup_brokers/<YYYY>.json（fetch_limitup_brokers.py：鎖漲停當天買超／賣超前 15 名分點，只有張數）
  data/research/yahoo_adj（原始日線：當天量、隔日開高低收量）
「鎖漲停的人」近似：鎖漲停（收＝高＝漲停價）當天的買超分點；主要買超＝買超 ≥ max(當天量 MAJOR_PCT%, MAJOR_MIN 張)
指標（t＝漲停日，皆 t 收盤後可知，除了「佔隔日實際量」只做事後對照）：
  nMajor     主要買超分點家數（越多＝越多不同人鎖）
  top1, top5 前 1／前 5 大買超佔「前 15 大買超合計」比例（越低＝越分散）
  lockPct    前 15 大買超合計 ÷ 當天成交量（%）（鎖的張數相對流動性）
  lockNext   前 15 大買超合計 ÷ 隔日實際成交量（%）（事後對照：出場壓力）
  sellPct    前 15 大賣超合計 ÷ 當天成交量（漲停日有人在倒＝籌碼鬆動）
  streak     連續漲停第幾天；value 成交金額（億）
隔日（t+1）：gap 開盤跳空、o2c 開盤→收盤、c2c 收盤→收盤、hi 最高相對開盤、黑K＝收 < 開
  樣態：一字鎖（開＝高＝低＝漲停）、拉高黑K（開後最高 ≥ +2% 再收 < 開）、開高走低（開 > 0、無明顯拉高、收 < 開）、
        開低走低（開 ≤ 0、收 < 開）、開高走高／開低走高（收 ≥ 開）
輸出 data/research/limitup_lock.json；用法：python scripts/research_limitup_lock.py
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
sys.path.insert(0, str(ROOT / "scripts"))
from build_strategy import limit_up  # noqa: E402

MAJOR_PCT, MAJOR_MIN = 1.0, 20
PULL = 2.0   # 拉高黑K：開盤後最高至少再漲 2%


def load_px() -> dict:
    px = {}
    for f in (DATA / "research" / "yahoo_adj").glob("*.json"):
        j = json.loads(f.read_text(encoding="utf-8"))
        if len(j["code"]) == 4 and j["code"].isdigit():
            px[j["code"]] = j["d"]
    return px


def pattern(o, h, lo, c, pc, lu):
    if abs(o - lu) < 1e-6 and abs(h - lu) < 1e-6 and abs(lo - lu) < 1e-6:
        return "一字鎖"
    if c < o:
        if (h / o - 1) * 100 >= PULL:
            return "拉高黑K"
        return "開高走低" if o > pc else "開低走低"
    return "開高走高" if o > pc else "開低走高"


def rows() -> list[dict]:
    px = load_px()
    idx = {c: {r[0]: i for i, r in enumerate(d)} for c, d in px.items()}
    out = []
    for f in sorted((DATA / "research" / "limitup_brokers").glob("*.json")):
        for key, rec in json.loads(f.read_text(encoding="utf-8")).items():
            if rec.get("none"):
                continue
            d, code = key.split("|")
            if code not in idx or d not in idx[code]:
                continue
            i = idx[code][d]
            dd = px[code]
            if i + 1 >= len(dd) or i < 1:
                continue
            _, o, h, lo, c, v = dd[i][:6]
            _, o1, h1, l1, c1, v1 = dd[i + 1][:6]
            vol, vol1 = v / 1000, v1 / 1000
            if not vol or not vol1 or not o1:
                continue
            buys = [x for x in rec.get("b", []) if x[4] > 0]
            sells = [x for x in rec.get("s", []) if x[4] > 0]
            tot = sum(x[4] for x in buys)
            if tot <= 0:
                continue
            nets = sorted((x[4] for x in buys), reverse=True)
            major = [x for x in nets if x >= max(vol * MAJOR_PCT / 100, MAJOR_MIN)]
            streak = 0
            j = i
            while j >= 1 and abs(dd[j][4] - limit_up(dd[j - 1][4])) < 0.001 + 1e-6 * dd[j][4]:
                streak += 1
                j -= 1
            lu1 = limit_up(c)
            out.append({
                "buyers": [(x[0], x[4]) for x in buys],
                "topName": max(buys, key=lambda x: x[4])[0],
                "d": d, "code": code, "value": round(v * c / 1e8, 2), "streak": streak,
                "nMajor": len(major), "top1": nets[0] / tot, "top5": sum(nets[:5]) / tot,
                "lockPct": tot / vol * 100, "lockNext": tot / vol1 * 100, "sellPct": sum(x[4] for x in sells) / vol * 100,
                "volRatio": vol1 / vol,
                "gap": (o1 / c - 1) * 100, "o2c": (c1 / o1 - 1) * 100, "c2c": (c1 / c - 1) * 100,
                "hi": (h1 / o1 - 1) * 100, "black": c1 < o1, "pat": pattern(o1, h1, l1, c1, c, lu1),
            })
    return out


PARTS = ("2022", "2023", "2024", "2025", "2026")


def part(d):
    return d[:4]


def summarize(rs: list[dict]) -> dict:
    n = len(rs)
    if not n:
        return {"n": 0}
    pc = Counter(r["pat"] for r in rs)
    return {"n": n, "black": round(sum(r["black"] for r in rs) / n * 100, 1), "o2c": round(st.mean(r["o2c"] for r in rs), 2),
            "ex": round(st.mean(r["ex"] for r in rs), 2),
            "gap": round(st.mean(r["gap"] for r in rs), 2), "c2c": round(st.mean(r["c2c"] for r in rs), 2),
            "hi": round(st.mean(r["hi"] for r in rs), 2), "pat": {k: round(v / n * 100) for k, v in pc.most_common()}}


def bins(rs, key, edges):
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        sub = [r for r in rs if lo <= r[key] < hi]
        out.append((f"{lo:g}～{hi:g}", summarize(sub), {p: summarize([r for r in sub if part(r["d"]) == p]) for p in PARTS}))
    return out


def show(title, res):
    print(f"■ {title}")
    for lab, s, parts in res:
        if not s["n"]:
            continue
        pp = "｜".join(f"{p} n{v['n']} 黑K{v['black']:.0f}% {v['ex']:+.2f}" for p, v in parts.items() if v["n"])
        pat = " ".join(f"{k}{v}%" for k, v in s["pat"].items())
        print(f"  {lab:>10}: n{s['n']:>5} 黑K {s['black']:>5}% 開→收 {s['o2c']:+.2f}%（扣同日 {s['ex']:+.2f}） 跳空 {s['gap']:+.2f}% 收→收 {s['c2c']:+.2f}% 開後最高 {s['hi']:+.2f}%｜{pat}")
        print(f"  {'':>10}  {pp}")


def main():
    rs = [r for r in rows() if r["streak"] >= 1]
    # 控制大盤：減掉同一天其他漲停股的平均開→收（當天至少 3 檔）
    byd = defaultdict(list)
    for r in rs:
        byd[r["d"]].append(r)
    for d, g in byd.items():
        for r in g:
            others = [x["o2c"] for x in g if x is not r]
            r["ex"] = r["o2c"] - st.mean(others) if len(others) >= 2 else 0.0
    # 漲停常客：只用 2022-23 統計「當主要買超」的次數，套用到 2024 之後（避免用到未來）
    cnt = Counter()
    for r in rs:
        if r["d"] < "2024":
            vol = r["lockPct"] and sum(v for _, v in r["buyers"]) / r["lockPct"] * 100
            for name, v in r["buyers"]:
                if v >= max(vol * MAJOR_PCT / 100, MAJOR_MIN):
                    cnt[name] += 1
    regulars = {n for n, c in cnt.most_common(30)}
    print("漲停常客（2022-23 當主要買超次數前 30）：" + "、".join(f"{n}{c}" for n, c in cnt.most_common(30)))
    for r in rs:
        tot = sum(v for _, v in r["buyers"])
        r["regShare"] = sum(v for n, v in r["buyers"] if n in regulars) / tot * 100 if tot else 0
    print(f"樣本 {len(rs)}（{min(r['d'] for r in rs)}～{max(r['d'] for r in rs)}）")
    out = {"all": summarize(rs)}
    print("全部：", out["all"])
    first = [r for r in rs if r["streak"] == 1]
    specs = [("主要買超分點家數（越多＝越多人鎖）", "nMajor", [0, 2, 4, 6, 8, 11, 16]),
             ("前 1 大買超佔比（越低＝越分散）", "top1", [0, 0.2, 0.3, 0.4, 0.5, 0.7, 1.01]),
             ("前 5 大買超佔比", "top5", [0, 0.6, 0.7, 0.8, 0.9, 1.01]),
             ("前 15 大買超 ÷ 當天量 %（鎖的量）", "lockPct", [0, 20, 30, 40, 50, 70, 1000]),
             ("前 15 大買超 ÷ 隔日實際量 %（事後：出場壓力）", "lockNext", [0, 10, 20, 30, 50, 80, 10000]),
             ("前 15 大賣超 ÷ 當天量 %（漲停日倒貨）", "sellPct", [0, 10, 20, 30, 50, 1000]),
             ("連續漲停天數", "streak", [1, 2, 3, 4, 99]),
             ("漲停常客佔買超 %（2024 起才算樣本外）", "regShare", [0, 20, 40, 60, 80, 101])]
    for title, key, edges in specs:
        res = bins([r for r in rs if r["d"] >= "2024"] if key == "regShare" else rs, key, edges)
        show(title, res)
        out[key] = [(a, b, c) for a, b, c in res]
    print("■ 只看第一根漲停（排除連板）")
    for title, key, edges in specs[:5]:
        res = bins(first, key, edges)
        show("首板・" + title, res)
        out["first_" + key] = [(a, b, c) for a, b, c in res]
    # 交叉：分散 × 鎖量大
    print("■ 交叉：家數 × 鎖量（前 15 買超 ÷ 當天量）")
    cross = {}
    for nl, nh in ((0, 4), (4, 8), (8, 99)):
        for ll, lh in ((0, 30), (30, 50), (50, 1000)):
            s = summarize([r for r in rs if nl <= r["nMajor"] < nh and ll <= r["lockPct"] < lh])
            cross[f"{nl}-{nh}|{ll}-{lh}"] = s
            if s["n"]:
                print(f"  家數 {nl}～{nh} 鎖量 {ll}～{lh}%: n{s['n']} 黑K {s['black']}% 開→收 {s['o2c']:+.2f}% 跳空 {s['gap']:+.2f}%")
    out["cross"] = cross
    for r in rs:
        r.pop("buyers", None)
    (DATA / "research" / "limitup_lock.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
