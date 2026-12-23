#!/usr/bin/env python3
"""
大盤大跌後的類股反彈（sw_grouprb，研究 V3）每日紙上追蹤：只記錄，不推播、不下單、不當交易訊號、不調參數
使用者 2026-12-23 在決定卡選「開始紙上追蹤」；規則以 scripts/research_rebound_group.py 的 sig_of(V3)、sim() 為準（docs/research/sw_grouprb.md 第 4、7 節）
  大盤（t−1 收盤）：加權離 250 日最高收盤 ≥ 10%；類股條件用 t−1；個股條件用 t
  A 版（t 收盤買）：收盤後才算得出完整訊號 → 買價是事後記的；收盤漲停算買不到
  B 版（t+1 收盤買）：事前寫下的紀錄（回測夏普同樣約 0.90）；t+1 收盤漲停買不到
  兩版都：抱 20 個交易日（買進日算第 1 天）、隔天開盤賣，跌停順延；不設停損；10 格、每格 1/10、滿了成交金額大的優先（沒排進的也記）；成本 stock_swing
  每天記：訊號寫入時間、當天幾檔與原因（大盤沒大跌／沒有股票符合）、同期加權報酬
  從 START（上線後第一個交易日）開始，不回填（回測裡 12-03 進的 3044 健鼎不算）
資料：data/research/yahoo_adj（grouprb-paper.yml 每次抓近 3 年 Yahoo 還原日線，不進 git）
輸出：data/strategy/grouprb_paper.json；summary.closed 滿 30 筆轉回研究 thread
用法：python scripts/grouprb_paper.py [--check]（--check：和 data/research/reports/sw_grouprb_trades.csv 對 2025 起的進場）
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "strategy" / "grouprb_paper.json"
TPE = timezone(timedelta(hours=8))
START = os.environ.get("GRB_START") or "2026-12-24"   # GRB_START 只給試跑（配 --dry-run）
TARGET = 30


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    import numpy as np
    import research_rebound_group as R
    G, N = R.G, R.N
    days = list(G["days"])
    last = days[-1]
    sig = R.sig_of(R.V3)
    names = R.names() if hasattr(R, "names") else {}
    print(f"資料 {days[0]}～{last}，{len(G['codes'])} 檔")
    if a.check:
        ref = []
        with open(DATA / "research" / "reports" / "sw_grouprb_trades.csv", encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r["進場日"] >= "2025-01-01":
                    ref.append((r["進場日"], r["代號"]))
        r = R.sim(R.V3, sig=sig, start="2025-01-01")
        mine = {(t["in"], t["code"]) for t in r.trades} | {(o["in"], o["code"]) for o in r.extra["open"]}
        want = set(ref)
        print(f"核對 2025 起進場：研究 {len(want)} 筆、我 {len(mine)} 筆；少 {sorted(want - mine)}；多 {sorted(mine - want)}")
        if a.dry_run and not os.environ.get("GRB_START"):
            return 0
    if last < START:
        print(f"資料只到 {last}，{START} 才開始記")
        if a.dry_run or a.check:
            return 0
    st = _load(OUT, None) or {"start": START, "params": R.V3, "days": {}, "note": "只紙上記錄，不推播、不下單"}
    t0 = int(np.searchsorted(np.array(days), START))
    mk = R.mkdd()
    tw = G["TW"]
    now = datetime.now(TPE).isoformat(timespec="minutes")
    import build_margin
    known = days
    valid = (np.isfinite(G["C"]) & ~G["BAD"]).sum(axis=1)
    for t in range(t0, len(days)):
        d = days[t]
        if d in st["days"]:
            continue
        nxt = build_margin.add_trading_days(DATA, d, 1, known)
        nv, pv = int(valid[t]), int(valid[t - 1]) if t else 0
        js = np.flatnonzero(sig[t] & ~G["BAD"][t])
        if mk[t] > -R.V3["mk"]:
            why = f"大盤沒大跌：前一天加權離 250 日最高收盤 {mk[t] * 100:+.1f}%（要 ≤ −10%）"
        elif not len(js):
            why = f"大盤離高 {mk[t] * 100:+.1f}%，但沒有股票同時符合跌深、自己轉強、類股轉強、營收年增 ≥ 0、不追大漲爆量"
        else:
            why = ""
        rows = sorted(({"code": G["codes"][j], "name": names.get(G["codes"][j], ""), "close": round(float(G["C"][t, j]), 2),
                        "valueYi": round(float(G["VAL"][t, j]) / 1e8, 2)} for j in js), key=lambda x: -x["valueYi"])
        st["days"][d] = {"recordedAt": now, "n": len(rows), "why": why, "rows": rows, "mkDD": round(float(mk[t]) * 100, 2),
                         "twii": round(float(tw[t]), 2) if np.isfinite(tw[t]) else None, "validN": nv,
                         "dataIncomplete": bool(pv and nv < 0.95 * pv),
                         "late": now > f"{nxt}T13:25"}   # 晚於下一個交易日 13:25 才寫下 → 漏記，B 版不算
    # 訊號一律用當天寫下的 rows（之後 Yahoo 修正還原價、營收也不改紀錄）
    sigA, sigB = sig.copy(), sig.copy()
    sigA[t0:], sigB[t0:] = False, False
    gone = []
    for d, x in st["days"].items():
        if d < START:
            continue
        t = days.index(d) if d in days else None
        for r in x["rows"]:
            j = R.CI.get(r["code"])
            if j is None or t is None:
                gone.append({"date": d, "code": r["code"], "name": r.get("name", ""), "why": "Yahoo 清單沒有這檔（可能下市或停牌）"})
                continue
            sigA[t, j] = True
            if not x.get("late"):
                sigB[t, j] = True
    # 兩版紙上組合（用同一套 sim 從 START 起算；只用到當天為止的資料）
    out, prev = {}, st.get("portfolio") or {}
    for k, p, sg in (("A_close_t", R.V3, sigA), ("B_close_t1", {**R.V3, "entry": "lag"}, sigB)):
        r = R.sim(p, sig=sg, start=START)
        tr = [t for t in r.trades if t["in"] >= START]
        tws = {d: tw[i] for i, d in enumerate(days)}
        for t in tr:
            a0, a1 = tws.get(t["in"]), tws.get(t["out"])
            t["twii"] = round((a1 / a0 - 1) * 100, 2) if a0 and a1 else None
            t["ret"] = round(t["ret"] * 100, 2)
        eq = r.eq
        here = {t["code"] for t in tr} | {o["code"] for o in r.extra["open"]}
        kept = [dict(o, gone="Yahoo 清單沒有這檔了，保留上次紀錄") for o in (prev.get(k) or {}).get("open", [])
                if o["code"] not in R.CI and o["code"] not in here]
        kept += [dict(o, gone="Yahoo 清單沒有這檔了，保留上次紀錄") for o in (prev.get(k) or {}).get("trades", [])
                 if o["code"] not in R.CI and o["code"] not in here]
        kept += [o for o in (prev.get(k) or {}).get("gone", []) if o["code"] not in R.CI and o["code"] not in here]   # 前一次的 gone 也帶下來
        kept = list({(o["code"], o.get("in")): o for o in kept}.values())   # 同一檔、同一進場日去重；又出現在清單的自然移除
        out[k] = {"gone": kept, "trades": tr, "open": [o | {"ret": round(o["ret"] * 100, 2)} for o in r.extra["open"]], "miss": r.extra["miss"],
                  "nav": [[d, round(v, 5)] for d, v in eq.items() if d >= START]}
    st["portfolio"] = out
    st["gone"] = gone
    st["noteTwii"] = "trades 的 twii＝進場日收盤到出場日收盤的加權報酬；個股是出場日開盤賣，兩者差半天"
    closedB = len(out["B_close_t1"]["trades"])   # B 版不含漏記那天的買進
    st["summary"] = {"asof": last, "signals": sum(x["n"] for x in st["days"].values()), "closed": closedB,
                     "closedA": len(out["A_close_t"]["trades"]), "target": TARGET,
                     "note": f"B 版（t+1 收盤買）已出場 {closedB} 筆；滿 {TARGET} 筆轉回研究評估"}
    st["updatedAt"] = now
    print(json.dumps(st["summary"], ensure_ascii=False))
    print(f"{last}：{st['days'].get(last, {}).get('n')} 檔；{st['days'].get(last, {}).get('why')}")
    if a.dry_run:
        for d, x in st["days"].items():
            print(d, x["n"], [r["code"] for r in x["rows"]], "有效", x["validN"], "不齊" if x["dataIncomplete"] else "", "漏記" if x["late"] else "")
        for k, v in st["portfolio"].items():
            print(k, "出場", [(t["code"], t["in"], t["out"], t["ret"]) for t in v["trades"]], "持有", [(o["code"], o["in"]) for o in v["open"]], v["miss"])
    if not a.dry_run:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
