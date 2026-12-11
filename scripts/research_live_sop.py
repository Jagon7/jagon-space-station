#!/usr/bin/env python3
"""
上線中的策略搬進制式流程（docs/BACKTEST_SOP.md）：用 research_scorecard 的「線上同一套規則」重建逐筆交易，
包成 bt.Spec ＋ run()，跑八步驗證 → docs/research/<id>.md、data/research/registry.json

  當沖空單：g85、dtFade、luLock、gWeak（隔天開盤空、收盤補、停損昨收 +7.5%）
  盤中：exhaust（早盤力竭）
  波段：exdiv（除息黑K空 4 天）、newHigh（新高法 11 天）、theme（族群點火 120 天）、bottom（抄底 20 天）
  台指期：txTrial（試行規則）、txRegime、txNight、txRebound

隨機對照：
  個股類 → 同一天、同樣的進場時點，股票改成當天隨機一檔（同樣的方向、持有天數、成本）
  指數類（族群點火、抄底）→ 隨機日期買加權指數，持有天數一樣
  台指期 → 同樣的日子、同樣的點數大小，方向隨機
  早盤力竭 → 未測（要 1 分 K 的隨機進場，還沒做）
用法：python scripts/research_live_sop.py [策略…]   （不給＝全部）
"""
from __future__ import annotations

import random
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as SC  # noqa: E402
from bt import Result, Spec, checks, report, run_pipeline  # noqa: E402

DT_DATA = ["data/research/yahoo_adj（原始日線 2012 起，只有現在還掛牌的股票）", "data/strategy/daytrade_params.json（目前參數）"]
DT_EXEC = "訊號日收盤決定、隔天開盤空、收盤補；停損昨收 +7.5%（盤中碰到用停損價）；開盤跳空 ≥ 停損或 ≤ −9.5% 不做"
SV = "只有現在還掛牌的股票（沒有下市股）→ 有存活者偏差；歷史處置股、暫停先賣後買、券源、盤中滑價沒辦法重現"


_BYDAY = None


def byday():
    global _BYDAY
    if _BYDAY is None:
        _BYDAY = SC.by_day()
    return _BYDAY


# ------------------------------------------------------------------ 共用：每日損益 → Result
def _pnl_result(trades: list[dict], byd: dict, days: list[str]) -> Result:
    trades.sort(key=lambda x: x["in"])
    if not trades:
        return Result(pnl={d: 0.0 for d in days[-30:]}, capital=100.0, trades=[])
    first = trades[0]["in"]
    alld = [x for x in days if x >= first]
    per = sorted(len(v) for v in byd.values() if v)
    cap = per[int(len(per) * 0.9)] if per else 1
    return Result(pnl={d: sum(byd.get(d, [])) for d in alld}, capital=100.0 * cap, trades=trades,
                  extra={"capUnits": cap, "perDayAvg": st.mean(per) if per else 0, "perDayMax": max(per) if per else 0})


# ------------------------------------------------------------------ 當沖空單
_SIG: dict = {}


def _sigs(name: str, params: dict):
    key = (name, repr(sorted(params.items())))
    if key not in _SIG:
        P = {name: params}
        f = {"g85": SC.sig_g85, "dtFade": SC.sig_dtfade, "luLock": SC.sig_lulock, "gWeak": SC.sig_gweak}[name]
        r = f(P)
        _SIG[key] = r if isinstance(r, tuple) else (r, None)
    return _SIG[key]


def dt_run(name: str):
    def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
        sigs, since = _sigs(name, params)
        rnd = random.Random(seed) if seed is not None else None
        byday_ = byday() if rnd else None
        extra = SC.DT_COST * (cost_mult - 1)
        trades, byd = [], defaultdict(list)
        for t, c, i, lo, hi in sigs:
            if since and t < since:
                continue
            if rnd:
                c, i = rnd.choice(byday_[t])
            d = SC.px()[c]
            r = SC.short(d, i, lo, hi)
            if r is None:
                continue
            ret = r[0] - extra
            d1 = d[i + 1][0]
            trades.append({"in": d1, "out": d1, "ret": ret / 100, "hold": 0, "code": c, "stopped": r[1]})
            byd[d1].append(ret)
        return _pnl_result(trades, byd, SC.all_days())
    return run


