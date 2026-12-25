#!/usr/bin/env python3
"""
補測上線策略報告裡標「未測」的優化點（2026-12-26；只測，不改上線規則；只用現有資料，不抓永豐）
  g85     連漲天數（試撮價 2026-12-14 才開始記錄、沒有歷史 → 換成這一項）
  dtFade  和 85g 同一檔重疊時只做一次
  luLock  和「漲停打開回測」（sw_luunlock）一起做：每日損益相關、合併夏普、同一檔接著做
  exhaust 09:00～09:30 和 09:30～09:45 的力竭分開看；附 1 分 K 涵蓋率，另看涵蓋率高的月份結論一不一樣
  theme   和動能輪動重疊的不買；族群成交佔全市場比重放大才買（代替社群熱度，沒有歷史）；買成交值最大 10 檔（近似族群 ETF，沒有 ETF 歷史價）
  bottom  大盤融資維持率（2013 起自己推算）；恐慌開盤日收盤買；槓桿 2 倍（正 2 沒有歷史價 → 用加權每日 2 倍近似）、大台 1 口要準備多少保證金
  dtFade15 高當沖比 2015、2016 年（當沖資料已補齊）單獨看
  exdiv   除息黑K：用現行規則（前一天加權跌 ≥ 1% 不做）重跑持有天數、殖利率、停損、個股期、季線、檔數上限、旺季；除權（配股）另外測
  newHigh 創新高動能 13:15 上線版：停損、檔數上限、排除生技、成交值、漲停買不到的處理、和動能輪動合併
  exhaustRnd 早盤力竭隨機對照 300 次
輸出 data/research/round7/opt_fill.json。用法（Actions study，要 yahoo_adj）：python scripts/research_opt_fill.py <上面任一個>
"""
from __future__ import annotations

import gzip
import json
import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as S  # noqa: E402
import strat_metrics as M  # noqa: E402

OUT = S.DATA / "research" / "round7" / "opt_fill.json"
DT_SPLIT = "2020"   # 同 live_* 報告：≤ 2019 樣本內


def corr(a, b):
    return st.correlation(a, b) if len(a) > 2 and st.pstdev(a) and st.pstdev(b) else None


def brief(trades, days=None, byd=None):
    """當沖逐筆 → 夏普、每筆、勝率、DD（本金＝每天筆數 p90）；trades 的 ret 是小數"""
    if len(trades) < 2:
        return {"n": len(trades)}
    d = defaultdict(list)
    for x in trades:
        d[x["in"]].append(x["ret"] * 100)
    r = S._dt_rep([dict(x) for x in trades], d, "", days)
    dm = [st.mean(v) for v in d.values()]
    return {"n": len(trades), "avg": r["trades"]["avg"], "win": r["trades"]["win"], "sharpe": r["sharpe"], "mdd": r["mdd"],
            "cap": r["perDay"]["p90"], "dayAvg": st.mean(dm), "daySe": st.stdev(dm) / len(dm) ** 0.5 if len(dm) > 1 else None}


def segs(trades, split=DT_SPLIT):
    return {"全期": brief(trades), "樣本內": brief([t for t in trades if t["in"] < split]), "樣本外": brief([t for t in trades if t["in"] >= split])}


def open_trades(sigs, since=None):
    """開盤空口徑的逐筆（多帶訊號日 sig 和位置 i）"""
    out = []
    for t, c, i, lo, hi in sigs:
        if since and t < since:
            continue
        r = S.short(S.px()[c], i, lo, hi)
        if r:
            d1 = S.px()[c][i + 1][0]
            out.append({"in": d1, "out": d1, "ret": r[0] / 100, "hold": 0, "code": c, "stopped": r[1], "sig": t, "i": i})
    return out


def g85():
    tr = open_trades(S.sig_g85(S.params()))
    for x in tr:
        d, k = S.px()[x["code"]], x["i"]
        n = 0
        while k > 0 and d[k][4] > d[k - 1][4]:
            n, k = n + 1, k - 1
        x["up"] = n
    res = {"現行": segs(tr)}
    for lab, f in (("連漲 0～1 天", lambda n: n <= 1), ("連漲 2～3 天", lambda n: 2 <= n <= 3), ("連漲 ≥ 4 天", lambda n: n >= 4),
                   ("只做連漲 ≥ 2 天", lambda n: n >= 2), ("不做連漲 ≥ 4 天", lambda n: n < 4)):
        res[lab] = segs([x for x in tr if f(x["up"])])
    return res


