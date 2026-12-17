#!/usr/bin/env python3
"""
盤中偵測 WAP（VWAP／TWAP 演算法拆單）單：盤中的成交型態，能不能看出當天外資或投信在大買／大賣？（2026-12-17 使用者新專案，第一階段）

限制：逐筆成交沒有身分，盤中看不到是誰下的；這裡是找「像演算法拆單」的型態，再用收盤後的三大法人買賣超驗證。
資料：orderflow_ticks.py 的 5 分鐘 bar（Actions cache ~/.cache/jss-orderflow/<日期>.json，前 100 大成交，2026-05-19 起）
      {代號: [[bar, 買張, 賣張, 買金額, 賣金額, 大單買金額, 大單賣金額, 收盤價, 筆數], ...]}；bar＝(分鐘 − 9:00) ÷ 5
      三大法人個股買賣超：證交所 T86、櫃買 dailyTrade（借用 fetch_t86_hist.twse／tpex，只讀不改）→ data/research/wap/inst.json
事先寫死（看結果前）：
  判斷時點 10:30（bar < 18）、11:30（bar < 30）
  特徵（只用判斷時點前的 bar）：imb 累計失衡＝(買金額 − 賣金額) ÷ (買＋賣)；tstat 每根失衡的 t 值（平均 ÷ 標準差 × √根數）；
        run 結尾連續同向根數（帶正負號）；big 大單失衡 ÷ 成交金額；各自再算 z＝(今天 − 近 20 天同時點平均) ÷ 標準差
  標籤：外資、投信各自買賣超 ÷ 當天成交股數，≥ +10%＝大買、≤ −10%＝大賣
  交易：|特徵 z| 超過樣本內 90 分位 → 判斷時點價（最後一根 bar 收盤）順勢做到收盤，扣當沖成本（bt/costs stock_daytrade）
  樣本內＝日期前 60%、之後樣本外
輸出：data/research/wap/result.json、docs/research/wap.md
用法：python scripts/research_wap.py [--cache 目錄] [--no-fetch]
"""
from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402

OUTD = DATA / "research" / "wap"
DOC = ROOT / "docs" / "research" / "wap.md"
T_BARS = {"10:30": 18, "11:30": 30}
FEATS = ["imb", "tstat", "run", "big"]
BIG_PCT = 10.0
IS_FRAC = 0.6
COST = costs.cost("stock_daytrade") * 100 if hasattr(costs, "cost") else 0.23


def fetch_inst(days: list, codes: set) -> dict:
    import fetch_t86_hist as F
    OUTD.mkdir(parents=True, exist_ok=True)
    p = OUTD / "inst.json"
    have = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    todo = [d for d in days if d not in have]
    print(f"三大法人：{len(days)} 天，要抓 {len(todo)} 天", flush=True)
    for n, d in enumerate(todo, 1):
        got = {}
        for fn in (F.twse, F.tpex):
            r = fn(d)
            if r:
                got.update({c: v for c, v in r.items() if c in codes})
            time.sleep(3)
        have[d] = got
        if n % 20 == 0:
            p.write_text(json.dumps(have, separators=(",", ":")), encoding="utf-8")
            print(f"  {n}/{len(todo)}", flush=True)
    OUTD.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(have, separators=(",", ":")), encoding="utf-8")
    return have


def feats(bars: list, kT: int):
    pre = [b for b in bars if b[0] < kT]
    if len(pre) < kT * 0.7:
        return None
    buy, sell = sum(b[3] for b in pre), sum(b[4] for b in pre)
    if buy + sell <= 0:
        return None
    per = [(b[3] - b[4]) / (b[3] + b[4]) for b in pre if b[3] + b[4] > 0]
    sd = st.pstdev(per) if len(per) > 2 else 0
    tstat = st.mean(per) / sd * len(per) ** 0.5 if sd else 0.0
    run, sgn = 0, 0
    for x in reversed(per):
        s = 1 if x > 0 else -1 if x < 0 else 0
        if s == 0 or (sgn and s != sgn):
            break
        sgn, run = s, run + 1
    return {"imb": (buy - sell) / (buy + sell), "tstat": tstat, "run": run * sgn,
            "big": sum(b[5] - b[6] for b in pre) / (buy + sell), "px": pre[-1][7]}


