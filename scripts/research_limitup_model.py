#!/usr/bin/env python3
"""
漲停隔日黑K 綜合因子模型：評估每天所有鎖漲停股，挑最推薦的幾檔（勝率高、停損少、連虧少＝打起來舒服）

母體：research_limitup_chaos.build_rows()（2022～2026/11 收盤鎖漲停、成交 ≥ 1 億、有富邦分點）
交易：隔天開高 2～7.5% 開盤空、漲到昨收 +7.5% 停損、收盤回補，扣 0.23%（日線、停損保守假設）
因子（都在隔天 09:00 開盤時知道）：
  籌碼：mTop1 bigShare foreign nMajor top5 sellTop1 sellPct lockPct；主鎖分點的過去戰績 mainHist／mainN（只用之前的交易）
  熱度：dt turn volr；型態：streak p5 ext grpN value；當天全市場鎖漲停家數 nLimit
  隔夜：費半 sox、那斯達克 ixic、台積電 ADR tsm（美國 t 日）、台指期夜盤 night（t 晚上收盤 vs t 日盤收盤）
  開盤：gap（開盤跳空，09:00 才知道）
  盤中（1 分 K，2025 起約 4 成有，缺的補中位數）：lockT 最後一次鎖住的時間、opens 鎖住後被打開次數
模型：逐年滾動（只用之前的年份訓練、預測下一年）：①分數表（單因子分組勝率）②邏輯迴歸 ③梯度提升樹；比每天前 1／2／3 名
指標：每筆淨報酬、勝率、停損率、最多連虧筆數、累計最大回落（每筆等額、％相加）
輸出 data/research/limitup_model.json（＋上線用的邏輯迴歸係數）；用法：python scripts/research_limitup_model.py
"""
from __future__ import annotations

import gzip
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_limitup_chaos as C  # noqa: E402
from build_strategy import limit_up  # noqa: E402

DATA = C.DATA
GAP = (2.0, 7.5)
FEATS = ["mTop1", "bigShare", "foreign", "nMajor", "top5", "sellTop1", "sellPct", "lockPct", "mainHist", "mainN",
         "dt", "turn", "volr", "streak", "p5", "ext", "grpN", "value", "nLimit", "sox", "ixic", "tsm", "night", "gap", "lockT", "opens"]


def us_ret(sym):
    y = json.loads((DATA / "research" / "yahoo" / f"{sym}.json").read_text(encoding="utf-8"))["d"]
    out, prev = {}, None
    for r in y:
        if r[4] and prev:
            out[r[0]] = (r[4] / prev - 1) * 100
        prev = r[4] or prev
    return out


def night_ret():
    import research_tx_regime as rr
    day = rr.load_dir(DATA / "futures" / "day")
    night = rr.load_dir(DATA / "futures" / "night")
    out = {}
    for d, b in night.items():
        if d in day and day[d] and b:
            dc = day[d][max(day[d])][3]
            out[d] = (b[max(b)][3] / dc - 1) * 100
    return out


def lock_stats(pc, m):
    """1 分 K（bp）：最後一次鎖住的分鐘（之後所有成交都在漲停）、鎖住後被打開次數（沒成交的分鐘視為仍鎖住）"""
    lim = round((limit_up(pc) / pc - 1) * 1e4)
    ks = sorted(m)
    at = [m[k][3] >= lim - 1 for k in ks]
    if not ks or not at[-1]:
        return None, None
    i = len(ks) - 1
    while i > 0 and at[i - 1]:
        i -= 1
    opens = sum(1 for a, b in zip(at[:-1], at[1:]) if a and not b)
    return ks[i], opens


