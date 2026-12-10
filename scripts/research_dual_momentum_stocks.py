#!/usr/bin/env python3
"""
雙動能・台股個股版（把 Antonacci《雙動能投資》的兩個濾網套到台股選股）

書中 GEM 是「資產類別」輪動（美股／美國以外股票／債券）；這裡把同一套邏輯搬到個股：
  1. 絕對動能（大盤）：每月底看大盤過去 12 個月報酬 > 0（mkt 設定）；不成立 → 全部出清、拿現金，下個月再看
  2. 絕對動能（個股）：個股自己過去 12 個月還原報酬 > 0 才有資格
  3. 相對動能：資格內依分數（score）排序，買前 N 檔等權
     r12   過去 12 個月（252 日）報酬（書中用的回看期）
     r12_1 過去 12 個月但去掉最近 1 個月（學術動能因子常用，避開短期反轉）
     r6    過去 6 個月（126 日）
     rs    IBD 式 3/6/9/12 個月加權（2:1:1:1）
  每月最後一個交易日收盤算訊號，隔一個交易日開盤成交；持股掉出前 K 名才賣（K＝N 或 2N，緩衝減少換手）
  空出的位置用現金 ÷ 空位數補進；隔天開盤漲停（≥ 前收 +9.5%）買不到 → 換下一檔；停牌不賣、隔天再試
  停損（stop）：收盤跌破進場價 ×(1−stop) → 隔天開盤賣，空位留現金到下次月底
股池：普通股、股價 ≥ 10 元、20 日平均成交金額 ≥ 1 億（research_momo_rotation.load）
成本：買 0.1425%×6 折、賣 0.1425%×6 折＋證交稅 0.3%（來回 ≈ 0.47%）
對照：同股池、同樣「大盤＋個股 12 個月報酬 > 0」但隨機挑 N 檔（5 個種子平均）＝ 相對動能排名本身有沒有用；0050 買進持有
三段：2012-18／2019-22／2023+
⚠ 存活者偏差：Yahoo 只有現在還掛牌的股票，下市的不在裡面 → 做多報酬偏高；和「隨機挑」比的超額較可信
資料：data/research/yahoo_adj（fetch_yahoo_adj.py）、data/research/yahoo/_TWII.json、otc_index.json
輸出：data/research/dual_momentum_stocks.json；用法：python scripts/research_dual_momentum_stocks.py
"""
from __future__ import annotations

import itertools
import json
import random
import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_momo_rotation as M  # noqa: E402
import strat_metrics  # noqa: E402

G = M.G
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "research" / "dual_momentum_stocks.json"
START = "2012-01-01"
BUY_FEE = 0.001425 * 0.6
SELL_FEE = 0.001425 * 0.6 + 0.003
PARTS = (("2012-18", "2012", "2019"), ("2019-22", "2019", "2023"), ("2023+", "2023", "2100"))


def prep():
    M.load()
    C = G["C"]

    def ret(n, skip=0):
        out = np.full_like(C, np.nan)
        out[n:] = C[n - skip:len(C) - skip] / C[:-n] - 1 if skip else C[n:] / C[:-n] - 1
        return out
    G["r12"], G["r6"] = ret(252), ret(126)
    r12_1 = np.full_like(C, np.nan)
    r12_1[252:] = C[231:-21] / C[:-252] - 1
    G["r12_1"] = r12_1
    with np.errstate(invalid="ignore", divide="ignore"):
        lr = np.log(C / np.roll(C, 1, axis=0))
    lr[0] = np.nan
    vol = pd.DataFrame(lr).rolling(126, min_periods=100).std().to_numpy() * np.sqrt(245)
    with np.errstate(invalid="ignore", divide="ignore"):
        G["rv6"], G["rv12"] = G["r6"] / vol, G["r12"] / vol
    G["hi250x"] = pd.DataFrame(C).rolling(250, min_periods=225).max().to_numpy()
    G["wk"] = G["lastwd"]
    days = G["days"]
    G["me"] = np.array([i + 1 < len(days) and days[i + 1][:7] != d[:7] for i, d in enumerate(days)])
    tw, otc = G["tw"], G["otc"]
    for nm, ser in (("tw", tw), ("otc", otc)):
        r = np.full(len(ser), np.nan)
        r[252:] = ser[252:] / ser[:-252] - 1
        G[f"{nm}12"] = r
        G[f"{nm}ma200"] = pd.Series(ser).rolling(200).mean().to_numpy()
    gem_prep()