# ------------------------------------------------------------------ 早盤力竭（盤中）
_EX: dict = {}


def ex_run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
    if seed is not None:
        raise NotImplementedError("要 1 分 K 的隨機進場，還沒做")
    k = params["last"]
    if k not in _EX:
        SC.EX_LAST = k
        _EX[k] = SC.exhaust_trades()
    trades, byd = [], defaultdict(list)
    for d, c, r, stopped in _EX[k]:
        ret = r - SC.DT_COST * (cost_mult - 1)
        trades.append({"in": d, "out": d, "ret": ret / 100, "hold": 0, "code": c, "stopped": stopped})
        byd[d].append(ret)
    days = sorted(byd)
    return _pnl_result(trades, byd, [x for x in SC.all_days() if x >= days[0]] if days else [])


# ------------------------------------------------------------------ 波段：路徑 → 每日損益
_SW: dict = {}


def _legs(name: str) -> tuple[list[dict], list[str] | None]:
    """[{code, side, cost(%), lead(開頭是不是 0 的進場日), raw:[(日期, 累計報酬 % 不含成本)]}]"""
    if name in _SW:
        return _SW[name]
    days = None
    if name == "exdiv":
        import json
        sf = set((json.loads((SC.DATA / "strategy" / "stockfutures.json").read_text(encoding="utf-8")) or {}).get("codes", []))
        tr = SC.exdiv_trades()
        legs = []
        for t in tr:
            c = 0.10 if t["code"] in sf else 0.60
            raw = t["path"][:-1] + [(t["path"][-1][0], t["path"][-1][1] + c)]
            legs.append({"code": t["code"], "side": -1, "cost": c, "lead": 0, "raw": raw})
    elif name == "newHigh":
        legs = [{"code": t["code"], "side": 1, "cost": 0.47, "lead": 0,
                 "raw": t["path"][:-1] + [(t["path"][-1][0], t["path"][-1][1] + 0.47)]} for t in SC.newhigh_trades()]
    elif name == "theme":
        legs = []
        for t in SC.theme_trades():
            full = len(t["path"]) == 121
            raw = t["path"][:-1] + [(t["path"][-1][0], t["path"][-1][1] + (0.47 if full else 0))]
            legs.append({"code": t["code"], "side": 1, "cost": 0.47, "lead": 1, "raw": raw, "open": not full})
    elif name == "bottom":
        tr, days = SC.bottom_trades()
        legs = [{"code": t["code"], "side": 1, "cost": 0.10, "lead": 1,
                 "raw": t["path"][:-1] + [(t["path"][-1][0], t["path"][-1][1] + 0.10)]} for t in tr]
    _SW[name] = (legs, days)
    return _SW[name]


def _rand_leg(leg: dict, rnd: random.Random, index: bool) -> dict | None:
    n = len(leg["raw"]) - leg["lead"]
    if index:
        tw = SC._twii()
        ds = [d for d in sorted(tw) if d >= SC.FROM]
        i = rnd.randrange(0, len(ds) - n - 1)
        raw = [(ds[i], 0.0)] + [(ds[i + k], (tw[ds[i + k]] / tw[ds[i]] - 1) * 100) for k in range(1, n + 1)]
        return {**leg, "code": "加權（隨機日）", "raw": raw, "lead": 1}
    e0 = leg["raw"][0][0]
    cands = byday().get(e0) or []
    for _ in range(20):
        if not cands:
            return None
        c, i = rnd.choice(cands)
        d = SC.px()[c]
        if i + n <= len(d) and d[i][0] == e0:
            o = d[i][1]
            raw = [(d[i + k][0], leg["side"] * (d[i + k][4] / o - 1) * 100) for k in range(n)]
            if all(abs(x[1]) < 200 for x in raw):
                return {**leg, "code": c, "raw": raw}
    return None


