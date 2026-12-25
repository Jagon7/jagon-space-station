#!/usr/bin/env python3
"""
強勢股低接＋留強汰弱（ovndip）：把日線整理成「股票×日」事件表，樣本內、樣本外分兩個檔（樣本內研究時不碰樣本外檔）
  只有 Actions 有 yahoo_adj，所以先在那裡輸出，後面的回測在本機就能跑
  價格欄位都是「相對當天參考價」；隔天欄位（n*）是「相對隔天參考價」，除權息、停牌都對得上
  留下的列：前一天為止 20 天漲幅前 20%、或前 10 天有漲停、或當天跌破前 20 天最低、或當天漲 ≥ 5%、或隨機 12%（對照用，w＝1/0.12）
用法：python scripts/research_ovndip_export.py is｜oos
"""
from __future__ import annotations

import bisect
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50_lib as L  # noqa: E402

OUT = L.D / "ovndip"
START, SAMPLE = "2014-01-06", 0.12


def main(which: str):
    G = L.load(L.IS_END if which == "is" else None)
    days, sh, b, rs = G["days"], L.sh, L.b, L.rs
    O, H, Lo, C, REF, BAD, AF, V = (G[k] for k in ("O", "H", "L", "C", "REF", "BAD", "AF", "V"))
    with np.errstate(invalid="ignore", divide="ignore"):
        o, h, lo, c = ((np.where(BAD, np.nan, x / REF)) for x in (O, H, Lo, C))
        isl = b(C >= G["lu"])
        f = {"o": o, "h": h, "l": lo, "c": c, "lu": G["lu"] / REF, "ld": G["ld"] / REF, "ref": REF}
        bf = lambda x: pd.DataFrame(sh(x, -1)).bfill(limit=20).to_numpy()  # noqa: E731  下一個有成交的日子
        f.update(no=bf(o), nh=bf(h), nl=bf(lo), nc=bf(c), nld=bf(np.where(BAD, np.nan, G["ld"] / REF)))
        f["n2o"] = pd.DataFrame(sh(f["no"], -1)).bfill(limit=20).to_numpy()
        p = {"r1": G["r1"], "r5": L.ret(5), "r20": L.ret(20), "r60": L.ret(60)}
        p["pct20"] = L.pct(p["r20"])
        p["lu10"], p["lu5"] = rs(isl.astype(float), 10), rs(isl.astype(float), 5)
        p["lu0"] = isl.astype(float)
        p["hi250"] = AF / rs(AF, 250, "max", 120) - 1
        for n in (5, 10, 20, 60):
            p[f"ma{n}"] = AF / rs(AF, n, "mean") - 1
        p["val20"], p["val"] = G["val20"] / 1e8, G["VAL"] / 1e8
        p["vr"] = V / sh(G["v20"])
        p["sd20"] = rs(np.where(np.isfinite(G["r1"]), G["r1"], np.nan), 20, "std")
        p["on20"], p["id20"] = rs(G["on"], 20, "mean"), rs(G["id"], 20, "mean")
        p["body"] = G["id"]
        p["lo20"] = rs(Lo * G["K"], 20, "min") / AF              # 前 20 天最低 ÷ 前一天收盤
        p["lo60"] = rs(Lo * G["K"], 60, "min") / AF
        mg = L.margin()["bal"]
        p["mg5"] = mg / sh(mg, 5) - 1
        p["mgv"] = mg * 1000 / G["v20"]                          # 融資餘額 ÷ 20 日均量（天）
        p["dtr"] = L.dtr()
        U = G["U"]
    f.update({"p_" + k: sh(v) for k, v in p.items()})
    U1 = L.shb(U)
    D = np.zeros(C.shape, bool)
    for r in json.loads((L.D / "disposal_hist.json").read_text(encoding="utf-8"))["rows"]:
        j = G["ci"].get(r[1])
        if j is not None:
            D[bisect.bisect_left(days, r[3]):bisect.bisect_right(days, r[4]), j] = True
    rnd = np.random.default_rng(7).random(C.shape) < SAMPLE
    if which != "is":                                            # 同一顆種子、樣本外檔只存 2020 起
        pass
    with np.errstate(invalid="ignore"):
        keep = U1 & ~BAD & np.isfinite(c) & ((f["p_pct20"] >= 0.8) | (f["p_lu10"] >= 1) | (lo < f["p_lo20"]) | (c >= 1.05) | rnd)
    keep[:bisect.bisect_left(days, START if which == "is" else "2020-01-01")] = False
    t, j = np.nonzero(keep)
    out = {k: v[t, j].astype(np.float32) for k, v in f.items()}
    out.update(t=t.astype(np.int16), j=j.astype(np.int16), disp=D[t, j], rnd=rnd[t, j], days=np.array(days), codes=np.array(G["codes"]),
               tw=G["TW"], mkt=G["mkt"], nU=U1.sum(1).astype(np.int16))
    # 大盤狀態（每天，前一天以前可算）：股池漲家比、強勢股隔夜平均
    OUT.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(OUT / f"ev_{which}.npz", **out)
    print(which, len(t), days[t[0]], days[t[-1]], round((OUT / f"ev_{which}.npz").stat().st_size / 1e6, 1), "MB", "dropped", G["dropped"])
    print({k: round(float(np.isnan(v).mean()), 3) for k, v in out.items() if v.dtype == np.float32})


if __name__ == "__main__":
    main(sys.argv[1])
