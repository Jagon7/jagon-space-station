"""
早盤力竭反轉放空（當沖）每日候選 → public/data/exhaust.json

規則（scripts/research_intraday2.py ①，1 分 K 回測 2025/6～2026/11，每筆扣成本 0.23%）：
  候選（今天收盤就知道）：今天週轉率前 TOP 名（成交 ≥ 1 億；週轉率＝成交股數 ÷ 已發行股數，public/data/turnover.json），
        另外列週轉率前 TOP2 名且當沖比 ≥ DT_MIN% 的（散戶擁擠）
  明天盤中（09:00～10:00）：
    ① 開盤後拉高：盤中最高比開盤高 ≥ 2%（昨收的 2%），最高漲幅在 +3%～+9%（還沒漲停）
    ② 轉弱：之後第一根 5 分 K 收盤跌破前一根 5 分 K 最低 → 下一分鐘放空
    停損：當天最高價（最多到昨收 +DT_STOP%）；13:25 前回補
  回測：週轉前 20 每筆 +0.59%（913 筆，勝 52%，t 3.9）；週轉前 50＋當沖比 ≥ 50% +0.42%（1,673 筆，t 3.1）；
        09:30 前出現訊號的較好；同一批股票直接開盤空 −0.17%（要等力竭訊號）；前一天當沖比 < 30% 的反而虧（−0.57%）
  只有 1 年半的 1 分 K（2024 年資料還在補），樣本外還沒驗證
不做：明天處置中、今天暫停先賣後買、今天當沖比 < DT_LOW%（散戶少，回測 −0.57%／筆）
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

from build_strategy import DT_STOP, TPE, _load, tick

TOP, TOP2, DT_MIN, DT_LOW, MIN_VAL = 20, 50, 50.0, 30.0, 1.0


def _ceil(p):
    t = tick(p)
    return round(math.ceil(p / t - 1e-6) * t, 2)


def _floor(p):
    t = tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def build(data_dir: Path, public_dir: Path):
    tv = _load(public_dir / "turnover.json", {}) or {}
    today = [r for r in tv.get("today") or [] if (r.get("valueYi") or 0) >= MIN_VAL]
    if not today:
        return
    cand = []
    for k, r in enumerate(today[:TOP2], 1):
        dt = r.get("dt")
        if k > TOP and not (dt is not None and dt >= DT_MIN):
            continue
        if dt is not None and dt < DT_LOW:
            continue   # 當沖比低（散戶少）回測反而虧（−0.57%／筆）
        c = r["close"]
        cand.append({"code": r["code"], "name": r["name"], "mk": r["mk"], "close": c, "ret": r["ret"], "rank": k,
                     "turnover": r["turnover"], "dt": dt, "valYi": r["valueYi"], "limit": r.get("limit", False),
                     "tier": "A" if k <= TOP else "B",
                     "hiLo": _ceil(c * 1.03), "hiHi": _floor(c * 1.09), "stopCap": _floor(c * (1 + DT_STOP / 100)),
                     "noShort": bool(r.get("noShort")), "disposed": bool(r.get("disposed"))})
    ok = [x for x in cand if not x["noShort"] and not x["disposed"]]
    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": tv.get("asof"), "next": tv.get("next"),
           "rule": {"top": TOP, "top2": TOP2, "dtMin": DT_MIN, "dtLow": DT_LOW, "minValYi": MIN_VAL, "stop": DT_STOP},
           "backtest": {"A": {"avg": 0.59, "n": 913, "win": 52, "t": 3.9}, "B": {"avg": 0.42, "n": 1673, "win": 52, "t": 3.1},
                        "period": "2025-06～2026-11", "note": "1 分 K 回測、扣成本 0.23%；樣本外（2024）待驗證"},
           "cand": ok, "excluded": [x for x in cand if x["noShort"] or x["disposed"]]}
    (public_dir / "exhaust.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"早盤力竭反轉：{out['asof']} 收盤，明天 {out['next']} 候選 {len(ok)} 檔（週轉前 {TOP} {sum(x['tier'] == 'A' for x in ok)} 檔）")
