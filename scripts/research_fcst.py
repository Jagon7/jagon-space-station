#!/usr/bin/env python3
"""
預估 EPS 研究（2026-12-20 使用者：「重點是要用預估 EPS 才能避免股價已反映」→ 選鉅亨網 FactSet 新聞當資料源，同意下一步）
  1. 準不準：FactSet 共識 EPS（中位數）vs 實際年度 EPS；對照「天真預估」＝當時已公布的近四季 EPS
  2. 上修之後股價還漲不漲：事件研究（超額報酬＝個股 − 市場等權；另做產業中性），依上修幅度分組
  3. 能不能交易：上修 ≥ X% → 隔天開盤買、持有 H 天（bt 八步驗證）

規則在看結果之前寫死（Spec）：
  事件：kind=eps 的文章、預估年度＝文章當年（fy＝年）、前次中位數 |prev| ≥ 0.3 元；上修幅度 rev＝(新中位數 − 前次中位數) ÷ |前次|
  訊號日：文章 09:00 前發 → 前一個交易日收盤就算有訊號（當天開盤買）；09:00 以後 → 當天收盤算（隔天開盤買）
  同一檔同一訊號日多則 → 取最後一則
  市場：當天成交值 20 日均 ≥ 5,000 萬、收盤 ≥ 10 元的股票等權；產業：同產業等權（用同一個流動性門檻）
  分組：rev ≤ −5%、−5～−1%、−1～+1%、+1～+5%、≥ +5%
  交易（Spec）：rev ≥ 3% → 隔天開盤買（漲停買不到），持有 20 個交易日收盤賣；10 格等權；上修幅度大的先買
  樣本內 2023-01～2024-12；樣本外 2025-01 起
資料：data/research/factset/news.json（2023-01-04 起，研究用、不上網站）、data/research/winner/income＋data/fund/income（季報）、
      data/research/yahoo_adj（還原日線，Actions 快取）

用法：python scripts/research_fcst.py acc   → 只做準確度（不用股價，沙盒可跑）
      python scripts/research_fcst.py       → 全部（要股價，在 Actions 跑）
"""
from __future__ import annotations

import bisect
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUTD = DATA / "research" / "fcst"
IS_END = "2024-12-31"
START = "2023-01-03"
BASE = {"X": 0.03, "H": 20, "N": 10, "stop": None, "pre": None, "fy0": 1}
BUCKETS = [(-9, -0.05, "下修 ≥5%"), (-0.05, -0.01, "下修 1～5%"), (-0.01, 0.01, "±1% 內"), (0.01, 0.05, "上修 1～5%"), (0.05, 9, "上修 ≥5%")]
HS = (1, 5, 20, 60)


# ---------------- 資料 ----------------

def news():
    return json.loads((DATA / "research" / "factset" / "news.json").read_text(encoding="utf-8"))


def actual_eps():
    """{(代號, 年): 全年 EPS}＝第 4 季累計 EPS"""
    out = {}
    for base in (DATA / "research" / "winner" / "income", DATA / "fund" / "income"):
        for f in sorted(base.glob("*Q4.json")):
            y = f.stem[:4]
            for c, v in json.loads(f.read_text(encoding="utf-8")).items():
                if v[7] is not None:
                    out[(c, y)] = float(v[7])
    return out


def quarterly_eps():
    """{代號: {(年, 季): 單季 EPS}}（累計相減）"""
    cum = defaultdict(dict)
    for base in (DATA / "research" / "winner" / "income", DATA / "fund" / "income"):
        for f in sorted(base.glob("*.json")):
            y, q = int(f.stem[:4]), int(f.stem[5])
            for c, v in json.loads(f.read_text(encoding="utf-8")).items():
                if v[7] is not None:
                    cum[c][(y, q)] = float(v[7])
    out = {}
    for c, d in cum.items():
        o = {}
        for (y, q), v in d.items():
            if q == 1:
                o[(y, q)] = v
            elif (y, q - 1) in d:
                o[(y, q)] = v - d[(y, q - 1)]
        out[c] = o
    return out


def known_q(date: str):
    """這天已過法定期限的最新一季（Q1 5/15、Q2 8/14、Q3 11/14、Q4 隔年 3/31）"""
    y, md = int(date[:4]), date[5:10]
    if md >= "11-15":
        return y, 3
    if md >= "08-15":
        return y, 2
    if md >= "05-16":
        return y, 1
    if md >= "04-01":
        return y - 1, 4
    return y - 1, 3