def enrich(rows):
    sox, ixic, tsm, night = us_ret("_SOX"), us_ret("_IXIC"), us_ret("TSM"), night_ret()

    def last_on_or_before(series, d):
        ks = [k for k in series if k <= d]
        return series[max(ks)] if ks else None
    us_dates = {s: sorted(v) for s, v in (("sox", sox), ("ixic", ixic), ("tsm", tsm))}
    import bisect

    def at(name, series, d):
        ks = us_dates[name]
        i = bisect.bisect_right(ks, d) - 1
        return series[ks[i]] if i >= 0 else None
    bars = {}
    for f in sorted((DATA / "research" / "intraday_1m").glob("*.json.gz")):
        for k, v in json.loads(gzip.decompress(f.read_bytes())).items():
            if v and v[1]:
                bars[k] = (v[0], {b[0]: b[1:] for b in v[1]})
    nlim = defaultdict(int)
    for r in rows:
        nlim[r["d"]] += 1
    for r in rows:
        r["nLimit"] = nlim[r["d"]]
        r["sox"], r["ixic"], r["tsm"] = at("sox", sox, r["d"]), at("ixic", ixic, r["d"]), at("tsm", tsm, r["d"])
        r["night"] = night.get(r["d"])
        r["foreign"] = 1.0 if r["foreign"] else 0.0
        b = bars.get(f"{r['d']}|{r['code']}")
        r["lockT"], r["opens"] = lock_stats(*b) if b else (None, None)
    # 主鎖分點過去戰績（只用之前日期、可交易的那幾筆；收縮到全體平均，避免樣本少的分點亂跳）
    hist = defaultdict(list)
    allp: list[float] = []
    for d in sorted({r["d"] for r in rows}):
        today = [r for r in rows if r["d"] == d]
        mu = st.mean(allp) if allp else 0.0
        for r in today:
            h = hist[r["main"]]
            r["mainN"] = len(h)
            r["mainHist"] = (sum(h) + mu * 20) / (len(h) + 20)
        for r in today:
            if r["ret"] is not None and GAP[0] <= r["gap"] < GAP[1] and r["mTop1"] >= 0.3:
                hist[r["main"]].append(r["ret"])
                allp.append(r["ret"])
    return rows


def metrics(xs):
    """xs：依日期排序的交易"""
    if not xs:
        return {"n": 0}
    r = [x["ret"] for x in xs]
    cum = peak = mdd = 0.0
    lose = worst = 0
    for v in r:
        cum += v
        peak = max(peak, cum)
        mdd = max(mdd, peak - cum)
        lose = lose + 1 if v <= 0 else 0
        worst = max(worst, lose)
    months = defaultdict(float)
    for x in xs:
        months[x["d"][:7]] += x["ret"]
    return {"n": len(r), "net": round(st.mean(r), 2), "win": round(sum(v > 0 for v in r) / len(r) * 100), "stop": round(sum(x["stopped"] for x in xs) / len(xs) * 100),
            "maxLoseStreak": worst, "mdd": round(mdd, 1), "sum": round(sum(r), 1), "winMonths": round(sum(v > 0 for v in months.values()) / len(months) * 100)}


def fmt(m):
    return ("n0" if not m["n"] else f"n{m['n']:>4} 淨 {m['net']:+.2f}% 勝 {m['win']}% 停損 {m['stop']}% 最多連虧 {m['maxLoseStreak']} "
            f"最大回落 {m['mdd']:.0f}% 賺錢月 {m['winMonths']}%")


def matrix(xs, med):
    return np.array([[x[f] if x.get(f) is not None else med[f] for f in FEATS] for x in xs], dtype=float)