def sw_run(name: str, index: bool = False):
    def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
        legs, days = _legs(name)
        rnd = random.Random(seed) if seed is not None else None
        h = params.get("hold")
        pnl, conc, trades = defaultdict(float), defaultdict(int), []
        for leg in legs:
            if rnd:
                leg = _rand_leg(leg, rnd, index)
                if leg is None:
                    continue
            raw = leg["raw"]
            if h:
                raw = raw[:leg["lead"] + h]
            path = list(raw)
            closed = not leg.get("open") or (h and len(leg["raw"]) - leg["lead"] > h)
            if closed:
                path[-1] = (path[-1][0], path[-1][1] - leg["cost"] * cost_mult)
            prev = 0.0
            for d, v in path:
                pnl[d] += v - prev
                conc[d] += 1
                prev = v
            trades.append({"in": path[0][0], "out": path[-1][0], "ret": prev / 100, "hold": len(path) - leg["lead"], "code": leg["code"]})
        trades.sort(key=lambda x: x["in"])
        alld = [x for x in (days or SC.all_days()) if x >= trades[0]["in"]]
        cs = sorted(conc[d] for d in alld if conc[d])
        cap = cs[int(len(cs) * 0.9)] if cs else 1
        return Result(pnl={d: pnl.get(d, 0.0) for d in alld}, capital=100.0 * cap, trades=trades,
                      extra={"capUnits": cap, "concAvg": st.mean(conc[d] for d in alld), "concMax": max(cs) if cs else 0})
    return run


# ------------------------------------------------------------------ 台指期
def _tx_pct():
    tw = SC._twii()
    tws = sorted(tw)
    last = tw[tws[-1]]

    def mg(d):
        k = tw.get(d) or tw[max(x for x in tws if x <= d)]
        return SC.TX_MARGIN * k / last
    return mg


TX_COST_PTS = 3.0


def tx_run(name: str):
    def daily_of(params):
        rows = SC.tx_rows()
        if name == "txTrial":
            lo, hi = params["lo"], params["hi"]
            return {x["d"]: (x["S21"] if lo <= x["pos915"] < hi else x["M30"]) for x in rows}
        if name == "txRegime":
            return {x["d"]: (x["BO"] if x["plan"] == "BO" else x["MR"] if x["plan"] == "MR" else 0.0) for x in rows}
        if name == "txRebound":
            import tx_rebound_live as L
            L.RISE, L.MAX_RISK = params["rise"], params["maxRisk"]
            return _rebound_daily()
        if name == "txNight":
            return _night_daily(params["orb"])
        raise KeyError(name)
    cache: dict = {}

    def run(params: dict, cost_mult: float = 1.0, seed: int | None = None) -> Result:
        k = repr(sorted(params.items()))
        if k not in cache:
            cache[k] = daily_of(params)
        daily = cache[k]
        mg = _tx_pct()
        rnd = random.Random(seed) if seed is not None else None
        pnl, trades = {}, []
        for d, v in sorted(daily.items()):
            if v == 0:
                pnl[d] = 0.0
                continue
            g = v + TX_COST_PTS
            if rnd and rnd.random() < 0.5:
                g = -g
            net = g - TX_COST_PTS * cost_mult
            r = net * SC.TX_PV / mg(d)
            pnl[d] = r * 100
            trades.append({"in": d, "out": d, "ret": r, "hold": 0, "pts": net})
        return Result(pnl=pnl, capital=100.0, trades=trades)
    return run


def _rebound_daily() -> dict:
    import research_tx_exhaust as ex
    import research_tx_regime as rr
    import tx_rebound_live as L
    global _DAY, _IV
    if "_DAY" not in globals():
        _DAY = rr.load_dir(SC.DATA / "futures" / "day")
        import json
        _IV = {}
        for f in sorted((SC.DATA / "market" / "index_vol").glob("20*.json")):
            for d, v in json.loads(f.read_text(encoding="utf-8")).items():
                _IV[d] = {b[0] + 15: b[5] for b in v.get("tse") or []}
    day, iv = _DAY, _IV
    dates = sorted(d for d, b in day.items() if len(b) >= 250)
    hist, atr = [], {}
    for d in dates:
        if len(hist) >= 20:
            atr[d] = st.mean(hist[-20:])
        hist.append(max(x[1] for x in day[d].values()) - min(x[2] for x in day[d].values()))
    daily = {}
    for d in dates:
        if d not in atr or d not in iv:
            continue
        daily[d] = 0.0
        sg = ex.find(day[d], atr[d], 1, L.WINDOW, L.RISE, L.VOL_RULE, L.MIN_UP, iv[d])
        if not sg:
            continue
        r = ex.trade(day[d], sg[0], sg[1], 1, "close", None)
        if not r or r[1] > L.MAX_RISK * atr[d]:
            continue
        daily[d] = r[0]
    return daily


