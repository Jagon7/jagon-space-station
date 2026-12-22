#!/usr/bin/env python3
"""
波段研究：台股「大漲」之前有什麼共同特徵？＋ Kristjan Kullamägi（Qullamaggie）三招回測
（影片：「保全炒股兩個月賠掉 90%，後來靠這三招把帳戶做到一億」）

資料：data/research/yahoo_adj（上市＋上櫃還原日線 2011 起；只有現在還掛牌的 → 存活者偏差，做多會偏樂觀，所以一律跟「同條件的隨機日子」比）、
      data/research/revenue_hist.json＋data/fund/revenue（月營收 2011 起；M 月營收當成 M+1 月 11 日後才知道）、data/research/yahoo/_TWII.json（加權）、
      data/research/dt_hist（當沖股數 2014 起，只存當沖買進 ≥ 3,000 萬的）、data/strategy/shares.json（發行股數，用現在的）
對象：20 日均成交 ≥ 3,000 萬、股價 ≥ 10 元的普通股；2012 起；三段 2012-18／2019-22／2023+

Part 1　大漲前的共同特徵（事件研究）
  大漲＝之後 60 個交易日內最高收盤比今天收盤高 ≥ 50%（另看 120 日內翻倍）
  每個因子分組，看各組「之後大漲」的機率 ÷ 全體機率（lift；> 1 代表大漲前比較常出現這個特徵），三段都看方向是否一致
  因子（今天收盤就知道）：
    位階：近 60 日漲幅、離 250 日高點多遠、站上 MA50／MA200
    整理：近 15 日高低區間幅度（越小越收斂）、波動收縮 ATR5÷ATR50、量縮 10 日均量÷50 日均量
    突破：今天收盤創 20／60 日新高、今天量÷50 日均量、MA10>MA20>MA50 多頭排列
    EP（重大消息）：今天跳空 ≥ 5% 且量 ≥ 3 倍
    營收（題材／基本面）：最新月營收年增率、年增率加速（減前 3 個月平均）、創 12 個月新高
    大盤：加權 > MA50；規模：市值（發行股數 × 股價）
    散戶：當沖比（2014 起）
Part 2　三招回測（每筆扣成本：做多 0.47%、放空 0.47%＋借券約 0.1%）
  ① Breakout 突破：前 60 日漲 ≥ 30%（強勢股）→ 之後整理 10～40 天、整理區間 ≤ 15%（或 ≤ 1.5×ATR20 倍數）、ATR5 < ATR20（收斂）
     → 收盤突破整理區間高點、量 ≥ 1.5 倍 50 日均量 → 隔天開盤買；停損＝突破那天最低；出場：收盤跌破 MA10／MA20（另測 5 天後先賣一半）
  ② EP（Episodic Pivot）：之前 60 日漲跌在 ±20% 內（沒人注意）→ 跳空 ≥ 5%、量 ≥ 3 倍 50 日均量、收盤 ≥ 開盤
     → 當天收盤買；停損＝當天最低；出場同上；另看「最近 10 天有營收年增 ≥ 30% 公布」（消息面）
  ③ Parabolic Short 拋物線放空：小型股（市值後 50%）5 日漲 ≥ 50% 或 20 日漲 ≥ 100%
     → 第一根收盤跌破前一天最低（轉弱）隔天開盤空；停損＝波段最高；回補：收盤站回 MA10 以上或最多 20 天（台股融券限制：要可券、會遇到強制回補，結果只當參考）
  對照：同樣強勢條件、任意一天買拿 20 天
輸出 data/research/big_move.json；用法：python scripts/research_big_move.py
"""
from __future__ import annotations

import glob
import json
import math
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
PARTS = (("2012-18", "2012", "2019"), ("2019-22", "2019", "2023"), ("2023+", "2023", "2100"))
LONG_COST, SHORT_COST = 0.47, 0.57


def part(d):
    return "2012-18" if d < "2019" else "2019-22" if d < "2023" else "2023+"


def sma(x, n):
    c = np.cumsum(np.insert(x, 0, 0.0))
    out = np.full(len(x), np.nan)
    out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def rolling_max(x, n):
    from numpy.lib.stride_tricks import sliding_window_view
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = sliding_window_view(x, n).max(axis=1)
    return out


