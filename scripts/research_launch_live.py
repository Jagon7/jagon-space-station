#!/usr/bin/env python3
"""個股即將起漲：每晚紙上紀錄（使用者 2026-12-31 選「先每晚記錄」）。只記錄，不推播、不上網頁、不下單、不調參數；規格 docs/research/sw_launch_live.md
  run    收盤和三大法人到齊後記當天名單、更新紙上結果 → data/strategy/launch_paper.json；--dry-run 只印不存；--start 試跑用
  check  只用近 3 年日線重算，名單要和全期回測一樣（不存檔）
規則直接用回測的 research_launch（score、sets），不另外寫一份"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone

import build_margin
import research_launch as RL
from bt.report import _names
from research_launch_lib import CONDS, G, K, L, X, feats, groups, np

DATA = L.D.parent
OUT = DATA / "strategy" / "launch_paper.json"
START = "2027-01-04"
TYPES = {"A": "第一次到 9 分", "B": "第一次到 8 分", "C": "點火（8 分以上＋自己漲 7%＋同族齊漲）"}
H, TARGET = 60, 100
BACKTEST = {"60 天內最高漲五成的比例（2024-07 後，扣掉隔天漲停買不到的）": {"隨便一檔": 11.6, "A": 22.0, "B": 20.4, "C": 30.3}, "60 天贏全市場（同上）": {"隨便一檔": 1.4, "A": 6.7, "B": 6.3, "C": 6.4},
            "策略 A（10 檔）": {"夏普": 1.15, "2024-07 後所有訊號平均買的夏普": 0.67, "最大回撤": -40.6, "每筆": 11.22, "勝率": 54}}


def fill_insti():
    """研究用的法人檔不是每天更新 → 缺的日子用每日檔 data/insti 補（同樣是張數）"""
    M = L.insti()
    for t, d in enumerate(G["days"]):
        if np.isfinite(M["f"][t]).any():
            continue
        f = DATA / "insti" / f"{d}.json"
        x = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        if sum(v[1] == 1 for v in x.values()) < 300 or sum(v[1] == 0 for v in x.values()) < 500:      # 上市或上櫃沒到齊
            continue
        for k, i in (("f", 2), ("t", 3)):
            M[k][t] = 0.0
            for c, v in x.items():
                j = G["ci"].get(c)
                if j is not None:
                    M[k][t, j] = v[i] or 0
    return np.isfinite(M["f"]).any(1)


def prep(start=None):
    L.load(start=start)
    has = fill_insti()
    return RL.setup(), RL.sets(), has


def outcome(d, code):
    """隔天收盤買，之後 60 天內收盤最高漲多少、60 天後漲多少、贏全市場等權多少"""
    t, j = G["di"].get(d), G["ci"].get(code)
    if t is None or j is None:
        return {"why": "日線裡沒有這檔或這天"}
    b = t + 1
    if b >= len(G["days"]):
        return {}
    if G["BAD"][b, j] or not np.isfinite(G["A"][b, j]) or G["C"][b, j] >= G["lu"][b, j]:
        return {"buy": G["days"][b], "why": "隔天收漲停或沒成交，買不到"}
    e = min(len(G["days"]) - 1, b + H)
    A = G["AF"][:, j]
    o = {"buy": G["days"][b], "n": e - b, "done": e == b + H}
    if e > b:
        o |= {"max": round(float(np.nanmax(A[b + 1:e + 1]) / A[b] - 1) * 100, 1), "ret": round(float(A[e] / A[b] - 1) * 100, 1),
              "x": round(float(A[e] / A[b] - X["M"][e] / X["M"][b]) * 100, 1)}
    return o


def run(dry):
    c, S, has = prep()
    days, codes, nm = G["days"], G["codes"], _names()
    F, sc, mg = feats(), c["sc"], {G["codes"][j]: k for k, js in groups().items() for j in js}
    st = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"start": START, "note": "紙上紀錄：只記錄，不推播、不下單", "types": TYPES, "backtest": BACKTEST, "days": {}, "wait": {}}
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
    valid = np.isfinite(G["C"]).sum(1)
    st["wait"] = {}
    for t in range(int(np.searchsorted(days, START)), len(days)):
        d = days[t]
        if d in st["days"]:
            continue
        why = "三大法人還沒到齊" if not has[t] else f"Yahoo 只有 {valid[t]} 檔" if valid[t] < 0.95 * valid[t - 1] else ""
        if why:
            st["wait"][d] = why
            print(d, "先不記，下次補：", why, flush=True)
            continue
        nxt = build_margin.add_trading_days(DATA, d, 1, days)
        js = np.flatnonzero((sc[t] >= 8) & G["U"][t])
        js = js[np.argsort(-c["rank"][t, js], kind="stable")]
        rows = []
        for j in js:
            ty = [k for k in TYPES if S[k][t, j]]
            if ty:
                rows.append({"code": codes[j], "name": nm.get(codes[j], ""), "g": mg.get(codes[j], ""), "ty": "".join(ty), "score": int(sc[t, j]), "rank": round(float(c["rank"][t, j]), 4),
                             "close": round(float(G["C"][t, j]), 2), "chg": round(float(F["r1"][t, j]) * 100, 1), "no": [i for i, (_, _, k, v) in enumerate(CONDS) if not np.nan_to_num(F[k][t, j], nan=-9) >= v]})
        st["days"][d] = {"at": now, "late": now[:16] >= f"{nxt}T13:25", "valid": int(valid[t]), "pool": " ".join(f"{codes[j]}:{sc[t, j]}" for j in js), "rows": rows}
    st["conds"] = [x[1] for x in CONDS]
    # 結果只看當時寫下的名單；滿 60 天就定案、不再改
    for d, v in st["days"].items():
        for r in v["rows"]:
            if not (r.get("o") or {}).get("done"):
                r["o"] = outcome(d, r["code"])
    P, sc_ = np.zeros(sc.shape, bool), np.full(sc.shape, -1e18)
    for d, v in st["days"].items():
        t = G["di"].get(d)
        for r in v["rows"]:
            j = G["ci"].get(r["code"])
            if "A" in r["ty"] and not v["late"] and t is not None and j is not None:
                P[t, j], sc_[t, j] = True, r["rank"]
    p = L.Sig(P, sc_, H, lag=1)
    p.S = P
    q = L.slots(p, 10, START)
    f = lambda x: {**x, "name": nm.get(x["code"], ""), "ret": round(x["ret"] * 100, 2)}  # noqa: E731
    st["portfolio"] = {"rule": "第一次到 9 分，隔天收盤買、抱 60 天、10 檔、扣成本 0.471%", "trades": [f(x) for x in q.trades], "open": [f(x) for x in q.extra["open"]], "nav": [[d, round(v, 5)] for d, v in q.eq.items()]}
    su = {}
    for k in TYPES:
        w = [r["o"] for v in st["days"].values() if not v["late"] for r in v["rows"] if k in r["ty"]]
        z = [o for o in w if o.get("done")]
        su[k] = {"n": len(w), "done": len(z), "nobuy": sum("why" in o for o in w), "hit50": round(float(np.mean([o["max"] >= 50 for o in z])) * 100, 1) if z else None,
                 "ret": round(float(np.mean([o["ret"] for o in z])), 1) if z else None, "x": round(float(np.mean([o["x"] for o in z])), 1) if z else None,
                 "sofar50": sum(o.get("max", 0) >= 50 for o in w)}
    nv = np.array([1.0] + [x[1] for x in st["portfolio"]["nav"]])
    st["summary"] = {"asof": days[-1], "target": TARGET, "days": len(st["days"]), "late": sum(v["late"] for v in st["days"].values()), **su, "nav": round(float(nv[-1]), 4), "mdd": round(float((nv / np.maximum.accumulate(nv) - 1).min()) * 100, 1),
                     "note": f"A、B、C 都滿 60 天的各 {TARGET} 筆，轉回研究評估"}
    st["updatedAt"] = now
    print("資料", days[0], days[-1], "檔", len(codes), json.dumps(st["summary"], ensure_ascii=False))
    for d in list(st["days"])[-1:]:
        v = st["days"][d]
        print(d, "觀察池", len(v["pool"].split()), [(r["code"] + r["name"], r["ty"], r["score"]) for r in v["rows"]])
    if not dry:
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(st, ensure_ascii=False, separators=(",", ":"), default=float), encoding="utf-8")
        print("→", OUT, OUT.stat().st_size)
    return st


def check():
    def snap(a):
        c, S, has = prep(a)
        u = {}
        for t, d in enumerate(G["days"]):
            if d >= CK:
                u[d] = [{(G["codes"][j], int(c["sc"][t, j])) for j in np.flatnonzero((c["sc"][t] >= 8) & G["U"][t])}] + [{G["codes"][j] for j in np.flatnonzero(S[k][t] & G["U"][t])} for k in TYPES]
        return u, int(has.sum())
    L.load()
    CK = G["days"][-60]
    y = f"{int(G['days'][-1][:4]) - 3}{G['days'][-1][4:]}"
    full, n0 = snap(None)
    for z in (G, X, RL.C0):
        z.clear()
    part, n1 = snap(y)
    bad = [d for d in full if full[d] != part.get(d)]
    print(f"近 60 天，全期 vs 只用 {y} 起：名單不同 {len(bad)} 天 {bad[:5]}；法人天數 {n0}／{n1}")
    for d in bad[:3]:
        print(d, [len(a ^ b) for a, b in zip(full[d], part[d])], [sorted(map(str, a ^ b))[:5] for a, b in zip(full[d], part[d])])
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "check"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--start", help="試跑：從這天開始記（要配 --dry-run）")
    a = ap.parse_args()
    if a.start and not a.dry_run:
        ap.error("--start 只能配 --dry-run")
    START = a.start or START
    if a.cmd == "check":
        sys.exit(check())
    run(a.dry_run)
