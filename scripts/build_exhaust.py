"""
散戶擁擠＋早盤力竭反轉（當沖空，取代「高週轉＋漲停」）每日候選 → public/data/exhaust.json

研究：scripts/research_crowd_combo.py、research_intraday2.py ①（1 分 K 回測 2025/6～2026/11，每筆扣成本 0.23%、停損 +7.5% 內）
候選（今天收盤就知道，成交 ≥ 1 億，週轉率＝成交股數 ÷ 已發行股數，public/data/turnover.json）：
  A 散戶擁擠：週轉率前 50 名、當沖比 ≥ 60%、今天收漲但沒漲停、收紅 K（收盤 ≥ 開盤）
  B 高週轉：週轉率前 20 名、當沖比 ≥ 30%（A 已列的不重複）→ 2026-12-20 使用者決定只推藍燈 A，B 不列候選、盤中不盯
    （研究 docs/research/exhaust_ab.md：A 全期每筆 +0.75%、勝率 62.7%、DD −13.0%；B +0.59%、59.0%、DD −26.7%）
明天：
  開盤就空（原散戶擁擠做法）2025/6 起已經不賺（−0.1～+0.1%），所以一律等盤中訊號；開高 ≥ 3% 的不做（只 +0.15%）
  09:45 前（2026-12-11 起；12-06～12-11 到 09:30、之前到 10:00）：開盤後拉高 ≥ 2%（昨收的 2%）、最高漲幅 +3%～+9%（還沒漲停），之後第一根 5 分 K 收盤跌破前一根 5 分 K 最低 → 放空
  停損：昨收 +DT_STOP%（所有策略一律 +7.5%）；13:25 前回補
回測：A ＋0.72%／筆（397 筆，勝 56%，t 3.3）；B ＋0.58%（909 筆，t 3.9）；合併、開高 ≥ 3% 不做 ＋0.63%（979 筆，勝 53%，t 3.9，每天約 3 筆）
      2020-03～2026-12 制式回測（docs/research/live_exhaust.md）：09:45 前每筆 +0.66%、勝率 60%、3,083 筆、夏普 2.92；
      樣本內 2020～2023 夏普 3.31、樣本外 2024 起 2.53；觀察到 09:30／10:00 夏普 2.38／2.62
不做：明天處置中、今天暫停先賣後買
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

from build_strategy import DT_STOP, TPE, _load, tick

CROWD_TOP, CROWD_DT, TOP, TOP_DT, MIN_VAL, GAP_MAX = 50, 60.0, 20, 30.0, 1.0, 3.0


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
    for k, r in enumerate(today[:CROWD_TOP], 1):
        dt, c = r.get("dt"), r["close"]
        crowd = dt is not None and dt >= CROWD_DT and (r.get("ret") or 0) >= 0 and not r.get("limit") and c >= (r.get("open") or c)
        if not crowd:   # 只留散戶擁擠（藍燈 A）；高週轉 B 2026-12-20 起不推
            continue
        cand.append({"code": r["code"], "name": r["name"], "mk": r["mk"], "close": c, "ret": r["ret"], "rank": k,
                     "turnover": r["turnover"], "dt": dt, "valYi": r["valueYi"], "limit": r.get("limit", False),
                     "tier": "A" if crowd else "B",
                     "hiLo": _ceil(c * 1.03), "hiHi": _floor(c * 1.09), "gapMax": _floor(c * (1 + GAP_MAX / 100)),
                     "stopCap": _floor(c * (1 + DT_STOP / 100)),
                     "noShort": bool(r.get("noShort")), "disposed": bool(r.get("disposed"))})
    cand.sort(key=lambda x: (x["tier"], x["rank"]))
    ok = [x for x in cand if not x["noShort"] and not x["disposed"]]
    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": tv.get("asof"), "next": tv.get("next"),
           "rule": {"crowdTop": CROWD_TOP, "crowdDt": CROWD_DT, "onlyA": True, "minValYi": MIN_VAL, "gapMax": GAP_MAX, "stop": DT_STOP},
           "backtest": {"A": {"avg": 0.76, "n": 1118, "win": 63}, "B": {"avg": 0.60, "n": 1965, "win": 59},
                        "all": {"avg": 0.75, "n": 1144, "win": 62.7},   # 2026-12-20 起只做 A：docs/research/exhaust_ab.md A 全期
                        "period": "2020-03～2026-12", "note": "只做散戶擁擠 A（2026-12-20 起）：docs/research/exhaust_ab.md 全期 1,144 筆、每筆 +0.75%、勝率 62.7%、夏普 2.37、DD −13.0%（樣本外 2024 起 +0.58%、夏普 1.91）。舊 A＋B 合併：1 分 K 回測、只做 09:45 前的訊號、停損昨收 +7.5%、扣成本 0.23%；夏普 2.92、最大回撤 −16.7%；逐年 2020 +75%、2021 +95%、2022 +71%、2023 +55%、2024 +30%、2025 +35%、2026 +144%（docs/research/live_exhaust.md 2026-12-11）"},
           "cand": ok, "excluded": [x for x in cand if x["noShort"] or x["disposed"]]}
    (public_dir / "exhaust.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"散戶擁擠＋力竭反轉：{out['asof']} 收盤，明天 {out['next']} 候選 {len(ok)} 檔（散戶擁擠 {sum(x['tier'] == 'A' for x in ok)} 檔）")