def ttm(qe: dict, y: int, q: int):
    ks, yy, qq = [], y, q
    for _ in range(4):
        ks.append((yy, qq))
        yy, qq = (yy, qq - 1) if qq > 1 else (yy - 1, 4)
    v = [qe.get(k) for k in ks]
    return None if any(x is None for x in v) else sum(v)


def events(db=None):
    """EPS 預估文章 → [{date, time, code, name, fy, med, prev, rev, n, tp}]"""
    db = db or news()
    out = []
    for nid, x in db.items():
        s = x["est"]
        if s.get("kind") != "eps" or not s.get("fy") or not s.get("eps"):
            continue
        fy = s["fy"]
        arr = s["eps"].get(fy) or [None]
        med, pv = arr[0], s.get("prev_med")
        rev = (med - pv) / abs(pv) if med is not None and pv is not None and abs(pv) >= 0.3 else None
        out.append({"id": nid, "date": x["date"][:10], "time": x["date"][11:16], "code": x["code"], "name": x["name"], "fy": fy,
                    "med": med, "prev": pv, "rev": rev, "n": s.get("n"), "tp": s.get("tp"),
                    "fy1": (s["eps"].get(str(int(fy) + 1)) or [None])[0]})
    return sorted(out, key=lambda e: (e["date"], e["time"]))


def _p(v, n=1):
    return "—" if v is None else f"{v * 100:.{n}f}%"


def _t(v):
    return "—" if v is None else f"{v:.1f}"


# ---------------- 1 準確度 ----------------

def accuracy():
    act, qe = actual_eps(), quarterly_eps()
    rows = []
    for x in news().values():
        s = x["est"]
        if s.get("kind") != "eps":
            continue
        d = x["date"][:10]
        ky, kq = known_q(d)
        for fy, arr in (s.get("eps") or {}).items():
            a = act.get((x["code"], fy))
            if a is None or arr[0] is None or abs(a) < 0.3:
                continue
            m = (int(fy) - int(d[:4])) * 12 + 12 - int(d[5:7])
            nv = ttm(qe.get(x["code"], {}), ky, kq)
            rows.append({"m": m, "e": (arr[0] - a) / abs(a), "naive": None if nv is None else (nv - a) / abs(a),
                         "code": x["code"], "fy": fy, "date": d})
    groups = [("年度結束後 1～3 個月", -99, 0), ("年底前 0～3 個月", 0, 3), ("3～6 個月", 3, 6), ("6～12 個月", 6, 12),
              ("12～24 個月", 12, 24), ("24 個月以上", 24, 99)]
    tab = []
    for nm, lo, hi in groups:
        g = [r for r in rows if lo <= r["m"] < hi]
        if not g:
            continue
        e = np.array([r["e"] for r in g])
        nb = np.array([r["naive"] for r in g if r["naive"] is not None])
        ep = np.array([r["e"] for r in g if r["naive"] is not None])
        tab.append({"name": nm, "n": len(g), "bias": float(np.median(e)), "mae": float(np.median(np.abs(e))), "over": float(np.mean(e > 0)),
                    "naive_mae": float(np.median(np.abs(nb))) if len(nb) else None, "fs_mae_same": float(np.median(np.abs(ep))) if len(ep) else None,
                    "fs_better": float(np.mean(np.abs(ep) < np.abs(nb))) if len(nb) else None})
    by_year = {}
    for fy in sorted({r["fy"] for r in rows}):
        g = np.array([r["e"] for r in rows if r["fy"] == fy and 6 <= r["m"] < 12])
        if len(g):
            by_year[fy] = {"n": len(g), "bias": float(np.median(g)), "mae": float(np.median(np.abs(g)))}
    for t in tab:
        print(f"{t['name']:14s} {t['n']:5d} 筆 偏差中位 {t['bias'] * 100:+.1f}% 絕對誤差中位 {t['mae'] * 100:.1f}% 高估 {t['over'] * 100:.0f}% "
              f"| 天真（近四季 EPS）絕對誤差 {_p(t['naive_mae'], 1)} FactSet 比天真準的比例 {_p(t['fs_better'], 0)}", flush=True)
    print("年底前 6～12 個月的偏差（依年度）：", {k: f"{v['bias'] * 100:+.1f}%（{v['n']}）" for k, v in by_year.items()}, flush=True)
    return {"groups": tab, "by_year": by_year, "n": len(rows)}


# ---------------- 2 事件研究 ----------------

_IDX: dict = {}


