#!/usr/bin/env python3
"""
台指期盤勢判斷：VIX 與其他因子，能不能讓「試行規則」（09:15 pos915 在中間做 2:1、兩側做順勢 09:15 起）更好？

每天損益同 research_tx_regime_pick.py（大台、扣成本）：M30＝順勢 09:15 起、S21＝現行 2:1、試行＝中間 S21／兩側 M30
因子（09:15 前就知道；美股用台灣日期前一個美國交易日收盤、台灣籌碼用前一個交易日收盤後的資料）：
  VIX：vix 水準、vixChg 單日變化 %、vixPct 一年百分位、vixRel 對 20 日平均
  美股／亞股：spx sox tsm 前一晚漲跌 %、tnx 10 年債利率變化、twd 美元兌台幣變化 %、jp kr 今天開盤跳空 %
  台指期籌碼（futures_hist）：pcOI P/C 未平倉比、pcVol P/C 成交量比、fNet 外資期貨淨口數（2023/12 起）、fD1 外資單日變化、
    retail 散戶小台多空比、oiChg5 台指期未平倉 5 日變化 %
  大盤：turnRel 前一天成交金額 ÷ 20 日平均、trend60 台指期收盤對 60 日均線（ATR 倍數）
  近期表現：prevM30／prevS21 前一天損益 %ATR、roll10M30／roll10S21 近 10 天平均 %ATR
  日曆：weekday（週一 0）
  另加 regime_rows 既有的 09:15 特徵（對照）
測法（每個因子）：
  A 描述：全樣本三等分，M30／S21／試行 每天平均 %ATR
  B 單獨用：逐年滾動（門檻、選擇都只用過去年份），三組各挑過去最好的 {M30, S21, 不做}
  C 疊在試行規則上：兩側日（本來做順勢）依因子三組，過去這組順勢平均 %ATR < 0 就改做 2:1（2:1 也 < 0 就不做）；
    中間日照試行規則。跟試行規則比：樣本外每年有沒有變好、總點數、最大回撤
  測很多因子一定會有碰巧變好的 → 只把「樣本外 6 年至少 5 年變好、而且總點數與回撤都改善」的列為候選，仍需試行驗證
輸出 data/research/tx_regime_factors.json；用法：python scripts/research_tx_regime_factors.py [--cache 路徑.pkl]
"""
from __future__ import annotations

import argparse
import bisect
import json
import pickle
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_regime_pick as R  # noqa: E402

DATA = R.DATA
Y = DATA / "research" / "yahoo"


def yahoo(sym):
    d = json.loads((Y / f"{sym}.json").read_text(encoding="utf-8"))["d"]
    return [r for r in d if r[4]]


def before(series, day):
    """最後一個日期 < day 的 index"""
    ds = [r[0] for r in series]
    return bisect.bisect_left(ds, day) - 1


def add_factors(rows):
    vix, spx, sox, tsm, tnx, twd = (yahoo(s) for s in ("_VIX", "_GSPC", "_SOX", "TSM", "_TNX", "TWD=X"))
    jp, kr = yahoo("_N225"), yahoo("_KS11")
    jpd, krd = {r[0]: r for r in jp}, {r[0]: r for r in kr}
    fh = json.loads((DATA / "research" / "futures_hist.json").read_text(encoding="utf-8"))
    fk = sorted(fh)
    turn = json.loads((DATA / "research" / "market_hist.json").read_text(encoding="utf-8"))["turnover"]
    tk = sorted(turn)
    closes = {}
    import research_tx_momo as M
    for d in sorted(M.DAY):
        b = M.DAY[d]
        if len(b) >= 250:
            closes[d] = b[max(b)][3]
    ck = sorted(closes)

    def ret1(s, i):
        return (s[i][4] / s[i - 1][4] - 1) * 100 if i >= 1 else None

    for n, x in enumerate(rows):
        d = x["d"]
        i = before(vix, d)
        v = [r[4] for r in vix[max(0, i - 251):i + 1]]
        x["vix"] = v[-1]
        x["vixChg"] = ret1(vix, i)
        x["vixPct"] = sum(1 for a in v if a <= v[-1]) / len(v)
        x["vixRel"] = v[-1] / st.mean(v[-20:])
        for name, s in (("spx", spx), ("sox", sox), ("tsm", tsm), ("twd", twd)):
            x[name] = ret1(s, before(s, d))
        j = before(tnx, d)
        x["tnx"] = tnx[j][4] - tnx[j - 1][4]
        for name, s, sd in (("jp", jp, jpd), ("kr", kr, krd)):
            r = sd.get(d)
            k = before(s, d)
            x[name] = (r[1] / s[k][4] - 1) * 100 if r and r[1] else None
        k = bisect.bisect_left(fk, d) - 1
        f = fh[fk[k]]
        x["pcOI"] = (f.get("pc") or [None, None])[1]
        x["pcVol"] = (f.get("pc") or [None, None])[0]
        tf = (f.get("txf") or {}).get("f")
        x["fNet"] = tf[0] if tf else None
        p1 = (fh[fk[k - 1]].get("txf") or {}).get("f")
        x["fD1"] = tf[0] - p1[0] if tf and p1 else None
        mtx, oi = f.get("mtx") or {}, f.get("mtxOI")
        x["retail"] = -sum(mtx[w][0] for w in ("d", "t", "f")) / oi * 100 if mtx and oi and all(w in mtx for w in ("d", "t", "f")) else None
        o5 = fh[fk[k - 5]].get("txfOI") if k >= 5 else None
        x["oiChg5"] = (f["txfOI"] / o5 - 1) * 100 if f.get("txfOI") and o5 else None
        k = bisect.bisect_left(tk, d) - 1
        x["turnRel"] = turn[tk[k]] / st.mean(turn[t] for t in tk[k - 19:k + 1]) if k >= 20 else None
        k = bisect.bisect_left(ck, d) - 1
        x["trend60"] = (closes[ck[k]] - st.mean(closes[c] for c in ck[k - 59:k + 1])) / x["atr"] if k >= 60 else None
        x["weekday"] = float(__import__("datetime").date.fromisoformat(d).weekday())
        if n >= 1:
            p = rows[n - 1]
            x["prevM30"], x["prevS21"] = R.pct(p, "M30"), R.pct(p, "S21")
        if n >= 10:
            x["roll10M30"] = st.mean(R.pct(p, "M30") for p in rows[n - 10:n])
            x["roll10S21"] = st.mean(R.pct(p, "S21") for p in rows[n - 10:n])


