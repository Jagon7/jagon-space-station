#!/usr/bin/env python3
"""兩個當沖上線版本的逐筆明細（策略總表用；只算、不下單）→ data/research/reports/{dt50b_hot,dt50_v1x}_0905_trades.csv
  人氣王收紅（HOT）：原版 09:05 逐筆裡，訊號日週轉率 ≥ 10% 的
  當沖比暴增（V1X）：候選（signals.json.gz 的 V1+）09:45 前出現早盤力竭，下一分鐘開盤空；停損昨收 +7.5%、收盤補
兩個都扣成本 0.23%＋滑價 0.10%，和 docs/research/dt50_live.md 的回測同口徑。資料都在 repo，本機可跑（約 1 分鐘）"""
from __future__ import annotations

import csv
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_dt50_deep import COST, _exh, _short  # noqa: E402

DATA = Path(__file__).resolve().parent.parent / "data"
REP, O = DATA / "research" / "reports", DATA / "research" / "dt50"
START = "2020-06-01"


def _gz(p):
    return json.loads(gzip.decompress(Path(p).read_bytes()))


def _rows(name):
    with open(REP / f"{name}_0905_trades.csv", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _save(name, rows):
    with open(REP / f"{name}_0905_trades.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    r = np.array([float(x["報酬%（扣 0.33%）"]) for x in rows])
    print(f"{name}：{len(r)} 筆、每筆 {r.mean():+.3f}%、勝率 {(r > 0).mean():.1%}")


def hot():
    ft = _gz(O / "second" / "deep_feat.json.gz")["BA24"]
    _save("dt50b_hot", [r for r in _rows("dt50b_a24") if (ft.get(f"{r['日期']}|{r['代號']}", {}).get("週轉率") or 0) >= 0.10])


def v1x():
    names = {r["代號"]: r["名稱"] for r in _rows("dt50_v1")}
    by: dict = {}
    for x in _gz(O / "signals.json.gz")["V1+"]:
        if x[0] >= START:
            by.setdefault(x[0][:7], []).append(x)
    out = []
    for ym, xs in sorted(by.items()):                     # 一次只讀一個月，省記憶體
        B = _gz(DATA / "research" / "intraday_1m" / f"{ym}.json.gz")
        for x in xs:
            v = B.get(f"{x[0]}|{x[1]}")
            if not v or not v[1] or v[1][0][0] != 0:
                continue
            a = np.array(v[1], float)
            a[:, 1:5] = x[3] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
            i = _exh(a, x[2])
            y = _short(a, i, x[2], x[6]) if i is not None else None
            if y:
                m = int(a[i, 0])
                out.append({"日期": x[0], "代號": x[1], "名稱": names.get(x[1], ""), "方向": "空", "昨收": round(x[2], 2), "進場": f"{9 + m // 60:02d}:{m % 60:02d}",
                            "報酬%（扣 0.33%）": round((y[0] - COST) * 100, 3), "出場": "停損 昨收+7.5%" if y[1] else "收盤回補"})
        del B
    _save("dt50_v1x", sorted(out, key=lambda r: (r["日期"], r["代號"])))


if __name__ == "__main__":
    hot()
    v1x()
