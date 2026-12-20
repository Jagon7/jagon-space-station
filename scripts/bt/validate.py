"""
制式驗證流程（run_pipeline）：每一步都會跑，做不到的標「未測」並寫原因
  1 全期    strat_metrics 同一套口徑
  2 樣本內／樣本外  spec.is_end 切開，各算一次
  3 子期間  2012-18／2019-22／2023+（或依資料起點）＋逐年
  4 成本加倍  cost_mult=2
  5 參數鄰近  spec.grid 每個參數單獨換值，其他固定
  6 隨機對照  seed=0..N-1（選股／進場隨機），看策略是不是只是吃大盤
  7 滾動前進（選用）  每段用前 train_years 年挑最好的參數、套到下一年
  8 上線門檻  gate()：全部過＝可用；過大部分＝小量試行；否則＝不建議
"""
from __future__ import annotations

import statistics as st
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import strat_metrics as M  # noqa: E402

from .spec import Result, Spec  # noqa: E402

PARTS = (("2012-18", "2012-01-01", "2018-12-31"), ("2019-22", "2019-01-01", "2022-12-31"), ("2023+", "2023-01-01", "2100-12-31"))

# 上線門檻（改這裡＝改所有研究的標準）
GATE = {
    "sharpe_full": 0.8,        # 全期夏普
    "sharpe_oos": 0.5,         # 樣本外夏普
    "oos_ratio": 0.5,          # 樣本外夏普 ÷ 樣本內夏普
    "cost2_positive": True,    # 成本加倍後年化（或每年報酬）仍 > 0
    "parts_negative_max": 0,   # 子期間報酬 < 0 的段數上限
    "param_drop": 0.30,        # 參數換鄰近值，夏普最多掉 30%
    "random_edge": 1.0,        # 策略年化 − 隨機對照平均 ≥ 隨機對照標準差 × 1（而且 > 0）
    "min_trades": 100,         # 交易筆數下限（資產配置類改 20）
}


def metrics(res: Result, start: str | None = None, end: str | None = None) -> dict | None:
    """同一套口徑（strat_metrics）；start/end 切子期間（日期含頭尾）"""
    def keep(d):
        return (start is None or d >= start) and (end is None or d <= end)
    tr = [t for t in res.trades if keep(t.get("in") or t.get("out") or "")]
    if res.eq:
        ds = [d for d in sorted(res.eq) if keep(d)]
        if len(ds) < 20:
            return None
        return M.report({d: res.eq[d] for d in ds}, tr, {d: res.expo[d] for d in ds if d in res.expo} if res.expo else None)
    ds = [d for d in sorted(res.pnl or {}) if keep(d)]
    if len(ds) < 20:
        return None
    return M.from_daily_pnl({d: res.pnl[d] for d in ds}, res.capital, tr)


def parts_for(spec: Spec, full: dict | None) -> tuple:
    """子期間：spec.parts 有給就用；資料從 2015 前開始用 2012-18／2019-22／2023+；較短的資料切成三等份"""
    if spec.parts:
        return tuple(spec.parts)
    if not full or full["from"] < "2015-01-01":
        return PARTS
    from datetime import date
    a, b = date.fromisoformat(full["from"]), date.fromisoformat(full["to"])
    k = (b - a) / 3
    cut = [a, a + k, a + 2 * k, b]
    one = date(2000, 1, 2) - date(2000, 1, 1)
    return tuple((f"{cut[i]:%Y-%m}～{cut[i + 1]:%Y-%m}", cut[i].isoformat(), (cut[i + 1] if i == 2 else cut[i + 1] - one).isoformat())
                 for i in range(3))


def annual(m: dict | None) -> float | None:
    """年化（複利曲線用 cagr，固定本金用每年報酬佔本金）"""
    if not m:
        return None
    return m.get("cagr") if "cagr" in m else m.get("perYearPct")


def _short(m: dict | None) -> dict | None:
    if not m:
        return None
    t = m.get("trades") or {}
    return {"ann": annual(m), "sharpe": m.get("sharpe"), "mdd": m.get("mdd"), "mddDays": m.get("mddDays"), "n": t.get("n"),
            "avg": t.get("avg"), "win": t.get("win"), "from": m.get("from"), "to": m.get("to")}


