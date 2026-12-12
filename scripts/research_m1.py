#!/usr/bin/env python3
"""
研究用：個股 1 分 K（data/research/intraday_1m）讀取＋校正，換成和 Yahoo 日線（research_px）同一個價格尺度
  注意：清單裡的「前一天收盤」是當時的 Yahoo 收盤，Yahoo 的價格會因為之後的配股／分割整段往回調，
        所以舊檔案裡「相對前一天收盤的萬分之一」對有配股的股票是錯的（2025-06 約 15% 的筆數差 > 0.3%）。
  校正：用「第一根 K 的開盤＝當天第一筆成交＝Yahoo 開盤價」把整天的 K 棒換成 Yahoo 尺度（2024-03～2026-11 抽查，
        沒有配股的股票 Yahoo 開盤和 1 分 K 開盤完全一致）；換完再用 Yahoo 收盤檢查，差 > 1.5% 的丟掉
load(keys) → {(日期, 代號): np.ndarray (n, 6) [分, 開, 高, 低, 收, 量]}（分＝0 是 09:00；價格是 Yahoo 尺度）
"""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

import research_px as P

DIR = P.DATA / "research" / "intraday_1m"


def load(keys, G=None) -> dict:
    G = G or P.load()
    di, ci = G["di"], {c: i for i, c in enumerate(G["codes"])}
    want = defaultdict(set)
    for d, c in keys:
        want[d[:7]].add(f"{d}|{c}")
    out = {}
    for ym, ks in sorted(want.items()):
        f = DIR / f"{ym}.json.gz"
        if not f.exists():
            continue
        doc = json.loads(gzip.decompress(f.read_bytes()))
        for k in ks:
            v = doc.get(k)
            if not v or not v[1]:
                continue
            d, c = k.split("|")
            t, j = di.get(d), ci.get(c)
            if t is None or j is None:
                continue
            pc = v[0]
            b = np.array(v[1], dtype=float)
            raw = pc * (1 + b[:, 1:5] / 10000)
            yo = G["O"][t, j]
            if not np.isfinite(yo) or raw[0, 0] <= 0:
                continue
            px = raw * (yo / raw[0, 0])
            yc = G["C"][t, j]
            if b[-1, 0] >= 265 and np.isfinite(yc) and abs(px[-1, 3] / yc - 1) > 0.015:
                continue
            out[(d, c)] = np.column_stack([b[:, 0], px, b[:, 5]])
    return out


def price_at(bars: np.ndarray, minute: int) -> float:
    """minute 這一分鐘結束時的價格（該分鐘以前最後一根 K 的收盤）；還沒有成交 → nan"""
    m = bars[:, 0]
    i = np.searchsorted(m, minute, side="right") - 1
    return float(bars[i, 4]) if i >= 0 else float("nan")


def first_minute(bars: np.ndarray) -> int:
    return int(bars[0, 0])


def window(bars: np.ndarray, m0: int, m1: int) -> np.ndarray:
    """m0 ≤ 分 ≤ m1 的 K 棒"""
    m = bars[:, 0]
    return bars[(m >= m0) & (m <= m1)]
