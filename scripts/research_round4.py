#!/usr/bin/env python3
"""
第四輪研究（2026-12-13）：要用 yahoo_adj 日線，沙盒沒有 → 在 GitHub Actions 跑
  drift   85g、族群點火連續 2 週偏離：現在這段近 60 天在歷史上有多罕見、偏離的時候暫停推播有沒有用、近 60 天輸在哪裡
  params  週復盤的參數建議：luLock gapMax 5→7、gWeak corr 0.5→0.4、txNight orb 30→20（同一套八步驗證＋近 250／60 天）
  margin  「前一天融資買進佔成交 ≥ 15% 不做」用 2013 起的全期融資重測（dtFade、dt_bigfade、luLock）
結果寫 data/research/round4/<part>.json；報告由人整理進 docs/research/round4_2026-12-13.md
用法：python scripts/research_round4.py drift|params|margin
"""
from __future__ import annotations

import copy
import gzip
import json
import math
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import os  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUTDIR = DATA / "research" / "round4"


def _stat(xs: list[float]) -> dict:
    """xs：每筆報酬（%）"""
    if not xs:
        return {"n": 0, "avg": None, "win": None}
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100,
            "med": st.median(xs), "sd": st.pstdev(xs) if len(xs) > 1 else None}


def _tday(trades: list[dict], key: str = "in") -> dict:
    """同一天的平均再做 t（避免同一天很多筆灌水）"""
    by = defaultdict(list)
    for t in trades:
        by[t[key]].append(t["ret"] * 100)
    m = [st.mean(v) for v in by.values()]
    if len(m) < 3:
        return {"days": len(m), "t": None}
    sd = st.pstdev(m)
    return {"days": len(m), "t": st.mean(m) / (sd / math.sqrt(len(m))) if sd else None}


def _save(part: str, obj: dict):
    OUTDIR.mkdir(parents=True, exist_ok=True)
    p = OUTDIR / f"{part}.json"
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", p)


# ------------------------------------------------------------------ drift
def _replay_rule(trades: list[dict], days: list[str], step: int = 5, warm: int = 250) -> dict:
    """每 step 個交易日（約每週）用「當時」知道的資料算一次週復盤的偏離判定（近 60 天每筆 < 到當時為止的全期 − 2 個標準誤）；
    連續 2 次偏離＝照規則暫停。回傳：每次判定、暫停期間進場的交易 vs 沒暫停的、偏離後 60／120 天的表現"""
    trades = sorted(trades, key=lambda t: t["out"])
    ix = {d: i for i, d in enumerate(days)}
    checks = []
    for k in range(warm, len(days), step):
        dk = days[k]
        d60 = days[max(0, k - 59)]
        past = [t["ret"] * 100 for t in trades if t["out"] <= dk]
        rec = [t["ret"] * 100 for t in trades if d60 <= t["out"] <= dk]
        if len(rec) < 10 or len(past) <= 30:
            checks.append({"d": dk, "flag": False, "n60": len(rec)})
            continue
        se = st.pstdev(past) / math.sqrt(len(rec))
        checks.append({"d": dk, "flag": st.mean(rec) < st.mean(past) - 2 * se, "avg60": st.mean(rec), "full": st.mean(past), "n60": len(rec)})
    # 暫停狀態：連續 2 次偏離 → 暫停，直到某次不偏離
    state, prev, paused_from = {}, False, []
    for i, c in enumerate(checks):
        p = c["flag"] and prev
        if p and not (i and state.get(checks[i - 1]["d"])):
            paused_from.append(c["d"])
        state[c["d"]] = p
        prev = c["flag"]
    # 每筆交易進場時是不是在暫停中（用進場前最近一次判定）
    cds = [c["d"] for c in checks]
    import bisect
    on, off = [], []
    for t in trades:
        j = bisect.bisect_right(cds, t["in"]) - 1
        (on if j >= 0 and state.get(cds[j]) else off).append(t["ret"] * 100)
    # 每次「開始暫停」之後 60／120 個交易日進場的交易
    fwd = []
    for d in paused_from:
        k = ix[d]
        for h in (60, 120):
            e = days[min(len(days) - 1, k + h)]
            xs = [t["ret"] * 100 for t in trades if d < t["in"] <= e]
            fwd.append({"from": d, "h": h, **_stat(xs)})
    base = {}
    for h in (60, 120):
        xs = []
        for c in checks:
            k = ix[c["d"]]
            e = days[min(len(days) - 1, k + h)]
            xs.extend(t["ret"] * 100 for t in trades if c["d"] < t["in"] <= e)
        base[h] = _stat(xs)
    return {"checks": len(checks), "flags": sum(c["flag"] for c in checks), "pauses": paused_from,
            "pausedTrades": _stat(on), "activeTrades": _stat(off), "afterPause": fwd, "uncond": base,
            "flaggedNow": checks[-2:] if checks else []}


