#!/usr/bin/env python3
"""
波段 50 想法（swing50）：樣本內過關、名單凍結之後才跑的最後一段（樣本外只看一次）
  oos              全部凍結的候選：樣本外超額（Holm）、八步門檻、同訊號隨機順序 20 次、隨機選股、對 0050 含息的 alpha → oos.json
  full <代號…>     產生完整報告：SOP 報告、10 個優化點全實測、十輪攻防的數字、和現行策略的重疊、圖、逐筆明細
候選定義在 research_swing50_rebuild.CANDS（R 物件）
"""
from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_swing50 as M  # noqa: E402
import research_swing50_lib as L  # noqa: E402
from bt import Spec, report, run_pipeline  # noqa: E402
from bt import validate as V  # noqa: E402

f = M.f
SURV = "只有現在還掛牌的股票（Yahoo 日線）→ 有存活者偏差，做多的回測偏樂觀；對照組用同一個股池，超額報酬受影響較小（推測），絕對報酬會偏高"


@dataclass
class R:
    id: str
    name: str
    idea: str
    econ: str
    hypo: str
    entry: str
    fn: object                       # fn(**params 去掉 N) → Sig
    params: dict
    grid: dict
    start: str = "2012-06-01"
    data: list = field(default_factory=list)
    src: str = ""                    # 從哪些想法重建來的
    know: str = ""                   # 決策時點
    app: str = ""
    conc: str = ""


def mk(r: R, p: dict):
    return r.fn(**{k: v for k, v in p.items() if k != "N"})


_S: dict = {}


def run_of(r: R):
    def run(p, cost_mult=1.0, seed=None, **k):
        key = (r.id, repr(sorted((a, b) for a, b in p.items() if a != "N")))
        if key not in _S:
            _S.clear() if len(_S) > 12 else None
            _S[key] = mk(r, p)
        s = _S[key]
        if seed is not None:
            s = L.permuted(s, seed)
        res = L.slots(s, N=p["N"], start=r.start, cost_mult=cost_mult, **k)
        res.extra["curves"] = {"0050（含息）": {d: v for d, v in BENCH.items() if d >= r.start}}
        return res
    return run


BENCH: dict = {}


def spec_of(r: R) -> Spec:
    H = r.params["H"]
    return Spec(id=r.id, name=r.name, kind="swing", idea=r.idea, economics=r.econ, hypothesis=r.hypo,
                universe="上市櫃普通股、20 日均成交 ≥ 5,000 萬、收盤 ≥ 10 元、價格可信",
                entry=r.entry, exit=f"最後一次出訊號後抱 {H} 個交易日，隔天開盤賣（開盤跌停順延）",
                stop="本體不設停損，靠時間出場；停損版（−8%、−12%、−15%、移動 −15%）全部實測，結果在第 6 節",
                sizing=f"{r.params['N']} 個等權格子、每格 {100 / r.params['N']:.0f}%、複利；訊號多於格子時照分數高的先買",
                execution=r.know, data=r.data, start=r.start, is_end=L.IS_END, params=r.params, grid=r.grid, cost="stock_swing",
                capital_note=f"{r.params['N']} 格等權，每格＝總資金的 {100 / r.params['N']:.0f}%", live="未上線（研究）",
                script="scripts/research_swing50_final.py full " + r.id, oos_clean=True,
                notes=["樣本外只看一次；規則在樣本內凍結"])


def brief(res, a=None, b=None):
    m = V.metrics(res, a, b) or {}
    t = m.get("trades") or {}
    return {"sharpe": m.get("sharpe"), "ann": m.get("cagr"), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "n": t.get("n"), "avg": t.get("avg"),
            "win": t.get("win"), "hold": t.get("holdAvg"), "expo": m.get("expo")}


