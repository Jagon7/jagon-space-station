#!/usr/bin/env python3
"""
2026-12-12 新策略研究（3 當沖＋3 動能波段）共用的模擬器：
  dt_sim：日線當沖（前一天收盤就知道的訊號 → 當天開盤進、收盤出；停損用當天高低點判斷，碰到就算出場）
  sw_sim：波段（收盤訊號 → 隔天開盤進，持有 H 個交易日、第 H 天收盤出；停損碰到就出；漲停買不到、跌停賣不掉順延）
成本：bt.costs（stock_daytrade／stock_swing）
"""
from __future__ import annotations

import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_px as P  # noqa: E402
from bt import Result, costs  # noqa: E402

G = P.load()
LIMIT_TOL = 0.005   # 漲跌停判斷容忍（見 feats）


def feats() -> dict:
    """常用欄位（只算一次）"""
    if "F" in G:
        return G["F"]
    C, A, V, VAL = G["C"], G["A"], G["V"], G["VAL"]
    with np.errstate(invalid="ignore", divide="ignore"):
        r1 = C / G["REF"] - 1                      # 當天漲跌（對參考價）
    F = {"r1": r1, "val20": P.rmean(VAL, 20, 15), "v20": P.rmean(V, 20, 15)}
    F["val20p"] = np.vstack([np.full((1, C.shape[1]), np.nan), F["val20"][:-1]])   # 到昨天為止的 20 日均量（不含今天）
    F["v20p"] = np.vstack([np.full((1, C.shape[1]), np.nan), F["v20"][:-1]])
    for n in (5, 10, 20, 50, 60, 120):
        F[f"ma{n}"] = P.rmean(A, n)
    F["hi250"], F["hi60"], F["hi20"] = P.rmax(A, 250), P.rmax(A, 60), P.rmax(A, 20)
    F["lo20"] = P.rmin(A, 20)
    up, dn = P.limits(G["REF"], G["LIM"])
    # 漲跌停「判斷門檻」：Yahoo 價格是單精度浮點（15.45 存成 15.4499998），而且有配股／分割的股票整段往回調、不在 tick 格點上，
    # 直接拿理論漲停價比會漏掉大量真的漲停（2026-12-12 發現：隔日沖訊號有一半其實收漲停、收盤根本買不到）
    # → 離理論漲跌停 0.5% 以內都當作漲跌停（漲停排不到、跌停賣不掉）；寧可少做幾筆一檔差一兩個 tick 的
    F["lu"] = np.minimum(up, G["REF"] * (1 + G["LIM"])) * (1 - LIMIT_TOL)
    F["ld"] = np.maximum(dn, G["REF"] * (1 - G["LIM"])) * (1 + LIMIT_TOL)
    for k in (5, 20, 60):
        x = np.full_like(A, np.nan)
        x[k:] = A[k:] / A[:-k] - 1
        F[f"r{k}"] = x
    tw, otc = G["TW"], G["OTC"]
    F["tw_ma20"], F["tw_ma60"], F["otc_ma60"] = P.ma1(tw, 20), P.ma1(tw, 60), P.ma1(otc, 60)
    G["F"] = F
    return F