_NS = None


def _night_daily(orb: int = 30) -> dict:
    """orb：美股開盤後幾分鐘當開盤區間（線上 30）"""
    import research_tx_multi as mu
    global _NS
    if _NS is None:
        _NS = mu.sessions()["夜盤美股段"]
    daily = {}
    for d, b, s0, _, end in _NS:
        s1 = s0 + orb
        bars = [b[m] for m in range(s0, s1) if m in b]
        if len(bars) < orb * 2 // 3:
            continue
        orh, orl = max(x[1] for x in bars), min(x[2] for x in bars)
        daily[d] = sum(x[0] for x in mu.run(b, orh, orl, s1, end, "BO1"))
    return daily


# ------------------------------------------------------------------ 規格
def _dt_spec(id_, name, entry, params, grid, is_end, start="2012-01-01", data=None, live="", hyp="") -> Spec:
    return Spec(id=id_, name=name, kind="daytrade", hypothesis=hyp, universe="普通股（4 碼）", entry=entry,
                exit="當天收盤回補", stop="昨收 +7.5%（所有當沖空單共用）", sizing="每筆固定 1 單位；本金＝9 成的日子夠用的筆數 × 1 單位",
                execution=DT_EXEC, data=data or DT_DATA, start=start, is_end=is_end, params=params, grid=grid, cost="stock_daytrade",
                capital_note="每筆 1 單位，本金＝每天筆數 p90 × 1 單位（不複利）", live=live, script="scripts/research_live_sop.py", oos_clean=False)


