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
    G["r3"] = ret(63)
    r6s = np.full_like(C, np.nan)
    r6s[131:] = C[126:-5] / C[:-131] - 1   # 6 個月但跳過最近 5 天（避開短期反轉）
    G["r6s"] = r6s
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


def gem_variant(kind: str) -> list:
    """資產層級訊號的變體（都用還原／總報酬價格；月底決定）
    base   12 個月報酬，較強的 > 國庫券 → 抱它，否則 TLT（書中原版）
    adm    加速雙動能：1／3／6 個月報酬平均（Accelerating Dual Momentum），較強的 > 0 → 抱它，否則 TLT
    blend  3／6／12 個月報酬平均，較強的 > 國庫券
    sma    較強的（12 個月）而且收盤在 10 個月（210 日）均線上 → 抱它，否則 TLT
    vote   1／3／6／12 個月四個回看期各投一票（較強且 > 國庫券），最多票的資產"""
    A, tb = gem_assets()
    days = G["days"]
    sig, cur = [], None
    def r(k, d, n, t):
        p = days[t - n]
        return A[k][d] / A[k][p] - 1 if d in A[k] and p in A[k] else None
    for t, d in enumerate(days):
        if G["me"][t] and t >= 252:
            h = tb.get(d, 0)
            rr = {k: {n: r(k, d, n, t) for n in (21, 63, 126, 252)} for k in ("TW", "US")}
            if all(v is not None for x in rr.values() for v in x.values()):
                if kind == "base":
                    sc = {k: rr[k][252] for k in rr}; thr = h
                elif kind == "adm":
                    sc = {k: (rr[k][21] + rr[k][63] + rr[k][126]) / 3 for k in rr}; thr = 0.0
                elif kind == "blend":
                    sc = {k: (rr[k][63] + rr[k][126] + rr[k][252]) / 3 for k in rr}; thr = h
                elif kind == "sma":
                    sc = {k: rr[k][252] for k in rr}; thr = h
                if kind == "vote":
                    votes = {"TW": 0, "US": 0, "TLT": 0}
                    for n in (21, 63, 126, 252):
                        b = max(rr, key=lambda k: rr[k][n])
                        votes[b if rr[b][n] > h * n / 252 else "TLT"] += 1
                    cur = max(votes, key=lambda k: (votes[k], k == "TLT"))
                else:
                    b = max(sc, key=sc.get)
                    ok = sc[b] > thr
                    if kind == "sma":
                        ks = [days[t - i] for i in range(210) if days[t - i] in A[b]]
                        ok = ok and A[b][d] > np.mean([A[b][x] for x in ks])
                    cur = b if ok else "TLT"
        sig.append(cur)
    return sig


def gem_only(sig: list) -> dict:
    """只做資產層級：月底收盤訊號、隔一個交易日收盤換（同 research_dual_momentum delay=1），換一次扣 0.27%"""
    A, days = G["gemA"], G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= START)
    v, out = 1.0, {}
    for t in range(t0, len(days)):
        a, a0 = sig[t - 2], sig[t - 3]
        d, p = days[t], days[t - 1]
        if a in A and d in A[a] and p in A[a]:
            v *= A[a][d] / A[a][p]
        if a != a0:
            v *= 1 - 0.0027
        out[d] = v
    return out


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
    tw = A["TW"]
    G["tw50_12"] = np.array([tw[d] / tw[days[t - 252]] - 1 if t >= 252 and d in tw and days[t - 252] in tw else np.nan
                             for t, d in enumerate(days)])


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
    if m == "tw50":   # 書附錄 B 絕對動能：0050 還原（含息）過去 12 個月報酬 > 0（台幣現金當無風險）
        return bool(G["tw50_12"][t] > 0)
    if m == "gem":
        return G["gem"][t] == "TW"
    if m.startswith("gem_"):
        return G[m][t] == "TW"
    if m == "both60":
        return bool(G["bull_both60"][t])
    raise ValueError(m)