def indices():
    """市場、產業等權累積指數（還原收盤）、開盤跳空（市場等權）"""
    if _IDX:
        return _IDX
    import research_newstrat_lib as N_
    import research_winner as W
    G, F = N_.G, N_.feats()
    A, O, K = G["A"], G["O"], G["K"]
    _, _, _, IND, NAME, _ = W._fund()
    with np.errstate(invalid="ignore", divide="ignore"):
        r = A[1:] / A[:-1] - 1
        gap = O[1:] * K[1:] / A[:-1] - 1
    liq = (F["val20"][:-1] >= 5e7) & (G["C"][:-1] >= 10) & ~G["BAD"][:-1] & ~G["BAD"][1:]
    r = np.where(liq & np.isfinite(r) & (np.abs(r) < 0.5), r, np.nan)
    gap = np.where(liq & np.isfinite(gap) & (np.abs(gap) < 0.5), gap, np.nan)
    T = len(G["days"])
    mk = np.ones(T)
    mk[1:] = np.cumprod(1 + np.nan_to_num(np.nanmean(r, axis=1)))
    mg = np.zeros(T)
    mg[1:] = np.nan_to_num(np.nanmean(gap, axis=1))
    ind_of = np.array([IND.get(c, "") for c in G["codes"]])
    ii = {}
    for k in set(ind_of):
        cols = np.flatnonzero(ind_of == k)
        if len(cols) < 3:
            continue
        x = np.ones(T)
        with np.errstate(invalid="ignore"):
            x[1:] = np.cumprod(1 + np.nan_to_num(np.nanmean(r[:, cols], axis=1)))
        ii[k] = x
    _IDX.update(G=G, F=F, mk=mk, mg=mg, ind=ii, ind_of=ind_of, NAME=NAME, ci={c: j for j, c in enumerate(G["codes"])})
    return _IDX


def sig_day(days, d: str, tm: str):
    """訊號日 index：09:00 前 → 前一個交易日；之後 → 當天（不是交易日就往前找最近的交易日）"""
    k = bisect.bisect_left(days, d) if tm < "09:00" else bisect.bisect_right(days, d)
    return k - 1


def event_rows(evs):
    X = indices()
    G = X["G"]
    A, O, K, days = G["A"], G["O"], G["K"], G["days"]
    T = len(days)
    seen = {}
    for e in evs:
        j = X["ci"].get(e["code"])
        if j is None:
            continue
        t = sig_day(days, e["date"], e["time"])
        if t < 20 or t + 1 >= T:
            continue
        seen[(e["code"], t)] = (e, j, t)   # 同一檔同一訊號日留最後一則
    out = []
    for e, j, t in seen.values():
        a0 = A[t, j]
        if not np.isfinite(a0) or a0 <= 0:
            continue
        ix = X["ind"].get(X["ind_of"][j])
        row = dict(e, t=t, j=j, sday=days[t])
        row["pre20"] = float(A[t, j] / A[t - 20, j] - 1 - (X["mk"][t] / X["mk"][t - 20] - 1)) if np.isfinite(A[t - 20, j]) else None
        o1 = O[t + 1, j] * K[t + 1, j]
        row["gap"] = float(o1 / a0 - 1 - X["mg"][t + 1]) if np.isfinite(o1) else None
        path, ipath = {}, {}
        for k in range(-20, 61):
            if 0 <= t + k < T and np.isfinite(A[t + k, j]):
                path[k] = float(A[t + k, j] / a0 - 1 - (X["mk"][t + k] / X["mk"][t] - 1))
                if ix is not None:
                    ipath[k] = float(A[t + k, j] / a0 - 1 - (ix[t + k] / ix[t] - 1))
        row["path"], row["ipath"] = path, ipath
        for h in HS:
            row[f"car{h}"] = path.get(h)
            row[f"icar{h}"] = ipath.get(h)
            row[f"trd{h}"] = (path[h] - row["gap"]) if h in path and row["gap"] is not None else None
        out.append(row)
    return out


def _tstat_month(rows, key):
    """依訊號月份平均，再對月份做 t（同一個月的事件會一起漲跌）"""
    bym = defaultdict(list)
    for r in rows:
        if r.get(key) is not None:
            bym[r["sday"][:7]].append(r[key])
    ms = np.array([np.mean(v) for v in bym.values()])
    if len(ms) < 3:
        return None, None
    return float(np.mean(ms)), float(np.mean(ms) / (np.std(ms, ddof=1) / np.sqrt(len(ms))))