NEW = ["vix", "vixChg", "vixPct", "vixRel", "spx", "sox", "tsm", "tnx", "twd", "jp", "kr", "pcOI", "pcVol", "fNet", "fD1", "retail",
       "oiChg5", "turnRel", "trend60", "weekday", "prevM30", "prevS21", "roll10M30", "roll10S21"]
OLD = ["gapATR", "absGapATR", "prevRangeATR", "prevEff", "atrPct", "nightRangeATR", "nightDir", "orATR", "vwapCross30", "rvol30", "volRatio", "trend20"]
LABEL = {"vix": "VIX 水準", "vixChg": "VIX 單日變化%", "vixPct": "VIX 一年百分位", "vixRel": "VIX÷20日均", "spx": "S&P500 前晚%", "sox": "費半 前晚%",
         "tsm": "台積 ADR 前晚%", "tnx": "美債10年 變化", "twd": "美元兌台幣 變化%", "jp": "日經 開盤跳空%", "kr": "韓股 開盤跳空%", "pcOI": "P/C 未平倉比",
         "pcVol": "P/C 成交量比", "fNet": "外資期貨淨口數", "fD1": "外資期貨單日變化", "retail": "散戶小台多空比", "oiChg5": "台指期未平倉 5日變化%",
         "turnRel": "成交金額÷20日均", "trend60": "對60日均線(ATR)", "weekday": "星期", "prevM30": "前一天順勢%ATR", "prevS21": "前一天2:1 %ATR",
         "roll10M30": "近10天順勢%ATR", "roll10S21": "近10天2:1 %ATR"}


def mid(x):
    return R.POS_MID[0] <= x["pos915"] < R.POS_MID[1]


def trial(x):
    return x["S21"] if mid(x) else x["M30"]