def candidates(cfg, t, rnd=None) -> list[int]:
    if cfg["score"] == "mix":   # 3／6／12 個月報酬在股池內的百分位平均
        ok0 = G["univ"][t] & (G["r12"][t] > 0)
        sc = np.full(len(G["codes"]), np.nan)
        ix = np.where(ok0 & ~np.isnan(G["r3"][t]) & ~np.isnan(G["r6"][t]))[0]
        if len(ix):
            rk = sum(pd.Series(G[k][t][ix]).rank(pct=True).to_numpy() for k in ("r3", "r6", "r12")) / 3
            sc[ix] = rk
    else:
        sc = G["rsraw"][t] if cfg["score"] == "rs" else G[cfg["score"]][t]
    ok = G["univ"][t] & (G["r12"][t] > 0) & ~np.isnan(sc)
    if cfg.get("ma"):
        ok &= G["C"][t] > G[f"ma{cfg['ma']}"][t]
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
            want_buy = [s for s in cand if s not in pos]
            if cfg.get("seccap"):
                cnt = {}
                for s0 in pos:
                    if s0 not in want_sell:
                        cnt[G["sec"][s0]] = cnt.get(G["sec"][s0], 0) + 1
                wb = []
                for s0 in want_buy:
                    if cnt.get(G["sec"][s0], 0) < cfg["seccap"]:
                        wb.append(s0)
                        cnt[G["sec"][s0]] = cnt.get(G["sec"][s0], 0) + 1
                want_buy = wb
            want_buy = want_buy[:N * 3]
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


def with_gem(eq: dict, expo: dict, key: str = "gem") -> dict:
    """沒持股的現金改抱 GEM 訊號的資產（US＝00646、TLT＝00679B）"""
    A, days = G["gemA"], G["days"]
    ti = {d: i for i, d in enumerate(days)}
    ds = sorted(eq)
    out, v = {}, 1.0
    for i, d in enumerate(ds):
        if i:
            p = ds[i - 1]
            a = G[key][ti[p]]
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


def volscale_w(eq: dict, target: float = 0.25, n: int = 63, cost: float = 0.00235) -> tuple[dict, float]:
    """實際可做的版本：只在每週最後一個交易日收盤調整持股比例（隔天生效），調整量 |Δw| 扣 0.235%（買賣成本平均）"""
    ds = sorted(eq)
    ti = {d: i for i, d in enumerate(G["days"])}
    r = np.array([eq[ds[i]] / eq[ds[i - 1]] - 1 for i in range(1, len(ds))])
    v, out, ws, w = 1.0, {ds[0]: 1.0}, [], 1.0
    for i in range(1, len(ds)):
        k = i - 1
        v *= 1 + w * r[k]
        ws.append(w)
        if k + 1 >= n and G["wk"][ti[ds[i]]]:
            vol = r[k + 1 - n:k + 1].std() * np.sqrt(245)
            nw = min(1.0, target / vol) if vol > 0 else 1.0
            v *= 1 - abs(nw - w) * cost
            w = nw
        out[ds[i]] = v
    return out, float(np.mean(ws))


def volscale_gem(eq: dict, target: float = 0.25, n: int = 63, cost: float = 0.00235, thr: float = 0.05) -> tuple[dict, dict]:
    """實盤版波動控制：每週最後一個交易日收盤算策略近 n 日實現波動，股票比例 w = min(1, 目標 ÷ 波動)，
    和現在差 ≥ thr 才調整（|Δw| 扣 0.235%）；沒投入的 1−w 抱 GEM 訊號資產（美股／美債，台股訊號時放現金）。回傳 (淨值, {日期: w})"""
    ds = sorted(eq)
    ti = {d: i for i, d in enumerate(G["days"])}
    r = np.array([eq[ds[i]] / eq[ds[i - 1]] - 1 for i in range(1, len(ds))])
    v, out, w, ws = 1.0, {ds[0]: 1.0}, 1.0, {}
    for i in range(1, len(ds)):
        k = i - 1
        ws[ds[i - 1]] = w
        v *= 1 + w * r[k]
        if k + 1 >= n and G["wk"][ti[ds[i]]]:
            vol = r[k + 1 - n:k + 1].std() * np.sqrt(245)
            nw = min(1.0, target / vol) if vol > 0 else 1.0
            if abs(nw - w) >= thr:
                v *= 1 - abs(nw - w) * cost
                w = nw
        out[ds[i]] = v
    ws[ds[-1]] = w
    return with_gem(out, ws), ws


def volscale(eq: dict, target: float = 0.20, n: int = 63) -> tuple[dict, float]:
    """動能崩盤保護（Barroso & Santa-Clara 2015 的簡化版）：前 n 天策略實現波動 > 目標 → 持股按比例降低，其餘放現金；
    每天調整、沒算調整的額外成本（偏樂觀）；回傳 (淨值, 平均曝險)"""
    ds = sorted(eq)
    r = np.array([eq[ds[i]] / eq[ds[i - 1]] - 1 for i in range(1, len(ds))])
    v, out, ws = 1.0, {ds[0]: 1.0}, []
    for i in range(1, len(ds)):
        k = i - 1
        w = 1.0
        if k >= n:
            vol = r[k - n:k].std() * np.sqrt(245)
            w = min(1.0, target / vol) if vol > 0 else 1.0
        ws.append(w)
        v *= 1 + w * r[k]
        out[ds[i]] = v
    return out, float(np.mean(ws))


