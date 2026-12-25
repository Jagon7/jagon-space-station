#!/usr/bin/env python3
"""
首頁「交易推薦」的每日資料（2026-12-25 使用者要求）→ data/strategy/trade_picks.json；只算、不推播、不下單

三塊：
  dt     隔天最值得留意的 5 檔黑K當沖空：六個前一晚就有名單的黑K策略合起來，照「收黑機率、賺賠比、夏普」歷史值排序
  groups 接下來最有機會往上的族群裡最強的 5 檔（方法與驗證 research_trade_picks.py groups）
  tx     加權指數整體方向（20／60／200 日均線）
歷史值（每個策略 × 前 60 日波動分組的收黑機率、賺賠比、夏普、樣本數）由 scripts/research_trade_picks.py 算好放 data/research/trade_picks/stats.json。
散戶擁擠力竭是盤中才出訊號，前一晚的候選九成以上不會成交，所以不單獨進前 5 檔，只當標籤。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent

DT = {"A": "股性黑K", "B": "弱勢股急漲", "L": "漲停隔日黑K", "G": "85g", "W": "空族群弱勢", "F": "高當沖比"}
VCUT = (0.02, 0.03)          # 前 60 日平均 |收盤÷開盤−1|：<2%、2～3%、≥3%
VNAME = ("波動小", "波動中", "波動大")
METRICS = ("bk", "pay", "shp")
SHRINK = 300                 # 小樣本往「該策略全部」再往「全體」拉回，等效 300 筆


def vq(vol) -> int:
    """波動分組；缺值當中間"""
    return 1 if vol is None or vol != vol else sum(vol >= x for x in VCUT)


def bucket_scores(stats: dict, metrics=METRICS) -> dict:
    """{'A|2': 0～1}：每個指標在 18 格裡的百分位，三個指標等權平均"""
    ks = [k for k in stats if "|" in k]
    out = dict.fromkeys(ks, 0.0)
    for m in metrics:
        v = sorted(stats[k]["s_" + m] for k in ks)
        for k in ks:
            x = stats[k]["s_" + m]
            out[k] += (sum(y < x for y in v) + sum(y <= x for y in v)) / 2 / len(v) / len(metrics)
    return out


def pick_bucket(strats, q: int, sc: dict) -> tuple[float, float, str]:
    """這一檔被哪些策略選到 → (最好那格的分數, 所有格子分數的平均（同分時用）, 最好那格)"""
    ks = [f"{k}|{q}" for k in strats]
    best = max(ks, key=lambda k: sc[k])
    return sc[best], sum(sc[k] for k in ks) / len(ks), best