def _windows(trades: list[dict], days: list[str], w: int = 60) -> dict:
    """每個交易日往回 w 天（依出場日）的每筆平均；現在這段的百分位、每年最差的一段"""
    trades = sorted(trades, key=lambda t: t["out"])
    outs = [t["out"] for t in trades]
    rets = [t["ret"] * 100 for t in trades]
    import bisect
    vals = []
    for k in range(w, len(days)):
        a, b = bisect.bisect_left(outs, days[k - w + 1]), bisect.bisect_right(outs, days[k])
        if b - a >= 10:
            vals.append((days[k], st.mean(rets[a:b]), b - a))
    if not vals:
        return {}
    cur = vals[-1][1]
    worst = {}
    for d, v, n in vals:
        y = d[:4]
        if y not in worst or v < worst[y][1]:
            worst[y] = (d, v, n)
    return {"now": vals[-1], "pctile": sum(v <= cur for _, v, _ in vals) / len(vals) * 100, "nWin": len(vals),
            "worstByYear": worst, "share_le_now": sum(v <= cur for _, v, _ in vals)}


def drift():
    import research_live_sop as L
    import research_scorecard as SC
    from bt.validate import metrics
    tw = SC._twii()
    twd = sorted(tw)
    twprev = {twd[i]: (tw[twd[i - 1]] / tw[twd[i - 2]] - 1) * 100 for i in range(2, len(twd))}   # 進場日的「前一天」加權漲跌
    out = {}
    for name in ("g85", "theme"):
        spec, run, _ = L.JOBS[name]
        r = run(spec.params)
        days = sorted(r.pnl)
        tr = r.trades
        d60 = days[-60]
        rec = [t for t in tr if t["out"] >= d60]
        o = {"full": metrics(r), "r250": metrics(r, days[-min(250, len(days))]), "r60": metrics(r, d60),
             "tradesFull": _stat([t["ret"] * 100 for t in tr]), "trades60": _stat([t["ret"] * 100 for t in rec]),
             "windows": _windows(tr, days), "rule": _replay_rule(tr, days)}
        if name == "g85":
            # 近 60 天輸在哪：停損比例、前一天加權、跳空（開盤 vs 昨收）、星期
            def grp(ts, f):
                g = defaultdict(list)
                for t in ts:
                    g[f(t)].append(t["ret"] * 100)
                return {k: _stat(v) for k, v in sorted(g.items())}

            def twb(t):
                x = twprev.get(t["in"])
                return "不知道" if x is None else "≤−1%" if x <= -1 else "≥+1%" if x >= 1 else "−1～+1%"
            o["byPrevTW"] = {"full": grp(tr, twb), "r60": grp(rec, twb)}
            o["stopRate"] = {"full": sum(bool(t.get("stopped")) for t in tr) / len(tr) * 100,
                             "r60": sum(bool(t.get("stopped")) for t in rec) / max(1, len(rec)) * 100}
            o["byMonth60"] = grp(rec, lambda t: t["in"][:7])
            o["worst60"] = sorted(({"d": t["in"], "code": t.get("code"), "ret": t["ret"] * 100, "stopped": t.get("stopped")} for t in rec),
                                  key=lambda x: x["ret"])[:10]
            # 加權在近 60 天的走勢（空單吃不吃大盤）
            o["twii60"] = (tw[twd[-1]] / tw[[d for d in twd if d <= d60][-1]] - 1) * 100
        else:
            # 族群點火：近 60 天出場的是哪一批進場（同一個月進場的高度相關）、同期間加權、超額報酬
            coh = defaultdict(list)
            for t in rec:
                coh[t["in"][:7]].append(t)
            o["cohorts60"] = {m: {**_stat([t["ret"] * 100 for t in v]),
                                  "twii": st.mean((tw.get(t["out"], math.nan) / tw[t["in"]] - 1) * 100 for t in v if t["in"] in tw),
                                  "groups": [t["code"] for t in v][:20]} for m, v in sorted(coh.items())}
            # 歷史上每個進場月份一批的平均（看現在這批是不是史上最差、獨立樣本有幾批）
            allc = defaultdict(list)
            for t in tr:
                allc[t["in"][:7]].append(t["ret"] * 100)
            cs = sorted((st.mean(v), m, len(v)) for m, v in allc.items())
            o["cohortAll"] = {"n": len(cs), "worst": cs[:8], "best": cs[-5:], "avgOfCohorts": st.mean(c[0] for c in cs),
                              "negShare": sum(c[0] < 0 for c in cs) / len(cs) * 100}
            # 族群相對加權的超額（同樣的進出日買加權）
            ex = [t["ret"] * 100 - ((tw[t["out"]] / tw[t["in"]] - 1) * 100) for t in tr if t["in"] in tw and t["out"] in tw]
            ex60 = [t["ret"] * 100 - ((tw[t["out"]] / tw[t["in"]] - 1) * 100) for t in rec if t["in"] in tw and t["out"] in tw]
            o["excess"] = {"full": _stat(ex), "r60": _stat(ex60)}
            o["worst60"] = sorted(({"in": t["in"], "out": t["out"], "code": t.get("code"), "ret": t["ret"] * 100} for t in rec),
                                  key=lambda x: x["ret"])[:10]
            # 持有期縮短（週復盤的建議 hold=90）
            o["hold"] = {}
            for h in (60, 90, 120):
                rr = run({"hold": h})
                ds = sorted(rr.pnl)
                o["hold"][h] = {"full": metrics(rr), "r250": metrics(rr, ds[-min(250, len(ds))]), "trades": _stat([t["ret"] * 100 for t in rr.trades])}
        out[name] = o
        print(name, "done", flush=True)
    _save("drift", out)