def _try(fn, *a, **k):
    try:
        return fn(*a, **k), None
    except NotImplementedError as e:
        return None, f"未測（{e or '策略沒有支援'}）"


LAST_CURVE: dict = {}   # spec.id → 基準參數的每日報酬、逐筆、目前持股（給 report.save 畫圖、出持股明細）


def run_pipeline(spec: Spec, run, n_random: int = 5, walk_forward: bool = False, train_years: int = 5, log=print) -> dict:
    t0 = time.time()
    out: dict = {"spec": spec.__dict__, "steps": {}, "untested": {}}
    S = out["steps"]
    log(f"[1/8] 全期 {spec.id} {spec.params}")
    base = run(spec.params)
    full = metrics(base)
    # 視覺化用（2026-12-20 使用者規定：回報附權益曲線、回撤、持股明細）；report.save 用完不存進 json
    # 不放進 out（有些研究程式會把 out 整包存成 json）
    LAST_CURVE[spec.id] = {"rets": base.rets(), "trades": base.trades, "open": (base.extra or {}).get("open"),
                           "extra_curves": (base.extra or {}).get("curves")}
    S["full"] = full
    S["base_extra"] = base.extra
    log(f"[2/8] 樣本內（≤ {spec.is_end}）／樣本外")
    S["is"] = _short(metrics(base, spec.start, spec.is_end))
    S["oos"] = _short(metrics(base, _next_day(spec.is_end)))
    log("[3/8] 子期間")
    S["parts"] = {nm: _short(metrics(base, a, b)) for nm, a, b in parts_for(spec, full)}
    log("[4/8] 成本加倍")
    r2, why = _try(run, spec.params, cost_mult=2.0)
    S["cost2"] = _short(metrics(r2)) if r2 else None
    if why:
        out["untested"]["cost2"] = why
    log("[5/8] 參數鄰近")
    S["grid"] = {}
    cache = {_key(spec.params): base}
    for k, vals in (spec.grid or {}).items():
        rows = []
        for v in vals:
            p = {**spec.params, k: v}
            r = cache.get(_key(p)) or run(p)
            cache[_key(p)] = r
            rows.append({"value": v, "chosen": v == spec.params.get(k), **(_short(metrics(r)) or {})})
        S["grid"][k] = rows
    if not spec.grid:
        out["untested"]["grid"] = "未測（spec.grid 沒有填）"
    log(f"[6/8] 隨機對照 × {n_random}")
    rnd = []
    for sd in range(n_random):
        r, why = _try(run, spec.params, seed=sd)
        if why:
            out["untested"]["random"] = why
            break
        rnd.append(_short(metrics(r)))
    S["random"] = rnd
    if walk_forward and spec.grid:
        log("[7/8] 滾動前進")
        S["walk"] = _walk(spec, run, cache, train_years)
    else:
        out["untested"]["walk"] = "未測（沒有開 walk_forward 或沒有 grid）"
    log("[8/8] 上線門檻")
    out["gate"] = gate(spec, S)
    out["elapsed"] = round(time.time() - t0, 1)
    return out


def _key(p: dict) -> str:
    return repr(sorted(p.items()))


def _next_day(d: str) -> str:
    from datetime import date, timedelta
    return (date.fromisoformat(d) + timedelta(days=1)).isoformat()


def _walk(spec: Spec, run, cache: dict, train_years: int) -> dict:
    """每年年初：用前 train_years 年（樣本內口徑）夏普最高的參數組合，套到當年；拼成一條樣本外曲線"""
    import itertools
    keys = list(spec.grid)
    combos = [dict(zip(keys, vs)) for vs in itertools.product(*(spec.grid[k] for k in keys))]
    if len(combos) > 40:
        combos = [{**spec.params, k: v} for k in keys for v in spec.grid[k]]
    res = {}
    for c in combos:
        p = {**spec.params, **c}
        res[_key(p)] = (p, cache.get(_key(p)) or run(p))
    y0 = int(spec.start[:4]) + train_years
    y1 = max(int(d[:4]) for d in next(iter(res.values()))[1].rets())
    rets, picks = {}, []
    for y in range(y0, y1 + 1):
        best = max(res.values(), key=lambda pr: (metrics(pr[1], f"{y - train_years}-01-01", f"{y - 1}-12-31") or {}).get("sharpe") or -9)
        picks.append([y, {k: best[0][k] for k in keys}])
        rets.update({d: r for d, r in best[1].rets().items() if d[:4] == str(y)})
    eq, v = {}, 1.0
    for d in sorted(rets):
        v *= 1 + rets[d]
        eq[d] = v
    return {"picks": picks, "oos": _short(M.report(eq)) if len(eq) > 20 else None}