def rolling_min(x, n):
    from numpy.lib.stride_tricks import sliding_window_view
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = sliding_window_view(x, n).min(axis=1)
    return out


def load():
    tw = {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    tdays = sorted(tw)
    twc = np.array([tw[d] for d in tdays])
    twma = dict(zip(tdays, sma(twc, 50)))
    rev = json.loads((DATA / "research" / "revenue_hist.json").read_text(encoding="utf-8"))
    for fp in sorted((DATA / "fund" / "revenue").glob("20*.json")):   # 2023/9 起接每月抓的營收（[名稱, 產業, 市場, 當月, 去年同月, ...]）
        doc = json.loads(fp.read_text(encoding="utf-8"))
        rev.setdefault(fp.stem, {}).update({c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4 and v[3]})
    shares = (json.loads((DATA / "strategy" / "shares.json").read_text(encoding="utf-8")) or {}).get("shares", {})
    dt = {}
    for f in glob.glob(str(DATA / "research" / "dt_hist" / "20*.json")):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            dt[d] = {**(v.get("tw") or {}), **(v.get("tp") or {})}
    return tw, twma, rev, shares, dt


G_RT: dict = {}


def rev_feats(rev, code, tdays=None):
    """{生效日: (年增率%, 加速, 創 12 月新高)}；生效日＝截止日（M+1 月 10 日含以後第一個交易日，遇假日順延）的下一個交易日
    （這裡是當天收盤買，截止日當晚才公布的要隔天才算知道；2026-12-22 改，原本寫死 M+1 月 11 日）"""
    import research_revtime as RT
    if tdays is not None and "_DL" not in G_RT:
        G_RT["_DL"] = RT.deadlines(tdays)
        G_RT["days"] = sorted(tdays)
    ms = sorted(m for m in rev if code in rev[m] and rev[m][code] and rev[m][code][0])
    val = {m: rev[m][code][0] for m in ms}
    out = []
    for m in ms:
        y, mo = int(m[:4]), int(m[5:])
        prev = f"{y - 1}-{mo:02d}"
        if prev not in val or val[prev] <= 0:
            continue
        yoy = (val[m] / val[prev] - 1) * 100
        past = []
        for k in range(1, 4):
            yy, mm = (y, mo - k) if mo - k >= 1 else (y - 1, mo - k + 12)
            a, b = f"{yy}-{mm:02d}", f"{yy - 1}-{mm:02d}"
            if a in val and b in val and val[b] > 0:
                past.append((val[a] / val[b] - 1) * 100)
        last12 = [val[x] for x in ms if prev < x < m]
        rec = len(last12) >= 10 and val[m] >= max(last12)
        ny, nm = (y, mo + 1) if mo < 12 else (y + 1, 1)
        eff = RT.effective_day(m, G_RT["days"], G_RT["_DL"]) if "_DL" in G_RT else f"{ny}-{nm:02d}-11"
        out.append((eff, yoy, yoy - st.mean(past) if past else None, rec))
    return out


BINS = {
    "r60": [-99, -10, 0, 10, 30, 60, 999],
    "hi250": [0, 0.7, 0.85, 0.95, 1.0001],
    "rng15": [0, 0.08, 0.12, 0.2, 0.35, 99],
    "atrc": [0, 0.6, 0.8, 1.0, 1.3, 99],
    "vdry": [0, 0.6, 0.8, 1.0, 1.5, 99],
    "vol50": [0, 1, 1.5, 3, 99],
    "yoy": [-999, -10, 10, 30, 100, 99999],
    "yacc": [-999, -20, 0, 20, 99999],
    "mcap": [0, 50, 200, 1000, 1e9],
    "dtr": [-1, 0.001, 20, 40, 60, 101],
}
FLAGS = ["new20", "new60", "align", "ep", "rec", "mkt", "ma50", "ma200", "qbase"]


EPF = []


def main():
    tw, twma, rev, shares, dtmap = load()
    lift = {k: defaultdict(lambda: [0, 0, 0]) for k in list(BINS) + FLAGS}   # (part, bin) -> [n, big50, big100]
    tot = defaultdict(lambda: [0, 0, 0])
    trades = defaultdict(list)
    files = sorted(glob.glob(str(DATA / "research" / "yahoo_adj" / "*.json")))
    for fi, f in enumerate(files):
        j = json.loads(Path(f).read_text(encoding="utf-8"))
        code = j["code"]
        if not (len(code) == 4 and code.isdigit() and code[0] != "0"):
            continue
        R = [r for r in j["d"] if all(r[1:5]) and r[6]]
        if len(R) < 400:
            continue
        D = [r[0] for r in R]
        k = np.array([r[6] / r[4] for r in R])
        o, h, l, c = (np.array([r[i] for r in R]) * k for i in (1, 2, 3, 4))
        raw_c = np.array([r[4] for r in R])
        v = np.array([float(r[5]) for r in R])
        tv = raw_c * v
        ret = np.r_[0, c[1:] / c[:-1] - 1]
        bad = np.abs(ret) > 0.11
        n = len(R)
        ma10, ma20, ma50, ma200 = sma(c, 10), sma(c, 20), sma(c, 50), sma(c, 200)
        tr = np.maximum(h, np.r_[c[0], c[:-1]]) - np.minimum(l, np.r_[c[0], c[:-1]])
        atr5, atr20, atr50 = sma(tr, 5), sma(tr, 20), sma(tr, 50)
        v10, v50 = sma(v, 10), sma(v, 50)
        tv20 = sma(tv, 20)
        hi20, hi60, hi250 = rolling_max(c, 20), rolling_max(c, 60), rolling_max(c, 250)
        h15, l15 = rolling_max(h, 15), rolling_min(l, 15)
        fmax60 = np.full(n, np.nan)
        fmax120 = np.full(n, np.nan)
        rm60 = rolling_max(c, 60)
        rm120 = rolling_max(c, 120)
        fmax60[:n - 60] = rm60[60:]
        fmax120[:n - 120] = rm120[120:]
        rf = rev_feats(rev, code, tw)
        sh = shares.get(code)
        ri = 0
        cur_rev = None
        badwin = np.convolve(bad.astype(int), np.ones(80, int), "full")[:n]   # 近 80 天有沒有壞資料
        for i in range(260, n):
            d = D[i]
            while ri < len(rf) and rf[ri][0] <= d:
                cur_rev = rf[ri]
                ri += 1
            if d < "2012" or badwin[i] or tv20[i] < 3e7 or raw_c[i] < 10:
                continue
            # ---------- Part 1 ----------
            if i < n - 60:
                big50 = fmax60[i] / c[i] >= 1.5
                big100 = i < n - 120 and fmax120[i] / c[i] >= 2.0
                p = part(d)
                fv = {
                    "r60": (c[i] / c[i - 60] - 1) * 100, "hi250": c[i] / hi250[i], "rng15": h15[i] / l15[i] - 1,
                    "atrc": atr5[i] / atr50[i] if atr50[i] else None, "vdry": v10[i] / v50[i] if v50[i] else None,
                    "vol50": v[i] / v50[i] if v50[i] else None,
                    "yoy": cur_rev[1] if cur_rev and cur_rev[0] > D[i - 40] else None,
                    "yacc": cur_rev[2] if cur_rev and cur_rev[0] > D[i - 40] and cur_rev[2] is not None else None,
                    "mcap": sh * raw_c[i] / 1e8 if sh else None,
                    "dtr": (dtmap[d].get(code, 0) / v[i] * 100 if v[i] else None) if d in dtmap else None,
                }
                fl = {"new20": c[i] >= hi20[i - 1] if i else False, "new60": c[i] >= hi60[i - 1], "align": c[i] > ma10[i] > ma20[i] > ma50[i],
                      "ep": o[i] / c[i - 1] - 1 >= 0.05 and v50[i] and v[i] >= 3 * v50[i], "rec": bool(cur_rev and cur_rev[3] and cur_rev[0] > D[i - 40]),
                      "mkt": d in twma and twma[d] == twma[d] and tw[d] > twma[d], "ma50": c[i] > ma50[i], "ma200": c[i] > ma200[i],
                      "qbase": (c[i - 15] / c[i - 75] - 1 >= 0.3) and (h15[i] / l15[i] - 1 <= 0.15) and atr5[i] < atr20[i]}
                t = tot[p]
                t[0] += 1
                t[1] += big50
                t[2] += big100
                for key, x in fv.items():
                    if x is None or x != x:
                        continue
                    b = BINS[key]
                    for bi in range(len(b) - 1):
                        if b[bi] <= x < b[bi + 1]:
                            z = lift[key][(p, bi)]
                            z[0] += 1
                            z[1] += big50
                            z[2] += big100
                            break
                for key, x in fl.items():
                    z = lift[key][(p, bool(x))]
                    z[0] += 1
                    z[1] += big50
                    z[2] += big100
        # ---------- Part 2：策略 ----------
        def simulate(entry_i, entry_px, stop, exit_rule, side=1, maxhold=120, half5=False):
            pos = 1.0
            pnl = 0.0
            for t_ in range(entry_i, min(n, entry_i + maxhold + 1)):
                if t_ > entry_i or side < 0:
                    if side > 0 and l[t_] <= stop:
                        px = min(o[t_], stop)
                        return pnl + pos * (px / entry_px - 1) * 100, t_ - entry_i, "stop"
                    if side < 0 and h[t_] >= stop:
                        px = max(o[t_], stop)
                        return pnl + pos * (entry_px / px - 1) * 100, t_ - entry_i, "stop"
                if half5 and t_ == entry_i + 5 and pos == 1.0:
                    pnl += 0.5 * ((c[t_] / entry_px - 1) * 100 if side > 0 else (entry_px / c[t_] - 1) * 100)
                    pos = 0.5
                    stop = entry_px if side > 0 else stop   # 賣一半後停損移到成本
                m = ma10 if exit_rule == "ma10" else ma20
                if t_ > entry_i and ((side > 0 and c[t_] < m[t_]) or (side < 0 and c[t_] > m[t_])):
                    return pnl + pos * ((c[t_] / entry_px - 1) * 100 if side > 0 else (entry_px / c[t_] - 1) * 100), t_ - entry_i, "ma"
            t_ = min(n - 1, entry_i + maxhold)
            return pnl + pos * ((c[t_] / entry_px - 1) * 100 if side > 0 else (entry_px / c[t_] - 1) * 100), t_ - entry_i, "time"

        last_b = last_e = last_p = -99
        for i in range(260, n - 2):
            d = D[i]
            if d < "2012" or badwin[i] or tv20[i] < 3e7 or raw_c[i] < 10:
                continue
            # ① Breakout
            if i - last_b > 10:
                for L in (10, 20, 40):
                    base_hi, base_lo = h[i - L:i].max(), l[i - L:i].min()
                    if not (c[i - L] / c[i - L - 60] - 1 >= 0.3 if i - L - 60 >= 0 else False):
                        continue
                    if base_hi / base_lo - 1 > 0.15 or not atr5[i - 1] < atr20[i - 1]:
                        continue
                    if c[i] > base_hi and v50[i] and v[i] >= 1.5 * v50[i]:
                        e_i = i + 1
                        for rule, half in (("ma10", False), ("ma20", False), ("ma10", True)):
                            r_ = simulate(e_i, o[e_i], l[i], rule, half5=half)
                            trades[f"B_{rule}{'_half' if half else ''}"].append((d, r_[0] - LONG_COST, r_[1]))
                        last_b = i
                        break
            # 對照：前 60 日漲 ≥ 30% 的強勢股、任一天買拿 20 天（每 5 天抽一次）
            if i % 5 == 0 and c[i] / c[i - 60] - 1 >= 0.3 and i + 21 < n:
                trades["base_strong20"].append((d, (c[i + 20] / o[i + 1] - 1) * 100 - LONG_COST, 20))
            if i % 5 == 0 and i + 21 < n:
                trades["base_all20"].append((d, (c[i + 20] / o[i + 1] - 1) * 100 - LONG_COST, 20))
            # ② EP
            if i - last_e > 20 and abs(c[i - 1] / c[i - 61] - 1) <= 0.2 and o[i] / c[i - 1] - 1 >= 0.05 and v50[i] and v[i] >= 3 * v50[i] and c[i] >= o[i]:
                news = bool(cur_rev_at(rf, d) and cur_rev_at(rf, d)[1] >= 30 and cur_rev_at(rf, d)[0] >= D[i - 10])
                for rule, half in (("ma10", False), ("ma20", False), ("ma10", True)):
                    r_ = simulate(i, c[i], l[i], rule, half5=half)
                    trades[f"EP_{rule}{'_half' if half else ''}"].append((d, r_[0] - LONG_COST, r_[1]))
                    if news:
                        trades[f"EPnews_{rule}{'_half' if half else ''}"].append((d, r_[0] - LONG_COST, r_[1]))
                    if rule == "ma20" and not half:
                        cr = cur_rev_at(rf, d)
                        EPF.append({"d": d, "code": code, "r": r_[0] - LONG_COST, "gap": (o[i] / c[i - 1] - 1) * 100, "vm": v[i] / v50[i],
                                    "day": (c[i] / c[i - 1] - 1) * 100, "risk": (c[i] / l[i] - 1) * 100, "hi250": c[i] / hi250[i],
                                    "lim": c[i] >= raw_c[i - 1] * 1.095 * k[i] / k[i - 1] if k[i - 1] else False,
                                    "yoy": cr[1] if cr and cr[0] > D[i - 40] else None, "rec": bool(cr and cr[3] and cr[0] > D[i - 40]),
                                    "mcap": sh * raw_c[i] / 1e8 if sh else None, "mkt": bool(d in twma and twma[d] == twma[d] and tw[d] > twma[d]),
                                    "dtr": (dtmap[d].get(code, 0) / v[i] * 100) if d in dtmap and v[i] else None, "tv": tv[i] / 1e8})
                last_e = i
            # ③ Parabolic short
            mc = sh * raw_c[i] / 1e8 if sh else None
            if i - last_p > 20 and mc is not None and mc < 100 and (c[i - 1] / c[i - 6] - 1 >= 0.5 or c[i - 1] / c[i - 21] - 1 >= 1.0) and c[i] < l[i - 1]:
                e_i = i + 1
                top = h[i - 20:i + 1].max()
                r_ = simulate(e_i, o[e_i], top, "ma10", side=-1, maxhold=20)
                trades["PS_ma10"].append((d, r_[0] - SHORT_COST, r_[1]))
                last_p = i
        if fi % 300 == 0:
            print(fi, len(files), file=sys.stderr)

    out = {"total": {}, "lift": {}, "trades": {}}
    print("■ Part 1：之後 60 日內漲 ≥ 50% 的機率（lift＝÷全體）")
    for p, t in tot.items():
        out["total"][p] = {"n": t[0], "p50": round(t[1] / t[0] * 100, 2), "p100": round(t[2] / t[0] * 100, 2)}
    print("  全體：" + "｜".join(f"{p} {v['p50']}%（翻倍 {v['p100']}%）" for p, v in sorted(out["total"].items())))
    for key in list(BINS) + FLAGS:
        rows = []
        labels = [f"{BINS[key][b]}～{BINS[key][b + 1]}" for b in range(len(BINS[key]) - 1)] if key in BINS else [False, True]
        for bi, lab in enumerate(labels):
            bk = bi if key in BINS else lab
            cells = {}
            for p in ("2012-18", "2019-22", "2023+"):
                z = lift[key].get((p, bk))
                if z and z[0] >= 200:
                    base = tot[p][1] / tot[p][0]
                    cells[p] = {"n": z[0], "p50": round(z[1] / z[0] * 100, 2), "lift": round(z[1] / z[0] / base, 2) if base else None}
            if cells:
                rows.append({"bin": str(lab), **cells})
        out["lift"][key] = rows
        print(f"  {key}：" + "；".join(f"{r['bin']} " + "/".join(str(r[p]['lift']) if p in r else '—' for p in ('2012-18', '2019-22', '2023+')) for r in rows))
    print("\n■ Part 2：三招回測（每筆淨報酬 %）")
    for name, xs in sorted(trades.items()):
        res = {}
        for lab, a, b in PARTS:
            ys = [x for x in xs if a <= x[0] < b]
            if ys:
                rr = [y[1] for y in ys]
                wins = [y for y in rr if y > 0]
                loss = [y for y in rr if y <= 0]
                res[lab] = {"n": len(ys), "avg": round(st.mean(rr), 2), "med": round(st.median(rr), 2), "win": round(len(wins) / len(rr) * 100),
                            "pf": round(sum(wins) / -sum(loss), 2) if loss and sum(loss) else None, "hold": round(st.mean(y[2] for y in ys), 1),
                            "best": round(max(rr), 1)}
        out["trades"][name] = res
        print(f"  {name}：" + "｜".join(f"{k} {v['avg']:+.2f}%（{v['n']} 筆，勝 {v['win']}%，PF {v['pf']}，持有 {v['hold']} 天）" for k, v in res.items()))
    print("\n■ EP 細分（出場 MA20）")
    out["epSplit"] = {}
    for name, f in (("全部", lambda e: True), ("跳空 5～7%", lambda e: e["gap"] < 7), ("跳空 ≥ 7%", lambda e: e["gap"] >= 7),
                    ("量 3～5 倍", lambda e: e["vm"] < 5), ("量 ≥ 5 倍", lambda e: e["vm"] >= 5), ("收漲停", lambda e: e["lim"]), ("沒收漲停", lambda e: not e["lim"]),
                    ("停損距離 < 5%", lambda e: e["risk"] < 5), ("停損距離 ≥ 8%", lambda e: e["risk"] >= 8),
                    ("離一年高點 5% 內", lambda e: e["hi250"] >= 0.95), ("離一年高點 > 15%", lambda e: e["hi250"] < 0.85),
                    ("營收年增 ≥ 30%", lambda e: (e["yoy"] or -999) >= 30), ("營收年增 < 0", lambda e: e["yoy"] is not None and e["yoy"] < 0),
                    ("營收創 12 月新高", lambda e: e["rec"]),
                    ("★ 離一年高點 5% 內＋沒收漲停", lambda e: e["hi250"] >= 0.95 and not e["lim"]),
                    ("★ 同上＋當沖比 < 40%", lambda e: e["hi250"] >= 0.95 and not e["lim"] and (e["dtr"] or 0) < 40),
                    ("★ 同上＋營收年增 ≥ 0", lambda e: e["hi250"] >= 0.95 and not e["lim"] and (e["dtr"] or 0) < 40 and (e["yoy"] is None or e["yoy"] >= 0)), ("市值 < 50 億", lambda e: e["mcap"] is not None and e["mcap"] < 50),
                    ("市值 ≥ 200 億", lambda e: (e["mcap"] or 0) >= 200), ("大盤 > MA50", lambda e: e["mkt"]), ("大盤 < MA50", lambda e: not e["mkt"]),
                    ("當沖比 ≥ 40%", lambda e: (e["dtr"] or 0) >= 40), ("當沖比 < 20%（有資料）", lambda e: e["dtr"] is not None and e["dtr"] < 20),
                    ("成交 ≥ 5 億", lambda e: e["tv"] >= 5), ("成交 < 2 億", lambda e: e["tv"] < 2)):
        res = {}
        for lab, a, b in PARTS:
            ys = [e["r"] for e in EPF if a <= e["d"] < b and f(e)]
            if len(ys) >= 20:
                res[lab] = (round(st.mean(ys), 2), len(ys), round(sum(y > 0 for y in ys) / len(ys) * 100))
        out["epSplit"][name] = res
        print(f"  {name}：" + "｜".join(f"{k} {v[0]:+.2f}%（{v[1]}，勝 {v[2]}%）" for k, v in res.items()))
    (DATA / "research" / "big_move.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def cur_rev_at(rf, d):
    last = None
    for x in rf:
        if x[0] <= d:
            last = x
        else:
            break
    return last


if __name__ == "__main__":
    main()