def dt_sim(sig: np.ndarray, score: np.ndarray, side: str, cost_mult=1.0, stop=None, top=5, start="2014-01-06",
           seed=None, end=None):
    """sig[t,j]＝第 t 天開盤要做（訊號用 t−1 收盤以前的資料算好）；score 越大越優先；side long／short
    stop：('open', x) 進場價 ±x；('prev', x) 參考價 ±x（空單 0.075＝昨收 +7.5%）；None 不停損
    seed：隨機對照，當天同樣筆數、改從「當天可交易、流動性相同門檻」的股票隨機挑"""
    O, H, L, C, REF, BAD = G["O"], G["H"], G["L"], G["C"], G["REF"], G["BAD"]
    F = feats()
    cst = costs.cost("stock_daytrade", cost_mult)
    days = G["days"]
    t0 = G["di"].get(start) or next(i for i, d in enumerate(days) if d >= start)
    t1 = len(days) if end is None else next((i for i, d in enumerate(days) if d > end), len(days))
    rng = np.random.default_rng(seed) if seed is not None else None
    pnl, trades = {}, []
    for t in range(t0, t1 - 1):
        js = np.flatnonzero(sig[t] & ~BAD[t])
        if rng is not None and len(js):
            pool = np.flatnonzero(~BAD[t] & (F["val20p"][t] >= 5e7) & (REF[t] >= 10))
            js = rng.choice(pool, size=min(len(js), top, len(pool)), replace=False) if len(pool) else js[:0]
        elif len(js) > top:
            js = js[np.argsort(-score[t, js], kind="stable")[:top]]
        day = []
        for j in js:
            o, h, lo, c, ref = O[t, j], H[t, j], L[t, j], C[t, j], REF[t, j]
            if side == "long":
                if o >= F["lu"][t, j] - 1e-9:
                    continue        # 開盤漲停：買不到
                sp = None if stop is None else (o * (1 - stop[1]) if stop[0] == "open" else ref * (1 - stop[1]))
                if sp is not None and lo <= sp and sp < o:
                    ex, why = sp, "停損"
                elif c <= F["ld"][t, j] + 1e-9 and not BAD[t + 1, j]:
                    ex, why = O[t + 1, j] * G["K"][t + 1, j] / G["K"][t, j], "跌停賣不掉→隔天開盤"
                else:
                    ex, why = c, "收盤"
                r = ex / o - 1 - cst
            else:
                if o <= F["ld"][t, j] + 1e-9 or o >= F["lu"][t, j] - 1e-9:
                    continue        # 開盤跌停空不到／開盤漲停先不空
                sp = None if stop is None else (o * (1 + stop[1]) if stop[0] == "open" else ref * (1 + stop[1]))
                if sp is not None and h >= sp and sp > o:
                    ex, why = sp, "停損"
                elif c >= F["lu"][t, j] - 1e-9 and not BAD[t + 1, j]:
                    ex, why = O[t + 1, j] * (G["K"][t + 1, j] / G["K"][t, j]), "漲停補不回→隔天開盤"
                else:
                    ex, why = c, "收盤"
                r = -(ex / o - 1) - cst
            if not np.isfinite(r):
                continue
            day.append(r)
            trades.append({"in": days[t], "out": days[t], "ret": float(r), "hold": 0, "code": G["codes"][j], "why": why,
                           "open": float(o), "exit": float(ex)})
        pnl[days[t]] = float(sum(day))
    cnt = defaultdict(int)
    for x in trades:
        cnt[x["in"]] += 1
    cap = float(np.percentile([v for v in cnt.values()], 90)) if cnt else 1.0
    return Result(pnl=pnl, capital=max(1.0, cap), trades=trades)