def gem_assets():
    """台幣計價：TW＝0050 還原、US＝S&P500 總報酬×匯率、IEF／TLT×匯率（research_dual_momentum.clean 後）"""
    import research_dual_momentum as RD
    e = json.loads((ROOT / "data" / "research" / "dm_assets.json").read_text(encoding="utf-8"))
    raw = RD.clean({k: {d: a for d, _c, a in v if a} for k, v in e.items()})
    cal = G["days"]
    fx = raw["TWD=X"]
    return {"TW": RD.ffill(raw["0050.TW"], cal), "US": RD.twd(raw["^SP500TR"], fx, cal),
            "IEF": RD.twd(raw["IEF"], fx, cal), "TLT": RD.twd(raw["TLT"], fx, cal)}, RD.tbill_12m(raw["^IRX"], cal)


def gem_prep():
    """資產層級 GEM（台幣）：月底收盤，0050 與 S&P500 比 12 個月報酬，較強的 > 國庫券 → 持有它，否則美債 20 年（TLT）；
    G["gem"][t]＝第 t 天收盤時最新的月底訊號"""
    A, tb = gem_assets()
    G["gemA"] = A
    days = G["days"]
    sig, cur = [], None
    for t, d in enumerate(days):
        if G["me"][t] and t >= 252:
            p = days[t - 252]
            r = {k: A[k][d] / A[k][p] - 1 for k in ("TW", "US") if d in A[k] and p in A[k]}
            if len(r) == 2:
                best = max(r, key=r.get)
                cur = best if r[best] > tb.get(d, 0) else "TLT"   # 台灣可買 00679B（美債 20 年）
        sig.append(cur)
    G["gem"] = sig


def mkt_on(cfg, t) -> bool:
    m = cfg["mkt"]
    if m == "none":
        return True
    if m == "tw12":
        return bool(G["tw12"][t] > 0)
    if m == "both12":
        return bool(G["tw12"][t] > 0 and G["otc12"][t] > 0)
    if m == "tw200":
        return bool(G["tw"][t] > G["twma200"][t])
    if m == "gem":
        return G["gem"][t] == "TW"
    if m == "both60":
        return bool(G["bull_both60"][t])
    raise ValueError(m)


def candidates(cfg, t, rnd=None) -> list[int]:
    sc = G["rsraw"][t] if cfg["score"] == "rs" else G[cfg["score"]][t]
    ok = G["univ"][t] & (G["r12"][t] > 0) & ~np.isnan(sc)
    if cfg.get("liq", 1e8) > 1e8:
        ok &= G["val20"][t] >= cfg["liq"]
    if cfg.get("nearhi"):
        ok &= G["C"][t] >= G["hi250x"][t] * (1 - cfg["nearhi"])
    idx = np.where(ok)[0]
    if rnd is not None:
        idx = idx.copy()
        rnd.shuffle(idx)
        return list(idx)
    return list(idx[np.argsort(-sc[idx])])


def sim(cfg, seed=None):
    days, O, C, Cf = G["days"], G["O"], G["C"], G["Cf"]
    rnd = random.Random(seed) if seed is not None else None
    N, K, stop = cfg["N"], cfg["N"] * cfg["buf"], cfg.get("stop", 0)
    t0 = next(i for i, d in enumerate(days) if d >= START)
    cash, pos = 1.0, {}          # s → [股數, 進場 t, 每股成本（含買進手續費）]
    eq, expo, trades = {}, {}, []
    want_sell, want_buy = set(), []

    def sell(s, t):
        nonlocal cash
        sh, ti, cost = pos.pop(s)
        px = O[t, s]
        cash += sh * px * (1 - SELL_FEE)
        trades.append({"in": days[ti], "out": days[t], "ret": px * (1 - SELL_FEE) / cost - 1, "hold": t - ti,
                       "code": G["codes"][s]})

    for t in range(t0, len(days)):
        # --- 開盤：執行昨天收盤決定的賣、買 ---
        for s in list(want_sell):
            if s in pos and not np.isnan(O[t, s]):
                sell(s, t)
                want_sell.discard(s)
            elif s not in pos:
                want_sell.discard(s)
        if want_buy:
            slots = N - len(pos)
            for s in want_buy:
                if slots <= 0:
                    break
                if s in pos or np.isnan(O[t, s]) or np.isnan(C[t - 1, s]):
                    continue
                if O[t, s] / C[t - 1, s] - 1 >= 0.095:      # 開盤漲停買不到
                    continue
                amt = cash / slots
                cost = O[t, s] * (1 + BUY_FEE)
                pos[s] = [amt / cost, t, cost]
                cash -= amt
                slots -= 1
            want_buy = []
        # --- 收盤：估值 ---
        val = sum(sh * Cf[t, s] for s, (sh, _, _) in pos.items())
        eq[days[t]] = cash + val
        expo[days[t]] = val / (cash + val) if cash + val > 0 else 0.0
        # --- 收盤：停損 ---
        if stop:
            for s, (sh, ti, cost) in pos.items():
                if C[t, s] < cost * (1 - stop):
                    want_sell.add(s)
        # --- 月底：雙動能訊號 ---
        fq = cfg.get("freq", "m")
        chk = G["me"][t] if fq == "m" else G["wk"][t] if fq == "w" else (G["wk"][t] or G["me"][t])
        if chk and t + 1 < len(days):
            if not mkt_on(cfg, t):
                want_sell |= set(pos)
                continue
            cand = candidates(cfg, t, rnd)
            topk = set(cand[:K]) if rnd is None else set(cand) # 隨機：只要還在資格內就不換
            for s in pos:
                if s not in topk:
                    want_sell.add(s)
            want_buy = [s for s in cand if s not in pos][:N * 3]
    return eq, trades, expo