# ------------------------------------------------------------------ params
def params():
    import research_live_sop as L
    from bt import run_pipeline
    from bt.validate import metrics
    out = {}
    for name, key, vals in (("luLock", "gapMax", (5.0, 7.0)), ("gWeak", "corr", (0.5, 0.4)), ("txNight", "orb", (30, 20, 45))):
        spec, run, _ = L.JOBS[name]
        out[name] = {}
        for v in vals:
            s = copy.deepcopy(spec)
            s.params = {**spec.params, key: v}
            o = run_pipeline(s, run, n_random=5, walk_forward=False, log=lambda *a: None)
            r = run(s.params)
            ds = sorted(r.pnl)
            g = o["gate"]
            out[name][str(v)] = {"verdict": g["verdict"], "checks": [(c["name"], c["ok"], c["detail"]) for c in g["checks"]],
                                 "full": metrics(r), "r250": metrics(r, ds[-min(250, len(ds))]), "r60": metrics(r, ds[-min(60, len(ds))]),
                                 "is": o["steps"].get("is"), "oos": o["steps"].get("oos"), "parts": o["steps"].get("parts"),
                                 "cost2": o["steps"].get("cost2"), "random": o["steps"].get("random"),
                                 "trades": _stat([t["ret"] * 100 for t in r.trades]),
                                 "stopRate": (sum(bool(t.get("stopped")) for t in r.trades) / len(r.trades) * 100) if r.trades else None}
            print(name, v, g["verdict"], flush=True)
    # luLock：新增的「開高 5～7%」那一段單獨的逐筆
    spec, run, _ = L.JOBS["luLock"]
    a = {(t["in"], t["code"]) for t in run({**spec.params, "gapMax": 5.0}).trades}
    b = [t for t in run({**spec.params, "gapMax": 7.0}).trades if (t["in"], t["code"]) not in a]
    out["luLock"]["gap5to7"] = {**_stat([t["ret"] * 100 for t in b]), **_tday(b),
                                "stopRate": sum(bool(t.get("stopped")) for t in b) / max(1, len(b)) * 100,
                                "byYear": {y: _stat([t["ret"] * 100 for t in b if t["in"][:4] == y]) for y in sorted({t["in"][:4] for t in b})},
                                "cases": sorted(({"d": t["in"], "code": t["code"], "ret": t["ret"] * 100, "stopped": t.get("stopped")} for t in b),
                                                key=lambda x: x["d"])[-15:]}
    # gWeak：corr 0.4～0.5 新增的那一段
    spec, run, _ = L.JOBS["gWeak"]
    a = {(t["in"], t["code"]) for t in run({**spec.params, "corr": 0.5}).trades}
    b = [t for t in run({**spec.params, "corr": 0.4}).trades if (t["in"], t["code"]) not in a]
    out["gWeak"]["corr4to5"] = {**_stat([t["ret"] * 100 for t in b]), **_tday(b),
                                "byYear": {y: _stat([t["ret"] * 100 for t in b if t["in"][:4] == y]) for y in sorted({t["in"][:4] for t in b})},
                                "cases": sorted(({"d": t["in"], "code": t["code"], "ret": t["ret"] * 100} for t in b), key=lambda x: x["d"])[-15:]}
    _save("params", out)