def v4():
    """第二輪優化：資產訊號變體、個股分數、產業上限、站上均線、波動控制"""
    prep()
    def line(lab, e, tr=None, extra=""):
        r = strat_metrics.report(e, tr)
        ps = " ".join(f"{k}:{v['cagr']:+.0f}/{v['mdd']:.0f}/{v['sharpe']:.2f}" for k, v in parts(e).items())
        n = f" {r['perYear']:.0f}筆/年" if tr else ""
        print(f"  {lab:28s} 年化 {r['cagr']:5.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:5.1f}% 最長DD {r['mddDays']:4d}天{n}{extra} | {ps}")
    print("== A 資產層級訊號（只抱 0050／S&P500／TLT）")
    for k in ("base", "adm", "blend", "sma", "vote"):
        G[f"gem_{k}"] = gem_variant(k)
        sw = sum(1 for i in range(1, len(G["days"])) if G["days"][i] >= START and G[f"gem_{k}"][i] != G[f"gem_{k}"][i - 1])
        e = gem_only(G[f"gem_{k}"])
        line(k, e, extra=f" 換{sw / 14.9:.1f}次/年")
    if "--c" in sys.argv:
        tests_only_c = True
    else:
        tests_only_c = False
    print("== B 組合（GEM＋個股前 10，每週＋月底檢查）")
    base = dict(LIVE_CFG)
    tests = [("基準（r6、GEM base）", {}),
             ("GEM 改 adm", {"mkt": "gem_adm"}), ("GEM 改 blend", {"mkt": "gem_blend"}), ("GEM 改 sma", {"mkt": "gem_sma"}), ("GEM 改 vote", {"mkt": "gem_vote"}),
             ("分數 r6 跳過最近一週", {"score": "r6s"}), ("分數 3/6/12 月百分位平均", {"score": "mix"}),
             ("同產業最多 3 檔", {"seccap": 3}), ("同產業最多 2 檔", {"seccap": 2}),
             ("個股要站上 50 日線", {"ma": 50}), ("個股要站上 200 日線", {"ma": 200}),
             ("持股 15 檔、掉出 30 名換", {"N": 15}), ("持股 20 檔、掉出 40 名換", {"N": 20})]
    for lab, ch in ([] if tests_only_c else tests):
        cfg = {**base, **ch}
        e, tr, ex = sim(cfg)
        key = cfg["mkt"] if cfg["mkt"] != "gem" else "gem"
        line(lab, with_gem(e, ex, key), tr)
    print("== C 波動控制（組合基準淨值再套）")
    e, tr, ex = sim(base)
    eg = with_gem(e, ex)
    for tg in (0.15, 0.20, 0.25, 0.30):
        ev, w = volscale(eg, tg)
        line(f"目標波動 {tg:.0%}（每天調）", ev, extra=f" 平均曝險{w * 100:.0f}%")
        ev, w = volscale_w(eg, tg)
        line(f"目標波動 {tg:.0%}（每週調、扣成本）", ev, extra=f" 平均曝險{w * 100:.0f}%")
    for n in (21, 126):
        ev, w = volscale_w(eg, 0.25, n)
        line(f"25%、波動回看 {n} 天", ev, extra=f" 平均曝險{w * 100:.0f}%")
    e2, t2, x2 = sim({**base, "mkt": "none"})
    ev, w = volscale_w(e2, 0.25)
    line("不看 GEM、只做個股＋25%", ev, extra=f" 平均曝險{w * 100:.0f}%")
    e3, t3, x3 = sim({**base, "score": "mix"})
    ev, w = volscale_w(with_gem(e3, x3), 0.25)
    line("mix 分數＋25%", ev, extra=f" 平均曝險{w * 100:.0f}%")
    ev = gem_only(G["gem_base"]); ev2, w = volscale_w(ev, 0.15)
    line("資產 GEM＋15%", ev2, extra=f" 平均曝險{w * 100:.0f}%")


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
    # 3b 只有個股＋波動控制 25%（實盤試行版）
    ev, ws = volscale_gem(e2, 0.25)
    pack("volgem", ev, t2, ws, {"label": "台股動能前 10＋波動控制 25%（空餘抱 GEM）", "target": 0.25, "thr": 0.05})
    rv = []
    for sd in range(5):
        e4, _t4, _x4 = sim({**LIVE_CFG, "mkt": "none"}, seed=sd)
        rv.append(strat_metrics.report(volscale_gem(e4, 0.25)[0])["cagr"])
    out["randomVol"] = round(float(np.mean(rv)), 1)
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
    elif "--v4" in sys.argv:
        v4()
    elif "--v3" in sys.argv:
        v3()
    elif "--v2" in sys.argv:
        v2()
    else:
        main()