def with_bond(eq: dict, expo: dict) -> dict:
    """空手（現金）部位改抱美國 20 年公債（TLT×匯率，台灣可用 00679B）：每天報酬＝原報酬＋(1−持股比)×債券報酬"""
    import research_dual_momentum as RD
    e = json.loads((ROOT / "data" / "research" / "dm_assets.json").read_text(encoding="utf-8"))
    raw = RD.clean({k: {d: a for d, _c, a in v if a} for k, v in e.items()})
    ds = sorted(eq)
    b = RD.twd(raw["TLT"], raw["TWD=X"], ds)
    out, v = {}, 1.0
    for i, d in enumerate(ds):
        if i:
            p = ds[i - 1]
            r = eq[d] / eq[p] - 1 + (1 - expo[p]) * (b[d] / b[p] - 1 if d in b and p in b else 0)
            v *= 1 + r
        out[d] = v
    return out


def with_gem(eq: dict, expo: dict) -> dict:
    """沒持股的現金改抱 GEM 訊號的資產（US＝00646、TLT＝00679B）"""
    A, days = G["gemA"], G["days"]
    ti = {d: i for i, d in enumerate(days)}
    ds = sorted(eq)
    out, v = {}, 1.0
    for i, d in enumerate(ds):
        if i:
            p = ds[i - 1]
            a = G["gem"][ti[p]]
            br = A[a][d] / A[a][p] - 1 if a in ("US", "TLT") and d in A[a] and p in A[a] else 0.0
            v *= 1 + eq[d] / eq[p] - 1 + (1 - expo[p]) * br
        out[d] = v
    return out


def parts(eq):
    ds = sorted(eq)
    out = {}
    for nm, a, b in PARTS:
        sub = {d: eq[d] for d in ds if a <= d < b}
        if len(sub) > 20:
            r = strat_metrics.report(sub)
            out[nm] = {"cagr": round(r["cagr"], 1), "mdd": round(r["mdd"], 1), "sharpe": round(r["sharpe"], 2)}
    return out


def _job(cfg):
    eq, tr, ex = sim(cfg)
    r = strat_metrics.report(eq, tr, ex)
    rnd = []
    for sd in range(5):
        e2, t2, x2 = sim(cfg, seed=sd)
        rnd.append(strat_metrics.report(e2)["cagr"])
    return {"cfg": cfg, "all": {k: r[k] for k in ("cagr", "sharpe", "mdd", "mddDays")}, "parts": parts(eq),
            "rand": round(float(np.mean(rnd)), 1), "n": r["trades"].get("n"), "perYear": r.get("perYear"),
            "avg": r["trades"].get("avg"), "win": r["trades"].get("win"), "holdAvg": r["trades"].get("holdAvg"),
            "expo": r.get("expo")}


def bench():
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= START)
    e = json.loads((ROOT / "data" / "research" / "dm_assets.json").read_text(encoding="utf-8"))
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import research_dual_momentum as RD
    raw = RD.clean({k: {d: a for d, _c, a in v if a} for k, v in e.items()})
    z = raw["0050.TW"]
    base = next(z[d] for d in days[t0 - 1::-1] if d in z)
    eq = {d: z[d] / base for d in days[t0:] if d in z}
    r = strat_metrics.report(eq)
    return {"0050": {"all": {k: r[k] for k in ("cagr", "sharpe", "mdd", "mddDays")}, "parts": parts(eq), "yearly": r["yearly"]}}