P0 = SC.params()
JOBS = {
    "g85": (_dt_spec("live_g85", "85g 開高走低（當沖空）", "前一天漲停或 5 日漲 ≥ run5%、成交金額前 top 名、離 20 日線 < extMax%；隔天開高 gapLo～gapHi%",
                     P0["g85"], {"top": [20, 30, 50], "run5": [6.0, 8.0, 10.0], "gapHi": [2.0, 3.0, 5.0], "extMax": [15.0, 20.0, 30.0]},
                     "2019-12-31", live="上線（daytrade 推播，Telegram）", hyp="短線急漲股隔天開高，散戶追價、主力趁開高出貨，盤中容易走低"), dt_run("g85"), False),
    "dtFade": (_dt_spec("live_dtfade", "高當沖比＋開高走低（當沖空）", "當沖比 ≥ dtMin%、收黑K、漲幅 ≥ minRet%、成交 ≥ minVal 億；隔天開高 gapMin～gapMax%",
                        P0["dtFade"], {"dtMin": [60.0, 70.0, 80.0], "gapMax": [2.0, 3.0, 5.0]}, "2020-06-30", start="2014-01-01",
                        data=DT_DATA + ["data/research/dt_hist（當沖量 2014 起）"], live="上線（daytrade 推播）",
                        hyp="當沖比高＝籌碼都是短線客，隔天開高時短線客獲利了結，容易回落"), dt_run("dtFade"), False),
    "luLock": (_dt_spec("live_lulock", "漲停隔日黑K（一家主鎖，當沖空）", "收漲停、最大分點買超佔比 ≥ top1、不是外資；隔天開高 gapMin～gapMax%",
                        P0["luLock"], {"top1": [0.5, 0.6, 0.7, 0.8], "gapMin": [1.0, 2.0, 3.0], "gapMax": [4.0, 5.0, 7.0]}, "2024-06-30",
                        start="2022-01-01", data=DT_DATA + ["data/research/limitup_brokers（漲停分點 2022 起）"],
                        live="上線（2026-12-02，scripts/limitup_lock.py）", hyp="單一分點鎖漲停＝主力拉抬，隔天開高就是出貨點"), dt_run("luLock"), False),
    "gWeak": (_dt_spec("live_gweak", "強勢族群中的弱勢股（當沖空）", "族群龍頭漲停、成員漲 rMin～9%、與龍頭 60 日相關 ≥ corr、成交前 top；隔天開高 0～3%",
                       {**{"rMin": 0.02, "corr": 0.5, "top": 10, "gapMin": 0.0, "gapMax": 3.0}, **P0.get("gWeak", {})},
                       {"corr": [0.4, 0.5, 0.6], "rMin": [0.01, 0.02, 0.04]}, "2019-12-31", live="上線（daytrade 推播）",
                       hyp="族群裡跟漲但漲不多的，隔天沒有龍頭的買盤支撐，開高容易被賣"), dt_run("gWeak"), False),
    "exhaust": (Spec(id="live_exhaust", name="早盤力竭反轉（盤中當沖空）", kind="daytrade", hypothesis="散戶擁擠股早盤急拉後量能衰竭，追價買盤用完就回落",
                     universe="散戶擁擠（週轉前 50、當沖比 ≥ 60%）或高週轉（週轉前 20、當沖比 ≥ 30%）", entry="開盤後到 09:00+last 分鐘內出現力竭型態就空",
                     exit="13:25 前回補", stop="昨收 +7.5%", sizing="每筆 1 單位", execution="1 分 K 訊號出現的下一分鐘開盤成交；開高 ≥ 3% 不做",
                     data=["data/research/intraday_1m（2020-03 起，只有熱門股，有選樣偏差）"], start="2020-03-01", is_end="2023-12-31",
                     params={"last": SC.EX_LAST}, grid={"last": [20, 30, 45, 60]}, cost="stock_daytrade", capital_note="每筆 1 單位",
                     live="上線（盤中推播）", script="scripts/research_live_sop.py", oos_clean=False), ex_run, False),
    "exdiv": (Spec(id="live_exdiv", name="除息黑K放空（波段 4 天）", kind="swing", hypothesis="高殖利率股除息前被買高，除息後填息買盤不足，短線回落",
                   universe="殖利率 ≥ 4%、除息前 20 日均成交 ≥ 5000 萬、除息前 30 天總公司淨買超 ≥ 2%", entry="除息日開盤空", exit="第 4 個交易日收盤補",
                   stop="不設停損", sizing="每筆 1 單位", execution="除息日開盤成交；有個股期成本 0.10%、沒有用融券 0.60%",
                   data=["data/research/yahoo_adj", "data/strategy/exdiv_hq_hist.json（總公司買超，2021-11 起，所以只能從 2022 測）", "data/strategy/stockfutures.json"],
                   start="2022-01-01", is_end="2024-06-30", params={"hold": 4}, grid={"hold": [2, 3, 4]}, cost="stock_swing",
                   capital_note="每筆 1 單位，本金＝同時持有 p90 × 1 單位", live="上線（除息前一天推播）", script="scripts/research_live_sop.py",
                   oos_clean=False), sw_run("exdiv"), False),
    "newHigh": (Spec(id="live_newhigh", name="創新高動能（波段 11 天）", kind="swing", hypothesis="放量突破一年新高的族群龍頭，回測不破前高＝籌碼換手完成，續漲",
                     universe="族群龍頭、加權 > 60 日線", entry="放量長紅突破一年新高，1～3 天內收黑或十字星、守住前高、在 5 日線上 → 隔天開盤買",
                     exit="第 hold 個交易日收盤賣", stop="不設停損", sizing="每筆 1 單位", execution="隔天開盤成交",
                     data=["data/research/yahoo_adj", "data/fund/revenue（營收加速濾網）"], start="2012-01-01", is_end="2019-12-31",
                     params={"hold": 11}, grid={"hold": [5, 8, 11]}, cost="stock_swing", capital_note="每筆 1 單位，本金＝同時持有 p90 × 1 單位",
                     live="上線（scan_new_high 推播）", script="scripts/research_live_sop.py", oos_clean=False), sw_run("newHigh"), False),
    "theme": (Spec(id="live_theme", name="族群點火（波段 120 天）", kind="swing", hypothesis="族群相對強度第一次創一年新高＝資金開始輪動進來，趨勢會延續幾個月",
                   universe="theme_groups 族群（用現在的成分股，有偏差）", entry="族群 RS 第一次創 250 日新高且量比 ≥ 1.5 或站上 MA50 成員 ≥ 80% → 當天收盤買族群等權",
                   exit="持有 hold 個交易日", stop="不設停損", sizing="每個族群 1 單位", execution="訊號日收盤成交",
                   data=["data/research/yahoo_adj", "theme_groups（現在的族群成分）"], start="2012-01-01", is_end="2019-12-31",
                   params={"hold": 120}, grid={"hold": [60, 90, 120]}, cost="stock_swing", capital_note="每個族群 1 單位，本金＝同時持有 p90 × 1 單位",
                   live="上線（族群點火推播）", script="scripts/research_live_sop.py", oos_clean=False), sw_run("theme", index=True), True),
    "bottom": (Spec(id="live_bottom", name="底部訊號（加權指數 20 天）", kind="asset", hypothesis="深跌後美股大漲或 VIX 回落＝恐慌結束，指數短線反彈",
                    universe="加權指數（實際用 0050 或台指期）", entry="深跌＋美股大漲，或深跌＋VIX 回落＋止跌 → 當天收盤買", exit="持有 hold 個交易日",
                    stop="不設停損", sizing="1 單位", execution="訊號日收盤成交；成本 0.1%", data=["data/research/bottom.json（2005 起）", "data/research/yahoo/_TWII.json"],
                    start="2005-01-01", is_end="2016-12-31", params={"hold": 20}, grid={"hold": [10, 15, 20]}, cost="etf",
                    capital_note="1 單位", live="上線（bottom_watch 推播）", script="scripts/research_live_sop.py", oos_clean=False), sw_run("bottom", index=True), True),
    "txTrial": (Spec(id="live_tx_trial", name="台指期試行規則（09:15 位置在中間做 2:1，其他順勢）", kind="futures",
                     hypothesis="開盤區間位置在中間＝方向不明，做區間 2:1；偏一邊＝趨勢日，順勢", universe="台指期大台日盤",
                     entry="09:15 價格在開盤區間 lo～hi 之間做 S21，否則 09:15 起順勢（M30）", exit="當天收盤前", stop="依各子策略",
                     sizing="大台 1 口；資金＝期交所原始保證金（依當時指數換算）", execution="1 分 K，訊號下一分鐘成交；每口來回 3 點",
                     data=["data/futures/day（2020 起 1 分 K）"], start="2020-01-01", is_end="2023-12-31", params={"lo": 0.30, "hi": 0.73},
                     grid={"lo": [0.25, 0.30, 0.35], "hi": [0.68, 0.73, 0.78]}, cost="TX", capital_note="1 口原始保證金",
                     live="試行（tx_scalp_live）", script="scripts/research_live_sop.py", oos_clean=False), tx_run("txTrial"), False),
    "txRegime": (Spec(id="live_tx_regime", name="台指期 Regime 一天一筆", kind="futures", hypothesis="09:15 的型態分辨趨勢日（突破）與盤整日（均值回歸）",
                      universe="台指期大台日盤", entry="09:15 型態判斷 BO 或 MR，做其中一筆", exit="當天收盤前", stop="依子策略", sizing="大台 1 口",
                      execution="1 分 K；每口來回 3 點", data=["data/futures/day（2020 起）"], start="2020-01-01", is_end="2023-12-31", params={},
                      grid={}, cost="TX", capital_note="1 口原始保證金", live="小量（regime 推播）", script="scripts/research_live_sop.py",
                      oos_clean=False), tx_run("txRegime"), False),
    "txNight": (Spec(id="live_tx_night", name="台指期夜盤美股段突破", kind="futures", hypothesis="美股開盤後的區間突破反映美股方向，夜盤跟著走",
                     universe="台指期夜盤", entry="美股開盤後 orb 分鐘的區間，先突破哪邊做哪邊（BO1）", exit="夜盤收盤前", stop="區間另一端", sizing="大台 1 口",
                     execution="1 分 K；每口來回 3 點", data=["data/futures/night"], start="2020-01-01", is_end="2023-12-31", params={"orb": 30}, grid={"orb": [15, 20, 30, 45]},
                     cost="TX", capital_note="1 口原始保證金", live="降部位（夜盤推播）", script="scripts/research_live_sop.py", oos_clean=False), tx_run("txNight"), False),
    "txRebound": (Spec(id="live_tx_rebound", name="台指期開盤下殺量縮反彈（做多）", kind="futures", hypothesis="開盤急殺後量縮＝賣壓用完，短線反彈",
                       universe="台指期大台日盤", entry="開盤 WINDOW 分鐘內下殺、反彈 ≥ rise×ATR、量縮 → 做多", exit="收盤", stop="低點，風險 ≤ maxRisk×ATR",
                       sizing="大台 1 口", execution="1 分 K；每口來回 3 點", data=["data/futures/day", "data/market/index_vol"], start="2020-01-01",
                       is_end="2023-12-31", params={"rise": 0.15, "maxRisk": 0.5}, grid={"rise": [0.10, 0.15, 0.20], "maxRisk": [0.4, 0.5, 0.6]},
                       cost="TX", capital_note="1 口原始保證金", live="補充（tx_rebound_live 推播）", script="scripts/research_live_sop.py",
                       oos_clean=False), tx_run("txRebound"), False),
}