def oos(cands: list):
    L.load()
    BENCH.update(L.bench_0050())
    out = {}
    bench = {"is": V._short(V.metrics(L.Result(eq=BENCH), None, L.IS_END)), "oos": V._short(V.metrics(L.Result(eq=BENCH), "2020-01-01"))}
    print("0050 含息", bench, flush=True)
    for r in cands:
        run = run_of(r)
        s = mk(r, r.params)
        _S[(r.id, repr(sorted((a, b) for a, b in r.params.items() if a != "N")))] = s
        x = {"name": r.name, "is": M.ev(s, r.start, None, L.IS_END), "oos": M.ev(s, r.start, "2020-01-01")}
        base = run(r.params)
        x["slot"] = {"full": brief(base), "is": brief(base, None, L.IS_END), "oos": brief(base, "2020-01-01")}
        luck = [run(r.params, rnd=k) for k in range(20)]
        lk = [brief(q) for q in luck]
        lo = [brief(q, "2020-01-01") for q in luck]
        q3 = lambda xs, k: [float(np.percentile([v[k] for v in xs], z)) for z in (5, 50, 95)]  # noqa: E731
        x["luck"] = {"sharpe": q3(lk, "sharpe"), "ann": q3(lk, "ann"), "mdd": q3(lk, "mdd"), "oosSharpe": q3(lo, "sharpe"), "oosAnn": q3(lo, "ann")}
        rets = base.rets()
        x["alpha"] = {"full": L.alpha(rets, BENCH), "is": L.alpha({d: v for d, v in rets.items() if d <= L.IS_END}, BENCH),
                      "oos": L.alpha({d: v for d, v in rets.items() if d > L.IS_END}, BENCH)}
        # 0050 70%＋策略 30%（每天再平衡近似）有沒有比只抱 0050 好
        for nm, a, b in (("is", r.start, L.IS_END), ("oos", "2020-01-01", "9999")):
            ds = [d for d in sorted(rets) if a <= d <= b]
            pr = [d for d in sorted(BENCH)]
            ix = {d: i for i, d in enumerate(pr)}
            br = np.array([BENCH[d] / BENCH[pr[ix[d] - 1]] - 1 if ix[d] else 0 for d in ds])
            sr = np.array([rets[d] for d in ds])
            sh_ = lambda v: float(v.mean() / v.std() * 245 ** .5)  # noqa: E731
            x[f"mix_{nm}"] = {"0050": sh_(br), "mix": sh_(.7 * br + .3 * sr)}
        yr = {}
        for d, v in rets.items():
            yr[d[:4]] = yr.get(d[:4], 1) * (1 + v)
        x["yearly"] = {y: (v - 1) * 100 for y, v in yr.items()}
        out[r.id] = x
        o, i, a = x["oos"], x["is"], x["alpha"]["oos"]
        print(f"{r.id} {r.name}\n   日曆淨超額 樣本內 {f(i['net'], 1)}% t {f(i['t'])}｜樣本外 {f(o['net'], 1)}% t {f(o['t'])} 每筆 {f(o['per'])}% 進場 {o['new']}\n"
              f"   格子 樣本內 {x['slot']['is']}\n        樣本外 {x['slot']['oos']}\n   運氣 {x['luck']}\n   alpha 樣本外 {a}\n   混 0050 {x['mix_is']} {x['mix_oos']}\n   逐年 "
              + " ".join(f"{y}:{v:+.0f}" for y, v in x["yearly"].items()), flush=True)
    ps = sorted((M.pval(v["oos"]["t"]), k) for k, v in out.items())
    ok = True
    for n, (p, k) in enumerate(ps):
        adj = min(1.0, p * (len(ps) - n))
        ok = ok and adj <= 0.10
        out[k]["p"], out[k]["holm"], out[k]["holm_ok"] = p, adj, ok
    out["_0050"] = bench
    (L.SW / "oos.json").write_text(json.dumps(out, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print("Holm", [(k, round(out[k]["p"], 4), round(out[k]["holm"], 3)) for _, k in ps], flush=True)


# ------------------------------------------------------------------ 現行策略重疊
LIVE = {"創新高動能": ("entry_timing", "newHigh_只改賣出_trades.csv"), "大型低當沖比新高": ("entry_timing", "nhLowdt_只改賣出_trades.csv"),
        "族群點火": ("entry_timing", "theme_收盤買早盤賣_trades.csv"), "動能輪動": ("entry_timing", "momo_現行_trades.csv"),
        "量價齊揚": ("reports", "sw_climb_hybrid_trades.csv"), "出量做多": ("reports", "sw_volsurge_focus_trades.csv"),
        "處置出關前": ("reports", "sw_dispexit_trades.csv")}


def read_trades(p: Path) -> list:
    with open(p, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return []
    k = {n: next((c for c in rows[0] if c.startswith(w)), None) for n, w in (("code", "代號"), ("in", "進場日"), ("out", "出場日"))}
    return [{n: r[c] for n, c in k.items()} for r in rows if all(k.values())]


def held(trades) -> np.ndarray:
    X = np.zeros(L.G["C"].shape, bool)
    di, ci = L.G["di"], L.G["ci"]
    for t in trades:
        a, b, j = di.get(t["in"]), di.get(t["out"]), ci.get(t["code"])
        if None not in (a, b, j):
            X[a:b, j] = True
    return X


def overlap(base) -> dict:
    me = held(base.trades)
    r1 = np.nan_to_num(L.G["r1"])

    def ser(X):
        P = np.vstack([np.zeros((1, X.shape[1]), bool), X[:-1]])
        n = P.sum(1)
        return np.where(n > 0, (r1 * P).sum(1) / np.maximum(n, 1), np.nan)
    a, out = ser(me), {}
    for nm, (d, fn) in LIVE.items():
        p = L.D / d / fn
        if not p.exists():
            continue
        X = held(read_trades(p))
        q = ser(X)
        act = X.any(1) & me.any(1)
        ok = np.isfinite(a) & np.isfinite(q)
        out[nm] = {"持股重疊%": float((me & X)[act].sum() / max(me[act].sum(), 1) * 100), "日報酬相關": float(np.corrcoef(a[ok], q[ok])[0, 1]) if ok.sum() > 60 else None,
                   "扣大盤後相關": float(np.corrcoef(a[ok] - L.G["mkt"][ok], q[ok] - L.G["mkt"][ok])[0, 1]) if ok.sum() > 60 else None}
    return out


# ------------------------------------------------------------------ 優化點、攻防數字
def optims(r: R, run) -> list:
    G, p = L.G, r.params
    ma60 = L.pd.Series(G["TW"]).rolling(60).mean().to_numpy()
    prev_ok = np.r_[False, (G["TW"] > ma60)[:-1]]
    gate = np.r_[prev_ok[1:], False]                       # slots 用 gate[t-1]：t 進場看 t-1 收盤
    s = mk(r, p)

    def masked(m):
        q = mk(r, p)
        q.S &= m
        return L.slots(q, N=p["N"], start=r.start)
    late = mk(r, p)
    late.S = L.shb(late.S, 1) & G["U"]
    late.score = np.where(np.isfinite(L.sh(late.score)), L.sh(late.score), -1e18)
    T = [("1 持有天數", [(f"{h} 天", run({**p, 'H': h})) for h in sorted({max(3, p['H'] // 2), p['H'], int(p['H'] * 1.5), p['H'] * 2})]),
         ("2 檔數", [(f"{n} 檔", run({**p, 'N': n})) for n in (5, 10, 15, 20)]),
         ("3 停損", [("不停損（採用）", run(p))] + [(f"收盤跌破進場價 −{x:.0%}、隔天開盤賣", run(p, stop=x)) for x in (.08, .12, .15)] + [("移動停損 −15%", run(p, trail=.15))]),
         ("4 買進時點", [("採用", run(p)), ("隔天開盤買", run(p, entry="open")), ("再晚一天收盤買", L.slots(late, N=p["N"], start=r.start))]),
         ("5 賣出時點", [("隔天開盤賣（採用）", run(p)), ("到期當天收盤賣", run(p, exit_="close"))]),
         ("6 大盤濾網（前一天加權在季線上才開新倉）", [("不看大盤（採用）", run(p)), ("只在季線上買", run(p, gate=gate)), ("只在季線下買", run(p, gate=~gate))]),
         ("7 同產業上限", [("不限（採用）", run(p)), ("最多 2 檔", run(p, maxind=2)), ("最多 3 檔", run(p, maxind=3))]),
         ("8 流動性", [("≥ 5,000 萬（採用）", run(p)), ("≥ 2 億", masked(G["val20"] >= 2e8)), ("≥ 10 億", masked(G["val20"] >= 1e9)), ("只做 < 2 億", masked(G["val20"] < 2e8))]),
         ("9 排序", [("採用的分數", run(p)), ("成交值大的先", L.slots(s, N=p["N"], start=r.start, score=G["val20"])), ("60 日漲幅大的先", L.slots(s, N=p["N"], start=r.start, score=L.ret(60))),
                    ("波動小的先", L.slots(s, N=p["N"], start=r.start, score=-L.rs(G["r1"], 60, "std")))]),
         ("10 滑價", [(f"來回多付 {x:.1%}", run(p, slip=x)) for x in (.003, .006, .01)])]
    keys = [k for k in r.grid if k not in ("H", "N")]
    for k in keys:
        T.append((f"{10 + keys.index(k) + 1} 核心條件 {k}", [(f"{k}={v}", run({**p, k: v})) for v in r.grid[k]]))
    out = []
    for nm, xs in T:
        out.append((nm, [(lab, brief(x), brief(x, None, L.IS_END), brief(x, "2020-01-01")) for lab, x in xs]))
    return out


def debate_nums(r: R, base) -> dict:
    G, p = L.G, r.params
    s = mk(r, p)
    di, ci = G["di"], G["ci"]
    t0 = int(np.searchsorted(G["days"], r.start))
    S = s.S[t0:]
    v = np.array([G["VAL"][di[x["in"]], ci[x["code"]]] for x in base.trades]) / 1e4
    rec = np.array([x["in"] >= "2023" for x in base.trades])
    ret_ = np.array([x["ret"] for x in base.trades])
    lu = L.shb(s.S, s.lag) if s.lag else s.S
    ind = L.revenue()["ind"]
    H = held(base.trades)
    share = []
    im = np.array([ind.get(c, "?") for c in G["codes"]])
    for t in np.flatnonzero(H.any(1)):
        c = Counter(im[H[t]])
        share.append(max(c.values()) / H[t].sum())
    tw = L.pd.Series(G["TW"])
    up = (tw > tw.rolling(60).mean()).shift(1).to_numpy(dtype=object) == True  # noqa: E712
    ups = np.array([up[di[x["in"]]] for x in base.trades])
    top = np.sort(ret_)[::-1]
    k5 = max(1, len(ret_) // 20)
    codes = Counter(x["code"] for x in base.trades)
    nav, cst = p["N"], 0.0047
    late = sum(1 for x in base.trades if x["why"] == "到期" and x["hold"] > 0 and G["on"][di[x["out"]], ci[x["code"]]] <= -.09)
    q = lambda a, z: float(np.percentile(a, z)) if len(a) else None  # noqa: E731
    return {"訊號（檔·日）": int(S.sum()), "不重複進場": int(L.calendar(s, r.start)["new"].sum()), "格子買到": len(ret_),
            "收漲停買不到（檔·日）": int((lu[t0:] & L.b(G["C"][t0:] >= G["lu"][t0:])).sum()),
            "進場日成交金額萬元 p10/中位": [q(v, 10), q(v, 50)], "2023 起 p10/中位": [q(v[rec], 10), q(v[rec], 50)],
            "本金 100 萬時每格占成交 中位%": float(np.median(100 / nav / v) * 100) if len(v) else None,
            "本金 1000 萬時每格占成交 中位%": float(np.median(1000 / nav / v) * 100) if len(v) else None,
            "每格占成交 1% 時可放本金（萬，取 p25 成交）": q(v, 25) * .01 * nav if len(v) else None,
            "成本占每筆毛利%": cst / (ret_.mean() + cst) * 100, "賣出時開盤跌近跌停的筆數": late,
            "最差 5 筆%": [round(x * 100, 1) for x in np.sort(ret_)[:5]], "最好 5% 的交易拿掉後每筆%": float(np.mean(np.sort(ret_)[:-k5]) * 100),
            "最大產業平均占比%": float(np.mean(share) * 100), "最常買的 5 檔": codes.most_common(5),
            "大盤季線上進場 每筆%": float(ret_[ups].mean() * 100) if ups.any() else None, "筆數上": int(ups.sum()),
            "季線下進場 每筆%": float(ret_[~ups].mean() * 100) if (~ups).any() else None, "筆數下": int((~ups).sum()),
            "一天最多買幾檔": max(Counter(x["in"] for x in base.trades).values()), "最好5%報酬占總和%": float(top[:k5].sum() / ret_.sum() * 100)}


def m1324(r: R, base) -> dict:
    """有 1 分 K 的進場日：13:24 的價格 vs 收盤價"""
    import glob
    import gzip
    want = {(x["in"], x["code"]) for x in base.trades if x["in"] >= "2020-03"}
    d_ = []
    for fp in glob.glob(str(L.D / "intraday_1m" / "*.json.gz")):
        for k, v in json.loads(gzip.decompress(Path(fp).read_bytes())).items():
            a = tuple(k.split("|"))
            if a not in want or not v:
                continue
            bs = [z for z in v[1] if z[0] <= 264]
            t, j = L.G["di"].get(a[0]), L.G["ci"].get(a[1])
            if not bs or bs[-1][0] < 250 or t is None:
                continue
            o = v[0] * (1 + v[1][0][1] / 1e4)
            q = v[0] * (1 + bs[-1][4] / 1e4) * L.G["O"][t, j] / o
            d_.append(L.G["C"][t, j] / q - 1)
    return {"有 1 分 K 的進場": len(d_), "2020-03 起進場": len(want), "收盤比 13:24 高%": float(np.mean(d_) * 100) if d_ else None}


def full(cands: list, ids: list):
    L.load()
    BENCH.update(L.bench_0050())
    allx, daily = {}, {}
    for r in cands:
        if ids and r.id not in ids:
            continue
        run, sp = run_of(r), spec_of(r)
        out = run_pipeline(sp, run, n_random=5, walk_forward=True)
        base = run(r.params)
        x = {"opt": optims(r, run), "debate": debate_nums(r, base), "overlap": overlap(base), "m1": m1324(r, base), "gate": out["gate"],
             "cases": {"best": sorted(base.trades, key=lambda t: -t["ret"])[:5], "worst": sorted(base.trades, key=lambda t: t["ret"])[:5], "last": base.trades[-5:]},
             "open": base.extra["open"]}
        allx[r.id] = x
        daily[r.id] = base.rets()
        (L.SW / f"full_{r.id}.json").write_text(json.dumps(x, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
        _md(r, out, x)
    mix(daily)
    print("完成", list(allx))


def mix(daily: dict):
    """候選彼此與 0050 的日報酬相關、等權合併（每天再平衡近似）"""
    ds0 = sorted(BENCH)
    b = {d: BENCH[d] / BENCH[p] - 1 for p, d in zip(ds0, ds0[1:])}
    S = {**daily, "0050": b}
    ds = [d for d in ds0[1:] if all(d in v for v in S.values())]
    X = {k: np.array([v[d] for d in ds]) for k, v in S.items()}
    out = {"from": ds[0], "to": ds[-1], "corr": {a: {c: float(np.corrcoef(X[a], X[c])[0, 1]) for c in X} for a in X}, "mix": {}}
    me = list(daily)
    sets = {k: [k] for k in X} | {"全部等權": me} | {f"{a}＋{c}": [a, c] for i, a in enumerate(me) for c in me[i + 1:]} | {"全部等權一半＋0050 一半": me + ["0050"] * len(me)}
    oosm = np.array(ds) > L.IS_END
    for nm, ks in sets.items():
        r = np.mean([X[k] for k in ks], 0)
        row = {}
        for lab, m in (("全期", oosm | True), ("樣本外", oosm)):
            e = np.cumprod(1 + r[m])
            row[lab] = {"夏普": float(r[m].mean() / r[m].std() * 245 ** .5), "年化%": float((e[-1] ** (245 / m.sum()) - 1) * 100),
                        "DD%": float((e / np.maximum(np.maximum.accumulate(e), 1) - 1).min() * 100)}
        out["mix"][nm] = row
        print(nm, row, flush=True)
    (L.SW / "mix.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


def _md(r: R, out, x):
    g = lambda b: f"{f(b['sharpe'], 2, '')}／{f(b['ann'], 0)}%／{f(b['mdd'], 0)}%／{f(b['avg'], 1)}%"  # noqa: E731
    opt = [(nm.split(" ", 1)[1], "已測（夏普／年化／DD／每筆，括號是樣本內、樣本外夏普）：" + "；".join(
        f"{lab} {g(a)}（{f(i['sharpe'], 2, '')}、{f(o['sharpe'], 2, '')}）" for lab, a, i, o in xs)) for nm, xs in x["opt"]]
    nm = report._names()
    cs = [f"{lab}：{t['in']}～{t['out']} {t['code']} {nm.get(t['code'], '')} {t['ret'] * 100:+.1f}%" for lab, k in (("最好", "best"), ("最差", "worst"), ("最近", "last")) for t in x["cases"][k]]
    ex = ["", "## 8. 破壞與重建、十輪實務攻防、SOP", "", f"@@攻防 {r.id}@@", "", "### 和現行策略的重疊", "", "| 現行策略 | 持股重疊 | 日報酬相關 | 扣掉股池平均後的相關 |", "|---|---|---|---|"]
    ex += [f"| {k} | {v['持股重疊%']:.0f}% | {f(v['日報酬相關'])} | {f(v['扣大盤後相關'])} |" for k, v in x["overlap"].items()]
    ex += ["", "### 實務數字（程式算的原始值）", ""] + [f"- {k}：{v}" for k, v in {**x["debate"], **x["m1"]}.items()]
    n_bad = int((L.G["BAD"] & np.isfinite(L.G["C"])).sum())
    dc = (f"{len(L.G['codes'])} 檔、{L.G['days'][0]}～{L.G['days'][-1]}；整列拿掉的日子 {L.G['dropped']}（Yahoo 只剩幾檔）；價格不可信 {n_bad:,} 筆不交易；"
          "截斷資料重算訊號，最後 30 天和完整資料一致（沒有偷看）")
    md = report.build(out, conclusion=r.conc or "@@結論@@", optimizations=opt, application=r.app or "@@應用@@", cases=cs, data_check=dc, survivorship=SURV,
                      live_check=f"沒有實盤紀錄；13:24 價格核對：{x['m1']}")
    print(report.save(out, md + "\n".join(ex) + "\n"))


if __name__ == "__main__":
    from research_swing50_rebuild import CANDS
    if sys.argv[1] == "oos":
        oos(CANDS)
    else:
        full(CANDS, sys.argv[2:])
