#!/usr/bin/env python3
"""
第六輪研究（2026-12-13）：SOP 優化點裡「未測」、但現有資料就能測的項目（批次一）
  exdiv    除息黑K空：持有 2／3／4／6／8 天、殖利率門檻 4%／6%、停損 −8%、只做有個股期的、大盤濾網、最多同時 8 檔
  newhigh  創新高動能：收盤跌破 −15% 停損、最多同時 5 檔、排除生技醫療
  theme    族群點火：族群指數 −15% 停損、移動停利（離高點 −15%）、大盤季線濾網、最多同時 10 個族群、族群內只買最強 3 檔
  bottom   底部訊號：持有 10／20／40 天、每個訊號都做 vs 只做第一次、改買 0050
  momo     動能輪動：前一天加權跌 ≥ 1% 不買新股、同產業最多 2 檔、排除前一天融資買進佔成交 ≥ 15%
每個變體都和現行規則用同一套逐筆交易、同一套成本與 strat_metrics 口徑比較；結果寫 data/research/round6/<part>.json
這些多半是「看過全期才定的規則」再加條件，改善要在樣本內、樣本外兩段都成立才算數
用法：python scripts/research_round6.py exdiv|newhigh|theme|bottom|momo
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import Result  # noqa: E402
from bt.validate import metrics  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUTDIR = DATA / "research" / "round6"


def _stat(xs):
    if not xs:
        return {"n": 0, "avg": None, "win": None}
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs) * 100}


def _next(d):
    import datetime as dt
    return (dt.date.fromisoformat(d) + dt.timedelta(days=1)).isoformat()


def _summ(res: Result, is_end: str) -> dict:
    ds = sorted(res.eq or res.pnl or {})
    return {"full": metrics(res), "is": metrics(res, None, is_end), "oos": metrics(res, _next(is_end), None),
            "r250": metrics(res, ds[-min(250, len(ds))]) if ds else None,
            "trades": _stat([t["ret"] * 100 for t in res.trades]),
            "tIS": _stat([t["ret"] * 100 for t in res.trades if t["in"] <= is_end]),
            "tOOS": _stat([t["ret"] * 100 for t in res.trades if t["in"] > is_end])}


def _save(part, obj):
    OUTDIR.mkdir(parents=True, exist_ok=True)
    p = OUTDIR / f"{part}.json"
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", p)


def legs_result(legs: list[dict], days: list[str] | None = None) -> Result:
    """legs：[{code, in, path:[(日期, 累計報酬 %，已扣成本)]}] → 固定每筆 1 單位的每日損益（和 research_live_sop.sw_run 同口徑）"""
    import research_scorecard as SC
    pnl, conc, trades = defaultdict(float), defaultdict(int), []
    for g in legs:
        prev = 0.0
        for d, v in g["path"]:
            pnl[d] += v - prev
            conc[d] += 1
            prev = v
        trades.append({"in": g["in"], "out": g["path"][-1][0], "ret": prev / 100, "hold": len(g["path"]), "code": g["code"]})
    if not trades:
        return Result(pnl={}, capital=100.0, trades=[])
    trades.sort(key=lambda x: x["in"])
    alld = [x for x in (days or SC.all_days()) if x >= trades[0]["in"]]
    cs = sorted(conc[d] for d in alld if conc[d])
    cap = cs[int(len(cs) * 0.9)] if cs else 1
    return Result(pnl={d: pnl.get(d, 0.0) for d in alld}, capital=100.0 * cap, trades=trades)


def _cap(legs: list[dict], n: int) -> list[dict]:
    """最多同時 n 筆：照進場日排序，滿了就不進（同一天的照原本順序）"""
    out, open_ = [], []
    for g in sorted(legs, key=lambda x: x["in"]):
        open_ = [e for e in open_ if e >= g["in"]]
        if len(open_) >= n:
            continue
        out.append(g)
        open_.append(g["path"][-1][0])
    return out


# ================================================================== 除息黑K空
def exdiv():
    import research_scorecard as SC
    hist = json.loads((DATA / "strategy" / "exdiv_hq_hist.json").read_text(encoding="utf-8"))
    sf = set((json.loads((DATA / "strategy" / "stockfutures.json").read_text(encoding="utf-8")) or {}).get("codes", []))
    tw = SC._twii()
    twd = sorted(tw)
    twi = {d: i for i, d in enumerate(twd)}
    raw, ev = {}, []
    for k, (hq, _) in hist.items():
        c, d = k.split("_")
        if hq is None or hq < 2:
            continue
        if c not in raw:
            f = DATA / "research" / "yahoo_adj" / f"{c}.json"
            raw[c] = [r for r in json.loads(f.read_text(encoding="utf-8"))["d"] if all(r[1:5]) and r[6]] if f.exists() else []
        R = raw[c]
        idx = {r[0]: i for i, r in enumerate(R)}
        i = idx.get(d)
        if i is None or i < 21 or i + 8 > len(R):
            continue
        y = (1 - (R[i - 1][6] / R[i - 1][4]) / (R[i][6] / R[i][4])) * 100
        val = st.mean(r[4] * r[5] for r in R[i - 20:i])
        if not (4 <= y <= 30) or val < 5e7:
            continue
        j = twi.get(d)
        prevtw = (tw[twd[j - 1]] / tw[twd[j - 2]] - 1) * 100 if j and j >= 2 else None
        ma60 = st.mean(tw[x] for x in twd[j - 61:j - 1]) if j and j >= 61 else None
        ev.append({"code": c, "d": d, "y": y, "fut": c in sf, "bars": R[i:i + 8], "prevtw": prevtw,
                   "bull": (tw[twd[j - 1]] > ma60) if ma60 else None})

    def legs(h=4, ymin=4.0, stop=None, futonly=False, flt=None):
        out = []
        for e in ev:
            if e["y"] < ymin or (futonly and not e["fut"]) or (flt and not flt(e)):
                continue
            cost = 0.10 if e["fut"] else 0.60
            O = e["bars"][0][1]
            path = []
            for k in range(h):
                b = e["bars"][k]
                if stop is not None:
                    lvl = O * (1 + stop)
                    if k > 0 and b[1] >= lvl:            # 跳空穿過停損：用開盤價
                        path.append((b[0], -(b[1] / O - 1) * 100))
                        break
                    if b[2] >= lvl:
                        path.append((b[0], -stop * 100))
                        break
                path.append((b[0], -(b[4] / O - 1) * 100))
            path[-1] = (path[-1][0], path[-1][1] - cost)
            out.append({"code": e["code"], "in": e["d"], "path": path})
        return out
    IS = "2019-12-31"
    v = {"現行（4 天、殖利率 ≥ 4%）": legs()}
    for h in (2, 3, 6, 8):
        v[f"持有 {h} 天"] = legs(h=h)
    v["殖利率 ≥ 6%"] = legs(ymin=6.0)
    v["停損 −8%（進場價 +8%）"] = legs(stop=0.08)
    v["只做有個股期"] = legs(futonly=True)
    v["大盤濾網：前一天加權在季線上才做"] = legs(flt=lambda e: e["bull"] is True)
    v["大盤濾網：前一天加權在季線下才做"] = legs(flt=lambda e: e["bull"] is False)
    v["前一天加權跌 ≥ 1% 不做"] = legs(flt=lambda e: e["prevtw"] is None or e["prevtw"] > -1)
    v["最多同時 8 檔"] = _cap(legs(), 8)
    out = {"isEnd": IS, "events": len(ev), "variants": {k: _summ(legs_result(x), IS) for k, x in v.items()}}
    _save("exdiv", out)


# ================================================================== 創新高動能
def newhigh():
    import research_new_high as nh
    import research_round5 as R5
    IS = "2019-12-31"
    base = R5.nh_trades(250)
    sec = nh.sector_map()

    def legs(h=11, stop=None, biotech=True):
        out = []
        for g in base:
            if not biotech and "生技" in (sec.get(g["code"]) or ""):
                continue
            raw = g["raw"][:h]
            path = []
            for d, v in raw:
                path.append((d, v))
                if stop is not None and v <= -stop * 100:
                    break                                   # 收盤跌破就出（盤中停損要日內高低點，這裡用收盤近似）
            path[-1] = (path[-1][0], path[-1][1] - 0.47)
            out.append({"code": g["code"], "in": path[0][0], "path": path})
        return out
    v = {"現行（11 天）": legs(), "收盤跌破 −15% 出場": legs(stop=0.15), "收盤跌破 −10% 出場": legs(stop=0.10),
         "最多同時 5 檔": _cap(legs(), 5), "排除生技醫療": legs(biotech=False)}
    out = {"isEnd": IS, "variants": {k: _summ(legs_result(x), IS) for k, x in v.items()},
           "note": "「大盤 MA60 濾網」線上規則已經有（加權要在 60 日線上），不用再測；「成交值門檻」要改選股母體，這批沒做"}
    _save("newhigh", out)


# ================================================================== 族群點火
def theme():
    import numpy as np
    import research_round5 as R5
    import research_scorecard as SC
    import research_theme_start as ts
    import theme_groups as tg
    F = R5._theme_frames()
    days, idx, ign, T = F["days"], F["idx"], F["ign"], F["T"]
    IS = "2019-12-31"
    tw = SC._twii()
    twa = np.array([tw.get(d, np.nan) for d in days], dtype=float)
    ma60 = np.array([np.nanmean(twa[max(0, i - 59):i + 1]) for i in range(len(days))])

    def legs(stop=None, trail=None, flt=None, hold=120):
        out = []
        for g, xs in ign.items():
            for i in xs:
                if flt and not flt(g, i):
                    continue
                n = min(hold, len(days) - 1 - i)
                path, peak = [], 1.0
                for k in range(1, n + 1):
                    r = idx[g][i + k] / idx[g][i]
                    peak = max(peak, r)
                    path.append((days[i + k], (r - 1) * 100))
                    if (stop and r <= 1 - stop) or (trail and r <= peak * (1 - trail)):
                        break
                done = len(path) < n or n == hold
                if done:
                    path[-1] = (path[-1][0], path[-1][1] - 0.47)
                out.append({"code": g, "in": days[i], "path": [(days[i], 0.0)] + path})
        return out
    v = {"現行（120 天）": legs(), "族群指數跌 −15% 出場": legs(stop=0.15), "移動停利（離最高 −15%）": legs(trail=0.15),
         "移動停利（離最高 −10%）": legs(trail=0.10),
         "加權在季線上才進場": legs(flt=lambda g, i: twa[i] > ma60[i]), "最多同時 10 個族群": _cap(legs(), 10)}
    # 族群內只買最強 3 檔（點火日近 60 天漲幅最大的 3 檔，等權、抱 120 天）
    G = tg.groups()
    px_ = ts.load_px(sorted({c for cs in G.values() for c in cs}))
    top3 = []
    for g, xs in ign.items():
        mem = [c for c in G.get(g, []) if c in px_]
        for i in xs:
            d0 = days[i]
            n = min(120, len(days) - 1 - i)
            if i < 60:
                continue
            sc = []
            for c in mem:
                s = px_[c]
                if d0 in s and days[i - 60] in s:
                    sc.append((s[d0][0] / s[days[i - 60]][0] - 1, c))
            pick = [c for _, c in sorted(sc)[::-1][:3]]
            if not pick:
                continue
            path = []
            for k in range(1, n + 1):
                rs = [px_[c][days[i + k]][0] / px_[c][d0][0] for c in pick if days[i + k] in px_[c]]
                if rs:
                    path.append((days[i + k], (st.mean(rs) - 1) * 100))
            if not path:
                continue
            if n == 120:
                path[-1] = (path[-1][0], path[-1][1] - 0.47)
            top3.append({"code": g, "in": d0, "path": [(d0, 0.0)] + path})
    v["族群內只買最強 3 檔"] = top3
    _ = T
    out = {"isEnd": IS, "variants": {k: _summ(legs_result(x, days), IS) for k, x in v.items()},
           "note": "歷史成分股、社群熱度、族群 ETF：沒有資料，未測"}
    _save("theme", out)


# ================================================================== 底部訊號
def bottom():
    import research_scorecard as SC
    b = json.loads((DATA / "research" / "bottom.json").read_text(encoding="utf-8"))["combos"]
    dates = sorted({d for k in ("深跌＋美股大漲", "深跌＋VIX 回落＋止跌") for p in ("train", "test") for d in b[k][p].get("dates", [])})
    tw = SC._twii()
    twd = sorted(tw)
    ix = {d: i for i, d in enumerate(twd)}
    e50 = {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "0050.TW.json").read_text(encoding="utf-8"))["d"] if r[4]}
    IS = "2015-12-31"

    def legs(h=20, first=True, src="tw", cost=0.10):
        out, last = [], -999
        for d in dates:
            i = ix.get(d)
            if i is None or i + h >= len(twd) or (first and i - last < h):
                continue
            last = i
            px = tw if src == "tw" else e50
            if d not in px or any(twd[i + k] not in px for k in range(1, h + 1)):
                continue
            path = [(twd[i + k], (px[twd[i + k]] / px[d] - 1) * 100) for k in range(1, h + 1)]
            path[-1] = (path[-1][0], path[-1][1] - cost)
            out.append({"code": src, "in": d, "path": [(d, 0.0)] + path})
        return out
    v = {"現行（20 天、加權、只做第一次）": legs()}
    for h in (10, 40):
        v[f"持有 {h} 天"] = legs(h=h)
    v["每個訊號都做（重疊也做）"] = legs(first=False)
    v["改買 0050（2015 起，0050 之前有未還原的分割）"] = [x for x in legs(src="0050", cost=0.27) if x["in"] >= "2015-01-01"]
    v["同期間的加權（2015 起，對照 0050）"] = [x for x in legs() if x["in"] >= "2015-01-01"]
    out = {"isEnd": IS, "signals": len(dates), "variants": {k: _summ(legs_result(x, twd), IS) for k, x in v.items()},
           "note": "樣本只有約 40 次，任何差異都可能是雜訊；恐慌開盤日收盤買、改台指期、大盤融資維持率：這批沒做"}
    _save("bottom", out)


# ================================================================== 動能輪動
def momo():
    import gzip

    import numpy as np
    import research_momo_rotation as R
    import research_momo_sop as MS
    MS._prep()
    G = R.G
    base = dict(MS.SPEC.params)
    IS = MS.SPEC.is_end
    out = {"isEnd": IS, "variants": {}}

    def go(label):
        out["variants"][label] = _summ(MS.run(base), IS)
        print(label, flush=True)
    go("現行（試行版，不含波動控制）")
    # 同產業最多 2 檔
    MS.LIVE["seccap"] = 2
    go("同產業最多 2 檔")
    MS.LIVE.pop("seccap")
    # 前一天（決策當天）加權跌 ≥ 1% 不買新股
    tw = G["tw"]
    orig_bull = R.bull
    R.bull = lambda cfg, t: orig_bull(cfg, t) and not (t >= 1 and tw[t] / tw[t - 1] - 1 <= -0.01)
    go("當天加權跌 ≥ 1% 隔天不買新股")
    R.bull = orig_bull
    # 排除當天融資買進佔成交 ≥ 15%（成交股數 ≈ 成交金額 ÷ 收盤）
    di, ci = {d: i for i, d in enumerate(G["days"])}, {c: j for j, c in enumerate(G["codes"])}
    buy = np.full(G["C"].shape, np.nan, dtype=np.float32)
    for f in ("margin_stock_hist.json.gz", "margin_stock.json.gz"):
        z = json.load(gzip.open(DATA / "research" / f))
        rows = [di.get(d) for d in z["days"]]
        for c, vv in z["codes"].items():
            j = ci.get(c)
            if j is None:
                continue
            for t, x in zip(rows, vv):
                if t is not None and x and x[1] is not None:
                    buy[t, j] = x[1]
    with np.errstate(invalid="ignore", divide="ignore"):
        shares = G["V"] / G["raw"]
        mb = buy * 1000 / shares
    orig_rank = R.ranked
    R.ranked = lambda cfg, t, rnd=None: [s for s in orig_rank(cfg, t, rnd) if not (mb[t, s] >= 0.15)]
    go("排除融資買進佔成交 ≥ 15%（2013 起有資料）")
    R.ranked = orig_rank
    out["note"] = "「13:25 用盤中價排名收盤買」「用台指期避險取代賣股」：這批沒做"
    _save("momo", out)


if __name__ == "__main__":
    part = sys.argv[1] if len(sys.argv) > 1 else ""
    {"exdiv": exdiv, "newhigh": newhigh, "theme": theme, "bottom": bottom, "momo": momo}[part]()