def bucket_table(rows, key_prefix="car", sub=None):
    tab = []
    for lo, hi, nm in BUCKETS:
        g = [r for r in rows if r["rev"] is not None and lo <= r["rev"] < hi and (sub is None or sub(r))]
        if not g:
            continue
        x = {"name": nm, "n": len(g), "pre20": float(np.nanmean([r["pre20"] for r in g if r["pre20"] is not None])),
             "gap": float(np.nanmean([r["gap"] for r in g if r["gap"] is not None]))}
        for h in HS:
            v = [r[f"{key_prefix}{h}"] for r in g if r.get(f"{key_prefix}{h}") is not None]
            x[f"m{h}"] = float(np.mean(v)) if v else None
            x[f"w{h}"] = float(np.mean(np.array(v) > 0)) if v else None
            x[f"t{h}"] = _tstat_month(g, f"{key_prefix}{h}")[1]
        tab.append(x)
    return tab


def fmt_tab(tab, title):
    f = lambda v, n=1: "—" if v is None else f"{v * 100:+.{n}f}%"  # noqa: E731
    s = f"\n\n### {title}\n\n| 組別 | 筆數 | 事前 20 天超額 | 隔天開盤跳空超額 | " + " | ".join(f"{h} 天超額（月 t）" for h in HS) + " |\n|---|---|---|---|" + "---|" * len(HS) + "\n"
    for x in tab:
        s += (f"| {x['name']} | {x['n']} | {f(x['pre20'])} | {f(x['gap'], 2)} | "
              + " | ".join(f"{f(x['m' + str(h)], 2)}（{_t(x['t' + str(h)])}）" for h in HS) + " |\n")
    return s


def car_plot(rows, fn, title, key="path"):
    from bt import report as RP
    plt = RP.plt_setup()
    if plt is None:
        return ""
    fig, ax = plt.subplots(figsize=(9, 5))
    ks = list(range(-20, 61))
    for lo, hi, nm in BUCKETS:
        g = [r[key] for r in rows if r["rev"] is not None and lo <= r["rev"] < hi]
        if len(g) < 30:
            continue
        y = [np.mean([p[k] for p in g if k in p]) * 100 for k in ks]
        ax.plot(ks, y, lw=2 if "≥" in nm else 1.2, label=f"{nm}（{len(g)} 筆）")
    ax.axvline(0, color="#888", ls="--", lw=1)
    ax.axhline(0, color="#888", lw=0.8)
    ax.set_xlabel("離訊號日的交易日（0＝訊號日收盤）")
    ax.set_ylabel("累積超額報酬（%）")
    ax.set_title(title)
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    (RP.DOCS / "img").mkdir(parents=True, exist_ok=True)
    fig.savefig(RP.DOCS / "img" / fn, dpi=110)
    plt.close(fig)
    return f"\n\n![{title}](img/{fn})"


# ---------------- 3 交易 ----------------

_SIG: dict = {}


def signals(p):
    key = (p["X"], p.get("pre"), p.get("fy0"), p.get("neg"))
    if key in _SIG:
        return _SIG[key]
    X = indices()
    G = X["G"]
    T, S = G["A"].shape
    sig = np.zeros((T, S), dtype=bool)
    score = np.zeros((T, S))
    for r in ROWS:
        if r["rev"] is None:
            continue
        if p.get("fy0") and r["fy"] != r["date"][:4]:
            continue
        if p.get("neg"):
            if r["rev"] > -p["X"]:
                continue
        elif r["rev"] < p["X"]:
            continue
        if p.get("pre") is not None and (r["pre20"] is None or r["pre20"] > p["pre"]):
            continue
        sig[r["t"], r["j"]] = True
        score[r["t"], r["j"]] = abs(r["rev"])
    _SIG[key] = (sig, score)
    return sig, score


def run(p, cost_mult=1.0, seed=None):
    import research_newstrat_lib as N_
    sig, score = signals(p)
    return N_.sw_sim(sig, score, H=p["H"], N=p["N"], cost_mult=cost_mult, stop=p.get("stop"), start=START, seed=seed)


ROWS: list = []

VARIANTS = [
    ("基準", "上修 ≥3%、抱 20 天、10 格", {}),
    ("門檻", "上修 ≥1%", {"X": 0.01}),
    ("門檻", "上修 ≥5%", {"X": 0.05}),
    ("門檻", "上修 ≥10%", {"X": 0.10}),
    ("持有", "抱 5 天", {"H": 5}),
    ("持有", "抱 60 天", {"H": 60}),
    ("格數", "5 格", {"N": 5}),
    ("格數", "20 格", {"N": 20}),
    ("停損", "進場價 −10% 停損", {"stop": 0.10}),
    ("已反映", "排除事前 20 天超額 > 10%", {"pre": 0.10}),
    ("已反映", "只買事前 20 天超額 ≤ 0（還沒漲的）", {"pre": 0.0}),
    ("年度", "不限預估年度（含去年度）", {"fy0": 0}),
    ("對照", "買下修 ≥3%（反向對照）", {"neg": 1}),
]


