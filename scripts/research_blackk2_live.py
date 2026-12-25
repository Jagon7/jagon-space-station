#!/usr/bin/env python3
"""股性黑K（A）、弱勢股單日急漲（B）試行版的前一晚名單參考算法（只讀 data/daily，不用 Yahoo 日線）。

規格 docs/research/blackk2_live.md。只選股、不下單。
  watch 2026-12-24   那天收盤後的名單（Z 由大到小）
  check              和回測每天前 10 檔比對，寫 data/research/blackk2/live_check.json
"""
from __future__ import annotations

import csv
import functools
import gzip
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DAILY, OUTD = ROOT / "data" / "daily", ROOT / "data" / "research" / "blackk2"
MINVAL, ZMIN = 5e7, 1.0


@functools.lru_cache(maxsize=None)
def day(f: Path) -> dict:
    return json.loads(f.read_text(encoding="utf-8"))["q"]


def load(end: str, n: int = 60):
    """到 end 為止最多 n 天：日期、代號、名稱、{開, 收, 漲跌, 成交金額} 矩陣（天 × 檔）"""
    fs = [f for f in sorted(DAILY.glob("20*.json")) if f.stem <= end][-n:]
    if not fs or fs[-1].stem != end:
        raise SystemExit(f"沒有 {end} 的日線")
    qs = [day(f) for f in fs]
    codes = sorted(c for c in qs[-1] if len(c) == 4 and c.isdigit() and c[0] != "0")
    m = {k: np.full((len(fs), len(codes)), np.nan) for k in "OCGV"}
    for i, q in enumerate(qs):
        for j, c in enumerate(codes):
            r = q.get(c)
            if r and r[2] and r[5]:
                m["O"][i, j], m["C"][i, j], m["G"][i, j], m["V"][i, j] = r[2], r[5], r[6] or 0.0, r[8] or 0.0
    return [f.stem for f in fs], codes, {c: qs[-1][c][0] for c in codes}, m


def zscore(x, u):
    """在 u（流動性池）裡算 Z，樣本標準差；不到 30 檔不算"""
    y = x[u & np.isfinite(x)]
    if len(y) < 30:
        return np.full(x.shape, np.nan)
    return (x - y.mean()) / y.std(ddof=1)


def watch(end: str) -> dict:
    """{"A": [[代號, 名稱, Z, 收盤, 成交億], ...], "B": [...]}，Z 由大到小"""
    days, codes, names, m = load(end)
    if len(days) < 60:
        raise SystemExit(f"{end} 之前只有 {len(days)} 天日線，要 60 天")
    O, C, val = m["O"], m["C"], m["V"][-1]
    with np.errstate(invalid="ignore", divide="ignore"):
        u = (val > MINVAL) & np.isfinite(C[-1])
        # A：近 60 日收黑幅度加總 ÷ 收黑天數（幅度 = (開−收)/開），至少 54 天有資料
        # 停牌那幾天當成平盤（回測用的 Yahoo 日線就是這樣補的）；還沒上市的天數不算
        halt = ~np.isfinite(C) & (np.cumsum(np.isfinite(C), axis=0) > 0)
        body = C / O - 1
        body[np.abs(body) > 0.25] = np.nan
        body[halt] = 0.0
        ok = np.isfinite(body)
        amp = np.nansum(np.where(body < 0, -body, 0.0), axis=0) / np.maximum((body < 0).sum(axis=0), 1)
        amp[ok.sum(axis=0) < 54] = np.nan
        za = zscore(amp, u)
        # B：日報酬 = 收盤 ÷ 參考價 − 1（參考價 = 收盤 − 漲跌）；T-20～T-1 平均要低於股池平均
        ret = C / (C - m["G"]) - 1
        ret[np.abs(ret) > 0.12] = np.nan
        ret[halt] = 0.0
        w = ret[-21:-1]
        n = np.isfinite(w).sum(axis=0)
        avg = np.where(n >= 18, np.nansum(w, axis=0) / np.maximum(n, 1), np.nan)
        alpha = avg - np.nanmean(avg[u])
        zb = zscore(ret[-1], u)
        sel = {"A": (u & (za > ZMIN) & (body[-1] > 0), za), "B": (u & (zb > ZMIN) & (ret[-1] > 0) & (alpha < 0), zb)}
    return {k: [[codes[j], names[codes[j]], round(float(z[j]), 2), float(C[-1, j]), round(float(val[j]) / 1e8, 2)]
                for j in sorted(np.flatnonzero(s), key=lambda j: -z[j])] for k, (s, z) in sel.items()}


def check():
    """回測每天的前 10 檔（已扣掉開盤不能做的）應該都在前一晚名單裡，Z 也要接近"""
    sg = json.loads(gzip.decompress((OUTD / "signals.json.gz").read_bytes()))
    days = [f.stem for f in sorted(DAILY.glob("20*.json"))]
    res0905 = {}
    for k, f in (("A", "blackbody"), ("B", "weakpop")):
        with open(ROOT / "data" / "research" / "reports" / f"dt_{f}_0905_trades.csv", encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                res0905[k, r["日期"], r["代號"]] = [float(r["報酬%（扣成本）"]), r["出場"]]
    out, stat = {}, {k: {"回測檔數": 0, "名單有": 0, "Z差>0.1": 0, "最深名次": [], "名單檔數": []} for k in "AB"}
    for t, d in zip(days[59:], days[60:]):
        rows = {k: [r for r in sg[k] if r[0] == d] for k in "AB"}
        if not any(rows.values()):
            continue
        w = watch(t)
        for k in "AB":
            pos = {r[0]: i for i, r in enumerate(w[k])}
            s = stat[k]
            hit = [r for r in rows[k] if r[1] in pos]
            s["回測檔數"] += len(rows[k])
            s["名單有"] += len(hit)
            s["Z差>0.1"] += sum(abs(w[k][pos[r[1]]][2] - r[7]) > 0.1 for r in hit)
            s["最深名次"].append(max((pos[r[1]] + 1 for r in hit), default=0))
            s["名單檔數"].append(len(w[k]))
        out[d] = {k: {"前一晚日期": t, "前一晚名單": w[k][:30], "名單總檔數": len(w[k]),
                      "回測當天做的": [{"代號": r[1], "Z": r[7], "昨收": r[2], "開盤": r[3], "停損價": round(r[2] * 1.075, 2), "收盤": r[6],
                                  "09:05版報酬%": (res0905.get((k, d, r[1])) or [None])[0],
                                  "09:05版出場": (res0905.get((k, d, r[1])) or [None, "沒做（09:05 前已到停損價，或沒有 1 分 K）"])[1]} for r in rows[k]]} for k in "AB"}
    for k, s in stat.items():
        for q in ("最深名次", "名單檔數"):
            v = s.pop(q)
            s[q] = {"中位": float(np.median(v)), "九成日子≤": float(np.percentile(v, 90)), "最多": int(max(v)), "天數": len(v)}
        print(k, json.dumps(s, ensure_ascii=False))
    last = dict(sorted(out.items())[-5:])
    (OUTD / "live_check.json").write_text(json.dumps({"說明": "A＝股性黑K、B＝弱勢股單日急漲；名單欄位：代號、名稱、Z、T 收盤、T 成交金額（億）", "統計": stat, "樣本": last}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"]:
        check()
    else:
        for k, v in watch(sys.argv[2]).items():
            print(k, len(v), "檔")
            for r in v[:25]:
                print("  ", *r)
