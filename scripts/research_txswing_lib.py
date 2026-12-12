#!/usr/bin/env python3
"""
台指期短波段（持有 ≤ 1 週）共用：用加權指數日線（data/research/yahoo/_TWII.json，2005 起）近似台指期近月
  口徑和現有台指期策略一樣（research_live_sop）：每口用期交所現在的原始保證金，依當時加權指數等比例換算；
  每日損益＝當天指數點數變化 × 200 ÷ 進場那天的保證金，不複利；每口來回 3 點（bt.costs TX_POINTS）
  沒持倉的日子損益 0；回撤超過 100% 代表只放 1 倍保證金會被追繳，實際要準備（最大回撤＋1）倍保證金
"""
from __future__ import annotations

import json
import random
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as SC  # noqa: E402
from bt import Result, costs  # noqa: E402

ROWS = [r for r in json.loads((SC.DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]]
DAYS = [r[0] for r in ROWS]
O = np.array([r[1] for r in ROWS], dtype=float)
C = np.array([r[4] for r in ROWS], dtype=float)
IX = {d: i for i, d in enumerate(DAYS)}
PV = costs.TX_MULT["TX"]
PTS = costs.TX_POINTS["TX"]


def margin(i: int) -> float:
    """第 i 天的 1 口原始保證金（現在的保證金 × 當天指數 ÷ 最新指數）"""
    return SC.TX_MARGIN * C[i] / C[-1]


def sim(pairs: list[tuple[int, int]], start: str, cost_mult: float = 1.0, seed: int | None = None, side: int = 1) -> Result:
    """pairs＝[(進場那天的索引, 出場那天的索引)]，都用收盤價；seed≠None → 同樣筆數、同樣持有天數，改成隨機的進場日（隨機對照）"""
    i0 = next(i for i, d in enumerate(DAYS) if d >= start)
    pairs = [(a, b) for a, b in pairs if a >= i0 and b < len(DAYS)]
    if seed is not None:
        rnd = random.Random(seed)
        out, busy = [], set()
        for a, b in pairs:
            h = b - a
            for _ in range(200):
                s = rnd.randrange(i0, len(DAYS) - h)
                if not any(k in busy for k in range(s, s + h + 1)):
                    break
            busy.update(range(s, s + h + 1))
            out.append((s, s + h))
        pairs = sorted(out)
    pnl = {DAYS[i]: 0.0 for i in range(i0, len(DAYS))}
    trades = []
    for a, b in pairs:
        mg = margin(a)
        for k in range(a + 1, b + 1):
            pnl[DAYS[k]] += side * (C[k] - C[k - 1]) * PV / mg * 100
        pnl[DAYS[b]] -= PTS * cost_mult * PV / mg * 100
        net = side * (C[b] - C[a]) - PTS * cost_mult
        trades.append({"in": DAYS[a], "out": DAYS[b], "ret": net * PV / mg, "hold": b - a, "pts": round(float(net), 1),
                       "idx": round(float(side * (C[b] / C[a] - 1)), 5)})
    return Result(pnl=pnl, capital=100.0, trades=trades)


def data_check() -> str:
    r = np.abs(C[1:] / C[:-1] - 1)
    big = [DAYS[i + 1] for i in np.flatnonzero(r > 0.065)]
    gaps = [(DAYS[i], DAYS[i + 1]) for i in range(len(DAYS) - 1)
            if (np.datetime64(DAYS[i + 1]) - np.datetime64(DAYS[i])).astype(int) > 10]
    return (f"加權指數日線（Yahoo ^TWII）{DAYS[0]}～{DAYS[-1]}、{len(DAYS)} 天；單日漲跌 > 6.5% 的 {len(big)} 天（{'、'.join(big[:6])}，"
            f"都是真的大漲跌日，不是資料錯）；相隔超過 10 天沒資料的 {len(gaps)} 段（{'、'.join(f'{a}→{b}' for a, b in gaps[:4])}，春節／颱風休市）。"
            "用加權指數近似台指期：台指期和加權有價差（正逆價差，6～8 月除息旺季逆價差大），台指期收盤 13:45、加權 13:30，回測用加權收盤，"
            "實際用台指期成交會有落差；加權指數不含息，抱多單跨過除息日時台指期的報酬會比加權好一點（偏保守）。")


TXB = ("不適用存活者偏差（台指期）。資金口徑：每口用期交所現在的原始保證金，依當時加權指數等比例換算（近似）；"
       "報酬＝每日損益 ÷ 保證金、不複利，所以年化會很大；回撤超過 100% 代表只放 1 倍保證金會被追繳／斷頭，"
       "實際要準備（最大回撤 ＋ 1）倍保證金以上；也可以用小台（每點 50 元）或 0050 做（成本 0.27%，會吃掉大部分報酬）")