# ------------------------------------------------------------------ margin
def margin_lookup() -> dict:
    """{代號: {日期: (融資餘額, 融資買進)}}（張；2013-01 起，兩個檔案接起來）"""
    data = DATA / "research"
    out: dict = defaultdict(dict)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        z = json.load(gzip.open(data / f))
        for c, v in z["codes"].items():
            for d, x in zip(z["days"], v):
                if x and x[1] is not None:
                    out[c][d] = (x[0], x[1])
    return out


def margin():
    import research_live_sop as L
    import research_scorecard as SC
    mg = margin_lookup()
    px = SC.px()
    vol = {}   # (代號, 日期) → 成交股數

    def prev_vol(code: str, d_in: str):
        """訊號日（進場日的前一個交易日）的融資買進 ÷ 成交量（張）"""
        rows = px.get(code)
        if not rows:
            return None, None
        if code not in vol:
            vol[code] = {r[0]: i for i, r in enumerate(rows)}
        i = vol[code].get(d_in)
        if not i:
            return None, None
        d0, v = rows[i - 1][0], rows[i - 1][5]
        m = mg.get(code, {}).get(d0)
        if not m or not v:
            return d0, None
        return d0, m[1] * 1000 / v

    def bucket(x):
        if x is None:
            return "沒資料"
        return "<5%" if x < 0.05 else "5～15%" if x < 0.15 else "≥15%"

    sets = {}
    for name in ("dtFade", "luLock"):
        spec, run, _ = L.JOBS[name]
        sets[name] = (run(spec.params).trades, spec.is_end)
    import research_dt_bigfade as BF
    sets["bigfade"] = (BF.run(BF.SPEC.params).trades, BF.SPEC.is_end)
    out = {}
    for name, (tr, is_end) in sets.items():
        rows = []
        for t in tr:
            d0, x = prev_vol(t["code"], t["in"])
            rows.append({**t, "mb": x, "b": bucket(x)})
        per = {"2013～2021-11（新補的）": lambda t: t["in"] < "2021-12-01", "2021-12 起（第二輪測過的）": lambda t: t["in"] >= "2021-12-01",
               "全期": lambda t: True, f"樣本內（≤ {is_end}）": lambda t: t["in"] <= is_end, "樣本外": lambda t: t["in"] > is_end}
        res = {}
        for pn, f in per.items():
            sub = [t for t in rows if f(t)]
            res[pn] = {b: {**_stat([t["ret"] * 100 for t in sub if t["b"] == b]), **_tday([t for t in sub if t["b"] == b])}
                       for b in ("<5%", "5～15%", "≥15%", "沒資料")}
            keep = [t["ret"] * 100 for t in sub if t["b"] != "≥15%"]
            res[pn]["排除 ≥15% 後"] = _stat(keep)
            res[pn]["全部"] = _stat([t["ret"] * 100 for t in sub])
        res["byYear≥15%"] = {y: _stat([t["ret"] * 100 for t in rows if t["b"] == "≥15%" and t["in"][:4] == y]) for y in sorted({t["in"][:4] for t in rows})}
        res["byYearAll"] = {y: _stat([t["ret"] * 100 for t in rows if t["in"][:4] == y]) for y in sorted({t["in"][:4] for t in rows})}
        res["cases≥15%"] = sorted(({"d": t["in"], "code": t["code"], "mb": round(t["mb"] * 100, 1), "ret": t["ret"] * 100} for t in rows if t["b"] == "≥15%"),
                                  key=lambda x: x["d"])[-12:]
        res["coverage"] = {"trades": len(rows), "withMargin": sum(t["mb"] is not None for t in rows), "from": min((t["in"] for t in rows), default=None)}
        out[name] = res
        print(name, "done", flush=True)
    _save("margin", out)


