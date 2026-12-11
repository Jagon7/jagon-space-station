#!/usr/bin/env python3
"""
雙動能書（Antonacci《雙動能投資》）附錄 B「絕對動能」：照書的規則重做，並套到台灣投資人（台幣計價）

書的規則（附錄 B，1974～2012 美國資料）：
  - 絕對動能＝資產過去 12 個月報酬 − 同期國庫券報酬（超額報酬）；> 0 持有該資產，≤ 0 改持國庫券，直到再翻正
  - 每月底重新評估；每次轉換扣 20bp（書）；最大回撤用月底資料
  - 回顧期 2～18 個月都測，12 個月最穩（表 B.1、圖 B.1）
  - 套用方式：單一資產（表 B.2）、60/40 股債（表 B.4：每個成分各自判斷絕對動能）、
    平價投組（表 B.6：美股、長期公債、REIT、信用債、黃金 5 種等權，各自判斷絕對動能）
這裡：
  ① 架構核對（美元、跟書同口徑）：^SP500TR、長期公債（VUSTX）、REIT（VGSIX，1996 起）vs ^IRX 國庫券，
     月底訊號、月底成交、每次轉換 20bp；1989～2012（書的期間內，資料到得了的部分）與 2013～2026（書出版後）
  ② 台灣版（台幣計價、SOP 八步驗證）：0050、美股（^SP500TR×匯率＝00646 的原型）、長期美債（TLT×匯率＝00679B）、
     信用債（LQD×匯率＝00720B）、REIT（VNQ×匯率＝00712）、黃金（GLD×匯率＝00635U）
     訊號：月底收盤；成交：下一個台股交易日收盤（美國資產用前一個美國收盤，不偷看）；
     無風險利率：台幣現金報酬當 0（台灣國庫券／定存利率歷史資料這裡沒有＝不知道；實際定存約有利息 → 回測偏保守）；
     敏感度：門檻改用美國國庫券（^IRX）
     成本：bt/costs.py（股票 ETF etf、債券 ETF bond_etf；海外 ETF 在台灣用對應的國內 ETF 下單）
資料：data/research/dm_assets.json（scripts/fetch_dm_assets.py）
用法：python scripts/research_dm_absolute.py [--only 0050,6040,parity6,parity5] [--tables]
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import random
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import Result, Spec, run_pipeline  # noqa: E402
from bt import checks, costs, report  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW = json.loads((ROOT / "data" / "research" / "dm_assets.json").read_text(encoding="utf-8"))

# 台幣版的資產：(名稱, Yahoo 代號, 是否美元計價, 成本鍵, 台灣下單用的 ETF)
ASSETS = {
    "TW": ("台股 0050", "0050.TW", False, "etf", "0050"),
    "US": ("美股 S&P 500", "^SP500TR", True, "etf", "00646"),
    "LT": ("長期美債", "TLT", True, "bond_etf", "00679B"),
    "CR": ("投資級信用債", "LQD", True, "bond_etf", "00720B"),
    "RE": ("美國 REIT", "VNQ", True, "etf", "00712"),
    "AU": ("黃金", "GLD", True, "etf", "00635U"),
    "HY": ("高收益債", "HYG", True, "bond_etf", "（無對應）"),
    "CM": ("商品 GSCI", "GSG", True, "etf", "（無對應）"),
    "EA": ("美國以外 EAFE", "EFA", True, "etf", "（無對應）"),
}
MODES = {
    "0050": {"TW": 1.0},
    "6040": {"TW": 0.6, "LT": 0.4},
    "parity5": {k: 0.2 for k in ("US", "LT", "CR", "RE", "AU")},
    "parity6": {k: 1 / 6 for k in ("TW", "US", "LT", "CR", "RE", "AU")},
}
START = "2010-07-01"   # 0050 還原資料 2009-01 起，回顧期最長測 18 個月


def _clean_all():
    """Yahoo 資料清理沿用 research_dual_momentum.clean（0050 2014 前沒還原 1 拆 4、2009 年初亂跳；TWD=X 單日錯價）"""
    from research_dual_momentum import clean
    return clean({k: {d: a for d, _c, a in v if a and a > 0} for k, v in RAW.items()})


CLEAN = _clean_all()


def _ser(sym):
    return CLEAN[sym]


def _prev(ser_days, ser, d, strict):
    i = (bisect.bisect_left if strict else bisect.bisect_right)(ser_days, d) - 1
    return ser[ser_days[i]] if i >= 0 else None


def build_daily():
    """台股交易日曆上的台幣價值；美國資產／匯率用台股收盤時已知的值（日期 < 當天）"""
    tw = _ser("0050.TW")
    cal = sorted(tw)
    fx = _ser("TWD=X")
    fxd = sorted(fx)
    irx = {d: c for d, c, _a in RAW["^IRX"]}
    irxd = sorted(irx)
    px = {}
    for k, (_n, sym, usd, _c, _e) in ASSETS.items():
        s = _ser(sym)
        sd = sorted(s)
        out = {}
        for d in cal:
            if not usd:
                v = s.get(d)
            else:
                a, f = _prev(sd, s, d, True), _prev(fxd, fx, d, True)
                v = a * f if a and f and sd[0] < d else None
            if v:
                out[d] = v
        px[k] = out
    rf = {d: (_prev(irxd, irx, d, True) or 0) / 100 for d in cal}
    return cal, px, rf


CAL, PX, IRX = build_daily()


def month_end_idx(cal):
    return [i for i in range(len(cal) - 1) if cal[i][:7] != cal[i + 1][:7]]


ME = month_end_idx(CAL)


def _val(k, i):
    """第 i 天的值，缺就往前找（停牌、假日差）"""
    p = PX[k]
    while i >= 0:
        v = p.get(CAL[i])
        if v:
            return v
        i -= 1
    return None


def signal(k, me_pos, lb, rf):
    """第 me_pos 個月底：過去 lb 個月報酬 − 無風險（台幣現金 0 或美國國庫券）> 0 → True"""
    if me_pos - lb < 0:
        return None
    i, j = ME[me_pos], ME[me_pos - lb]
    a, b = _val(k, i), _val(k, j)
    if not a or not b or CAL[j] < min(PX[k]):
        return None
    ex = a / b - 1
    if rf == "irx":
        ex -= sum(IRX[CAL[ME[p]]] / 12 for p in range(me_pos - lb + 1, me_pos + 1))
    return ex > 0


def simulate(weights: dict, lb: int = 12, mom: bool = True, rf: str = "cash0", cost_mult: float = 1.0,
             seed: int | None = None, start: str = START, delay: int = 1, cost_bp: float | None = None):
    """日資料模擬；每月底收盤判斷，delay 天後收盤成交（0＝書的月底收盤成交）；每月再平衡回目標權重。
    cost_bp 給了就用書的「每次轉換 X bp」，否則用 bt/costs.py（買賣各一半）"""
    rnd = random.Random(seed) if seed is not None else None
    on_frac = {}
    if rnd:   # 隨機對照：每個資產每個月隨機進出，進場機率＝原策略該資產的在場比例
        for k in weights:
            sg = [signal(k, p, lb, rf) for p in range(len(ME))]
            sg = [x for x, p in zip(sg, range(len(ME))) if x is not None and CAL[ME[p]] >= start]
            on_frac[k] = sum(sg) / len(sg) if sg else 0.5
    i0 = bisect.bisect_left(CAL, start)
    exec_days = {}
    for p, i in enumerate(ME):
        e = i + delay
        if e < len(CAL) and CAL[e] >= start:
            exec_days[e] = p
    nav, eq, expo, trades = 1.0, {}, {}, []
    hold = {k: 0.0 for k in weights}       # 各資產部位（以 nav 為單位的金額）
    cash = 0.0
    opened = {}                            # 資產: (進場日 index, 進場值)
    started = False
    for i in range(i0, len(CAL)):
        if started:
            for k in hold:
                if hold[k]:
                    a, b = _val(k, i), _val(k, i - 1)
                    if a and b:
                        hold[k] *= a / b
            nav = cash + sum(hold.values())
        if i in exec_days:
            p = exec_days[i]
            tgt = {}
            for k, w in weights.items():
                s = signal(k, p, lb, rf) if mom else True
                if s is None:
                    s = False if mom else True
                if rnd and mom:
                    s = rnd.random() < on_frac[k]
                tgt[k] = w * nav if s and _val(k, i) else 0.0
            if not started and not any(tgt.values()) and not mom:
                continue
            c = 0.0
            for k in weights:
                dv = abs(tgt[k] - hold[k])
                half = (cost_bp / 1e4 / 2 if cost_bp is not None else costs.cost(ASSETS[k][3], cost_mult) / 2)
                if cost_bp is not None and ((hold[k] > 0) != (tgt[k] > 0)):
                    half = cost_bp / 1e4 * cost_mult      # 書：每次轉換（進或出）扣 20bp
                elif cost_bp is not None:
                    half = 0.0                             # 書：月度再平衡不扣成本（註 115）
                c += dv * half
                if hold[k] > 0 and tgt[k] == 0 and k in opened:
                    j0, v0 = opened.pop(k)
                    trades.append({"in": CAL[j0], "out": CAL[i], "code": ASSETS[k][4], "hold": i - j0,
                                   "ret": _val(k, i) / v0 - 1 - (cost_bp * 2 / 1e4 if cost_bp is not None else costs.cost(ASSETS[k][3], cost_mult))})
                if hold[k] == 0 and tgt[k] > 0:
                    opened[k] = (i, _val(k, i))
            hold = dict(tgt)
            nav -= c
            invested = sum(hold.values())
            cash = nav - invested
            started = True
        if started:
            eq[CAL[i]] = nav
            expo[CAL[i]] = sum(hold.values()) / nav if nav else 0
    for k, (j0, v0) in opened.items():   # 還在場上的當作最後一天出場（報告用）
        trades.append({"in": CAL[j0], "out": CAL[-1], "code": ASSETS[k][4], "hold": len(CAL) - 1 - j0, "open": True,
                       "ret": _val(k, len(CAL) - 1) / v0 - 1 - costs.cost(ASSETS[k][3], cost_mult)})
    return eq, trades, expo


# ------------------------------------------------------------------ SOP 規格
def make_spec(mode: str) -> Spec:
    w = MODES[mode]
    names = "、".join(f"{ASSETS[k][0]}（{ASSETS[k][4]}）{v:.0%}" for k, v in w.items())
    title = {"0050": "台股 0050", "6040": "60/40 股債（0050／長期美債）", "parity5": "書中平價投組 5 資產（台幣計）",
             "parity6": "台灣版平價投組 6 資產（加 0050）"}[mode]
    return Spec(
        id=f"dm_abs_{mode}",
        name=f"絕對動能（書附錄 B）・{title}",
        kind="asset",
        hypothesis="時間序列動能：資產過去 12 個月的超額報酬和下個月報酬正相關（Moskowitz、Ooi、Pedersen 2012）；"
                   "趨勢轉負時退到現金，可以避開大部分空頭（書表 B.2、B.7）",
        universe=names,
        entry="每月最後一個交易日收盤：資產過去 12 個月報酬（台幣計）− 無風險 > 0 → 持有（台幣現金當無風險、報酬 0）",
        exit="月底同一個判斷 ≤ 0 → 賣出改放現金，直到再翻正；持有中的資產每月再平衡回目標權重",
        stop="不設停損（書的規則只有月底絕對動能；停損未測）",
        sizing=f"目標權重：{names}；訊號負的那份放現金",
        execution="月底收盤判斷、下一個台股交易日收盤成交；美國資產與匯率用台股收盤時已知的前一個美國收盤",
        data=["data/research/dm_assets.json（Yahoo 還原收盤：0050、^SP500TR、TLT、LQD、VNQ、GLD、TWD=X、^IRX）"],
        start=START,
        is_end="2017-12-31",
        params={"lb": 12, "rf": "cash0"},
        grid={"lb": [6, 9, 12, 15], "rf": ["cash0", "irx"]},
        cost="etf",
        capital_note="一筆資金按目標權重分配；每月再平衡",
        live="未上線（研究）",
        script="scripts/research_dm_absolute.py",
        parts=[("2010-07～2015", "2010-07-01", "2015-12-31"), ("2016～2020", "2016-01-01", "2020-12-31"), ("2021～", "2021-01-01", "2099-12-31")],
        oos_clean=True,
        notes=["規則（12 個月、月底、退到現金）照書 2014 年出版時的設定，沒用台灣資料調過 → 樣本外乾淨",
               "台幣現金報酬當 0（台灣國庫券利率歷史資料沒有）→ 回測偏保守"],
    )


def make_run(mode: str):
    w = MODES[mode]

    def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
        eq, tr, ex = simulate(w, lb=params["lb"], rf=params["rf"], cost_mult=cost_mult, seed=seed)
        return Result(eq=eq, trades=tr, expo=ex)
    return run


def data_check() -> tuple[str, str]:
    ser = {ASSETS[k][4]: [[d, v] for d, v in sorted(PX[k].items())] for k in ("TW", "US", "LT", "CR", "RE", "AU")}
    return checks.fmt(checks.series_check(ser)), "ETF／指數，沒有個股存活者偏差；但美國資產是事後挑出來的大類（書也一樣）"


# ------------------------------------------------------------------ 書的表格（月資料口徑）
def monthly_stats(eq: dict, rf_m: dict | None = None) -> dict:
    """書的口徑：月底資料；年化報酬（複利）、年化標準差（月×√12）、夏普（月超額報酬平均×12 ÷ 年化標準差）、月底最大回撤、獲利月份 %"""
    ds = sorted(eq)
    me = [d for i, d in enumerate(ds) if i == len(ds) - 1 or ds[i + 1][:7] != d[:7]]
    v = [eq[d] for d in me]
    r = [v[i] / v[i - 1] - 1 for i in range(1, len(v))]
    if len(r) < 12:
        return {}
    ex = [x - (rf_m.get(me[i + 1][:7], 0) if rf_m else 0) for i, x in enumerate(r)]
    sd = st.pstdev(r) * math.sqrt(12)
    peak, mdd = v[0], 0.0
    for x in v:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    yrs = len(r) / 12
    return {"ann": ((v[-1] / v[0]) ** (1 / yrs) - 1) * 100, "sd": sd * 100, "sharpe": (st.mean(ex) * 12 / sd) if sd else None,
            "mdd": mdd * 100, "pos": sum(x > 0 for x in r) / len(r) * 100, "from": me[0][:7], "to": me[-1][:7]}


def us_check() -> list[str]:
    """① 架構核對：美元、書的口徑（月底成交、每次轉換 20bp、國庫券當無風險）"""
    irx = {d[:7]: c for d, c, _a in RAW["^IRX"]}
    sers = {"美股 S&P 500 TR": _ser("^SP500TR"), "長期公債（VUSTX）": _ser("VUSTX"), "REIT（VGSIX）": _ser("VGSIX")}
    L = []
    for per, a, b in (("1989～2012（書的期間內）", "1989-01", "2012-12"), ("2013～2026（書出版後）", "2013-01", "2026-11")):
        L += [f"**{per}**", "", "| 資產 | 年化報酬 | 年化標準差 | 夏普 | 最大回撤 | 獲利月份 | 書（1974～2012） |", "|---|---|---|---|---|---|---|"]
        book = {"美股 S&P 500 TR": ("12.26／11.57／0.55／−22.90／75", "11.62／15.74／0.37／−50.65／61"),
                "長期公債（VUSTX）": ("10.08／8.43／0.52／−12.92／77", "9.74／10.54／0.39／−20.08／61"),
                "REIT（VGSIX）": ("14.16／11.74／0.69／−19.97／75", "14.74／17.25／0.50／−68.30／62")}
        for nm, s in sers.items():
            me = {}
            for d in sorted(s):
                me[d[:7]] = s[d]
            ms = [m for m in sorted(me) if a <= m <= b or (m < a and m >= f"{int(a[:4]) - 1}{a[4:]}")]
            if len(ms) < 14:
                continue
            # 月資料回測：月底判斷、月底成交（書的假設）
            nav_m, nav_b, in_mkt, eqm, eqb = 1.0, 1.0, False, {}, {}
            first = True
            for t in range(12, len(ms)):
                m = ms[t]
                if m < a:
                    continue
                if not first:
                    r = me[m] / me[ms[t - 1]] - 1
                    nav_b *= 1 + r
                    nav_m *= (1 + r) if in_mkt else (1 + irx.get(ms[t - 1], 0) / 100 / 12)
                ex = me[ms[t]] / me[ms[t - 12]] - 1 - sum(irx.get(ms[q], 0) / 100 / 12 for q in range(t - 11, t + 1))
                want = ex > 0
                if want != in_mkt and not first:
                    nav_m *= 1 - 0.002
                in_mkt = want if not first else want
                first = False
                eqm[m + "-28"], eqb[m + "-28"] = nav_m, nav_b
            rfm = {m: irx.get(m, 0) / 100 / 12 for m in ms}
            # monthly_stats 用的 rf 要對齊「該月」報酬 → 用上個月底的殖利率
            rfm2 = {ms[t]: rfm.get(ms[t - 1], 0) for t in range(1, len(ms))}
            for lab, e, bk in (("絕對動能", eqm, book[nm][0]), ("無動能", eqb, book[nm][1])):
                x = monthly_stats(e, rfm2)
                if x:
                    L.append(f"| {nm} {lab} | {x['ann']:+.2f}% | {x['sd']:.2f}% | {x['sharpe']:.2f} | {x['mdd']:.1f}% | {x['pos']:.0f}% | {bk if per.startswith('1989') else '—'} |")
        L.append("")
    return L


def tw_tables() -> list[str]:
    """② 台幣版的表 B.1（回顧期）、B.2（單一資產）、B.4（60/40）、B.6（平價）"""
    L = ["### 表 B.1 台幣版：回顧期 2～18 個月的夏普（月資料口徑，2010-07～2026-11）", "",
         "| 資產 | " + " | ".join(f"{m}" for m in (18, 16, 14, 12, 10, 8, 6, 4, 2)) + " |", "|---" * 10 + "|"]
    for k in ("TW", "US", "EA", "LT", "CR", "HY", "RE", "CM", "AU"):
        row = []
        for lb in (18, 16, 14, 12, 10, 8, 6, 4, 2):
            eq, _t, _x = simulate({k: 1.0}, lb=lb)
            x = monthly_stats(eq)
            row.append(f"{x['sharpe']:.2f}" if x else "—")
        best = max((float(v), i) for i, v in enumerate(row) if v != "—") if any(v != "—" for v in row) else None
        if best:
            row[best[1]] = f"**{row[best[1]]}**"
        L.append(f"| {ASSETS[k][0]} | " + " | ".join(row) + " |")
    L += ["", "### 表 B.2 台幣版：12 個月絕對動能 vs 買進持有（2010-07～2026-11，扣成本）", "",
          "| 資產 | 年化報酬 | 年化標準差 | 夏普 | 最大回撤 | 獲利月份 | 在場比例 |", "|---|---|---|---|---|---|---|"]
    for k in ("TW", "US", "EA", "LT", "CR", "HY", "RE", "CM", "AU"):
        for lab, mom in (("絕對動能", True), ("無動能", False)):
            eq, _t, ex = simulate({k: 1.0}, mom=mom)
            x = monthly_stats(eq)
            if x:
                on = st.mean(ex.values()) * 100 if ex else 0
                L.append(f"| {ASSETS[k][0]} {lab} | {x['ann']:+.2f}% | {x['sd']:.2f}% | {x['sharpe']:.2f} | {x['mdd']:.1f}% | {x['pos']:.0f}% | {on:.0f}% |")
    L += ["", "### 表 B.4／B.6 台幣版：投組（2010-07～2026-11，扣成本）", "",
          "| 投組 | 年化報酬 | 年化標準差 | 夏普 | 最大回撤 | 獲利月份 | 平均在場 |", "|---|---|---|---|---|---|---|"]
    for mode, nm in (("0050", "0050"), ("6040", "60/40（0050／長期美債）"), ("parity5", "書中平價 5 資產"), ("parity6", "台灣版平價 6 資產")):
        for lab, mom in (("絕對動能", True), ("無動能", False)):
            eq, _t, ex = simulate(MODES[mode], mom=mom)
            x = monthly_stats(eq)
            on = st.mean(ex.values()) * 100 if ex else 0
            L.append(f"| {nm} {lab} | {x['ann']:+.2f}% | {x['sd']:.2f}% | {x['sharpe']:.2f} | {x['mdd']:.1f}% | {x['pos']:.0f}% | {on:.0f}% |")
    L += ["", "### 表 B.7 台灣版：加權指數（不含息）1998～2026，12 個月絕對動能 vs 買進持有（書的口徑：月底收盤判斷並成交；每次轉換扣 etf 成本；退出時現金報酬當 0，1998～2008 台灣定存利率 2～5% 沒算進去 → 絕對動能被低估）", ""]
    L += taiex_long()
    L += ["", "### 敏感度：成交時點與門檻（12 個月、扣成本，月資料口徑夏普／最大回撤）", "",
          "| 投組 | 月底收盤成交（書） | 隔一個交易日收盤（本回測） | 門檻改美國國庫券 |", "|---|---|---|---|"]
    for mode in ("0050", "6040", "parity6"):
        cells = []
        for kw in ({"delay": 0}, {"delay": 1}, {"rf": "irx"}):
            eq, _t, _x = simulate(MODES[mode], **kw)
            x = monthly_stats(eq)
            cells.append(f"{x['sharpe']:.2f}／{x['mdd']:.1f}%")
        L.append(f"| {mode} | " + " | ".join(cells) + " |")
    return L


def taiex_long() -> list[str]:
    """0050 還原資料只到 2009；要看 2000、2008 空頭只能用加權指數（價格指數、不含股利，買進持有和絕對動能都少算約每年股利）"""
    t = CLEAN["^TWII"]
    me = {}
    for d in sorted(t):
        me[d[:7]] = (d, t[d])
    ms = sorted(me)
    c = costs.cost("etf")
    nav_m, nav_b, on, eqm, eqb, sw = 1.0, 1.0, None, {}, {}, 0
    for i in range(12, len(ms)):
        if on is not None:
            r = me[ms[i]][1] / me[ms[i - 1]][1] - 1
            nav_b *= 1 + r
            nav_m *= (1 + r) if on else 1
        want = me[ms[i]][1] / me[ms[i - 12]][1] - 1 > 0
        if on is not None and want != on:
            nav_m *= 1 - c / 2
            sw += 1
        on = want
        eqm[me[ms[i]][0]], eqb[me[ms[i]][0]] = nav_m, nav_b
    L = ["| 期間 | 絕對動能 年化／夏普／最大回撤 | 買進持有 年化／夏普／最大回撤 |", "|---|---|---|"]
    for a, b in (("1998-07", "2026-11"), ("1998-07", "2009-12"), ("2010-01", "2026-11")):
        x = monthly_stats({d: v for d, v in eqm.items() if a <= d[:7] <= b})
        y = monthly_stats({d: v for d, v in eqb.items() if a <= d[:7] <= b})
        L.append(f"| {a}～{b} | {x['ann']:+.1f}%／{x['sharpe']:.2f}／{x['mdd']:.1f}% | {y['ann']:+.1f}%／{y['sharpe']:.2f}／{y['mdd']:.1f}% |")
    L += ["", f"轉換次數 {sw} 次（{len(eqm) / 12:.0f} 年）", "", "大空頭（月底高點到低點）：", "",
          "| 空頭 | 買進持有 | 絕對動能 |", "|---|---|---|"]
    for nm, a, b in (("2000 網路泡沫", "2000-02", "2001-09"), ("2008 金融海嘯", "2007-10", "2008-11"), ("2011 歐債", "2011-02", "2011-12"),
                     ("2015 股災", "2015-04", "2015-08"), ("2018 十月", "2018-01", "2018-12"), ("2020 疫情", "2020-01", "2020-03"),
                     ("2022 升息", "2022-01", "2022-10")):
        ks = [d for d in sorted(eqb) if a <= d[:7] <= b]
        if len(ks) < 2:
            continue
        pre = [d for d in sorted(eqb) if d[:7] < a][-1:]
        ks = pre + ks
        L.append(f"| {nm}（{a}～{b}） | {(eqb[ks[-1]] / eqb[ks[0]] - 1) * 100:+.1f}% | {(eqm[ks[-1]] / eqm[ks[0]] - 1) * 100:+.1f}% |")
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="0050,6040,parity5,parity6")
    ap.add_argument("--tables", action="store_true", help="只印書的對照表")
    x = ap.parse_args()
    extra = ["", "## 附錄：照書（附錄 B）重做的表", "", "### ① 架構核對（美元、書的口徑：月底成交、每次轉換 20bp、國庫券當無風險）", ""] + us_check() + [""] + tw_tables()
    (ROOT / "docs" / "research").mkdir(parents=True, exist_ok=True)
    (ROOT / "data" / "research" / "dm_absolute_tables.md").write_text("\n".join(extra), encoding="utf-8")
    print("\n".join(extra))
    if x.tables:
        return
    for mode in x.only.split(","):
        spec = make_spec(mode)
        out = run_pipeline(spec, make_run(mode), n_random=5, walk_forward=False)
        dc, sv = data_check()
        md = report.build(out, conclusion=CONCL.get(mode, "（待補）"), optimizations=OPT.get(mode, []),
                          application=APP.get(mode, "（待補）"), cases=CASES.get(mode), data_check=dc, survivorship=sv)
        print(report.save(out, md + "\n" + "\n".join(extra)))


_COMMON_OPT = [
    ("回顧期 2～18 個月（書表 B.1）", "見附錄表 B.1：台幣版沒有一致最好的回顧期，12 個月不是最好也不是最差"),
    ("回顧期 6／9／12／15（SOP 參數鄰近）", "見第 4 節；15 個月略好，但差距在雜訊內，照書維持 12"),
    ("門檻：台幣現金 0 vs 美國國庫券", "國庫券門檻全部變差（台幣投資人退場拿的是台幣現金，不該用美國利率當門檻）"),
    ("月底收盤成交（書）vs 隔一個交易日收盤", "隔一天成交夏普少 0.02～0.04，影響小"),
    ("成本加倍", "幾乎沒影響（一年轉換 1～4 次）"),
    ("加權指數 1998～2026 長期測試（含 2000、2008 空頭）", "大空頭損失砍半（2000 −63%→−21%、2008 −53%→−29%、2022 −29%→−9%），但 V 型急跌（2011、2020）躲不掉，全期報酬變低"),
    ("美元版架構核對（1989～2012 書的期間）", "美股夏普 0.43→0.69、回撤 −51%→−16%，方向和書表 B.2 一致；2013 年後美股反而變差（0.89→0.72）"),
    ("退場改抱短債 ETF（現金有利息）", "未測（台灣短期利率歷史資料沒有）"),
    ("和相對動能合併（完整 GEM）", "已有 research_dual_momentum.py（資產類別 GEM）；這份只測附錄 B 的單純絕對動能"),
    ("用週資料或 200 日均線取代 12 個月報酬", "未測"),
]
CONCL = {
    "0050": "照書附錄 B 的 12 個月絕對動能套在 0050（台幣、2010-07～2026-11）：年化 +12.5%、夏普 0.77、回撤 −28%，"
            "買進持有 0050 同期年化約 +15%、回撤約 −29%（月底口徑）→ **報酬變少、回撤沒少多少，不建議單獨用來取代抱 0050**。"
            "它真正有用的是長空頭：加權指數 2000、2008、2022 三次大空頭的損失都砍半以上；但 2010 年後台股多是 V 型回檔，躲不掉又買回來比較貴。"
            "建議當「長空頭保險」：0050 12 個月報酬轉負時減碼，而不是全進全出的主策略。",
    "6040": "60% 0050＋40% 長期美債（台幣）各自用 12 個月絕對動能：年化 +7.4%、夏普 0.68、回撤 −19.5%；不加動能的 60/40 年化約 +10%、回撤約 −26%。"
            "回撤少了，但報酬少更多，而且沒贏隨機進出 → **不建議**。長期美債 2013 年後是空頭（台幣計），這個組合吃虧最大。",
    "parity5": "書中平價 5 資產（美股、長期公債、REIT、信用債、黃金，台幣計各 20%）＋各自絕對動能：年化 +4.6%、夏普 0.44（日資料）、回撤 −19.7%；"
               "不加動能的平價投組同期報酬更高、夏普也更高，而且策略沒贏隨機進出 → **在台幣 2010～2026 不成立**。"
               "書中 1974～2012 夏普 1.06 主要來自 1970 年代通膨和 2000、2008 兩次長空頭，這段期間沒有。",
    "parity6": "台灣版平價 6 資產（再加 0050，各 1/6）＋各自絕對動能：年化 +6.1%、夏普 0.61（日資料）、回撤 −20%；不加動能的同組合報酬、夏普都更高，"
               "且沒贏隨機進出 → **不建議用動能進出**。這 6 種資產「等權、每月再平衡、不加動能」本身就是不錯的低波動配置（月資料夏普約 1.05、回撤約 −13%）。",
}
OPT = {m: _COMMON_OPT for m in MODES}
APP = {m: "每月最後一個交易日收盤後算：每個資產過去 12 個月（台幣計、含息）報酬 > 0 → 下個交易日持有（台灣掛牌對應：0050、00646、00679B、00720B、00712、00635U），"
          "≤ 0 → 賣掉放現金或短期定存；每月再平衡回目標權重。目前未上線；要上線會在月底前一天 Telegram 預告各資產的訊號。" for m in MODES}
CASES = {m: ["2000-02～2001-09 加權指數 −63%，絕對動能 −21%", "2007-10～2008-11 加權指數 −53%，絕對動能 −29%",
             "2020-01～2020-03 加權指數 −19%，絕對動能 −19%（跌太快，12 個月報酬還沒轉負）", "2022-01～2022-10 加權指數 −29%，絕對動能 −9%"] for m in MODES}

if __name__ == "__main__":
    main()