def dtfade():
    P = S.params()
    sig, since = S.sig_dtfade(P)
    a, b = open_trades(sig, since), open_trades(S.sig_g85(P), since)
    ka, kb = {(x["in"], x["code"]) for x in a}, {(x["in"], x["code"]) for x in b}
    both = ka & kb
    return {"重疊筆數": len(both), "高當沖比筆數": len(a), "85g 筆數": len(b), "since": since,
            "高當沖比（現行）": segs(a, "2020-07"), "高當沖比：重疊的那些": segs([x for x in a if (x["in"], x["code"]) in both], "2020-07"),
            "高當沖比：扣掉重疊": segs([x for x in a if (x["in"], x["code"]) not in both], "2020-07"),
            "兩個都做、重疊做兩次": segs(a + b, "2020-07"), "兩個都做、重疊只做一次": segs([x for x in a if (x["in"], x["code"]) not in both] + b, "2020-07")}


def lulock():
    import research_sw_luchase as L
    import research_sw_luunlock as U
    sig, since = S.sig_lulock(S.params())
    a = open_trades(sig, since)
    res = U.run(U.SPEC.params)
    D = L.data()
    days = [d for d in sorted(res.pnl) if d >= min(x["in"] for x in a)]
    cnt = defaultdict(int)
    pa = defaultdict(float)
    for x in a:
        pa[x["in"]] += x["ret"]
        cnt[x["in"]] += 1
    capa = sorted(cnt.values())[int(len(cnt) * 0.9)]
    ra, rb = [pa[d] / capa for d in days], [res.pnl[d] / res.capital for d in days]

    def rep(r, ds=days):
        m = M.from_daily_pnl(dict(zip(ds, [x * 100 for x in r])), 100.0)
        return {"sharpe": m["sharpe"], "perYearPct": m["perYearPct"], "mdd": m["mdd"]}
    out = {"start": days[0], "days": len(days), "本金單位": {"黑K": capa, "打開回測": res.capital}, "筆數": {"黑K": len(a), "打開回測": sum(x["out"] >= days[0] for x in res.trades)},
           "相關（每日，全部日子）": corr(ra, rb)}
    act = [(x, y) for x, y, d in zip(ra, rb, days) if x and y]
    out["兩邊同天都有損益"] = {"days": len(act), "corr": corr([x for x, _ in act], [y for _, y in act])}
    mix = [(x + y) / 2 for x, y in zip(ra, rb)]
    out["只做黑K"], out["只做打開回測"], out["各一半資金"] = rep(ra), rep(rb), rep(mix)
    for lab, lo, hi in (("2022-23", "2022", "2024"), ("2024 起", "2024", "2100")):
        ix = [i for i, d in enumerate(days) if lo <= d < hi]
        out[lab] = {k: rep([r[i] for i in ix], [days[i] for i in ix]) for k, r in (("只做黑K", ra), ("只做打開回測", rb), ("各一半資金", mix))}
    lk = {(x["sig"], x["code"]): x["ret"] * 100 for x in a}
    pair = [(x["ret"] * 100, lk[(x["in"], x["code"])]) for x in res.trades if (x["in"], x["code"]) in lk]
    out["同一檔先買後空"] = {"n": len(pair), "買那段": st.mean(p[0] for p in pair) if pair else None, "空那段": st.mean(p[1] for p in pair) if pair else None,
                       "corr": corr([p[0] for p in pair], [p[1] for p in pair]) if len(pair) > 2 else None}
    ks = {k for k in D["cov"] if k[0] >= days[0][:7] and k[1] in (0, 1)}
    out["打開回測 1 分 K 涵蓋率"] = {n: sum(D["cov"][k][1] for k in ks if k[1] == g) / max(1, sum(D["cov"][k][0] for k in ks if k[1] == g)) * 100
                             for g, n in ((0, "收盤鎖漲停"), (1, "碰到沒鎖"))}
    return out


def exhaust():
    import research_intraday2 as r2
    orig, old = r2.short_from, S.EX_LAST

    def spy(m, t, *a, **k):   # 借 exhaust_trades 同一套規則，只在「停損」欄多帶訊號時間
        r = orig(m, t, *a, **k)
        return r and (r[0], (r[1], t))
    r2.short_from, S.EX_LAST = spy, 60
    try:
        rows = S.exhaust_trades()
    finally:
        r2.short_from, S.EX_LAST = orig, old
    tr = [{"in": d, "out": d, "ret": r / 100, "hold": 0, "code": c, "stopped": h, "t": t} for d, c, r, (h, t) in rows]
    out = {}
    cov = defaultdict(lambda: [0, 0])
    for (d, _), has in S.EX_SEEN.items():
        for k in (d[:4], d[:7]):
            cov[k][0] += 1
            cov[k][1] += has
    out["涵蓋率"] = {k: [v[0], round(v[1] / v[0] * 100, 1)] for k, v in sorted(cov.items()) if len(k) == 4}
    good = {k for k, v in cov.items() if len(k) == 7 and v[1] / v[0] >= 0.9}
    out["涵蓋率 ≥ 90% 的月份"] = [len(good), min(good, default=None), max(good, default=None)]
    for lab, a, z in (("現行 09:45 前", 0, 45), ("09:00～09:30", 0, 30), ("09:30～09:45", 30, 45), ("09:45～10:00（參考）", 45, 60)):
        x = [t for t in tr if a <= t["t"] < z]
        out[lab] = {**segs(x, "2024"), "只看涵蓋率 ≥ 90% 的月份": brief([t for t in x if t["in"][:7] in good])}
    return out


