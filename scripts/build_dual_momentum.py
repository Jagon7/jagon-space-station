"""
雙動能・波動控制（試行）→ public/data/dual_momentum.json
來源：data/strategy/dual_momentum_live.json（dual_momentum_live.py：訊號、排名、股票比例、紙上投組）、
      data/research/dual_momentum_summary.json（research_dual_momentum_stocks.py --final：回測摘要）
"""
from __future__ import annotations

import json
from pathlib import Path

from build_strategy import _load


def build(data_dir: Path, public_dir: Path):
    s = _load(data_dir / "strategy" / "dual_momentum_live.json", {}) or {}
    bt = _load(data_dir / "research" / "dual_momentum_summary.json", {}) or {}
    if not s and not bt:
        return
    sl = s.get("sleeve") or {}
    w = s.get("w") or 0.0
    snav = (sl.get("cash") or 0) + sum(p["val"] for p in (sl.get("pos") or {}).values())
    pos = [{"code": c, "name": p["name"], "date": p["date"], "ret": round((p["val"] / p["cost"] - 1) * 100, 2),
            "w": round(w * p["val"] / snav * 100, 1) if snav else None} for c, p in (sl.get("pos") or {}).items()]
    nav = s.get("nav") or []
    view = s.get("view") or {}
    pend = s.get("pending") or {}
    spend = sl.get("pending") or {}
    vers = {}
    for k, v in (bt.get("versions") or {}).items():
        t = v.get("trades") or {}
        vers[k] = {"label": v.get("label"), "cagr": v.get("cagr"), "sharpe": v.get("sharpe"), "mdd": v.get("mdd"), "mddDays": v.get("mddDays"),
                   "n": t.get("n"), "perYear": v.get("perYear"), "avg": t.get("avg"), "win": t.get("win"), "holdAvg": t.get("holdAvg"),
                   "holdMed": t.get("holdMed"), "holdMax": t.get("holdMax"), "yearly": v.get("yearly"), "parts": v.get("parts"), "curve": v.get("curve"),
                   "from": v.get("from"), "to": v.get("to"), "expo": v.get("expo")}
    start = s.get("start") or ""
    doc = {"date": s.get("lastRun"), "start": s.get("start"), "gem": s.get("gem"), "gemNow": view.get("gemNow"), "gemHist": s.get("gemHist") or [],
           "rows": view.get("rows") or [], "nRows": view.get("nRows"), "pre": view.get("pre"),
           "w": w, "idle": s.get("idle"), "vol": s.get("vol"), "wWant": view.get("wWant"),
           "pos": sorted(pos, key=lambda r: r["date"]),
           "pending": {"date": pend.get("date"), "w": pend.get("w"), "idle": pend.get("idle", "keep"),
                       "sell": [x["code"] for x in spend.get("sell", [])], "buy": [x["code"] for x in spend.get("buy", [])][:spend.get("free") or 0]},
           "nav": [[d, round(v / nav[0][1], 4)] for d, v in nav] if nav else [],
           "trades": [t for t in (sl.get("trades") or []) if t.get("out", "") >= start][-60:][::-1],
           "backtest": {"versions": vers, "randomCombo": bt.get("randomCombo"), "randomVol": bt.get("randomVol")}}
    (public_dir / "dual_momentum.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"雙動能：股票 {w:.0%}、閒置 {s.get('idle')}、排名 {len(doc['rows'])} 檔、持股 {len(pos)}")
