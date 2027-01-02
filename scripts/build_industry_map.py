"""
產業鏈地圖 → public/data/industry_map.json（網站 /industry-map 頁讀，頁面本體在 public/maps/industry.html）。
資料 data/industry_map/map.json 由「打造個股與產業鏈地圖」thread 的 build.py 產生（13 條鏈起），網站只負責顯示，不改內容。
"""
from __future__ import annotations

import json
from pathlib import Path


def build(data_dir: Path, public_dir: Path):
    src = data_dir / "industry_map" / "map.json"
    if not src.exists():
        print("產業鏈地圖：沒有 data/industry_map/map.json，頁面會顯示讀取失敗")
        return
    d = json.loads(src.read_text(encoding="utf-8"))
    for k in ("cats", "groups", "name", "S", "CH", "C", "X", "R", "G", "N"):
        if k not in d:
            raise ValueError(f"產業鏈地圖資料缺欄位 {k}")
    (public_dir / "industry_map.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    m = d.get("meta") or {}
    print(f"產業鏈地圖：{len(d['CH'])} 條鏈、{len(d['C'])} 張個股卡、{len(d['R'])} 條關係（資料 {m.get('builtAt', '不知道')}）")