def swing(trades, split="2020", days=None):
    def one(xs):
        if len(xs) < 3:
            return {"n": len(xs)}
        r = S.swing_report(xs, "", days=days)
        return {"n": len(xs), "avg": r["trades"]["avg"], "win": r["trades"]["win"], "sharpe": r["sharpe"], "mdd": r["mdd"], "cap": r["conc"]["p90"]}
    return {"全期": one(trades), "樣本內": one([t for t in trades if t["path"][0][0] < split]), "樣本外": one([t for t in trades if t["path"][0][0] >= split])}


def theme():
    import numpy as np
    import research_momo_sop as MS
    res = MS.run(MS.SPEC.params)
    held = defaultdict(list)
    for t in res.trades:
        held[t["code"]].append((t["in"], t["out"]))
    cnt = [0, 0]

    def nomomo(x):
        e = x["days"][x["i"] + 1]
        keep = [c for c in x["pick"] if not any(a <= e < b for a, b in held[c])]
        cnt[0] += len(x["pick"])
        cnt[1] += len(x["pick"]) - len(keep)
        return keep

    def onlymomo(x):
        e = x["days"][x["i"] + 1]
        return [c for c in x["pick"] if any(a <= e < b for a, b in held[c])]

    def heat(x):
        i, a = x["i"], x["tv"] / x["tvAll"]
        return np.nanmean(a[i - 19:i + 1]) / np.nanmean(a[i - 119:i + 1])   # 沒有個股資料的日子（0÷0）略過

    def big(x):
        i = x["i"]
        ds = x["days"][i - 19:i + 1]
        return sorted((c for _, c in x["sc"]), key=lambda c: -sum(x["px"][c][d][1] for d in ds if d in x["px"][c]))[:10]
    out = {"現行": swing(S.theme_trades())}
    out["動能輪動已持有的不買"] = swing(S.theme_trades(pickf=nomomo))
    out["重疊檔數"] = {"族群點火選的檔次": cnt[0], "當時動能輪動也持有": cnt[1]}
    out["只買動能輪動也持有的"] = swing(S.theme_trades(pickf=onlymomo))
    for k in (1.2, 1.5):
        out[f"成交比重 20 日 ÷ 120 日 ≥ {k}"] = swing(S.theme_trades(pickf=lambda x, k=k: x["pick"] if heat(x) >= k else []))
        out[f"成交比重 20 日 ÷ 120 日 < {k}"] = swing(S.theme_trades(pickf=lambda x, k=k: x["pick"] if heat(x) < k else []))
    out["買成交值最大 10 檔（近似 ETF）"] = swing(S.theme_trades(pickf=big))
    return out


def maint():
    """大盤融資維持率（上市）＝融資張數 × 收盤 ÷ 官方融資金額，缺收盤的按張數比例補；回傳 {日: (維持率, 有收盤的張數比例)}"""
    amt = json.loads((S.DATA / "research" / "market_hist.json").read_text(encoding="utf-8"))["margin"]
    mkt, px = {}, {}
    for f in (S.DATA / "research" / "yahoo_adj").glob("*.json"):
        j = json.loads(f.read_text(encoding="utf-8"))
        mkt[j["code"]] = j["mkt"]
        px[j["code"]] = {r[0]: r[4] for r in j["d"] if r[4]}
    out = {}
    for fn in ("margin_stock_hist.json.gz", "margin_stock_recent.json.gz"):
        z = json.loads(gzip.open(S.DATA / "research" / fn).read())
        val, lots, alln = defaultdict(float), defaultdict(float), defaultdict(float)
        for c, vv in z["codes"].items():
            if len(c) != 4 or c[0] == "0" or mkt.get(c, 0) != 0:   # ETF、上櫃不算；查不到市場別（多半已下市）只進分母
                continue
            for d, v in zip(z["days"], vv):
                if not v or not v[0]:
                    continue
                alln[d] += v[0]
                p = px.get(c, {}).get(d)
                if p:
                    val[d] += v[0] * p * 1000
                    lots[d] += v[0]
        for d in val:
            a = amt.get(d)
            if a and a[0] and lots[d] / alln[d] > 0.5:
                out[d] = (val[d] / (lots[d] / alln[d]) / (a[0] * 1e8) * 100, lots[d] / alln[d] * 100)
    return out