TXB = ("不適用存活者偏差（台指期）。資金口徑：每口用期交所現在的原始保證金，依當時加權指數等比例換算（近似）；"
       "報酬＝每日損益 ÷ 保證金、不複利，所以年化會很大；回撤超過 100% 代表只放 1 倍保證金會被追繳／斷頭，"
       "實際要準備（最大回撤 ＋ 1）倍保證金以上")
BIAS = {
    "bottom": "不適用存活者偏差（加權指數，不含息）；隨機對照是 2012 起隨機日期買加權，跟訊號期間（2005 起）不完全一樣",
    "theme": "族群用現在的成分股 → 有存活者與後見偏差（現在強的族群成員才被放進來）；隨機對照是隨機日期買加權（市值加權），跟族群等權不完全可比",
    "exhaust": "1 分 K 只有候選股（散戶擁擠／高週轉）＋其他研究要的熱門股；2020-03 起；只有現在還掛牌的股票（存活者偏差）",
    **{k: TXB for k in ("txTrial", "txRegime", "txNight", "txRebound")},
}


def data_check(name: str) -> str:
    if name in ("g85", "dtFade", "luLock", "gWeak", "exdiv", "newHigh"):
        return checks.fmt(checks.series_check({c: [[r[0], r[4]] for r in d] for c, d in SC.px().items()}))
    return "沿用原研究程式的資料處理（未另外檢核）"


