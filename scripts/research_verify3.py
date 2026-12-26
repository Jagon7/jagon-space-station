#!/usr/bin/env python3
"""
三個優化改法的新資料驗證（使用者 2026-12-26「這三點先記著 驗證後再跟我說」）：只記錄、比較，不推播、不下單、不改現行規則
規格與檢討門檻：docs/research/verify3.md（2026-12-27 寫定，看到新資料之前；之後不改）
  momo   動能輪動：現行（收盤排名、隔天開盤買賣）對 改法（13:20 價格排名、當天收盤買、隔天開盤賣）
  fade   熱門股回吐：現行名單裡，前一天同業平均漲 ≥ 2% 的（改法會跳過）對 其他（改法保留）
  open   狂歡開盤放空＋恐慌開盤搶反彈 一起做
用法：
  run [--start 日期] [--dry-run]  收盤後重算 START 起的比較 → data/strategy/verify3.json；已寫下的日子不改
                                  另寫明天 13:20 要看價格的股票 data/strategy/momo_px13_watch.json
  check                           自我核對：13:20 排名程式餵收盤價，要和收盤排名一樣；前一晚名單有沒有漏掉隔天的前 20 名
  power                           用歷史資料估「累積多久才看得出差別」→ data/research/round7/verify3_power.json
資料：data/research/yahoo_adj（近 3 年就夠）、_TWII.json、otc_index.json、data/strategy/momo_px13.json（momo_px13.py 13:20 記的快照）
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_momo_rotation as R  # noqa: E402
from bt import costs  # noqa: E402

DATA = R.DATA
OUT = DATA / "strategy" / "verify3.json"
PX13, WATCH = DATA / "strategy" / "momo_px13.json", DATA / "strategy" / "momo_px13_watch.json"
POWER = DATA / "research" / "round7" / "verify3_power.json"
START = "2026-12-28"
MOMO = {"elig": "nh", "score": "r20", "N": 5, "H": 20, "K": 20, "ma": 0, "mkt": True, "msrc": "both", "mma": 60, "wd": 1, "weekly": False}
PEER = 0.02      # 前一天同業平均漲幅
WATCH_N = 200    # 13:20 看幾檔


# ------------------------------------------------------------------ 動能輪動
def rank13(px: dict):
    """用 13:20 的價格（原始價）代替當天收盤排名；沒有快照的日子回 None → 用收盤價，並在紀錄標 rank=close"""
    G, base = R.G, R.ranked
    hi, ci = R.roll_max(G["C"], 250), {c: i for i, c in enumerate(G["codes"])}

    def f(cfg, t, rnd=None):
        p = px.get(G["days"][t])
        if not p or rnd is not None:
            return base(cfg, t, rnd)
        out = []
        for c, x in p.items():
            s = ci.get(c)
            if s is None or not x or not np.isfinite(G["C"][t, s]):
                continue
            q = x * G["C"][t, s] / G["raw"][t, s]
            ma50 = (G["ma50"][t, s] * 50 - G["C"][t, s] + q) / 50
            new_high = G["nh"][t - 4:t, s].any() or q > hi[t, s]
            if new_high and q > ma50 and x >= 10 and G["val20"][t - 1, s] >= G["liq"] and not G["bad"][t, s]:
                out.append((q / G["C"][t - 20, s] - 1, s))
        return [s for r, s in sorted(out, reverse=True) if np.isfinite(r)]
    return f


def momo(start: str, px: dict | None = None) -> dict:
    """{版本: (每日淨值, 成交)}；都從 start 空手開始，沒有波動控制（兩邊條件一樣）"""
    R.load()
    s0, base, R.START = R.START, R.ranked, start
    try:
        out = {"now": R.sim({**MOMO, "px": "open"}), "newClose": R.sim({**MOMO, "px": "mix"})}
        if px is not None:
            R.ranked = rank13(px)
            out["new"] = R.sim({**MOMO, "px": "mix"})
    finally:
        R.START, R.ranked = s0, base
    return out


def watch(t: int | None = None) -> dict:
    """明天 13:20 要看的股票：近 4 天創過 250 日新高、或收盤離新高 10% 內（一天就可能創新高），成交夠大，20 日漲幅前 200"""
    G = R.G
    t = len(G["days"]) - 1 if t is None else t
    hi = R.pd.DataFrame(G["C"][max(0, t - 249):t + 1]).max().to_numpy()
    with np.errstate(invalid="ignore"):
        ok = G["univ"][t] & (G["nh"][t - 3:t + 1].any(0) | (G["C"][t] >= hi * 0.9)) & np.isfinite(G["r20"][t])
    idx = np.flatnonzero(ok)
    idx = idx[np.argsort(-G["r20"][t][idx])][:WATCH_N]
    return {"date": G["days"][t], "codes": [G["codes"][s] for s in idx], "note": "動能輪動改法驗證：下一個交易日 13:20 記一次價格（momo_px13.py）；只記錄"}


# ------------------------------------------------------------------ 兩個當沖
def daytrades(start: str):
    import research_dt_bigfade as BF
    import research_dt_euphoria as EU
    import research_dt_panic as PN
    import research_opt_fill_sop as S9
    N = BF.N
    pm = S9.peer_mean(N.feats()["r1"])
    di, ci = N.G["di"], {c: i for i, c in enumerate(N.G["codes"])}
    row = lambda t: {"date": t["in"], "code": t["code"], "retPct": round(t["ret"] * 100, 3), "why": t["why"]}  # noqa: E731
    fade = []
    for t in BF.run(BF.SPEC.params).trades:
        if t["in"] >= start:
            x = pm[di[t["in"]] - 1, ci[t["code"]]]
            fade.append({**row(t), "peerPct": None if np.isnan(x) else round(x * 100, 2), "skip": bool(x >= PEER)})
    op = [{**row(t), "strat": k} for k, m in (("euphoria", EU), ("panic", PN)) for t in m.run(m.SPEC.params).trades if t["in"] >= start]
    return fade, sorted(op, key=lambda x: (x["date"], x["strat"]))


def by_day(rows, f=lambda r: True):
    d = defaultdict(list)
    for r in rows:
        if f(r):
            d[r["date"]].append(r["retPct"])
    return d


def tstat(xs):
    return st.mean(xs) / (st.stdev(xs) / len(xs) ** 0.5) if len(xs) > 2 and st.stdev(xs) else None


def fade_t(rows):
    """保留的 − 跳過的（每筆平均 %），標準誤以「日」為一個樣本（同一天的股票會一起漲跌）"""
    g = [by_day(rows, lambda r, s=s: r["skip"] == s) for s in (False, True)]
    if min(len(x) for x in g) < 3:
        return None, None
    mu, var = [], 0.0
    for d in g:
        n = sum(len(v) for v in d.values())
        a = sum(sum(v) for v in d.values()) / n
        var += sum((sum(v) - a * len(v)) ** 2 for v in d.values()) / n ** 2
        mu.append(a)
    return mu[0] - mu[1], (mu[0] - mu[1]) / var ** 0.5


# ------------------------------------------------------------------ 歷史推估
def power():
    rng = np.random.default_rng(0)
    out = {}
    m = momo("2012-01-01")
    ds = sorted(m["now"][0])
    ret = {k: np.array([m[k][0][b] / m[k][0][a] - 1 for a, b in zip(ds, ds[1:])]) for k in ("now", "newClose")}
    dif, yr = (ret["newClose"] - ret["now"]) * 100, np.array([d[:4] for d in ds[1:]])
    out["momo"] = {"每日差 %": dif.mean(), "標準差 %": dif.std(), "全期 t": tstat(list(dif)), "逐年每日差總和 %": {y: dif[yr == y].sum() for y in sorted(set(yr))},
                   "每年筆數": len(m["now"][1]) / len(set(yr))}
    for lab, x in (("歷史差距是真的", dif), ("其實沒差", dif - dif.mean())):
        for n in (120, 245, 367, 490):
            k = 20
            i = rng.integers(0, len(x) - k, (3000, n // k + 1))
            s = x[i[:, :, None] + np.arange(k)].reshape(3000, -1)[:, :n]
            t = s.mean(1) / (s.std(1) / n ** 0.5)
            out["momo"][f"{lab}：{n} 個交易日"] = {"差距 > 0 %": (t > 0).mean() * 100, "t ≥ 1 %": (t >= 1).mean() * 100}
    fade, op = daytrades("2021-01-01")   # 只用樣本外
    d, t = fade_t(fade)
    dd = sorted({r["date"] for r in fade})
    byd = defaultdict(list)
    for r in fade:
        byd[r["date"]].append(r)
    yrs = len({d[:7] for d in dd}) / 12
    out["fade"] = {"保留−跳過 每筆 %": d, "t": t, "每年筆數": len(fade) / yrs, "每年跳過筆數": sum(r["skip"] for r in fade) / yrs, "每年訊號日": len(dd) / yrs}
    for lab, sh in (("歷史差距是真的", 0.0), ("其實沒差", d)):
        for n in (40, 80, 160, 240, 320):
            T = []
            for _ in range(1000):
                xs = [{**r, "date": f"{k}", "retPct": r["retPct"] + (sh if r["skip"] else 0)} for k, j in enumerate(rng.integers(0, len(dd), n)) for r in byd[dd[j]]]
                T.append(fade_t(xs)[1] or 0.0)
            out["fade"][f"{lab}：{n} 個訊號日"] = {"差距 > 0 %": np.mean(np.array(T) > 0) * 100, "t ≥ 1 %": np.mean(np.array(T) >= 1) * 100}
    out["open"] = {}
    for k in ("euphoria", "panic"):
        x = by_day(op, lambda r, k=k: r["strat"] == k)
        v = [st.mean(z) for z in x.values()]
        out["open"][k] = {"逐年訊號日": {y: sum(z[:4] == y for z in x) for y in sorted({z[:4] for z in x})}, "每天平均 %": st.mean(v), "標準差 %": st.stdev(v),
                          **{f"{n} 天時平均 > 0 %": np.mean([rng.choice(v, n).mean() > 0 for _ in range(3000)]) * 100 for n in (10, 15, 20, 30)}}
    import research_opt_fill as OF
    out = OF.rnd4(json.loads(json.dumps(out, default=float)))
    POWER.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))


def check():
    R.load()
    G = R.G
    t0 = next(i for i, d in enumerate(G["days"]) if d >= "2025-01-01")
    full, sub, miss, tot = {}, {}, 0, 0
    for t in range(t0, len(G["days"])):
        raw = {c: float(x) for c, x in zip(G["codes"], G["raw"][t]) if np.isfinite(x)}
        w = set(watch(t - 1)["codes"])
        full[G["days"][t]], sub[G["days"][t]] = raw, {c: x for c, x in raw.items() if c in w}
        top = [G["codes"][s] for s in R.ranked(MOMO, t)[:20]]
        tot, miss = tot + len(top), miss + sum(c not in w for c in top)
    key = lambda m: {(a, c) for a, b, c, r, h in m[1]}  # noqa: E731
    for lab, px in (("全部股票", full), ("只有前一晚名單", sub)):
        m = momo("2025-01-01", px)
        a, b = key(m["new"]), key(m["newClose"])
        print(f"{lab}：餵收盤價的 13:20 版 {len(a)} 筆、收盤排名版 {len(b)} 筆，相同 {len(a & b)} 筆")
    print(f"隔天前 20 名共 {tot} 檔次，前一晚名單漏掉 {miss}")
    print("WATCH " + json.dumps(watch(), ensure_ascii=False), "季線上", bool(R.bull(MOMO, len(G["days"]) - 1)))


# ------------------------------------------------------------------ 每日紀錄
def run(start: str, dry: bool):
    load = lambda p, d: json.loads(p.read_text(encoding="utf-8")) if p.exists() else d  # noqa: E731
    doc = {} if start != START else load(OUT, {})
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
    px = {d: v["px"] for d, v in load(PX13, {}).get("days", {}).items()}
    R.load()
    G = R.G
    valid = np.isfinite(G["raw"]).sum(1)
    last = len(G["days"]) - 1
    if valid[last] < valid[last - 1] * 0.95:
        print(f"{G['days'][last]} 日線只有 {valid[last]} 檔（前一天 {valid[last - 1]}），先不記")
        return
    wl = watch()
    if G["days"][last] >= start:
        m = momo(start, px)
        days = doc.setdefault("momo", {"days": {}, "trades": {}})
        ds = sorted(m["now"][0])
        for a, b in zip([None] + ds, ds):
            if b not in days["days"]:   # 寫下的不改
                days["days"][b] = {**{k: round((eq[b] / (eq[a] if a else 1.0) - 1) * 100, 4) for k, (eq, _) in m.items()}, "rank": "13:20" if px.get(b) else "close"}
        for k, (_, tr) in m.items():
            have = days["trades"].setdefault(k, [])
            seen = {(x["in"], x["code"]) for x in have}
            have += [{"in": a, "out": b, "code": c, "retPct": round(r * 100, 3), "hold": h} for a, b, c, r, h in tr if (a, c) not in seen]
        fade, op = daytrades(start)
        for key, rows in (("fade", fade), ("open", op)):   # 最後一天要等隔天開盤（鎖漲跌停的出場價），所以晚一天寫
            have = doc.setdefault(key, [])
            seen = {x["date"] for x in have}
            have += [r for r in rows if r["date"] not in seen]
    doc.update(start=start, updatedAt=now, dataTo=G["days"][last], note="只記錄、比較；規格與門檻 docs/research/verify3.md")
    doc["summary"] = summary(doc)
    print(json.dumps(doc["summary"], ensure_ascii=False, indent=1), len(wl["codes"]), wl["codes"][:10])
    if not dry:
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        WATCH.write_text(json.dumps(wl, ensure_ascii=False), encoding="utf-8")


def curve(xs):
    v, pk, dd = 1.0, 1.0, 0.0
    for x in xs:
        v *= 1 + x / 100
        pk = max(pk, v)
        dd = min(dd, v / pk - 1)
    sd = st.stdev(xs) if len(xs) > 2 else 0
    return {"totalPct": round((v - 1) * 100, 2), "mdd": round(dd * 100, 2), "sharpe": round(st.mean(xs) / sd * 245 ** 0.5, 2) if sd else None}


def summary(doc: dict) -> dict:
    r = lambda x, n=2: None if x is None else round(x, n)  # noqa: E731
    out = {}
    dm = (doc.get("momo") or {}).get("days") or {}
    ok = [v for v in dm.values()]
    if ok:
        dif = [v["new"] - v["now"] for v in ok]
        out["momo"] = {"days": len(ok), "heldDays": sum(bool(v["now"] or v["new"]) for v in ok), "days1320": sum(v["rank"] == "13:20" for v in ok), "t": r(tstat(dif)), "diffPctPerDay": r(st.mean(dif), 4),
                       **{k: {**curve([v[k] for v in ok]), "closed": len(doc["momo"]["trades"].get(k, []))} for k in ("now", "new", "newClose")}}
    f = doc.get("fade") or []
    if f:
        d, t = fade_t(f)
        g = lambda s: [x["retPct"] for x in f if x["skip"] == s]  # noqa: E731
        out["fade"] = {"days": len(by_day(f)), "skipDays": len(by_day(f, lambda x: x["skip"])), "keep": {"n": len(g(False)), "avg": r(st.mean(g(False))) if g(False) else None},
                       "skip": {"n": len(g(True)), "avg": r(st.mean(g(True))) if g(True) else None}, "diff": r(d), "t": r(t)}
    o = doc.get("open") or []
    out["open"] = {}
    for k in ("euphoria", "panic"):
        x = by_day(o, lambda z, k=k: z["strat"] == k)
        n = sum(len(v) for v in x.values())
        out["open"][k] = {"days": len(x), "n": n, "avg": r(sum(map(sum, x.values())) / n) if n else None}
    # 盤中實際紀錄（preopen_live 08:58 試撮名單；未扣成本，這裡扣當沖成本）
    try:
        jr = json.loads((DATA / "strategy" / "preopen_journal.json").read_text(encoding="utf-8"))["days"]
    except (OSError, ValueError, KeyError):
        jr = []
    cst = costs.cost("stock_daytrade", 1.0) * 100
    for k in ("euphoria", "panic"):
        v = [(d["date"], x["retPct"] - cst) for d in jr if d["date"] >= doc["start"] for x in d["rows"] if x["strat"] == k and x["retPct"] is not None]
        out["open"][k]["live"] = {"days": len({d for d, _ in v}), "n": len(v), "avg": r(st.mean(x for _, x in v)) if v else None}
    out["open"]["sameDay"] = len({x["date"] for x in o if x["strat"] == "euphoria"} & {x["date"] for x in o if x["strat"] == "panic"})
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["run", "power", "check"])
    ap.add_argument("--start", default=START)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if a.mode == "run":
        run(a.start, a.dry_run or a.start != START)
    else:
        {"power": power, "check": check}[a.mode]()