def sw_sim(sig: np.ndarray, score: np.ndarray, H: int = 5, N: int = 10, cost_mult=1.0, stop=None, start="2012-01-02",
           seed=None, end=None, gate=None, entry="open", exit="close"):
    """sig[t,j]：第 t 天收盤成立；N 個等權格子，複利；stop：進場價 −x（碰到低點就出，跳空穿過用開盤）；gate[t]：False 的日子不開新倉
    entry="open"：t+1 開盤買（還原價），第 1 天＝t+1；entry="close"：t 收盤集合競價買（收盤漲停排不到 → 不買），第 1 天＝t+1
    exit="close"：第 H 天收盤賣；exit="open"：第 H 天開盤賣（隔日沖 H=1：買在收盤、隔天開盤賣）"""
    O, L, A, K, BAD = G["O"], G["L"], G["A"], G["K"], G["BAD"]
    F = feats()
    with np.errstate(invalid="ignore"):
        Oa, La = O * K, L * K
    cst = costs.cost("stock_swing", cost_mult)
    days = G["days"]
    t0 = next(i for i, d in enumerate(days) if d >= start)
    t1 = len(days) if end is None else next((i for i, d in enumerate(days) if d > end), len(days))
    rng = np.random.default_rng(seed) if seed is not None else None
    cash, pos, eq, trades, expo = 1.0, {}, {}, [], {}
    pend = []
    for t in range(t0, t1):
        # 1 開盤買（前一天收盤的訊號）
        free = N - len(pos)
        if pend and free > 0:
            tot = cash + sum(p["val"] for p in pos.values())
            for j in pend:
                if free <= 0:
                    break
                if j in pos or BAD[t, j] or not np.isfinite(Oa[t, j]):
                    continue
                if O[t, j] >= F["lu"][t, j] - 1e-9:
                    continue   # 開盤漲停買不到
                amt = min(cash, tot / N)
                if amt <= tot * 0.005:
                    break
                cash -= amt
                pos[j] = {"t": t, "px": Oa[t, j], "amt": amt, "val": amt * (1 - cst / 2), "last": Oa[t, j]}
                free -= 1
        # 2 盤中停損、收盤出場、估值
        for j in list(pos):
            p = pos[j]
            a = A[t, j]
            if not np.isfinite(a) or BAD[t, j]:
                continue
            exitp, why = None, None
            if exit == "open" and t - p["t"] + 1 >= H and t >= p["t"]:
                if O[t, j] > F["ld"][t, j] + 1e-9:
                    exitp, why = Oa[t, j], f"第 {H} 天開盤"
            if exitp is None and stop is not None and t > p["t"] - 1:
                sp = p["px"] * (1 - stop)
                o_, lo_ = Oa[t, j], La[t, j]
                if (t > p["t"] or "tin" in p) and o_ <= sp:
                    exitp, why = o_, "停損（跳空）"
                elif lo_ <= sp:
                    exitp, why = sp, "停損"
            if exitp is None and exit == "close" and t - p["t"] + 1 >= H:
                if G["C"][t, j] <= F["ld"][t, j] + 1e-9:
                    pass   # 跌停賣不掉，明天再賣
                else:
                    exitp, why = a, f"持有 {H} 天"
            if exitp is not None:
                if why.startswith("停損") and exitp <= F["ld"][t, j] * K[t, j] + 1e-9 and G["C"][t, j] <= F["ld"][t, j] + 1e-9:
                    exitp, why = None, None   # 跌停鎖死賣不掉
            if exitp is not None:
                v = p["val"] * exitp / p["last"]
                cash += v * (1 - cst / 2)
                ret = v * (1 - cst / 2) / p["amt"] - 1
                trades.append({"in": days[p.get("tin", p["t"])], "out": days[t], "ret": float(ret), "hold": t - p.get("tin", p["t"]) + (0 if "tin" in p else 1),
                               "code": G["codes"][j], "why": why})
                del pos[j]
            else:
                p["val"] *= a / p["last"]
                p["last"] = a
        nav = cash + sum(p["val"] for p in pos.values())
        eq[days[t]] = nav
        expo[days[t]] = (nav - cash) / nav if nav > 0 else 0
        # 3 收盤決定明天買誰（entry=close：收盤直接買）
        pend = []
        if t + 1 < t1 and (gate is None or gate[t]):
            js = np.flatnonzero(sig[t] & ~BAD[t])
            if rng is not None and len(js):
                pool = np.flatnonzero(~BAD[t] & (F["val20"][t] >= 5e7) & (G["C"][t] >= 10))
                js = rng.choice(pool, size=min(len(js), len(pool)), replace=False)
            else:
                js = js[np.argsort(-score[t, js], kind="stable")]
            pend = [int(j) for j in js[:N * 2]]
        if entry == "close" and pend:
            free = N - len(pos)
            tot = cash + sum(p["val"] for p in pos.values())
            for j in pend:
                if free <= 0:
                    break
                if j in pos or G["C"][t, j] >= F["lu"][t, j] - 1e-9:
                    continue   # 收盤漲停：排不到
                amt = min(cash, tot / N)
                if amt <= tot * 0.005:
                    break
                cash -= amt
                pos[j] = {"t": t + 1, "px": A[t, j], "amt": amt, "val": amt * (1 - cst / 2), "last": A[t, j], "tin": t}
                free -= 1
            pend = []
            nav = cash + sum(p["val"] for p in pos.values())
            eq[days[t]] = nav
            expo[days[t]] = (nav - cash) / nav if nav > 0 else 0
    # 目前持股（最後一天還沒出場的；ret＝未實現、只扣了買進成本）
    opened = [{"code": G["codes"][j], "in": days[p.get("tin", p["t"])], "ret": float(p["val"] / p["amt"] - 1)} for j, p in pos.items()]
    return Result(eq=eq, trades=trades, expo=expo, extra={"open": opened})