def v2():
    """優化點：以 rs/r6、N10、掉出前 2N 才賣、不加大盤濾網為基準"""
    prep()
    base = [dict(score="rs", N=10, buf=2, mkt="none", stop=0), dict(score="r6", N=10, buf=2, mkt="none", stop=0),
            dict(score="rs", N=20, buf=1, mkt="none", stop=0), dict(score="r6", N=20, buf=1, mkt="none", stop=0)]
    tests = {"基準": {}, "季線濾網(加權+櫃買)": {"mkt": "both60"}, "停損10%": {"stop": 0.10}, "停損15%": {"stop": 0.15},
             "停損20%": {"stop": 0.20}, "每週檢查": {"freq": "w"}, "波動調整rv6": {"score": "rv6"},
             "波動調整rv12": {"score": "rv12"}, "大型股(均量5億)": {"liq": 5e8}, "離一年高點10%內": {"nearhi": 0.10},
             "季線+每週": {"mkt": "both60", "freq": "w"}}
    jobs = [{**b, **v, "_t": k} for b in base for k, v in tests.items()]
    with Pool() as p:
        res = p.map(_job, jobs)
    for b in base:
        print("== 基準", b)
        for x in res:
            c = x["cfg"]
            if all(c.get(k) == b[k] for k in ("N", "buf")) and (c["score"] == b["score"] or c["_t"].startswith("波動")) \
                    and (b["score"] == "rs") == (base.index(b) % 2 == 0):
                pass
        for x in res[base.index(b) * len(tests):(base.index(b) + 1) * len(tests)]:
            ps = " ".join(f"{k}:{v['cagr']:+.0f}/{v['mdd']:.0f}/{v['sharpe']:.2f}" for k, v in x["parts"].items())
            print(f"  {x['cfg']['_t']:16s} 年化 {x['all']['cagr']:5.1f}% 夏普 {x['all']['sharpe']:.2f} DD {x['all']['mdd']:5.1f}% "
                  f"隨機 {x['rand']:5.1f}% | {x['perYear']:.0f}筆/年 均{x['avg']:+.1f}% 勝{x['win']:.0f}% 抱{x['holdAvg']:.0f}天 "
                  f"持股{x['expo']:.0f}% | {ps}")
    # 空手抱債券
    for b in base[:2]:
        for k in ("基準", "季線濾網(加權+櫃買)"):
            cfg = {**b, **tests[k]}
            eq, tr, ex = sim(cfg)
            r = strat_metrics.report(with_bond(eq, ex))
            print(f"  空手抱TLT {b['score']} {k}: 年化 {r['cagr']:.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:.1f}%")


def v3():
    """完整雙動能：資產層級 GEM（0050 vs S&P500 vs 債券）決定抱不抱台股；抱台股時買個股動能前 N 檔"""
    prep()
    for sc, n, b, fq in (("r6", 10, 2, "m"), ("r6", 10, 2, "w"), ("r12", 10, 2, "m"), ("rs", 10, 2, "m"), ("r6", 20, 1, "m"),
                         ("r6", 20, 1, "w"), ("rv6", 20, 1, "m")):
        for mk in ("none", "gem"):
            cfg = dict(score=sc, N=n, buf=b, mkt=mk, stop=0, freq=fq)
            eq, tr, ex = sim(cfg)
            for lab, e in (("空手現金", eq), ("空手抱GEM資產", with_gem(eq, ex))):
                if mk == "none" and lab != "空手現金":
                    continue
                r = strat_metrics.report(e, tr, ex)
                ps = " ".join(f"{k}:{v['cagr']:+.0f}/{v['mdd']:.0f}/{v['sharpe']:.2f}" for k, v in parts(e).items())
                print(f"{sc:4s} N{n:<2d} K{b}N {fq} {mk:4s} {lab:8s} 年化 {r['cagr']:5.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:5.1f}% "
                      f"最長DD {r['mddDays']}天 持股{r['expo']:.0f}% | {ps}")
    days = G["days"]
    on = [G["gem"][t] for t in range(len(days)) if days[t] >= START]
    print({k: round(on.count(k) / len(on) * 100) for k in set(on)})


SUMMARY = ROOT / "data" / "research" / "dual_momentum_summary.json"
LIVE_CFG = dict(score="r6", N=10, buf=2, mkt="gem", stop=0, freq="wm")   # 每週最後交易日＋每月最後交易日檢查


