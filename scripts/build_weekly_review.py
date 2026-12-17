"""
復盤檢討 → public/data/weekly-review.json：data/research/weekly/<週五>.json（scripts/weekly_review.py，每週六產生）最近 26 週
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from build_scorecard import alerts
from build_strategy import TPE, _load


def build(data_dir: Path, public_dir: Path):
    fs = sorted((data_dir / "research" / "weekly").glob("20*.json"))[-26:]
    weeks = []
    for f in reversed(fs):
        d = _load(f, {}) or {}
        if d.get("reports"):
            weeks.append({"from": d["from"], "to": d["to"], "createdAt": d.get("createdAt"), "reports": d["reports"]})
    doc = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "weeks": weeks, "alerts": alerts(data_dir)}
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "weekly-review.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"復盤檢討：{len(weeks)} 週 → public/data/weekly-review.json")