def quick(res: Result, label: str = ""):
    from bt import validate as V
    m = V.metrics(res) or {}
    a = V.metrics(res, None, "2019-12-31") or {}
    b = V.metrics(res, "2020-01-01") or {}
    t = m.get("trades") or {}
    ann = V.annual(m)
    print(f"{label:32s} 年化 {ann if ann is not None else float('nan'):+6.1f}% 夏普 {m.get('sharpe') or 0:5.2f} DD {m.get('mdd') or 0:6.1f}% "
          f"n {t.get('n', 0):5d} 每筆 {t.get('avg', 0):+.2f}% 勝 {t.get('win', 0):.0f}% | ≤2019 {a.get('sharpe') or 0:.2f} / 2020+ {b.get('sharpe') or 0:.2f}",
          flush=True)
    return m


def prev(x: np.ndarray) -> np.ndarray:
    """往後移一天（第 t 天看到的是 t−1 的值）"""
    y = np.empty_like(x)
    y[0] = np.nan if x.dtype.kind == "f" else False
    y[1:] = x[:-1]
    return y


def liquid(t_shift: bool = False) -> np.ndarray:
    """股池：20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元、價格可信；t_shift=True → 用前一天（當沖開盤前就知道）"""
    F = feats()
    u = (F["val20"] >= 5e7) & (G["C"] >= 10) & ~G["BAD"]
    return prev(u) if t_shift else u


def gap_down_share(th: float = 0.02) -> np.ndarray:
    """每天開盤跳空 ≤ −th 的股票比例（股池內；09:00 開盤後就算得出來）"""
    if ("gds", th) in G:
        return G[("gds", th)]
    u = liquid(True) & ~G["BAD"]
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = G["O"] / G["REF"] - 1
    x = np.nansum((gap <= -th) & u, axis=1) / np.maximum(1, np.nansum(u, axis=1))
    G[("gds", th)] = x
    return x


def intraday_1324() -> dict:
    """1 分 K（data/research/intraday_1m，2024 起只有部分股票、2025 起每天成交前 120 名）：{(t, j): (13:24 價, 開盤到 13:24 最高, 最低)}"""
    if "m1324" in G:
        return G["m1324"]
    import glob
    import gzip
    import json
    out = {}
    ci = {c: i for i, c in enumerate(G["codes"])}
    for f in sorted(glob.glob(str(P.DATA / "research" / "intraday_1m" / "*.json.gz"))):
        doc = json.loads(gzip.decompress(Path(f).read_bytes()))
        for k, v in doc.items():
            if not v:
                continue
            d, c = k.split("|")
            t, j = G["di"].get(d), ci.get(c)
            if t is None or j is None:
                continue
            pc, bars = v[0], [b for b in v[1] if b[0] <= 264]
            if not bars or bars[-1][0] < 250:
                continue
            px = lambda x: pc * (1 + x / 10000)  # noqa: E731
            out[(t, j)] = (px(bars[-1][4]), px(max(b[2] for b in bars)), px(min(b[3] for b in bars)))
    G["m1324"] = out
    return out