def final():
    """網頁／推播用的回測摘要：4 個版本的完整數值（strat_metrics）＋每月淨值"""
    import research_dual_momentum as RD
    prep()
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= START)
    A, tb = G["gemA"], None
    out = {"from": START, "versions": {}}

    def pack(name, eq, tr=None, ex=None, extra=None):
        r = strat_metrics.report(eq, tr, ex)
        r["parts"] = parts(eq)
        ds = sorted(eq)
        r["curve"] = [[d, round(eq[d] / eq[ds[0]], 4)] for i, d in enumerate(ds) if i + 1 == len(ds) or ds[i + 1][:7] != d[:7]]
        r.update(extra or {})
        out["versions"][name] = r
        print(name, strat_metrics.fmt(r))
    # 1 資產 GEM（台幣，0050 vs S&P500，弱 → 美債 20 年；月底訊號、隔一個交易日收盤換）
    _, tb = gem_assets()
    cal = [d for d in days if all(d in A[k] for k in ("TW", "US", "TLT"))]
    B = {k: {d: A[k][d] for d in cal} for k in ("TW", "US", "TLT")}

    def rule(r, d):
        if not all(k in r for k in ("TW", "US")):
            return None
        best = max(("TW", "US"), key=lambda k: r[k])
        return best if r[best] > tb.get(d, 0) else "TLT"
    eq, tr = RD.backtest(B, cal, rule, lb=12, delay=1, start=START)
    for t in tr:
        t["hold"] = sum(1 for d in cal if t["in"] <= d < t["out"])
    pack("gem", eq, tr, extra={"label": "資產雙動能（0050／美股／美債）", "cost": RD.COST})
    # 2 組合（GEM ＋ 個股動能）
    e1, t1, x1 = sim(LIVE_CFG)
    pack("combo", with_gem(e1, x1), t1, {d: 1.0 for d in e1}, {"label": "雙動能組合（GEM＋台股動能前 10）", "stockExpo": strat_metrics.report(e1, None, x1)["expo"]})
    # 3 只有個股（不看 GEM）
    e2, t2, x2 = sim({**LIVE_CFG, "mkt": "none"})
    pack("stocks", e2, t2, x2, {"label": "只做台股動能前 10（不看大盤）"})
    # 4 0050
    pack("bh0050", bench_eq(), None, None, {"label": "0050 買進持有"})
    rnd = []
    for sd in range(5):
        e3, _t3, x3 = sim(LIVE_CFG, seed=sd)
        rnd.append(strat_metrics.report(with_gem(e3, x3))["cagr"])   # 同樣 GEM、空手抱 ETF，只是個股隨機挑
    out["randomCombo"] = round(float(np.mean(rnd)), 1)
    SUMMARY.write_text(json.dumps(out, ensure_ascii=False, default=float, separators=(",", ":")), encoding="utf-8")


def bench_eq():
    import research_dual_momentum as RD
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= START)
    e = json.loads((ROOT / "data" / "research" / "dm_assets.json").read_text(encoding="utf-8"))
    raw = RD.clean({k: {d: a for d, _c, a in v if a} for k, v in e.items()})
    z = raw["0050.TW"]
    base = next(z[d] for d in days[t0 - 1::-1] if d in z)
    return {d: z[d] / base for d in days[t0:] if d in z}


def main():
    prep()
    grid = [dict(score=sc, N=n, buf=b, mkt=m, stop=0)
            for sc, n, b, m in itertools.product(("r12", "r12_1", "r6", "rs"), (5, 10, 20), (1, 2), ("none", "tw12", "both12", "tw200"))]
    with Pool() as p:
        res = p.map(_job, grid)
    bm = bench()
    OUT.write_text(json.dumps({"grid": res, "bench": bm}, ensure_ascii=False, default=float), encoding="utf-8")
    print("0050", bm["0050"]["all"], bm["0050"]["parts"])
    res.sort(key=lambda x: -x["all"]["sharpe"])
    for x in res:
        c = x["cfg"]
        ps = " ".join(f"{k}:{v['cagr']:+.0f}/{v['mdd']:.0f}/{v['sharpe']:.2f}" for k, v in x["parts"].items())
        print(f"{c['score']:6s} N{c['N']:<2d} K{c['buf']}N {c['mkt']:6s} | 年化 {x['all']['cagr']:5.1f}% 夏普 {x['all']['sharpe']:.2f} "
              f"DD {x['all']['mdd']:5.1f}% 隨機 {x['rand']:5.1f}% | {x['perYear']:.0f}筆/年 均{x['avg']:+.1f}% 勝{x['win']:.0f}% "
              f"抱{x['holdAvg']:.0f}天 | {ps}")


if __name__ == "__main__":
    if "--final" in sys.argv:
        final()
    elif "--v3" in sys.argv:
        v3()
    elif "--v2" in sys.argv:
        v2()
    else:
        main()