def bottom():
    import research_newstrat_lib as N
    base, days = S.bottom_trades()
    tw = S._twii()
    ix = {d: i for i, d in enumerate(days)}
    out = {"現行": swing(base, "2017", days)}

    def legs(dates, cost=0.1, lev=1):
        r, last = [], -99
        for d in sorted(dates):
            i = ix.get(d)
            if i is None or i + 20 >= len(days) or i - last < 20:
                continue
            last, v, path = i, 1.0, [(d, 0.0)]
            for k in range(1, 21):
                v *= 1 + lev * (tw[days[i + k]] / tw[days[i + k - 1]] - 1)
                path.append((days[i + k], (v - 1) * 100))
            path[-1] = (path[-1][0], path[-1][1] - cost)
            r.append({"code": "加權", "path": path})
        return r
    b = json.loads((S.DATA / "research" / "bottom.json").read_text(encoding="utf-8"))["combos"]
    sig = {d for k in ("深跌＋美股大漲", "深跌＋VIX 回落＋止跌") for p in ("train", "test") for d in b[k][p].get("dates", [])}
    # ① 大盤融資維持率
    mt = maint()
    hist = {r[0]: r[1] for r in json.loads((S.DATA / "strategy" / "margin_hist.json").read_text(encoding="utf-8"))["series"] if r[1]}
    same = [(mt[d][0], hist[d]) for d in hist if d in mt]
    out["維持率核對（2021-11 起，和每日公式比）"] = {"days": len(same), "平均差": st.mean(x - y for x, y in same), "平均絕對差": st.mean(abs(x - y) for x, y in same)}
    out["維持率涵蓋"] = {"from": min(mt), "to": max(mt), "days": len(mt), "張數有收盤價 %": [min(v[1] for v in mt.values()), st.mean(v[1] for v in mt.values())]}
    rows = [{"d": t["path"][0][0], "ret": t["path"][-1][1], "maint": hist.get(t["path"][0][0]) or mt.get(t["path"][0][0], (None,))[0]} for t in base]
    out["每次訊號"] = rows   # 2021-11 起用每天算的維持率（margin_hist），之前用 maint() 推算
    for th in (140, 145, 150, 155):
        for lab, f in ((f"維持率 < {th}%", lambda m, th=th: m < th), (f"維持率 ≥ {th}%", lambda m, th=th: m >= th)):
            xs = [r["ret"] for r in rows if r["maint"] is not None and f(r["maint"])]
            out[lab] = {"n": len(xs), "avg": st.mean(xs) if xs else None, "win": sum(x > 0 for x in xs) / len(xs) * 100 if xs else None}
    # ② 恐慌開盤日收盤買
    gd = N.gap_down_share(0.02)
    pan = {d for d, x in zip(N.G["days"], gd) if x >= 0.3 and d >= "2012-01-01"}
    out["恐慌開盤日"] = len(pan)
    a12 = [t for t in base if t["path"][0][0] >= "2012"]
    out["2012 起：現行"], out["2012 起：恐慌開盤日收盤買"] = swing(a12, "2020", days), swing(legs(pan), "2020", days)
    out["2012 起：兩種訊號都做"] = swing(legs({d for d in sig if d >= "2012"} | pan), "2020", days)
    rng, pool, rnd = random.Random(7), [d for d in days if "2012" <= d], []
    n = len(legs(pan))
    for _ in range(300):
        rnd.append(st.mean(t["path"][-1][1] for t in legs(rng.sample(pool, n))))
    out["隨機日收盤買抱 20 天（300 次）"] = {"平均": st.mean(rnd), "p95": sorted(rnd)[284]}
    # ③ 槓桿：正 2 近似（加權每日 2 倍、成本 0.1% ＋ 內扣約 1%／年 × 20 天）
    out["每日 2 倍（近似正 2）"] = swing(legs(sig, 0.1 + 0.08, 2), "2017", days)
    lo = {r[0]: r[3] for r in json.loads((S.DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[3]}
    mae = []
    for t in base:
        ds = [d for d, _ in t["path"]]
        mae.append((min(lo.get(d, 9e9) for d in ds[1:]) / tw[ds[0]] - 1) * 100)
    srt = sorted(mae)
    out["大台 1 口：20 天內最大不利"] = {"最慘 %": srt[0], "第二慘 %": srt[1], "中位 %": st.median(mae), "超過 -7.5% 的次數": sum(x <= -7.5 for x in mae), "n": len(mae)}
    last = days[-1]
    out["大台 1 口合約價值（元）"] = {"date": last, "加權": tw[last], "價值": tw[last] * S.TX_PV, "原始保證金": S.TX_MARGIN}
    return out


def dtfade15():
    sig, since = S.sig_dtfade(S.params())
    a = open_trades(sig, since)
    hist = {y: len(json.loads((S.DATA / "research" / "dt_hist" / f"{y}.json").read_text(encoding="utf-8"))) for y in ("2014", "2015", "2016", "2017")}
    # 為什麼 2015-16 幾乎沒交易：看有當沖資料、成交 ≥ 1 億的股票，當沖比多高
    dt = {}
    for y in hist:
        for d, v in json.loads((S.DATA / "research" / "dt_hist" / f"{y}.json").read_text(encoding="utf-8")).items():
            dt[d] = {**(v.get("tw") or {}), **(v.get("tp") or {})}
    diag = defaultdict(list)
    for t, xs in S.by_day().items():
        for c, i in xs if t in dt else []:
            r = S.px()[c][i]
            if c in dt[t] and r[4] * r[5] >= 1e8:
                diag[t[:4] if t[:4] != "2014" else t[:4] + ("上" if t[5:7] < "07" else "下")].append((dt[t][c] / r[5] * 100, t, c, dt[t][c], r[5]))
    dg = {}
    for y, xs in sorted(diag.items()):
        xs.sort()
        dg[y] = {"檔日": len(xs), "當沖比中位": xs[len(xs) // 2][0], "p95": xs[int(len(xs) * .95)][0], "≥ 70%": sum(x[0] >= 70 for x in xs), "> 100%（單位有問題）": sum(x[0] > 100 for x in xs),
                 "最高 3 筆": [str(x[1:]) for x in xs[-3:]]}
    # 2014 上半年櫃買的當沖欄位存成「金額」不是股數（比值 > 100%），看扣掉後的數字
    dt_all = {}
    for f in sorted((S.DATA / "research" / "dt_hist").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            dt_all[d] = {**(v.get("tw") or {}), **(v.get("tp") or {})}
    for x in a:
        x["r"] = dt_all[x["sig"]].get(x["code"], 0) / S.px()[x["code"]][x["i"]][5] * 100
    over = defaultdict(int)
    for x in a:
        if x["r"] > 100:
            over[x["in"][:4] + ("：100～150%" if x["r"] <= 150 else "：> 150%")] += 1
    fix = {"當沖比 > 100% 的筆數": dict(sorted(over.items())), "扣掉 > 100% 的": segs([x for x in a if x["r"] <= 100], "2020-07"),
           "扣掉 > 150% 的": segs([x for x in a if x["r"] <= 150], "2020-07"), "只看 > 100% 的": brief([x for x in a if x["r"] > 100])}
    return {"單位錯誤": fix, "當沖比分布": dg, "當沖資料天數": hist, **{y: brief([x for x in a if x["in"][:4] == y]) for y in ("2014", "2015", "2016", "2017")},
            "2015-16": brief([x for x in a if x["in"][:4] in ("2015", "2016")]), "全期": brief(a), "全期扣掉 2015-16": brief([x for x in a if x["in"][:4] not in ("2015", "2016")])}


def _cap_n(tr, n):
    """最多同時 n 筆：照進場日排，滿了就不進"""
    out, open_ = [], []
    for t in sorted(tr, key=lambda x: (x["path"][0][0], x["code"])):
        open_ = [e for e in open_ if e >= t["path"][0][0]]
        if len(open_) < n:
            out.append(t)
            open_.append(t["path"][-1][0])
    return out


def _splits(codes):
    """Yahoo 的配股／分割事件 {代號: {日期: 倍數}}；抓不到的代號另外回報"""
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timedelta, timezone
    tz = timezone(timedelta(hours=8))
    q = json.loads(sorted((S.DATA / "daily").glob("20*.json"))[-1].read_text(encoding="utf-8"))["q"]

    def one(c):
        sym = c + (".TWO" if q[c][1] else ".TW")
        for _ in range(3):
            t = subprocess.run(["curl", "-s", "-m", "30", "-A", "Mozilla/5.0",
                                f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?period1=1262304000&period2=1798761600&interval=1mo&events=split"],
                               capture_output=True, text=True).stdout
            if '"timestamp"' in t:
                ev = (json.loads(t)["chart"]["result"][0].get("events") or {}).get("splits") or {}
                return c, {datetime.fromtimestamp(int(v["date"]), tz).date().isoformat(): v["numerator"] / v["denominator"] for v in ev.values() if v.get("denominator")}
        return c, None
    with ThreadPoolExecutor(6) as ex:
        res = dict(ex.map(one, [c for c in codes if c in q]))
    return {c: v for c, v in res.items() if v is not None}, sum(v is None for v in res.values())


def exdiv():
    hist = json.loads((S.DATA / "strategy" / "exdiv_hq_hist.json").read_text(encoding="utf-8"))
    sf = set((json.loads((S.DATA / "strategy" / "stockfutures.json").read_text(encoding="utf-8")) or {}).get("codes", []))
    tw = S._twii()
    twd = sorted(tw)
    twi = {d: i for i, d in enumerate(twd)}
    raw, ev = {}, []

    def bars(c):
        if c not in raw:
            f = S.DATA / "research" / "yahoo_adj" / f"{c}.json"
            R = [r for r in json.loads(f.read_text(encoding="utf-8"))["d"] if all(r[1:5]) and r[6]] if f.exists() else []
            raw[c] = (R, {r[0]: i for i, r in enumerate(R)})
        return raw[c]

    def mk(c, d):
        """事件日的共同欄位；資料不夠回 None"""
        R, idx = bars(c)
        i = idx.get(d)
        if i is None or i < 21 or i + 4 > len(R):
            return None
        j = twi.get(d)
        return {"code": c, "d": d, "y": (1 - (R[i - 1][6] / R[i - 1][4]) / (R[i][6] / R[i][4])) * 100, "val": st.mean(r[4] * r[5] for r in R[i - 20:i]),
                "fut": c in sf, "bars": R[i:i + 8], "prevtw": (tw[twd[j - 1]] / tw[twd[j - 2]] - 1) * 100 if j and j >= 2 else None,
                "bull": tw[twd[j - 1]] > st.mean(tw[x] for x in twd[j - 60:j]) if j and j >= 60 else None}
    for k, (hq, _) in hist.items():
        c, d = k.split("_")
        e = mk(c, d) if hq is not None and hq >= 2 else None
        if e and 4 <= e["y"] <= 30 and e["val"] >= 5e7:
            ev.append(e)

    def legs(h=4, ymin=4.0, stop=None, flt=None, src=None, drop=-1.0):
        out = []
        for e in ev if src is None else src:
            if len(e["bars"]) < h or e["y"] < ymin or (flt and not flt(e)) or (drop is not None and e["prevtw"] is not None and e["prevtw"] <= drop):
                continue
            O, path = e["bars"][0][1], []
            for n, b in enumerate(e["bars"][:h]):
                if stop and n and b[1] >= O * (1 + stop):   # 跳空穿過停損：用開盤價
                    path.append((b[0], -(b[1] / O - 1) * 100))
                    break
                if stop and b[2] >= O * (1 + stop):
                    path.append((b[0], -stop * 100))
                    break
                path.append((b[0], -(b[4] / O - 1) * 100))
            path[-1] = (path[-1][0], path[-1][1] - (0.10 if e["fut"] else 0.60))
            out.append({"code": e["code"], "path": path})
        return out
    sp = "2025"   # 2022-03 起才有資料，用 2025 前後當樣本內外
    summer = lambda e: e["d"][5:7] in ("06", "07", "08", "09")  # noqa: E731
    V = {"現行": legs()}
    assert len(V["現行"]) == len(S.exdiv_trades()), "和總表筆數不一致"
    for h in (2, 3, 6, 8):
        V[f"持有 {h} 天"] = legs(h=h)
    for y in (5.0, 6.0):
        V[f"殖利率 ≥ {y:.0f}%"] = legs(ymin=y)
    for s in (0.05, 0.08):
        V[f"停損 +{s:.0%}"] = legs(stop=s)
    V["只做有個股期"] = legs(flt=lambda e: e["fut"])
    V["沒有個股期（融券）的"] = legs(flt=lambda e: not e["fut"])
    V["加權在季線上才做"] = legs(flt=lambda e: e["bull"])
    V["加權在季線下才做"] = legs(flt=lambda e: e["bull"] is False)
    V["不管前一天加權（舊規則）"] = legs(drop=None)
    V["最多同時 8 檔"], V["最多同時 5 檔"] = _cap_n(legs(), 8), _cap_n(legs(), 5)
    V["旺季 6～9 月"], V["淡季（其他月份）"] = legs(flt=summer), legs(flt=lambda e: not summer(e))
    out = {k: swing(v, sp) for k, v in V.items()}
    # 旺季集中度：每天同時持有幾檔
    con, mon = defaultdict(int), defaultdict(int)
    for t in V["現行"]:
        mon[t["path"][0][0][5:7]] += 1
        for d, _ in t["path"]:
            con[d] += 1
    for lab, f in (("旺季", lambda m: "06" <= m <= "09"), ("淡季", lambda m: not "06" <= m <= "09")):
        xs = sorted(con.get(d, 0) for d in S.all_days() if d >= V["現行"][0]["path"][0][0] and f(d[5:7]))
        out[f"{lab}同時持有檔數"] = {"平均": st.mean(xs), "p90": xs[int(len(xs) * 0.9)], "最多": xs[-1], "有部位的天數 %": sum(x > 0 for x in xs) / len(xs) * 100}
    out["各月筆數"] = dict(sorted(mon.items()))
    # 除權（配股）：Yahoo 分割事件倍數 1.02～1.5；沒有總公司分點歷史，所以不套總公司 ≥ 2%，另外列同口徑的除息當對照
    sps, bad = _splits(sorted({c for c in S.px()}))
    xs = []
    for c, m in sps.items():
        for d, r in m.items():
            e = mk(c, d) if d >= "2022-02-24" and 1.02 <= r <= 1.5 else None
            if e and e["val"] >= 5e7:
                xs.append({**e, "r": r})
    alldiv = [e for k in hist for e in [mk(*k.split("_"))] if e and 4 <= e["y"] <= 30 and e["val"] >= 5e7]
    xk = {(e["code"], e["d"]) for e in xs}
    out["除權資料"] = {"有回應的檔數": len(sps), "沒回應的檔數": bad, "除權事件": len(xs), "同一天也除息": sum(e["y"] > 0.3 for e in xs), "其中已在現行除息名單": len(xk & {(e["code"], e["d"]) for e in ev})}
    out["除權全部（不看總公司）"] = swing(legs(ymin=-99, src=xs), sp)
    out["除權：只配股、沒除息"] = swing(legs(ymin=-99, src=[e for e in xs if e["y"] <= 0.3]), sp)
    out["除權：配股率 ≥ 5%"] = swing(legs(ymin=-99, src=[e for e in xs if e["r"] >= 1.05]), sp)
    out["對照：除息殖利率 ≥ 4%、也不看總公司"] = swing(legs(src=alldiv), sp)
    out["除權案例"] = [[e["code"], e["d"], e["r"]] for e in xs[:5]]
    return out


def newhigh():
    import numpy as np
    import research_momo_sop as MS
    import research_new_high as nh
    full = S.newhigh_trades(keep_lu=True)
    base, sec = [t for t in full if not t["lu"]], nh.sector_map()
    ix = {}

    def row(c, d):
        if c not in ix:
            ix[c] = {r[0]: i for i, r in enumerate(S.px()[c])}
        return ix[c].get(d)

    def stop(t, s):
        """收盤跌破 → 隔天開盤賣"""
        E = None
        for k, (d, v) in enumerate(t["path"][1:-1], 1):
            if v <= -s * 100:
                a, b = row(t["code"], t["path"][0][0]), row(t["code"], d)
                if a is None or b is None:
                    break
                E, R = S.px()[t["code"]][a][4], S.px()[t["code"]]
                return {"code": t["code"], "path": t["path"][:k + 1] + [(R[b + 1][0], (R[b + 1][1] / E - 1) * 100 - 0.47)]}
        return t

    def val(t):
        i = row(t["code"], t["path"][0][0])
        R = S.px()[t["code"]]
        return st.mean(r[4] * r[5] for r in R[i - 20:i]) if i and i >= 20 else 0

    def nextopen(t):
        o1 = t["open1"]
        p = [(d, ((1 + v / 100) / o1 - 1) * 100) for d, v in t["path"][1:-1]]
        d, v = t["path"][-1]
        return {"code": t["code"], "path": p + [(d, ((1 + (v + 0.47) / 100) / o1 - 1) * 100 - 0.47)]}
    lu = [t for t in full if t["lu"]]
    held = defaultdict(list)
    momo = MS.run(MS.SPEC.params)
    for t in momo.trades:
        held[t["code"]].append((t["in"], t["out"]))
    dup = {id(t) for t in base if any(a <= t["path"][0][0] < b for a, b in held[t["code"]])}
    V = {"現行": base}
    for s in (0.08, 0.10, 0.15):
        V[f"收盤跌破 −{s:.0%}、隔天開盤賣"] = [stop(t, s) for t in base]
    V["最多同時 5 檔"], V["最多同時 10 檔"] = _cap_n(base, 5), _cap_n(base, 10)
    V["排除生技醫療"] = [t for t in base if "生技" not in (sec.get(t["code"]) or "")]
    V["只做生技醫療"] = [t for t in base if "生技" in (sec.get(t["code"]) or "")]
    V["20 日均成交 ≥ 5 億"] = [t for t in base if val(t) >= 5e8]
    V["漲停的假設收盤買得到"] = full
    V["漲停的隔天開盤補買"] = base + [nextopen(t) for t in lu]
    V["只看漲停的：收盤買得到"], V["只看漲停的：隔天開盤補買"] = lu, [nextopen(t) for t in lu]
    V["動能輪動也持有的"], V["扣掉動能輪動也持有的"] = [t for t in base if id(t) in dup], [t for t in base if id(t) not in dup]
    out = {k: swing(v) for k, v in V.items()}
    out["重疊"] = {"創新高筆數": len(base), "動能輪動也持有": len(dup)}
    # 合併：兩個策略的每日損益（% 本金），各一半資金
    pnl, con = defaultdict(float), defaultdict(int)
    for t in base:
        prev = 0.0
        for d, v in t["path"]:
            pnl[d] += v - prev
            con[d] += 1
            prev = v
    cs = sorted(con.values())
    eq = momo.eq
    ds = sorted(d for d in eq if d >= min(pnl))
    a = np.array([pnl.get(d, 0.0) / cs[int(len(cs) * 0.9)] for d in ds[1:]])
    b = np.array([(eq[y] / eq[x] - 1) * 100 for x, y in zip(ds, ds[1:])])

    def sh(x):
        c = np.cumsum(x)
        return {"sharpe": x.mean() / x.std() * 245 ** 0.5, "年化 %": x.mean() * 245, "mdd（單利）": float((c - np.maximum.accumulate(np.maximum(c, 0))).min())}
    out["每日損益相關"] = float(np.corrcoef(a, b)[0, 1])
    out["同一段期間"] = {"from": ds[0], "to": ds[-1], "創新高": sh(a), "動能輪動": sh(b), "各一半": sh((a + b) / 2)}
    return out


def exhaust_rnd():
    """早盤力竭隨機對照（bt 門檻只跑 5 次，這裡跑 300 次看分布）"""
    rows = S.exhaust_trades()
    pool, times = dict(S.EX_POOL), list(S.EX_TIMES)
    tr = lambda xs: [{"in": d, "out": d, "ret": r / 100, "hold": 0, "code": c, "stopped": h} for d, c, r, h in xs]  # noqa: E731
    base = tr(rows)
    parts = {"全期": lambda d: True, "樣本內": lambda d: d < "2024", "樣本外": lambda d: d >= "2024"}
    out = {"現行": segs(base, "2024"), "每天候選檔數平均": st.mean(len(v) for v in pool.values()),
           "有訊號那天的候選檔數平均": st.mean(len(pool[d]) for d in {t[0] for t in times})}
    for lab, same in (("隨機候選股＋隨機時間", False), ("同一檔股票、只有時間隨機", True)):
        rs = [tr(S.exhaust_random(pool, times, random.Random(k), same)) for k in range(300)]
        o = {}
        for p, f in parts.items():
            avg = sorted(st.mean(x["ret"] for x in r if f(x["in"])) * 100 for r in rs)
            real = st.mean(x["ret"] for x in base if f(x["in"])) * 100
            o[p] = {"真實每筆": real, "隨機平均": st.mean(avg), "p5": avg[15], "p95": avg[284], "最好": avg[-1], "輸給隨機的比例 %": sum(a >= real for a in avg) / 3}
        sh = sorted(brief(r)["sharpe"] for r in rs[:60])
        o["夏普（60 次）"] = {"隨機平均": st.mean(sh), "最好": sh[-1]}
        out[lab] = o
    return out


def rnd4(o):
    if isinstance(o, dict):
        return {str(k): rnd4(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [rnd4(v) for v in o]
    return round(float(o), 4) if hasattr(o, "__float__") and not isinstance(o, (bool, int)) else o


def main():
    fns = {"g85": g85, "dtFade": dtfade, "luLock": lulock, "exhaust": exhaust, "theme": theme, "bottom": bottom,
           "dtFade15": dtfade15, "exhaustRnd": exhaust_rnd, "exdiv": exdiv, "newHigh": newhigh}
    for k in sys.argv[1:] or fns:
        r = rnd4(fns[k]())
        res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        res[k] = r
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(k, json.dumps(r, ensure_ascii=False, indent=1), flush=True)


if __name__ == "__main__":
    main()