def main():
    rows = enrich(C.build_rows())
    trade = sorted((r for r in rows if r["ret"] is not None and GAP[0] <= r["gap"] < GAP[1]), key=lambda r: r["d"])
    years = sorted({r["d"][:4] for r in trade})
    print(f"可交易 {len(trade)} 筆（{years[0]}～{years[-1]}）；全部：{fmt(metrics(trade))}")
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    preds = {"logit": {}, "gbm": {}}
    for y in years[1:]:
        tr = [r for r in trade if r["d"][:4] < y]
        te = [r for r in trade if r["d"][:4] == y]
        med = {f: float(np.median([r[f] for r in tr if r.get(f) is not None])) if any(r.get(f) is not None for r in tr) else 0.0 for f in FEATS}
        X, Xt = matrix(tr, med), matrix(te, med)
        yv = np.array([1 if r["ret"] > 0 else 0 for r in tr])
        sc = StandardScaler().fit(X)
        lg = LogisticRegression(C=0.3, max_iter=2000).fit(sc.transform(X), yv)
        gb = HistGradientBoostingClassifier(max_depth=3, learning_rate=0.05, max_iter=200, min_samples_leaf=40, l2_regularization=1.0).fit(X, yv)
        for r, p1, p2 in zip(te, lg.predict_proba(sc.transform(Xt))[:, 1], gb.predict_proba(Xt)[:, 1]):
            preds["logit"][id(r)], preds["gbm"][id(r)] = p1, p2
    oos = [r for r in trade if r["d"][:4] > years[0]]
    out = {"all": metrics(trade), "oosAll": metrics(oos), "models": {}}
    print(f"樣本外（{years[1]} 起）全部照做：{fmt(out['oosAll'])}")
    cand = [r for r in oos if r["mTop1"] >= 0.6 and not r["foreign"]]
    print(f"樣本外 現行候選（主鎖 ≥ 60%、非外資）：{fmt(metrics(cand))}")
    star = [r for r in cand if ((r["top5"] or 0) >= 0.9) + (r["nMajor"] <= 5) + (r["turn"] is not None and r["turn"] < 5) + (r["value"] < 10) >= 3]
    print(f"樣本外 現行 ★（集中分 ≥ 3）：{fmt(metrics(star))}")
    byd = defaultdict(list)
    for r in oos:
        byd[r["d"]].append(r)
    for name, P in preds.items():
        out["models"][name] = {}
        print(f"■ {name}（逐年滾動、樣本外）")
        for k in (1, 2, 3):
            xs = sorted((r for d, es in byd.items() for r in sorted(es, key=lambda r: -P[id(r)])[:k]), key=lambda r: r["d"])
            m = metrics(xs)
            out["models"][name][f"top{k}"] = m
            print(f"  每天前 {k}：{fmt(m)}")
        for th in (0.5, 0.55, 0.6, 0.65):
            xs = [r for r in oos if P[id(r)] >= th]
            m = metrics(xs)
            out["models"][name][f"p{th}"] = m
            print(f"  機率 ≥ {th}：{fmt(m)}（每天 {m['n'] / len(byd):.2f} 筆）")
        for th in (0.55, 0.6):
            xs = sorted((r for d, es in byd.items() for r in sorted((e for e in es if P[id(e)] >= th), key=lambda r: -P[id(r)])[:2]), key=lambda r: r["d"])
            m = metrics(xs)
            print(f"  機率 ≥ {th} 且每天最多 2 檔：{fmt(m)}")
    # 全樣本訓練最後模型（上線用：邏輯迴歸係數）＋因子重要性
    med = {f: float(np.median([r[f] for r in trade if r.get(f) is not None])) if any(r.get(f) is not None for r in trade) else 0.0 for f in FEATS}
    X = matrix(trade, med)
    yv = np.array([1 if r["ret"] > 0 else 0 for r in trade])
    sc = StandardScaler().fit(X)
    lg = LogisticRegression(C=0.3, max_iter=2000).fit(sc.transform(X), yv)
    coef = dict(zip(FEATS, lg.coef_[0]))
    print("■ 邏輯迴歸係數（標準化後，正＝越大越容易黑K賺）")
    for f, v in sorted(coef.items(), key=lambda kv: -abs(kv[1])):
        print(f"  {f:10s} {v:+.3f}")
    out["logit"] = {"feats": FEATS, "mean": list(sc.mean_), "scale": list(sc.scale_), "coef": list(lg.coef_[0]), "intercept": float(lg.intercept_[0]), "median": med}
    (DATA / "research" / "limitup_model.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    import pickle
    Path("/tmp/limitup_model_rows.pkl").write_bytes(pickle.dumps((trade, {k: {str(i): v for i, v in P.items()} for k, P in preds.items()})))


if __name__ == "__main__":
    main()
