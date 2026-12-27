#!/usr/bin/env python3
"""
波段策略每日紙上追蹤：只記錄，不下單、不調參數（營收搶跑 sx_early_rev 2026-12-27 起由營運 early_rev_live.py 讀這份推播）；規格 docs/research/swing2_live.md
  sw_month_start 營收連三月驚喜、月初卡位；sw_slow_climb 慢漲＋營收好＋不貴（使用者 2026-12-25 選「兩個都紙上追蹤」）
  sw_month_start_early 同一套選股，改在營收截止日後第 1 個交易日出名單（使用者 2026-12-25 選「兩種進場都記錄」；回測看過才找到的，不是樣本外證據）
  第二輪（使用者 2026-12-26 選「兩個都追蹤」）：sx_early_rev 公布前先漲＋好營收＋不貴；sx_low_accrual 低應計＋營收加速
  sx_low_accrual_20 同一份低應計名單，改成 20 檔、每檔 5%（回測看過才找到的對照版，不是樣本外證據）
  規則與參數直接用 research_swing50_rebuild.CANDS、research_swing51_rebuild.CANDS（和回測同一份程式）
  run    收盤後記當天訊號、更新兩版紙上部位 → data/strategy/swing2_paper.json；--dry-run 只印不存
  check  和回測逐筆明細比對：進場都要在訊號裡；只用近 3 年日線重算，訊號要和全期一樣（不存檔）
兩版：
  close  t 收盤買（規格版；訊號收盤後才寫下，買價是事後記的）
  open   t+1 開盤買（事前紀錄；t+1 09:00 以後才寫下的標 late、不算）
資料：data/research/yahoo_adj 近 3 年還原日線（排程抓，不進 git）、月營收、財報；第二輪另用 swing51/bs.json.gz（research_swing51_fetch.py bsnew 更新）
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_margin  # noqa: E402
import research_swing50_lib as L  # noqa: E402
from bt.report import _names  # noqa: E402
from research_swing50_rebuild import CANDS  # noqa: E402

DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA / "strategy" / "swing2_paper.json"
IDS, EARLY, TARGET = ("sw_month_start", "sw_slow_climb", "sx_early_rev", "sx_low_accrual"), "sw_month_start_early", 30
ACC20 = "sx_low_accrual_20"
REVDAY = (EARLY, "sx_early_rev", "sx_low_accrual", ACC20)          # 只在營收截止日後第 1 個交易日有名單
START = "2026-12-28"
BACKTEST = {"sw_month_start": {"sharpe": 1.16, "luckSharpe": 1.02, "avg": 3.79, "win": 47, "mdd": -40.6, "hold": 25},
            EARLY: {"sharpe": 1.41, "luckSharpe": 1.23, "avg": 4.27, "win": 54, "mdd": -32.5, "hold": 26, "note": "看過全部資料才找到的進場日，不是樣本外證據"},
            "sw_slow_climb": {"sharpe": 1.09, "luckSharpe": 1.06, "avg": 7.96, "win": 51, "mdd": -50.7, "hold": 58},
            "sx_early_rev": {"sharpe": 1.28, "luckSharpe": 1.32, "avg": 3.24, "win": 53, "mdd": -24.8, "hold": 22},
            "sx_low_accrual": {"sharpe": 0.86, "luckSharpe": 1.01, "avg": 5.46, "win": 54, "mdd": -31.8, "hold": 63},
            ACC20: {"sharpe": 1.14, "luckSharpe": None, "avg": 7.44, "win": 55, "mdd": -30.9, "hold": 64, "note": "看過全部資料才找到的檔數，不是樣本外證據"}}


def cands():
    import research_swing50_ask as Q
    from types import SimpleNamespace as NS
    import research_swing51_rebuild as R51
    x = {c.id: c for c in CANDS + R51.CANDS if c.id in IDS}
    m = x["sw_month_start"]
    x[EARLY] = NS(id=EARLY, name="營收連三月驚喜、截止日後第 1 天買", params=dict(m.params), fn=lambda **k: Q.month(publish=True, H=k["H"]))
    a = x["sx_low_accrual"]
    x[ACC20] = NS(id=ACC20, name="低應計＋營收加速（20 檔版）", params={**a.params, "N": 20}, fn=a.fn)
    return x


def sig_of(c):
    return c.fn(**{k: v for k, v in c.params.items() if k != "N"})


def run(dry: bool) -> int:
    G = L.load()
    days, codes, names = G["days"], G["codes"], _names()
    st = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"start": START, "note": "紙上紀錄；營收搶跑（sx_early_rev）2026-12-27 起上線推播（scripts/early_rev_live.py，推隔天開盤買版），其餘只記錄；都不下單", "strategies": {}}
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
    valid = np.isfinite(G["C"]).sum(1)
    t0, bad = int(np.searchsorted(days, START)), 0
    print(f"資料 {days[0]}～{days[-1]}，{len(codes)} 檔；{START} 起記", flush=True)
    for k, c in cands().items():
        x = st["strategies"].setdefault(k, {"name": c.name, "params": c.params, "backtest": BACKTEST[k], "days": {}})
        try:
            s = sig_of(c)
        except Exception as e:                                       # 一個策略的資料壞了，不拖累其他策略
            bad += 1
            print("✗", k, repr(e), flush=True)
            continue
        ms, ed = set(L.month_starts()), set(L.rev_days().values())
        for t in range(t0, len(days)):
            d = days[t]
            if d in x["days"]:
                continue
            if t == len(days) - 1 and valid[t] < 0.95 * valid[t - 1]:
                print(f"{d} Yahoo 只有 {valid[t]} 檔（前一天 {valid[t - 1]}），今天先不記，下次補")
                continue
            js = np.flatnonzero(s.S[t])
            js = js[np.argsort(-s.score[t, js], kind="stable")]
            nxt = build_margin.add_trading_days(DATA, d, 1, days)
            why = "" if len(js) else ("不是每月第一個交易日" if k == "sw_month_start" and t not in ms else "不是營收截止日後第 1 個交易日" if k in REVDAY and t not in ed else "沒有股票符合全部條件")
            x["days"][d] = {"recordedAt": now, "late": now[:16] >= f"{nxt}T09:00", "n": len(js), "why": why, "validN": int(valid[t]),
                            "rows": [{"code": codes[j], "name": names.get(codes[j], ""), "close": round(float(G["C"][t, j]), 2), "score": round(float(s.score[t, j]), 4),
                                      "limitUp": bool(G["C"][t, j] >= G["lu"][t, j])} for j in js]}
        # 部位只用當時寫下的名單；之後 Yahoo 或營收修正都不改紀錄
        x["portfolio"], gone = {}, []
        for ver, entry in (("close", None), ("open", "open")):
            S, sc = np.zeros(s.S.shape, bool), np.full(s.S.shape, -1e18)
            for d, v in x["days"].items():
                t = G["di"].get(d)
                for r in v["rows"]:
                    j = G["ci"].get(r["code"])
                    if t is None or j is None:
                        gone.append({"date": d, "code": r["code"], "why": "日線裡沒有這檔或這天"})
                    elif not (ver == "open" and v["late"]):
                        S[t, j], sc[t, j] = True, r["score"]
            p = L.Sig(S, sc, c.params["H"])
            p.S = S                                                  # 記錄當天已在股池，之後資料修正不再剔除
            r = L.slots(p, N=c.params["N"], start=START, entry=entry)
            tw = {d: float(v) for d, v in zip(days, G["TW"])}
            tr = [{**q, "name": names.get(q["code"], ""), "ret": round(q["ret"] * 100, 2), "twii": round((tw[q["out"]] / tw[q["in"]] - 1) * 100, 2)} for q in r.trades]
            x["portfolio"][ver] = {"trades": tr, "open": [{**o, "name": names.get(o["code"], ""), "ret": round(o["ret"] * 100, 2)} for o in r.extra["open"]],
                                   "nav": [[d, round(v, 5)] for d, v in r.eq.items()]}
        x["gone"] = gone
        su = {}
        for ver, v in x["portfolio"].items():
            rt = [q["ret"] for q in v["trades"]]
            nv = np.array([1.0] + [q[1] for q in v["nav"]])
            su[ver] = {"closed": len(rt), "open": len(v["open"]), "avg": round(float(np.mean(rt)), 2) if rt else None, "win": round(float(np.mean(np.array(rt) > 0)) * 100) if rt else None,
                       "nav": round(float(nv[-1]), 4), "mdd": round(float((nv / np.maximum.accumulate(nv) - 1).min()) * 100, 1)}
        x["summary"] = {"asof": days[-1], "target": TARGET, "closed": su["open"]["closed"], **su, "note": f"open 版（隔天開盤買）出場滿 {TARGET} 筆轉回研究評估"}
        last = x["days"].get(days[-1]) or {}
        print(k, json.dumps(x["summary"], ensure_ascii=False), "\n   今天", last.get("n"), last.get("why"), [r["code"] + r["name"] for r in last.get("rows", [])[:12]], flush=True)
    st["updatedAt"] = now
    if not dry:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(st, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
        print("→", OUT, OUT.stat().st_size)
    return 1 if bad else 0


def check() -> int:
    bad = 0
    G = L.load()
    full = {k: (sig_of(c).entries(), sig_of(c).S.copy()) for k, c in cands().items()}
    days, di, ci = list(G["days"]), dict(G["di"]), dict(G["ci"])
    a = int(np.searchsorted(days, "2025-07-01"))
    ed = set(L.rev_days().values())
    n = int(sum(full[EARLY][1][t].any() for t in range(a, len(days))))
    print(f"{EARLY}：{days[a]} 起 {n} 天有名單，不在截止日後第 1 天的 {sum(t not in ed for t in np.flatnonzero(full[EARLY][1].any(1)))} 天", flush=True)
    for k in IDS:
        with open(DATA / "research" / "reports" / f"{k}_trades.csv", encoding="utf-8-sig") as f:
            tr = [(r["進場日"], r["代號"]) for r in csv.DictReader(f) if r["進場日"] >= "2014-06-01"]
        miss = [q for q in tr if not (q[0] in di and q[1] in ci and full[k][0][di[q[0]], ci[q[1]]])]
        bad += len(miss)
        print(f"{k}：回測 {len(tr)} 筆進場，不在訊號裡的 {len(miss)} 筆 {miss[:8]}", flush=True)
    y = f"{int(days[-1][:4]) - 3}{days[-1][4:]}"
    G.clear()
    import research_swing50_ideas as X
    X._M.clear()
    L.load(start=y)
    assert L.G["days"][0] >= y
    for k, c in cands().items():
        S3 = sig_of(c).S
        m = 0
        for d in days[a:]:
            u = {q for q, j in ci.items() if full[k][1][di[d], j]}
            v = {q for q, j in L.G["ci"].items() if S3[L.G["di"][d], j]}
            m += u != v
        bad += m
        print(f"{k}：只用 {y} 以後的日線重算，{days[a]} 起 {len(days) - a} 天裡名單不同的 {m} 天", flush=True)
    print("核對", "通過" if not bad else f"有 {bad} 處不同")
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "check"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--start", help="試跑用：從這天開始記（要配 --dry-run）")
    z = ap.parse_args()
    if z.start and not z.dry_run:
        ap.error("--start 只能配 --dry-run")
    START = z.start or START
    sys.exit(check() if z.cmd == "check" else run(z.dry_run))