def auc(x, y):
    x, y = np.asarray(x, float), np.asarray(y, bool)
    p, n = x[y], x[~y]
    if len(p) < 5 or len(n) < 5:
        return None
    if np.nanstd(x) == 0:
        return None
    rk = np.argsort(np.argsort(np.r_[p, n])) + 1
    return float((rk[:len(p)].sum() - len(p) * (len(p) + 1) / 2) / (len(p) * len(n)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/jss-orderflow"))
    ap.add_argument("--no-fetch", action="store_true")
    a = ap.parse_args()
    cache = Path(a.cache)
    files = sorted(cache.glob("20*.json"))
    print(f"5 分鐘 bar：{len(files)} 天（{cache}）", flush=True)
    if len(files) < 40:
        print("資料不夠（< 40 天），停止")
        return
    days = [f.stem for f in files]
    B = {f.stem: json.loads(f.read_text(encoding="utf-8")) for f in files}
    codes = {c for d in B.values() for c in d if not c.startswith("_")}
    inst = fetch_inst(days, codes) if not a.no_fetch else json.loads((OUTD / "inst.json").read_text(encoding="utf-8"))
    # 每檔每天：特徵、當天成交股數、收盤
    rows = []
    hist = {}   # (code, T) -> 過去每天的特徵
    for d in days:
        for c, bars in B[d].items():
            if c.startswith("_") or not bars:
                continue
            vol_sh = sum(b[1] + b[2] for b in bars) * 1000
            au = (B[d].get("_auction") or {}).get(c)
            close = (au[1] if au and au[1] else None) or bars[-1][7]
            if au and au[0]:
                vol_sh += au[0] * 1000
            lab = (inst.get(d) or {}).get(c)
            for T, kT in T_BARS.items():
                f = feats(bars, kT)
                if not f:
                    continue
                h = hist.setdefault((c, T), [])
                z = {}
                if len(h) >= 20:
                    for k in FEATS:
                        xs = [x[k] for x in h[-20:]]
                        s = st.pstdev(xs)
                        z[k] = (f[k] - st.mean(xs)) / s if s else 0.0
                h.append(f)
                if not z or not lab or not vol_sh:
                    continue
                rows.append({"d": d, "c": c, "T": T, **{k: f[k] for k in FEATS}, **{k + "Z": z[k] for k in FEATS},
                             "fPct": lab[0] / vol_sh * 100, "tPct": lab[1] / vol_sh * 100,
                             "rest": (close / f["px"] - 1) * 100 if f["px"] else None})
    if not rows:
        print("沒有可用樣本（法人資料或歷史不足），停止")
        return
    ds = sorted({r["d"] for r in rows})
    cut = ds[int(len(ds) * IS_FRAC)]
    res = {"days": len(ds), "from": ds[0], "to": ds[-1], "cut": cut, "n": len(rows), "cost": COST, "T": {}}
    for T in T_BARS:
        R = [r for r in rows if r["T"] == T]
        out = {}
        for who, key in (("外資", "fPct"), ("投信", "tPct")):
            for side, sg in (("大買", 1), ("大賣", -1)):
                lab = lambda r: r[key] * sg >= BIG_PCT  # noqa: E731
                cell = {}
                for p, X in (("IS", [r for r in R if r["d"] < cut]), ("OOS", [r for r in R if r["d"] >= cut])):
                    y = [lab(r) for r in X]
                    cell[p] = {"n": len(X), "pos": sum(y), **{f: auc([r[f] * sg for r in X], y) for f in FEATS + [k + "Z" for k in FEATS]}}
                out[f"{who}{side}"] = cell
        # 相關：特徵 vs 外資＋投信淨買佔比
        corr = {}
        for p, X in (("IS", [r for r in R if r["d"] < cut]), ("OOS", [r for r in R if r["d"] >= cut])):
            y = np.array([r["fPct"] + r["tPct"] for r in X])
            corr[p] = {f: float(np.corrcoef([r[f] for r in X], y)[0, 1]) for f in FEATS + [k + "Z" for k in FEATS]} if len(X) > 30 else {}
        # 交易：用 tstatZ、imbZ（樣本內 90 分位）
        trade = {}
        for f in ("tstatZ", "imbZ", "bigZ"):
            IS = [r for r in R if r["d"] < cut and r["rest"] is not None]
            thr = float(np.quantile([abs(r[f]) for r in IS], 0.9)) if IS else None
            cell = {"thr": thr}
            for p, X in (("IS", IS), ("OOS", [r for r in R if r["d"] >= cut and r["rest"] is not None])):
                pn = [(1 if r[f] > 0 else -1) * r["rest"] - COST for r in X if abs(r[f]) > thr]
                cell[p] = {"n": len(pn), "avg": st.mean(pn) if pn else None,
                           "t": st.mean(pn) / (st.stdev(pn) / len(pn) ** 0.5) if len(pn) > 2 and st.stdev(pn) else None,
                           "win": sum(x > 0 for x in pn) / len(pn) * 100 if pn else None}
            trade[f] = cell
        res["T"][T] = {"auc": out, "corr": corr, "trade": trade}
    OUTD.mkdir(parents=True, exist_ok=True)
    (OUTD / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    f2 = lambda v, fmt="{:.2f}": "—" if v is None else fmt.format(v)  # noqa: E731
    L = ["# 盤中偵測 WAP 單（第一階段：5 分鐘主動買賣）", "",
         f"> `scripts/research_wap.py`・{res['from']}～{res['to']}（{res['days']} 天、{res['n']} 筆股票×時點）・樣本內 < {cut} ≤ 樣本外・"
         f"標籤：外資／投信買賣超 ≥ ±{BIG_PCT:g}% 當天成交股數・當沖成本 {COST:.2f}%", "",
         "- AUC：特徵（依方向調正負）分辨「大買」或「大賣」的能力，0.5＝猜。Z＝跟自己近 20 天同時點比。", ""]
    for T, v in res["T"].items():
        L += [f"## 判斷時點 {T}", "", "| 標籤 | 樣本內 筆數／正例 | " + "｜".join(FEATS + [k + "Z" for k in FEATS]) + "（樣本內 AUC） | 同（樣本外 AUC） |", "|---|---|---|---|"]
        for lab, cell in v["auc"].items():
            a1, a2 = cell["IS"], cell["OOS"]
            L.append(f"| {lab} | {a1['n']}／{a1['pos']} | " + " ".join(f2(a1[f]) for f in FEATS + [k + "Z" for k in FEATS]) +
                     " | " + " ".join(f2(a2[f]) for f in FEATS + [k + "Z" for k in FEATS]) + f"（樣本外正例 {a2['pos']}） |")
        L += ["", "相關（特徵 vs 外資＋投信淨買佔比）：樣本內 " + "、".join(f"{k} {f2(x)}" for k, x in v["corr"].get("IS", {}).items()) +
              "；樣本外 " + "、".join(f"{k} {f2(x)}" for k, x in v["corr"].get("OOS", {}).items()), "",
              "| 交易（順勢做到收盤） | 門檻 | 樣本內 筆數／每筆／t／勝率 | 樣本外 筆數／每筆／t／勝率 |", "|---|---|---|---|"]
        for f, cell in v["trade"].items():
            L.append(f"| {f} | {f2(cell['thr'])} | " + " | ".join(
                f"{cell[p]['n']}／{f2(cell[p]['avg'], '{:+.2f}%')}／{f2(cell[p]['t'])}／{f2(cell[p]['win'], '{:.0f}%')}" for p in ("IS", "OOS")) + " |")
        L.append("")
    DOC.write_text("\n".join(L), encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
