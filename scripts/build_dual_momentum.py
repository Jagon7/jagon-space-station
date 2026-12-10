"""
雙動能（試行）→ public/data/dual_momentum.json
來源：data/strategy/dual_momentum_live.json（dual_momentum_live.py：訊號、排名、紙上投組）、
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
    nav = s.get("nav") or []
    pos = [{"code": c, "name": p["name"], "date": p["date"], "ret": round((p["val"] / p["cost"] - 1) * 100, 2),
            "w": None} for c, p in (s.get("pos") or {}).items()]
    tot = (s.get("cash") or 0) + sum(p["val"] for p in (s.get("pos") or {}).values()) + ((s.get("etf") or {}).get("val") or 0)
    for (c, p), r in zip((s.get("pos") or {}).items(), pos):
        r["w"] = round(p["val"] / tot * 100, 1) if tot else None
    e = s.get("etf")
    view = s.get("view") or {}
    pend = s.get("pending") or {}
    vers = {}
    for k, v in (bt.get("versions") or {}).items():
        t = v.get("trades") or {}
        vers[k] = {"label": v.get("label"), "cagr": v.get("cagr"), "sharpe": v.get("sharpe"), "mdd": v.get("mdd"), "mddDays": v.get("mddDays"),
                   "n": t.get("n"), "perYear": v.get("perYear"), "avg": t.get("avg"), "win": t.get("win"), "holdAvg": t.get("holdAvg"),
                   "holdMed": t.get("holdMed"), "holdMax": t.get("holdMax"), "yearly": v.get("yearly"), "parts": v.get("parts"), "curve": v.get("curve"),
                   "from": v.get("from"), "to": v.get("to")}
    doc = {"date": s.get("lastRun"), "start": s.get("start"), "gem": s.get("gem"), "gemNow": view.get("gemNow"), "gemHist": s.get("gemHist") or [],
           "rows": view.get("rows") or [], "nRows": view.get("nRows"), "pre": view.get("pre"),
           "pos": sorted(pos, key=lambda r: r["date"]), "cash": round((s.get("cash") or 0) / tot * 100, 1) if tot else None,
           "etf": {"code": e["code"], "name": e["name"], "date": e["date"], "ret": round((e["val"] / e["cost"] - 1) * 100, 2)} if e else None,
           "pending": {"date": pend.get("date"), "sell": [x["code"] for x in pend.get("sell", [])], "buy": [x["code"] for x in pend.get("buy", [])][:pend.get("free") or 0],
                       "etfSell": pend.get("etfSell"), "etfBuy": pend.get("etfBuy")},
           "nav": [[d, round(v / nav[0][1], 4)] for d, v in nav] if nav else [],
           "trades": (s.get("trades") or [])[-60:][::-1],
           "backtest": {"versions": vers, "randomCombo": bt.get("randomCombo")}}
    (public_dir / "dual_momentum.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"雙動能：訊號 {(s.get('gem') or {}).get('sig')}、排名 {len(doc['rows'])} 檔、持股 {len(pos)}")