def main():
    global ROWS
    if len(sys.argv) > 1 and sys.argv[1] == "acc":
        accuracy()
        return
    import research_newstrat_lib as N_
    import research_winner as W
    from bt import Spec
    from bt import validate as V
    OUTD.mkdir(parents=True, exist_ok=True)
    acc = accuracy()
    evs = events()
    ROWS = event_rows(evs)
    X = indices()
    NAME = X["NAME"]
    print(f"事件 {len(evs)} 則 → 對到股價 {len(ROWS)} 筆（同檔同日合併）；有上修幅度 {sum(r['rev'] is not None for r in ROWS)}", flush=True)
    fy0 = [r for r in ROWS if r["fy"] == r["date"][:4]]
    t_all = bucket_table(fy0)
    t_ind = bucket_table(fy0, "icar")
    t_is = bucket_table(fy0, sub=lambda r: r["sday"] <= IS_END)
    t_oos = bucket_table(fy0, sub=lambda r: r["sday"] > IS_END)
    t_trd = bucket_table(fy0, "trd")
    pre = [r["pre20"] for r in fy0 if r["pre20"] is not None]
    cuts = np.percentile(pre, [33.3, 66.7]) if pre else [0, 0]
    t_lo = bucket_table(fy0, sub=lambda r: r["pre20"] is not None and r["pre20"] <= cuts[0])
    t_hi = bucket_table(fy0, sub=lambda r: r["pre20"] is not None and r["pre20"] > cuts[1])
    t_n = bucket_table(fy0, sub=lambda r: (r["n"] or 0) >= 15)
    for nm, tb in (("全部（市場超額）", t_all), ("產業中性", t_ind), ("樣本內", t_is), ("樣本外", t_oos), ("開盤進場可交易", t_trd),
                   ("事前沒漲（下 1/3）", t_lo), ("事前已漲（上 1/3）", t_hi), ("分析師 ≥15 位", t_n)):
        print("==", nm, flush=True)
        for x in tb:
            print(f"  {x['name']:10s} {x['n']:5d} 事前 {x['pre20'] * 100:+.1f}% 跳空 {x['gap'] * 100:+.2f}% "
                  + " ".join(f"{h}天 {(x[f'm{h}'] or 0) * 100:+.2f}%(t {x[f't{h}'] or 0:.1f})" for h in HS), flush=True)
    img = car_plot(fy0, "fcst_car.png", "預估 EPS 上修／下修前後的累積超額報酬（對市場等權）")
    img += car_plot(fy0, "fcst_car_ind.png", "同上，產業中性（對同產業等權）", key="ipath")
    # 目標價調整快訊（另一種訊號）
    tpr = []
    for nid, x in news().items():
        s = x["est"]
        if s.get("kind") == "tp" and s.get("tp") and s.get("tp_prev"):
            tpr.append({"date": x["date"][:10], "time": x["date"][11:16], "code": x["code"], "name": x["name"], "fy": "", "med": None,
                        "prev": None, "rev": s["tp"] / s["tp_prev"] - 1, "n": s.get("n"), "tp": s["tp"], "fy1": None, "id": nid})
    t_tp = bucket_table(event_rows(tpr)) if tpr else []
    # 交易
    bc = W.bench_curves(START)
    b50 = bc.get("0050（還原含息）")
    rows, res = [], {}
    f1 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    for g, nm, o in VARIANTS:
        p = dict(BASE, **o)
        r = run(p)
        res[nm] = r
        m, a, b = V.metrics(r) or {}, V.metrics(r, None, IS_END) or {}, V.metrics(r, "2025-01-01") or {}
        t = m.get("trades") or {}
        ex = np.mean(list(r.expo.values())) if r.expo else None
        rows.append({"g": g, "name": nm, "sharpe": m.get("sharpe"), "ann": V.annual(m), "mdd": m.get("mdd"), "avg": t.get("avg"),
                     "win": t.get("win"), "n": t.get("n"), "hold": t.get("holdAvg"), "is": a.get("sharpe"), "oos": b.get("sharpe"),
                     "oosAnn": V.annual(b), "expo": ex})
        print(f"{nm:30s} 夏普 {f1(m.get('sharpe'))} 年化 {f1(V.annual(m), 1)}% DD {f1(m.get('mdd'), 1)}% 筆 {t.get('n')} 每筆 {f1(t.get('avg'))}% "
              f"勝 {f1(t.get('win'), 0)}% 資金 {f1((ex or 0) * 100, 0)}% 內 {f1(a.get('sharpe'))} 外 {f1(b.get('sharpe'))}", flush=True)
    base = res[VARIANTS[0][1]]
    curves = {"上修 ≥3% 抱 20 天": base.eq, **({"0050（還原含息）": b50} if b50 else {}), "加權指數（不含息）": bc.get("加權指數（不含息）")}
    if b50:
        curves["0050 70%＋策略 30%"] = W._blend(base.eq, b50, 0.3)
    st = {k: {"all": W._stats(v), "is": W._stats(v, None, IS_END), "oos": W._stats(v, "2025-01-01")} for k, v in curves.items() if v}
    btbl = "\n".join(f"| {k} | {v['all']['cum']:+.0f}% | {v['all']['ann']:+.1f}% | {v['all']['sharpe'] or 0:.2f} | {v['all']['mdd']:.1f}% | "
                     f"{(v['is'] or {}).get('ann', float('nan')):+.1f}%／{(v['is'] or {}).get('sharpe') or 0:.2f} | "
                     f"{(v['oos'] or {}).get('ann', float('nan')):+.1f}%／{(v['oos'] or {}).get('sharpe') or 0:.2f} |" for k, v in st.items() if v["all"])
    yr = {}
    for k, v in curves.items():
        if not v:
            continue
        yy, prev, oy = {}, None, {}
        for d in sorted(v):
            yy.setdefault(d[:4], [v[d], v[d]])[1] = v[d]
        for y in sorted(yy):
            a0 = prev if prev is not None else yy[y][0]
            oy[y] = (yy[y][1] / a0 - 1) * 100
            prev = yy[y][1]
        yr[k] = oy
    ytbl = "| 年 | " + " | ".join(yr) + " |\n|---|" + "---|" * len(yr) + "\n" + "\n".join(
        f"| {y} | " + " | ".join(f"{yr[k].get(y, float('nan')):+.0f}%" for k in yr) + " |" for y in sorted(yr["上修 ≥3% 抱 20 天"]))
    from bt import report as RP
    plt = RP.plt_setup()
    cmp_md = ""
    if plt is not None:
        import datetime as _dt
        fig, ax = plt.subplots(2, 1, figsize=(10, 7.5), gridspec_kw={"height_ratios": [3, 1.4]})
        for k, v in curves.items():
            if not v:
                continue
            xs = sorted(v)
            y = np.array([v[d] / v[xs[0]] for d in xs])
            Xd = [_dt.date.fromisoformat(d) for d in xs]
            lw = 2.0 if k in ("上修 ≥3% 抱 20 天", "0050（還原含息）") else 1.1
            ax[0].plot(Xd, y, lw=lw, label=k)
            ax[1].plot(Xd, (y / np.maximum.accumulate(y) - 1) * 100, lw=lw, label=k)
        ax[0].set_title("預估 EPS 上修 ≥3% 買進抱 20 天 vs 0050 含息（起點＝1）")
        ax[0].legend(fontsize=8, loc="upper left")
        ax[1].set_title("回撤（%）")
        for a_ in ax:
            a_.grid(alpha=0.3)
            a_.axvline(_dt.date.fromisoformat(IS_END), color="#d29922", ls="--", lw=1)
        fig.tight_layout()
        fig.savefig(RP.DOCS / "img" / "sw_fcst_rev_compare.png", dpi=110)
        plt.close(fig)
        cmp_md = "\n\n![策略、0050 含息、核心＋衛星](img/sw_fcst_rev_compare.png)"
    vt = "\n".join(f"| {r['g']} | {r['name']} | {f1(r['sharpe'])} | {f1(r['ann'], 1)}% | {f1(r['mdd'], 1)}% | {f1(r['avg'])}%／{f1(r['win'], 0)}% | "
                   f"{r['n']} | {f1(r['hold'], 0)} | {f1((r['expo'] or 0) * 100, 0)}% | {f1(r['is'])} | {f1(r['oos'])}（年化 {f1(r['oosAnn'], 1)}%） |" for r in rows)
    acc_md = ("\n\n## 1. 預估準不準（FactSet 中位數 vs 實際全年 EPS，2023～2025 年度）\n\n"
              "| 離年度結束 | 筆數 | 偏差中位（+＝高估） | 絕對誤差中位 | 高估比例 | 天真預估（近四季 EPS）絕對誤差 | FactSet 比天真準的比例 |\n|---|---|---|---|---|---|---|\n"
              + "\n".join(f"| {t['name']} | {t['n']} | {t['bias'] * 100:+.1f}% | {t['mae'] * 100:.1f}% | {t['over'] * 100:.0f}% | "
                          f"{_p(t['naive_mae'], 1)} | {_p(t['fs_better'], 0)} |"
                          for t in acc["groups"])
              + "\n\n年底前 6～12 個月的偏差（依年度）：" + "、".join(f"{k} {v['bias'] * 100:+.1f}%（{v['n']} 筆）" for k, v in acc["by_year"].items()))
    ev_md = ("\n\n## 2. 上修之後股價還漲不漲（事件研究）\n\n超額＝個股 − 市場等權（同期間）；括號是依訊號月份算的 t 值（|t| ≥ 2 才算有）。"
             "「事前 20 天」看消息出來前股價是不是已經先漲；「隔天開盤跳空」是來不及買到的部分。"
             + fmt_tab(t_all, "全部（預估年度＝當年）") + fmt_tab(t_ind, "產業中性（對同產業等權）")
             + fmt_tab(t_trd, "可交易版：隔天開盤買（扣掉跳空）") + fmt_tab(t_is, "樣本內 2023～2024") + fmt_tab(t_oos, "樣本外 2025 起")
             + fmt_tab(t_lo, f"事前 20 天超額最低 1/3（≤ {cuts[0] * 100:+.1f}%，還沒漲）") + fmt_tab(t_hi, f"事前 20 天超額最高 1/3（> {cuts[1] * 100:+.1f}%，已經漲）")
             + fmt_tab(t_n, "分析師 ≥ 15 位") + (fmt_tab(t_tp, "對照：目標價調整快訊（依目標價調整幅度分組）") if t_tp else "") + img)
    json.dump({"acc": acc, "tables": {"all": t_all, "ind": t_ind, "trd": t_trd, "is": t_is, "oos": t_oos, "pre_lo": t_lo, "pre_hi": t_hi,
                                      "n15": t_n, "tp": t_tp}, "variants": rows, "curves_stats": st, "yearly": yr},
              open(OUTD / "summary.json", "w", encoding="utf-8"), ensure_ascii=False, default=float, indent=1)
    tr = sorted(base.trades, key=lambda x: x["ret"])
    cases = [f"最好：{x['code']} {NAME.get(x['code'], '')} {x['in']} 買、{x['out']} 賣，{x['ret'] * 100:+.1f}%" for x in tr[-5:][::-1]]
    cases += [f"最差：{x['code']} {NAME.get(x['code'], '')} {x['in']} 買、{x['out']} 賣，{x['ret'] * 100:+.1f}%" for x in tr[:5]]
    big = sorted([r for r in fy0 if r["rev"] is not None and r.get("car20") is not None], key=lambda r: -r["rev"])[:5]
    cases += [f"上修最多：{r['code']} {r['name']} {r['date']} 預估 {r['fy']} EPS 由 {r['prev']} 上修至 {r['med']}（{r['rev'] * 100:+.0f}%），"
              f"之後 20 天超額 {r['car20'] * 100:+.1f}%" for r in big]
    ob = st["上修 ≥3% 抱 20 天"]["all"]
    o50 = (st.get("0050（還原含息）") or {}).get("all") or {}
    up = next((x for x in t_all if x["name"] == "上修 ≥5%"), None)
    concl = (f"預估 EPS 上修 ≥3% 隔天開盤買、抱 20 天：全期年化 {ob['ann']:+.1f}%、夏普 {ob['sharpe'] or 0:.2f}、DD {ob['mdd']:.1f}%；"
             f"0050 含息 {o50.get('ann', float('nan')):+.1f}%、{o50.get('sharpe') or 0:.2f}、{o50.get('mdd', float('nan')):.1f}%。"
             + (f"事件研究：上修 ≥5% 的 {up['n']} 筆，之後 20 天超額 {up['m20'] * 100:+.2f}%（t {up['t20'] or 0:.1f}）、事前 20 天已有 {up['pre20'] * 100:+.1f}%。" if up else ""))
    SPEC = Spec(
        id="sw_fcst_rev", name="預估 EPS 上修動能（FactSet 共識上修 ≥3% → 買進抱 20 天）", kind="swing",
        idea="鉅亨網每天刊登 FactSet 分析師共識 EPS 的變化；共識 EPS 中位數上修 3% 以上的股票，隔天開盤買、抱 20 個交易日。"
             "想法是分析師上修是逐步的（先改一個、其他人陸續跟），股價也會慢慢反映。",
        economics="誰虧錢給你：對新資訊反應慢、或忽略分析師修正的投資人（定錨在舊預估）；為什麼沒被套利掉：修正是一點一點來，"
                  "單一次上修資訊量小，大資金要等多個分析師確認；什麼情況會失效：上修本身是追著股價或月營收跑（已反映）、"
                  "整體多頭讓上修集中在同一族群（只是產業 beta）、FactSet 共識的覆蓋面只有大型股（套利者多）。",
        hypothesis="預估 EPS 上修之後股價還有超額報酬（分析師修正漂移），而且不只是事前漲勢或產業 beta",
        universe="鉅亨網 FactSet 有涵蓋的台股（約 180 檔，偏大型股）；預估年度＝文章當年；前次中位數絕對值 ≥ 0.3 元",
        entry="文章 09:00 前發 → 當天開盤買；09:00 以後發 → 隔天開盤買；開盤漲停買不到；同一天多檔先買上修幅度大的",
        exit="持有第 20 個交易日收盤賣（跌停賣不掉順延）",
        stop="基準不設停損（持有期固定）；另測進場價 −10%",
        sizing="10 格等權，複利；格子滿了就不買",
        execution="新聞發布時間決定最早能買的開盤（決策延遲：09:00 後的新聞要等隔天）；成本 bt.costs stock_swing",
        data=["data/research/factset/news.json（鉅亨網 FactSet 最新調查，2023-01-04 起；研究用、不上網站）",
              "data/research/winner/income＋data/fund/income（季報累計 EPS）",
              "data/research/yahoo_adj（還原日線）"],
        start=START, is_end=IS_END, params=dict(BASE), grid={"X": [0.01, 0.03, 0.05], "H": [10, 20, 40]},
        cost="stock_swing", capital_note="最多 10 檔、每檔約總資金 10%；100 萬本金每檔約 10 萬", script="scripts/research_fcst.py",
        oos_clean=True,
        notes=["資料只有 4 年（2023 起，鉅亨網更早沒有這類文章）；樣本外只有 2 年",
               "2023～2026 是 AI 多頭，上修集中在電子；看產業中性表"])
    texts = {"conclusion": concl,
             "opt": [(r["name"] + "（已測）", f"夏普 {f1(r['sharpe'])}、年化 {f1(r['ann'], 1)}%、DD {f1(r['mdd'], 1)}%、筆數 {r['n']}、樣本內 {f1(r['is'])}／樣本外 {f1(r['oos'])}")
                     for r in rows[1:]]
                    + [("連續上修（30 天內第 2 次上修才買）", "未測"),
                       ("隔年度（FY+1）預估的變化", "未測：只有當年度有前值，FY+1 要自己用前後兩則文章相減"),
                       ("結合月營收公布時間（排除營收公布後 3 天內的上修）", "未測")],
             "app": "研究，沒上線、沒推播。資料只研究用，不放網站。",
             "cases": cases,
             "extra_md": acc_md + ev_md
                         + "\n\n## 3. 交易版本：每條規則換掉的結果\n\n| 群組 | 變體 | 夏普 | 年化 | DD | 每筆／勝率 | 筆數 | 平均持有 | 資金使用 | 樣本內夏普 | 樣本外夏普 |\n|---|---|---|---|---|---|---|---|---|---|---|\n" + vt
                         + "\n\n## 和 0050 比較\n\n| 組合 | 全期累積 | 年化 | 夏普 | DD | 樣本內 年化／夏普 | 樣本外 年化／夏普 |\n|---|---|---|---|---|---|---|\n" + btbl
                         + "\n\n逐年報酬：\n\n" + ytbl + cmp_md
                         + "\n\n逐筆進出：`data/research/reports/sw_fcst_rev_trades.csv`；事件統計：`data/research/fcst/summary.json`"}
    N_.main_for(SPEC, run, texts, N_.data_check_px,
                "只有現在還掛牌的股票（FactSet 涵蓋的大型股很少下市，影響小）；FactSet 只涵蓋約 180 檔大型股；"
                "鉅亨網文章只在預估有變動時才出（沒變動的日子沒有資料）", walk=True)


if __name__ == "__main__":
    main()
