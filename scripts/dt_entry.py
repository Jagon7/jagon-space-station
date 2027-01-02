#!/usr/bin/env python3
"""
當沖空單「實際放空時點」的成交口徑（2026-12-19 起，研究定的重播口徑；推播時間 PR 449）

  85g：09:05 那根 1 分 K 的開盤價（2026-12-28 起推播另外看進場分數、最多 7 檔，這裡是沒看分數的舊名單）
  漲停隔日黑K：09:01 那根的開盤價（2026-12-28 起，原本 09:05）
  空族群弱勢：09:20 那根 1 分 K 的開盤價
  高當沖比開高走低：維持 09:00 開盤價
規則：
  1. 進場前的 1 分 K 已碰到停損價（昨收 +7.5%）→「已噴出不空」，不算交易
  2. 進場後碰到昨收 +7.5% 停損，否則收盤回補；成本另計（0.23%）
  3. 沒有 1 分 K（或進場那分鐘附近沒有 K 棒）→ 退回開盤價，標「無 1 分 K、用開盤價」，不丟、不猜
  4. intraday_1m 價格是對前一天收盤的萬分比，基準可能跟日線不同 → 第一根開盤對齊日線開盤（同 research_dt_besttime.py 的 Pp）
資料：data/research/intraday_1m/<YYYY-MM>.json.gz {"日期|代號": [pc, [[分鐘序, 開, 高, 低, 收, 量], ...]]}
"""
from __future__ import annotations

import gzip
import math
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
M1_DIR = DATA / "research" / "intraday_1m"
STOP_PCT = 7.5
# 停損價往下取到一檔，和推播一致（2027-01-02，dt_stop_tick_eval.py 評估；設 DT_STOP_RAW=1 回到舊口徑）。
# 舊口徑（不取檔）→ 取到一檔，全期：85g 每筆 +0.339%→+0.337%、夏普 2.06→2.06；漲停隔日黑K +1.418%→+1.390%、2.95→2.91；
# 空族群弱勢 +0.344%→+0.339%、1.94→1.91（還原價早年不在檔位上，取檔只是近似）
STOP_TICK = os.environ.get("DT_STOP_RAW") != "1"


def _tick(p: float) -> float:
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5


def stop_price(pc: float, stop_pct: float = STOP_PCT) -> float:
    raw = pc * (1 + stop_pct / 100)
    if not STOP_TICK:
        return raw
    t = _tick(raw)
    return math.floor(raw / t + 1e-6) * t
ENTRY_M = {"g85": 5, "luLock": 1, "gWeak": 20, "dtFade": 0}
NO_M1 = "無 1 分 K、用開盤價"
SPIKED = "已噴出不空"


def hm(strat: str) -> str:
    m = ENTRY_M.get(strat, 0)
    return f"{9 + m // 60:02d}:{m % 60:02d}"


class M1:
    """按月份懶載入 1 分 K；只留需要的鍵就傳 keys"""

    def __init__(self, keys: set | None = None):
        self.keys, self.months, self.d = keys, set(), {}

    def bars(self, day: str, code: str):
        mon = day[:7]
        if mon not in self.months:
            self.months.add(mon)
            f = M1_DIR / f"{mon}.json.gz"
            if f.exists():
                try:
                    doc = json.loads(gzip.decompress(f.read_bytes()))
                except Exception:  # noqa: BLE001  壞檔就當沒有
                    doc = {}
                for k, v in doc.items():
                    if v and v[1] and (self.keys is None or tuple(k.split("|")) in self.keys):
                        self.d[k] = v[1]
        return self.d.get(f"{day}|{code}")


def short_at(strat: str, o1: float, h1: float, c1: float, pc: float, bars=None, stop_pct: float = STOP_PCT) -> dict:
    """隔天放空的結果（毛報酬 %，未扣成本）。
    回傳 {"skip": bool, "why": str|None, "ret": float|None, "stopped": bool, "entry": float|None, "basis": "1m"|"open", "note": str|None}"""
    stop = stop_price(pc, stop_pct)
    m = ENTRY_M.get(strat, 0)
    basis, note, ent, hit = "open", None, o1, None
    if m:
        ok = bars and bars[0][0] == 0
        nb = [b for b in bars if b[0] >= m] if ok else []
        if ok and nb and nb[0][0] <= m + 2:
            b0 = 1 + bars[0][1] / 10000
            px = lambda x: o1 * (1 + x / 10000) / b0  # noqa: E731
            if any(px(b[2]) >= stop for b in bars if b[0] < m):
                return {"skip": True, "why": SPIKED, "ret": None, "stopped": False, "entry": None, "basis": "1m", "note": None}
            ent, basis = px(nb[0][1]), "1m"
            hit = any(px(b[2]) >= stop for b in nb)
        else:
            note = NO_M1
    if ent >= stop:
        return {"skip": True, "why": SPIKED if m else "開盤已超過停損價", "ret": None, "stopped": False, "entry": ent, "basis": basis, "note": note}
    if hit is None:
        hit = h1 >= stop
    ex = stop if hit else c1
    return {"skip": False, "why": None, "ret": -(ex / ent - 1) * 100, "stopped": bool(hit), "entry": ent, "basis": basis, "note": note}
