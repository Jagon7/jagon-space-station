#!/usr/bin/env python3
"""產業鏈地圖：每日把地圖公司的重大訊息記成「待查證」清單。

只讀 data/announcements.json（fetch_data.py 已抓上市＋上櫃）與 config/industry_map_codes.json，
不連網、不推播、不改地圖內容。輸出 data/industry_map/pending.json。
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
OUT = ROOT / "data/industry_map/pending.json"
# 可能改變供應關係、出貨階段或營收比重的主旨
RULES = [
    ("訂單合約", r"訂單|合約|契約|長約|供貨|供應|承攬|得標"),
    ("合作投資", r"合作|策略聯盟|合資|併購|收購|股份轉換|取得.*股權|處分.*股權"),
    ("擴產設備", r"擴產|擴建|建廠|新廠|產能|機器設備|廠務"),
    ("法說會", r"法人說明會|法說會|業績發表會"),
    ("澄清", r"澄清|媒體報導"),
]
SKIP = r"背書保證|資金貸與|庫藏股|限制員工權利|員工認股|董事會決議.*股利|除權|除息|公司債.*(轉換|付息)"


def main() -> None:
    codes = json.loads((ROOT / "config/industry_map_codes.json").read_text(encoding="utf-8"))["codes"]
    ann = json.loads((ROOT / "data/announcements.json").read_text(encoding="utf-8"))["data"]
    old = json.loads(OUT.read_text(encoding="utf-8"))["items"] if OUT.exists() else []
    seen = {(x["code"], x["date"], x["time"], x["content"]) for x in old}
    new = []
    for a in ann:
        if a["code"] not in codes or re.search(SKIP, a["content"]):
            continue
        kind = next((k for k, p in RULES if re.search(p, a["content"])), None)
        key = (a["code"], a["date"], a["time"], a["content"])
        if kind and key not in seen:
            seen.add(key)
            new.append({"code": a["code"], "name": a["name"], "date": a["date"], "time": a["time"], "kind": kind,
                        "content": a["content"], "chains": codes[a["code"]]["chains"], "status": "待查證"})
    items = sorted(new + old, key=lambda x: (x["date"], x["time"]), reverse=True)
    if new or not OUT.exists():
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"產業鏈地圖：重大訊息 {len(ann)} 則，地圖公司 {len(codes)} 家，新增待查證 {len(new)} 則，累計 {len(items)} 則")


if __name__ == "__main__":
    main()