# ------------------------------------------------------------------ 融資斷頭（給 research_sw_margincut5.py 的優化點）
def margincut_texts(spec, run) -> dict:
    import numpy as np
    import research_newstrat_lib as N
    res = run(spec.params)
    tr = res.trades
    G = N.G
    di = G["di"]
    tw = G["TW"]
    opts = []

    def s(xs):
        x = _stat(xs)
        return "沒有交易" if not x["n"] else f"{x['n']} 筆、每筆 {x['avg']:+.2f}%、勝率 {x['win']:.0f}%"
    # 1 大盤狀態（進場日加權在季線上／下）
    ma60 = N.feats()["tw_ma60"]
    up = [t["ret"] * 100 for t in tr if t["in"] in di and tw[di[t["in"]]] >= ma60[di[t["in"]]]]
    dn = [t["ret"] * 100 for t in tr if t["in"] in di and tw[di[t["in"]]] < ma60[di[t["in"]]]]
    opts.append(("大盤季線上／下（已測）", f"季線上 {s(up)}；季線下 {s(dn)}"))
    # 2 同一天斷頭檔數（集中斷頭＝市場恐慌 vs 個股消息）
    byd = defaultdict(list)
    for t in tr:
        byd[t["in"]].append(t)
    one = [t["ret"] * 100 for v in byd.values() if len(v) == 1 for t in v]
    many = [t["ret"] * 100 for v in byd.values() if len(v) >= 3 for t in v]
    opts.append(("同一天只有 1 檔 vs ≥ 3 檔斷頭（已測）", f"1 檔（多半是個股消息）{s(one)}；≥ 3 檔（市場性斷頭）{s(many)}"))
    # 3 逐年
    ys = sorted({t["in"][:4] for t in tr})
    opts.append(("逐年（已測）", "；".join(f"{y} {s([t['ret'] * 100 for t in tr if t['in'][:4] == y])}" for y in ys)))
    # 4 最差 5 筆
    w = sorted(tr, key=lambda t: t["ret"])[:5]
    opts.append(("最差 5 筆（看要不要停損）", "、".join(f"{t['in']} {t['code']} {t['ret'] * 100:+.1f}%" for t in w)))
    opts += [("停損（進場 −10%）", "未測：測的是被迫賣後的反彈，停損會在低點出場"),
             ("排除全額交割、處置股", "未測：沒有歷史處置／全額交割名單"),
             ("融資維持率", "未測：沒有個股維持率歷史"),
             ("搭配連跌開低（隔天開低再買）", "未測"),
             ("券資比、融券回補", "未測"),
             ("同產業一天最多 2 檔", "未測")]
    best = sorted(tr, key=lambda t: -t["ret"])[:3]

    def fmt(ts):
        return "、".join("%s %s %+.1f%%" % (t["in"], t["code"], t["ret"] * 100) for t in ts)
    cases = ["最好：" + fmt(best), "最差：" + fmt(w[:3]), "最近 5 筆：" + fmt(sorted(tr, key=lambda t: t["in"])[-5:])]
    _ = np
    return {"opt": opts, "cases": cases}


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    {"drift": drift, "params": params, "margin": margin}[part]()