def tert(xs, f):
    v = sorted(x[f] for x in xs if x.get(f) is not None)
    return v[len(v) // 3], v[2 * len(v) // 3]


def test(rows, f):
    have = [x for x in rows if x.get(f) is not None]
    years = sorted({x["d"][:4] for x in have})
    res = {"n": len(have), "from": have[0]["d"]}
    q = tert(have, f)
    g3 = lambda x: 0 if x[f] < q[0] else 1 if x[f] < q[1] else 2  # noqa: E731
    res["desc"] = {}
    for k, nm in enumerate(("低", "中", "高")):
        xs = [x for x in have if g3(x) == k]
        if xs:
            res["desc"][nm] = {"n": len(xs), "cut": [round(q[0], 3), round(q[1], 3)], "M30": round(st.mean(R.pct(x, "M30") for x in xs), 2),
                               "S21": round(st.mean(R.pct(x, "S21") for x in xs), 2), "trial": round(st.mean(trial(x) / x["atr"] * 100 for x in xs), 2)}
    pickB, pickC = {}, {}
    for y in years[1:]:
        tr = [x for x in have if x["d"][:4] < y]
        if len(tr) < 150:
            continue
        qq = tert(tr, f)
        g = lambda x: 0 if x[f] < qq[0] else 1 if x[f] < qq[1] else 2  # noqa: E731
        avg = lambda xs, s: st.mean(R.pct(x, s) for x in xs) if xs else 0  # noqa: E731
        bestB = {k: max(("M30", "S21", "FLAT"), key=lambda s: avg([x for x in tr if g(x) == k], s)) for k in range(3)}
        side = [x for x in tr if not mid(x)]
        bestC = {}
        for k in range(3):
            xs = [x for x in side if g(x) == k]
            m30, s21 = avg(xs, "M30"), avg(xs, "S21")
            bestC[k] = "M30" if m30 >= 0 or not xs else ("S21" if s21 >= 0 else "FLAT")
        for x in have:
            if x["d"][:4] == y:
                pickB[x["d"]] = bestB[g(x)]
                pickC[x["d"]] = "S21" if mid(x) else bestC[g(x)]
    oos = [x for x in have if x["d"] in pickC]
    if not oos:
        return res
    yrs = sorted({x["d"][:4] for x in oos})
    by = lambda fn: {yy: round(sum(fn(x) for x in oos if x["d"][:4] == yy)) for yy in yrs}  # noqa: E731
    base, b, c = by(trial), by(lambda x: x[pickB[x["d"]]]), by(lambda x: x[pickC[x["d"]]])
    res["years"] = yrs
    res["trialByYear"], res["BByYear"], res["CByYear"] = base, b, c
    res["B"] = {"total": sum(b.values()), "better": sum(b[yy] > base[yy] for yy in yrs), "mdd": R.dd([(x["d"], x[pickB[x["d"]]]) for x in oos])["mdd"]}
    res["C"] = {"total": sum(c.values()), "better": sum(c[yy] > base[yy] for yy in yrs), "worse": sum(c[yy] < base[yy] for yy in yrs),
                "mdd": R.dd([(x["d"], x[pickC[x["d"]]]) for x in oos])["mdd"],
                "changed": sum(1 for x in oos if pickC[x["d"]] != ("S21" if mid(x) else "M30"))}
    res["trial"] = {"total": sum(base.values()), "mdd": R.dd([(x["d"], trial(x)) for x in oos])["mdd"]}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache")
    a = ap.parse_args()
    if a.cache and Path(a.cache).exists():
        rows = pickle.loads(Path(a.cache).read_bytes())
        import research_tx_momo as M
        M._init()
    else:
        rows = R.build()
        if a.cache:
            Path(a.cache).write_bytes(pickle.dumps(rows))
    add_factors(rows)
    print(f"樣本 {rows[0]['d']}～{rows[-1]['d']}，{len(rows)} 天；單位：A 是每天平均 %ATR，B／C 是樣本外大台點數（扣成本）")
    out = {}
    for f in NEW + OLD:
        r = test(rows, f)
        out[f] = r
        if "C" not in r:
            print(f"  {f}：資料太少（{r['n']} 天，{r['from']} 起）")
            continue
        d = r["desc"]
        desc = "／".join(f"{k}{v['M30']:+.1f},{v['S21']:+.1f},{v['trial']:+.1f}" for k, v in d.items())
        print(f"■ {LABEL.get(f, f)}（{f}，{r['n']} 天，樣本外 {r['years'][0]}～{r['years'][-1]}）")
        print(f"   A 三組 順勢,2:1,試行 %ATR：{desc}（切點 {d['低']['cut']}）")
        print(f"   試行 {r['trial']['total']:+,}（回撤 {r['trial']['mdd']:,}）｜B 單獨用 {r['B']['total']:+,}（{r['B']['better']}/{len(r['years'])} 年較好，回撤 {r['B']['mdd']:,}）"
              f"｜C 疊加 {r['C']['total']:+,}（{r['C']['better']} 年好 {r['C']['worse']} 年差，回撤 {r['C']['mdd']:,}，改了 {r['C']['changed']} 天）")
    good = [f for f, r in out.items() if "C" in r and r["C"]["better"] >= len(r["years"]) - 1 and r["C"]["total"] > r["trial"]["total"]
            and r["C"]["mdd"] <= r["trial"]["mdd"] and len(r["years"]) >= 5]
    print(f"■ 候選（疊加後樣本外至少 n−1 年變好、總點數與回撤都改善、至少 5 年樣本外）：測了 {len(NEW + OLD)} 個 → " + ("、".join(f"{LABEL.get(f, f)}" for f in good) or "沒有"))
    out["_good"] = good
    (DATA / "research" / "tx_regime_factors.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