def gate(spec: Spec, S: dict) -> dict:
    g = GATE
    min_tr = 20 if spec.kind == "asset" else g["min_trades"]
    full, oos, is_ = S["full"] or {}, S["oos"] or {}, S["is"] or {}
    checks = []

    def add(name, ok, detail):
        checks.append({"name": name, "ok": None if ok is None else bool(ok), "detail": detail})
    sf = full.get("sharpe")
    add("全期夏普", None if sf is None else sf >= g["sharpe_full"], f"{_f(sf)}（門檻 ≥ {g['sharpe_full']}）")
    so, si = oos.get("sharpe"), is_.get("sharpe")
    add("樣本外夏普", None if so is None else so >= g["sharpe_oos"], f"{_f(so)}（門檻 ≥ {g['sharpe_oos']}）")
    add("樣本外／樣本內", None if so is None or not si else so / si >= g["oos_ratio"],
        f"{_f(so / si if so is not None and si else None)}（門檻 ≥ {g['oos_ratio']}）")
    c2 = S.get("cost2")
    add("成本加倍仍賺錢", None if not c2 else (c2["ann"] or 0) > 0, f"年化 {_f(c2['ann'] if c2 else None, '%')}")
    neg = [k for k, v in (S.get("parts") or {}).items() if v and (v["ann"] or 0) < 0]
    add("子期間都賺錢", len(neg) <= g["parts_negative_max"], "虧損段：" + ("、".join(neg) or "無"))
    drops = []
    for k, rows in (S.get("grid") or {}).items():
        for r in rows:
            if not r.get("chosen") and r.get("sharpe") is not None and sf:
                drops.append((k, r["value"], 1 - r["sharpe"] / sf))
    worst = max(drops, key=lambda x: x[2]) if drops else None
    add("參數鄰近穩定", None if not drops else worst[2] <= g["param_drop"],
        "未測" if not worst else f"最差 {worst[0]}={worst[1]} 夏普掉 {worst[2]:.0%}（門檻 ≤ {g['param_drop']:.0%}）")
    rnd = [r["ann"] for r in S.get("random") or [] if r and r.get("ann") is not None]
    a = annual(full)
    if len(rnd) >= 2 and a is not None:
        mu, sd = st.mean(rnd), st.pstdev(rnd)
        add("贏隨機對照", a - mu > max(sd * g["random_edge"], 0), f"策略 {_f(a, '%')} vs 隨機平均 {_f(mu, '%')}（標準差 {_f(sd)}）")
    else:
        add("贏隨機對照", None, "未測")
    w = (S.get("walk") or {}).get("oos")
    add("滾動前進樣本外夏普", None if not w else (w.get("sharpe") or 0) >= g["sharpe_oos"],
        "未測" if not w else f"{_f(w.get('sharpe'))}（每年用前幾年最好的參數；門檻 ≥ {g['sharpe_oos']}）")
    n = (full.get("trades") or {}).get("n")
    add("交易筆數", None if n is None else n >= min_tr, f"{n} 筆（門檻 ≥ {min_tr}）")
    ok = [c for c in checks if c["ok"] is True]
    bad = [c for c in checks if c["ok"] is False]
    verdict = "可用" if not bad and len(ok) >= 7 else "小量試行" if len(bad) <= 2 and len(ok) >= 4 else "不建議"
    return {"verdict": verdict, "checks": checks, "pass": len(ok), "fail": len(bad), "untested": len(checks) - len(ok) - len(bad)}


def _f(x, unit="") -> str:
    return "不知道" if x is None else f"{x:+.2f}{unit}" if unit == "" else f"{x:+.1f}{unit}"
