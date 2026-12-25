#!/usr/bin/env python3
"""
Qullamaggie 三種交易（突破／EP 跳空／拋物線做空）回測；規格 docs/research/qulla/prereg.md；只算、不下單
  need   數各種參數範圍要多少 1 分 K、缺多少，輸出缺的清單 data/research/qulla/need_1m.json（intraday_qulla 抓）
  scan   三種策略 × 原文／台股版 × 收盤／盤中：單筆統計、帳戶、逐一拿掉規則 → scan.json
用法：python scripts/research_qulla.py need｜scan（個股日線只有 Actions 有：research.yml job=study）
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_qulla_lib as Q  # noqa: E402

G = Q.G
WIDE = {"bo 主版本": Q.BO, "bo 原文": Q.LIT["bo"], "bo 鄰近": {**Q.BO, "rank": .8, "adr": .03, "run": .2, "age": 5}, "bo 不看型態": {**Q.BO, "hl": False, "contr": False},
        "bo 近10天高": {**Q.BO, "line": "top10"}, "bo 全拿掉": {**Q.BO, "hl": False, "contr": False, "trend": False},
        "ep 主版本": Q.EP, "ep 原文": Q.LIT["ep"], "ep 原文不看財報": {**Q.LIT["ep"], "rev": None, "eps": None}, "ep 鄰近": {**Q.EP, "gap": .04, "rev": 0.0},
        "ep 不看營收": {**Q.EP, "rev": None}, "ps 主版本": Q.PS, "ps 原文": Q.LIT["ps"], "ps 鄰近": {**Q.PS, "up": .4}, "ps 不管券": {**Q.PS, "short": False}}
FETCH = ["bo 主版本", "bo 原文", "bo 鄰近", "bo 不看型態", "bo 近10天高", "ep 主版本", "ep 原文不看財報", "ep 鄰近", "ep 不看營收", "ps 主版本", "ps 原文", "ps 鄰近"]


def dump(nm, x):
    Q.OUT.mkdir(parents=True, exist_ok=True)
    f = lambda v: round(float(v), 4) if isinstance(v, (float, np.floating)) else int(v) if isinstance(v, np.integer) else str(v)  # noqa: E731
    clean = lambda v: {str(k): clean(z) for k, z in v.items()} if isinstance(v, dict) else [clean(z) for z in v] if isinstance(v, (list, tuple)) else \
        v if v is None or isinstance(v, (int, str, bool)) else f(v)  # noqa: E731
    (Q.OUT / f"{nm}.json").write_text(json.dumps(clean(x), ensure_ascii=False, indent=0), encoding="utf-8")


def need():
    F, have, res, tot = Q.feats(), {}, {}, {}
    for f in sorted((Q.L.D / "intraday_1m").glob("*.json.gz")):
        have[f.name[:7]] = set(json.loads(gzip.decompress(f.read_bytes())))
    pc = Q.sh(Q.L.ff(G["C"]))
    for nm, p in WIDE.items():
        m = Q.need_mask(p)
        ks = [(int(t), int(j)) for t, j in zip(*np.nonzero(m))]
        miss = [k for k in ks if f"{G['days'][k[0]]}|{G['codes'][k[1]]}" not in have.get(G["days"][k[0]][:7], ())]
        E = Q.events_close(p)
        res[nm] = {"要": len(ks), "缺": len(miss), "收盤版事件": len(E["t"]), "收盤版 2020 前": sum(G["days"][t] < "2020" for t in E["t"])}
        if nm in FETCH:
            tot.update({k: 1 for k in miss})
        print(nm, res[nm], flush=True)
    rows = sorted(([G["days"][t], G["codes"][j], round(float(pc[t, j]), 4)] for t, j in tot), reverse=True)
    res["合計要抓"] = len(rows)
    res["日線"] = {"起": G["days"][0], "迄": G["days"][-1], "檔數": len(G["codes"]), "整天刪掉": G["dropped"], "燈號天數（紅黃綠）": np.bincount(F["light"], minlength=3).tolist()}
    dump("need", res)
    (Q.OUT / "need_1m.json").write_text(json.dumps(rows), encoding="utf-8")
    print(res["合計要抓"], res["日線"])


if __name__ == "__main__":
    a = time.time()
    Q.L.load()
    {"need": need}[sys.argv[1]](*sys.argv[2:])
    print("秒", round(time.time() - a))