def close_entry_check(res: Result, cond_at, from_day: str = "2025-01-01") -> str:
    """收盤進場的波段：2025 起有 1 分 K 的訊號，改用 13:24 的價格重判一次（cond_at(t, j, p, hi, lo) → bool），
    看「13:24 就判斷得出來」的比例，以及兩組的每筆平均"""
    m = intraday_1324()
    di, ci = G["di"], {c: i for i, c in enumerate(G["codes"])}
    have, keep, r_all, r_keep = 0, 0, [], []
    for x in res.trades:
        if x["in"] < from_day:
            continue
        t, j = di.get(x["in"]), ci.get(x["code"])
        v = m.get((t, j))
        if v is None:
            continue
        have += 1
        r_all.append(x["ret"])
        if cond_at(t, j, *v):
            keep += 1
            r_keep.append(x["ret"])
    n = len([x for x in res.trades if x["in"] >= from_day])
    if not have:
        return f"{from_day[:4]} 起 {n} 筆訊號都沒有 1 分 K，不知道"
    import statistics as st
    return (f"{from_day} 起 {n} 筆訊號中 {have} 筆有 1 分 K（只抓成交前 120 名，偏大型股）：用 13:24 價格重判仍成立 {keep} 筆（{keep / have:.0%}）；"
            f"每筆平均 全部 {st.mean(r_all) * 100:+.2f}%、13:24 也成立的 {st.mean(r_keep) * 100 if r_keep else float('nan'):+.2f}%")


def overlap(a: Result, b: Result) -> float:
    """兩個策略的交易有多少比例是同一天同一檔"""
    sa = {(x["in"], x["code"]) for x in a.trades}
    sb = {(x["in"], x["code"]) for x in b.trades}
    return len(sa & sb) / max(1, len(sa))


def main_for(spec, run, texts: dict, data_check, survivorship: str, live_check: str = "", walk=True, n_random=5):
    """跑 SOP（或 --md：用存好的結果重新產生報告，不重跑）"""
    import json
    from bt import report, run_pipeline
    rp = P.DATA / "research" / "reports" / f"{spec.id}.json"
    if "--md" in sys.argv and rp.exists():
        out = json.loads(rp.read_text(encoding="utf-8"))
        out["spec"] = spec.__dict__
    else:
        out = run_pipeline(spec, run, n_random=n_random, walk_forward=walk)
    dc = data_check() if callable(data_check) else data_check
    md = report.build(out, conclusion=texts.get("conclusion", "（待補）"), optimizations=texts.get("opt", []),
                      application=texts.get("app", "（待補）"), cases=texts.get("cases"), data_check=dc,
                      survivorship=survivorship, live_check=live_check)
    extra = texts.get("extra_md")
    if extra:
        md += "\n" + extra + "\n"
    print(report.save(out, md))
    g = out["gate"]
    f = out["steps"]["full"] or {}
    print(spec.id, g["verdict"], f"pass {g['pass']} fail {g['fail']}", "sharpe", f.get("sharpe"), "mdd", f.get("mdd"))
    for c in g["checks"]:
        print("  ", "✅" if c["ok"] else "❌" if c["ok"] is False else "—", c["name"], c["detail"])
    return out


def data_check_px() -> str:
    """價格資料檢核（research_px 的 BAD 旗標＝開高低收超出漲跌幅、高低點和開收矛盾、缺參考價）"""
    C, A = G["C"], G["A"]
    n_obs = int(np.sum(~np.isnan(C)))
    n_bad = int(np.sum(G["BAD"] & ~np.isnan(C)))
    with np.errstate(invalid="ignore", divide="ignore"):
        r = A[1:] / A[:-1] - 1
    jumps = int(np.nansum(np.abs(r) > 0.25))
    return (f"{len(G['codes'])} 檔普通股、{G['days'][0]}～{G['days'][-1]}、{n_obs:,} 筆日線；"
            f"價格不可信（開高低收超出當天漲跌幅、高低點和開收矛盾、缺前一天價格）{n_bad:,} 筆（{n_bad / n_obs:.2%}），回測那天跳過；"
            f"還原價單日跳 > 25% {jumps} 次（多半是減資、分割，壞價那天不交易）；漲跌幅限制 2015-06-01 前 7%、之後 10%；"
            f"參考價用前一天收盤 × 還原因子比（除權息日也對）")
