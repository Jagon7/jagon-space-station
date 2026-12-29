"""
台指期當沖（09:15 型態、2:1 即時、夜盤美股開盤區間突破）→ public/data/tx_daytrade.json（網站「台指期當沖」頁）
資料：data/futures/regime_journal.json（09:15 判斷與盤後結果）、data/futures/scalp_journal.json（2:1 每天進出）、
      data/futures/night_journal.json（夜盤訊號）、data/futures/night_insti.json（夜盤三大法人：外資台指期淨多空增減）
回測摘要寫死在這裡（來源：research_tx_regime.py、research_tx_scalp.py、research_tx_multi.py；2020/3～2026/11，每筆扣 3 點）
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from build_strategy import TPE, _load

BACKTEST = {
    "regime": {"name": "09:15 當日型態（一天一筆）", "parts": ["2020-22", "2023-24", "2025+"], "perDay": [2.1, 1.2, 24.1], "win": 52.2,
               "rule": "開盤區間 08:45～09:15；回補跳空或區間窄 → 均值回歸（碰區間邊界逆勢、目標中點）；開高沒回補 → 突破；開低沒回補 → 依參數"},
    "scalp": {"name": "2:1 當沖（BO／MR 日，可重複進場）", "parts": ["2020-22", "2023-24", "2025+"], "perDay": [6.6, 1.9, 21.9], "win": 48,
              "rule": "突破日：收盤突破開盤區間高／低點順勢；均值回歸日：碰區間邊界逆勢。停損 0.4×ATR20、停利 2 倍；一次 1 口、12:30 後不進新單、13:30 平倉"},
    # 2026-12-13 使用者同意 30 → 20 分鐘（營運 #354）。每天點數 2026-12-17 研究給（research_live_sop._night_daily(orb=20)，每筆扣 3 點，2020-03-02～2026-12-16，1,649 個夜盤）
    "night": {"name": "夜盤：美股開盤後 20 分鐘區間突破", "parts": ["2020-22", "2023-24", "2025+"], "perDay": [8.1, 5.8, 13.9], "win": 43,
              "note": "每筆扣 3 點，2020-03-02～2026-12-16 共 1,649 個夜盤，全期勝率約 42.6%。分段勝率 43.5%／41.6%／42.3%、夏普 1.86／0.99／0.80、單日最差 −156／−206／−767 點。"
                      "30 分鐘版同口徑 +6.2／+7.2／+5.3 點：20 分鐘在 2023-24 較差，2025+ 的優勢有一部分來自少數大賺日",
              "rule": "美股開盤後 20 分鐘（夏令 21:30～21:50、冬令 22:30～22:50）的區間，突破高點做多、跌破低點做空，停損放區間另一側，05:00 出場"},
}


def build(data_dir: Path, public_dir: Path):
    reg = _load(data_dir / "futures" / "regime_journal.json", {}) or {}
    sc = _load(data_dir / "futures" / "scalp_journal.json", {}) or {}
    nt = _load(data_dir / "futures" / "night_journal.json", {}) or {}
    rows = []
    for d in sorted(reg, reverse=True)[:60]:
        r = reg[d]
        res = r.get("result") or {}
        s = sc.get(d) or {}
        rows.append({"d": d, "branch": r.get("branch"), "plan": r.get("plan"), "orh": r.get("orh"), "orl": r.get("orl"), "atr": r.get("atr"),
                     "pnl": res.get("pnl"), "best": res.get("best"), "right": res.get("right"), "bo": res.get("bo"), "mr": res.get("mr"),
                     "scalpPts": s.get("pts"), "scalpN": sum(1 for e in s.get("events", []) if e.get("kind") == "exit") if s else None,
                     "scalp": [{k: e.get(k) for k in ("kind", "m", "dir", "px", "pts", "why")} for e in s.get("events", []) if e.get("kind") in ("signal", "exit")] if s else []})
    ni = _load(data_dir / "futures" / "night_insti.json", {}) or {}
    nk = sorted(ni)

    def fnet(d):
        """d 晚上的夜盤＝期交所標成下一個交易日"""
        k = next((x for x in nk if x > d), None)
        r = ni.get(k) or {}
        if not (r.get("txf") or {}).get("f"):
            return None
        return {"tx": r["txf"]["f"][0], "mtx": (r.get("mtx") or {}).get("f", [0])[0]}
    days_n = sorted(set(nt) | {d for d in reg})
    nights = []
    for d in sorted(days_n, reverse=True)[:30]:
        row = {"d": d, **{k: v for k, v in (nt.get(d) or {}).items() if k in ("orh", "orl", "w", "last", "dir", "pnl", "result", "skip")}}
        f = fnet(d)
        if f:
            row["fNet"] = f
        if len(row) > 1:
            nights.append(row)
    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "backtest": BACKTEST, "days": rows, "nights": nights}
    (public_dir / "tx_daytrade.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
