#!/usr/bin/env python3
"""
雙動能（Gary Antonacci《雙動能投資 Dual Momentum Investing》，2014）回測：資產類別版

書中 GEM（Global Equities Momentum，全球股票動能）規則，每月底檢查一次：
  1. 絕對動能：美股（S&P 500）過去 12 個月報酬 > 美國國庫券（T-bill）過去 12 個月報酬？
       否 → 下個月全部改持有美國綜合債券（Barclays Aggregate）
  2. 相對動能：是 → 美股和美國以外股票（MSCI ACWI ex-US）比過去 12 個月報酬，持有較強的一個
  （書中 1974～2013：GEM 年化 17.43%、標準差 12.64%、夏普 0.87、最大回撤 −22.72%，未扣成本）

這裡測：
  A. 原版（美元）：S&P500 總報酬（^SP500TR）、美國以外（EFA；2008 起也可 ACWX）、債券（AGG／IEF）、T-bill（^IRX 殖利率）
     → 書出版後 2014～2026 是真正的樣本外
  B. 台灣投資人版（台幣計價）：台股（0050 還原；2009 以前用加權指數＋估計股利沒有，只用 2009 起）、
     美股（^SP500TR × 美元匯率）、美國以外（EFA × 匯率）、債券（IEF／TLT × 匯率）；
     可在台灣買的對應 ETF：0050（或 006208）、00646（S&P 500）、00679B（美債 20 年＝TLT）
執行：月底收盤算訊號；delay=0 是書中假設（月底收盤就換），delay=1 是隔一個交易日收盤換（實際做得到）
成本：每次換資產 0.27%（ETF 手續費 0.1425%×6 折×2＋ETF 證交稅 0.1%）
資料：data/research/dm_assets.json（scripts/fetch_dm_assets.py）
輸出：data/research/dual_momentum_assets.json；用法：python scripts/research_dual_momentum.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import strat_metrics  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "data" / "research" / "dm_assets.json"
OUT = ROOT / "data" / "research" / "dual_momentum_assets.json"
COST = 0.0027


def load():
    raw = json.loads(SRC.read_text(encoding="utf-8"))
    out = {k: {d: a for d, _c, a in v if a} for k, v in raw.items()}
    return clean(out)


def clean(raw: dict) -> dict:
    """Yahoo 資料清理（2026-12 檢查發現）：
    - TWD=X 有單日錯價（2011-10-24 1.80、2014-12-31 3.67）→ 匯率 <20 或 >40 的丟掉
    - 0050.TW 2014-01-02 以前沒做 2025 年 1 拆 4 還原（價格高 4 倍）→ 以前全部 ÷ 前後收盤比
    - 0050.TW 2009 年初報價亂跳、少數日還原錯 → 當天報酬和加權指數差 >4% 的，改用加權指數當天報酬
    """
    raw["TWD=X"] = {d: v for d, v in raw["TWD=X"].items() if 20 < v < 40}
    z, t = raw["0050.TW"], raw["^TWII"]
    ks = sorted(z)
    fixed, prev_d, prev_v = {}, None, None
    for d in ks:
        v = z[d]
        if prev_d is None:
            fixed[d] = v
        else:
            r = v / z[prev_d]
            if prev_d in t and d in t:
                rt = t[d] / t[prev_d]
                if abs(r / rt - 1) > 0.04:
                    r = rt
            fixed[d] = prev_v * r
        prev_d, prev_v = d, fixed[d]
    # 以最新價格為準重新定錨
    k = z[ks[-1]] / fixed[ks[-1]]
    raw["0050.TW"] = {d: v * k for d, v in fixed.items()}
    return raw


def ffill(series: dict, cal: list[str]) -> dict:
    out, last = {}, None
    ks = sorted(series)
    j = 0
    for d in cal:
        while j < len(ks) and ks[j] <= d:
            last = series[ks[j]]
            j += 1
        if last is not None:
            out[d] = last
    return out


def twd(px: dict, fx: dict, cal: list[str]) -> dict:
    a, f = ffill(px, cal), ffill(fx, cal)
    return {d: a[d] * f[d] for d in cal if d in a and d in f}


def month_ends(cal: list[str]) -> list[str]:
    return [d for i, d in enumerate(cal) if i + 1 == len(cal) or cal[i + 1][:7] != d[:7]]


def tbill_12m(irx: dict, cal: list[str]) -> dict:
    """過去 12 個月國庫券報酬 ≈ 這 12 個月 ^IRX 殖利率平均（%/年）"""
    f = ffill(irx, cal)
    out, buf = {}, []
    for d in cal:
        if d in f:
            buf.append((d, f[d]))
        cut = f"{int(d[:4]) - 1}{d[4:]}"
        while buf and buf[0][0] <= cut:
            buf.pop(0)
        if buf:
            out[d] = sum(v for _, v in buf) / len(buf) / 100
    return out


def backtest(assets: dict, cal: list[str], rule, lb: int = 12, delay: int = 0, start: str | None = None, end: str | None = None):
    """assets：{名稱: {日期: 價格}}（已對齊 cal）；rule(ret12: dict, d) → 要持有的資產名稱"""
    me = month_ends(cal)
    idx = {d: i for i, d in enumerate(cal)}
    sig = {}
    for k, d in enumerate(me):
        if k < lb:
            continue
        p = me[k - lb]
        r = {n: s[d] / s[p] - 1 for n, s in assets.items() if d in s and p in s}
        sig[d] = rule(r, d)
    eq, v, hold, trades, cur = {}, 1.0, None, [], None
    switch_at = {}
    for d, a in sig.items():
        i = idx[d] + delay
        if i < len(cal):
            switch_at[cal[i]] = a
    prev = None
    for d in cal:
        if (start and d < start) or (end and d > end):
            prev = d
            continue
        if hold and prev and prev in assets[hold] and d in assets[hold]:
            v *= assets[hold][d] / assets[hold][prev]
        if d in switch_at and switch_at[d] != hold:
            if hold is not None:
                v *= 1 - COST / 2
                trades.append({"in": cur[0], "out": d, "ret": v / cur[1] - 1, "asset": hold})
            hold = switch_at[d]
            if hold is not None:
                v *= 1 - COST / 2
                cur = (d, v / (1 - COST / 2))
        if hold is not None or eq:
            eq[d] = v
        prev = d
    if hold is not None and cur:
        trades.append({"in": cur[0], "out": cal[-1], "ret": v / cur[1] - 1, "asset": hold, "open": True})
    return eq, trades


def summary(eq: dict, trades: list[dict]) -> dict:
    r = strat_metrics.report(eq, trades)
    r["time"] = {}
    for t in trades:
        r["time"][t["asset"]] = r["time"].get(t["asset"], 0) + 1
    return r


def main():
    raw = load()
    out = {}

    # ---------- A. 原版（美元） ----------
    us_cal = sorted(set(raw["^SP500TR"]) & set(raw["IEF"]))
    A = {"US": ffill(raw["^SP500TR"], us_cal), "INTL": ffill(raw["EFA"], us_cal), "BOND": ffill(raw["AGG"], us_cal),
         "IEF": ffill(raw["IEF"], us_cal)}
    tb = tbill_12m(raw["^IRX"], us_cal)

    def gem(bond="BOND"):
        def rule(r, d):
            if "US" not in r or d not in tb:
                return None
            if r["US"] <= tb[d]:
                return bond if bond in r else "IEF"
            return "US" if r["US"] >= r.get("INTL", -9) else "INTL"
        return rule
    res = {}
    for name, rule in (("GEM", gem()), ("GEM_IEF", gem("IEF")),
                       ("US_only_abs", lambda r, d: ("US" if r.get("US", -9) > tb.get(d, 9) else "BOND") if "US" in r else None),
                       ("BH_US", lambda r, d: "US"), ("BH_INTL", lambda r, d: "INTL")):
        for lab, s, e in (("2004-2026", "2004-10-01", None), ("2004-2013", "2004-10-01", "2013-12-31"), ("2014-2026", "2014-01-01", None)):
            eq, tr = backtest(A, us_cal, rule, start=s, end=e)
            res[f"{name}|{lab}"] = summary(eq, tr)
    out["A_usd"] = res

    # ---------- B. 台灣投資人版（台幣） ----------
    tw_cal = sorted(d for d in raw["0050.TW"] if d >= "2009-01-01" and d in raw["^TWII"])
    fx = raw["TWD=X"]
    B = {"TW": ffill(raw["0050.TW"], tw_cal), "US": twd(raw["^SP500TR"], fx, tw_cal), "INTL": twd(raw["EFA"], fx, tw_cal),
         "IEF": twd(raw["IEF"], fx, tw_cal), "TLT": twd(raw["TLT"], fx, tw_cal), "AGG": twd(raw["AGG"], fx, tw_cal),
         "CASH": {d: 1.0 for d in tw_cal}}
    tbt = tbill_12m(raw["^IRX"], tw_cal)
    resb = {}

    def tw_rule(cands, bond, thr="tbill", abs_on="best"):
        def rule(r, d):
            if any(c not in r for c in cands):
                return None
            best = max(cands, key=lambda c: r[c])
            ref = r[best] if abs_on == "best" else r["TW"]
            h = tbt.get(d, 0) if thr == "tbill" else 0.0
            return best if ref > h else bond
        return rule
    variants = {
        "TW_US→IEF": tw_rule(["TW", "US"], "IEF"), "TW_US→TLT": tw_rule(["TW", "US"], "TLT"),
        "TW_US→CASH": tw_rule(["TW", "US"], "CASH"), "TW_US_INTL→IEF": tw_rule(["TW", "US", "INTL"], "IEF"),
        "TW→IEF": tw_rule(["TW"], "IEF"), "TW→CASH": tw_rule(["TW"], "CASH"),
        "TW_US→IEF_thr0": tw_rule(["TW", "US"], "IEF", thr="zero"),
        "TW_US→IEF_absTW": tw_rule(["TW", "US"], "IEF", abs_on="TW"),
        "BH_TW": lambda r, d: "TW", "BH_US": lambda r, d: "US",
        "BH_60_40": None,
    }
    for name, rule in variants.items():
        for lb in ((12,) if name.startswith("BH") else (6, 9, 12)):
            for delay in ((0,) if name.startswith("BH") else (0, 1)):
                for lab, s, e in (("2010-2026", "2010-01-01", None), ("2010-2017", "2010-01-01", "2017-12-31"), ("2018-2026", "2018-01-01", None)):
                    if rule is None:   # 0050 60%＋IEF 40%，每月再平衡
                        eq, v, prev = {}, 1.0, None
                        for d in tw_cal:
                            if d < s or (e and d > e):
                                continue
                            if prev:
                                v *= 0.6 * B["TW"][d] / B["TW"][prev] + 0.4 * B["IEF"][d] / B["IEF"][prev]
                            eq[d] = v
                            prev = d
                        resb[f"{name}|lb{lb}|d{delay}|{lab}"] = summary(eq, [])
                        continue
                    eq, tr = backtest(B, tw_cal, rule, lb=lb, delay=delay, start=s, end=e)
                    resb[f"{name}|lb{lb}|d{delay}|{lab}"] = summary(eq, tr)
    out["B_twd"] = resb
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=0, default=str), encoding="utf-8")

    def line(k, r):
        return (f"{k:42s} 年化 {r.get('cagr', 0):6.1f}%  夏普 {r.get('sharpe', 0):5.2f}  DD {r.get('mdd', 0):6.1f}%  "
                f"最長DD {r.get('mddDays', 0):4d}天  換 {(r.get('trades') or {}).get('n', 0):3d}次  {r.get('time')}")
    for k, r in res.items():
        print(line(k, r))
    print()
    for k, r in resb.items():
        print(line(k, r))


if __name__ == "__main__":
    main()