def main():
    want = set(sys.argv[1:]) or set(JOBS)
    for name in [k for k in JOBS if k in want]:
        spec, run, _ = JOBS[name]
        print(f"===== {name}")
        out = run_pipeline(spec, run, n_random=5, walk_forward=bool(spec.grid), train_years=3 if spec.start >= "2014" else 5)
        g = out["gate"]
        bad = [c["name"] for c in g["checks"] if c["ok"] is False]
        x = out["steps"].get("base_extra") or {}
        md = report.build(
            out,
            conclusion=f"制式流程判定「{g['verdict']}」" + (f"，沒過：{'、'.join(bad)}" if bad else "，門檻全部通過")
            + "。這些規則都是看過全期資料才定的，樣本外不乾淨，實盤紀錄才是真正的樣本外。"
            + (f" 每天平均 {x['perDayAvg']:.1f} 筆、最多 {x['perDayMax']} 筆。" if x.get("perDayAvg") else "")
            + (f" 同時持有平均 {x['concAvg']:.1f} 筆、最多 {x['concMax']}。" if x.get("concAvg") else ""),
            optimizations=[(f"參數 {k}", "見第 4 節參數表") for k in spec.grid]
            + [("舊研究測過的優化", "見 docs/strategies.md 該策略段落（還沒逐項搬進本報告）")],
            application="規則與推播照現在線上程式（見上線狀態）；本報告只重算數值與驗證，沒有改線上規則。",
            data_check=data_check(name), survivorship=BIAS.get(name, SV))
        print(report.save(out, md), g["verdict"], f"{out['elapsed']}s")


if __name__ == "__main__":
    main()
