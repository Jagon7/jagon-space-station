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
用法：python scripts/research_live_sop.py [策略…] [--md]   （不給＝全部；--md＝用存好的結果重新產生報告，不重跑）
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
    k = params["last"]
    if k not in _EX:
        SC.EX_LAST = k
        rows = SC.exhaust_trades()
        _EX[k] = (rows, next(iter(_EX.values()))[1] if _EX else dict(SC.EX_POOL), list(SC.EX_TIMES))   # 候選池跟 last 無關，共用一份
    rows, pool, times = _EX[k]
    if seed is not None:
        rows = SC.exhaust_random(pool, times, random.Random(seed))
    trades, byd = [], defaultdict(list)
    for d, c, r, stopped in rows:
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
        legs = [{"code": t["code"], "side": 1, "cost": 0.47, "lead": 1,
                 "raw": t["path"][:-1] + [(t["path"][-1][0], t["path"][-1][1] + 0.47)]} for t in SC.newhigh_trades(slots=10)]
    elif name == "theme":
        legs = []
        for t in SC.theme_trades():
            full = t["done"]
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


def _regime_params() -> dict:
    """線上現在用的一天一筆參數（每週自動調，data/futures/regime_params.json）"""
    import tx_regime_review as trv
    p = trv.params()["current"]
    return {"narrow": p["narrow"], "cGap": p["cGap"], "dPlan": p.get("dPlan") or "不做"}


_REG = _regime_params()


def tx_run(name: str):
    def daily_of(params):
        rows = SC.tx_rows()
        if name == "txTrial":
            lo, hi = params["lo"], params["hi"]
            return {x["d"]: (x["S21"] if lo <= x["pos915"] < hi else x["M30"]) for x in rows}
        if name == "txRegime":
            import tx_regime_review as trv
            P = {**trv.params()["current"], **params}
            return {x["d"]: trv.pnl({"bo": x["BO"], "mr": x["MR"]}, trv.decide(x, P)[1]) for x in rows}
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
                     "2019-12-31", live="上線・部位減半（daytrade 推播，Telegram）", hyp="短線急漲股隔天開高，散戶追價、主力趁開高出貨，盤中容易走低"), dt_run("g85"), False),
    "dtFade": (_dt_spec("live_dtfade", "高當沖比＋開高走低（當沖空）", "當沖比 ≥ dtMin%、收黑K、漲幅 ≥ minRet%、成交 ≥ minVal 億；隔天開高 gapMin～gapMax%",
                        P0["dtFade"], {"dtMin": [60.0, 70.0, 80.0], "gapMax": [2.0, 3.0, 5.0]}, "2020-06-30", start="2014-01-01",
                        data=DT_DATA + ["data/research/dt_hist（當沖量 2014 起）"], live="上線（daytrade 推播）",
                        hyp="當沖比高＝籌碼都是短線客，隔天開高時短線客獲利了結，容易回落"), dt_run("dtFade"), False),
    "luLock": (_dt_spec("live_lulock", "漲停隔日黑K（一家主鎖，當沖空）", "收漲停、最大分點買超佔比 ≥ top1、不是外資；隔天開高 gapMin～gapMax%",
                        P0["luLock"], {"top1": [0.5, 0.6, 0.7, 0.8], "gapMin": [1.0, 2.0, 3.0], "gapMax": [4.0, 5.0, 7.0]}, "2024-06-30",
                        start="2022-01-01", data=DT_DATA + ["data/research/limitup_brokers（漲停分點 2022 起）"],
                        live="上線（2026-12-02，scripts/limitup_lock.py）", hyp="單一分點鎖漲停＝主力拉抬，隔天開高就是出貨點"), dt_run("luLock"), False),
    "gWeak": (_dt_spec("live_gweak", "強勢族群中的弱勢股（當沖空）", "族群龍頭漲停、成員漲 rMin～9%、與龍頭 60 日相關 ≥ corr、成交前 top；隔天開高 0～3%",
                       {**{"rMin": 0.02, "top": 10, "gapMin": 0.0, "gapMax": 3.0}, **P0.get("gWeak", {}), "corr": 0.4},
                       {"corr": [0.4, 0.5, 0.6], "rMin": [0.01, 0.02, 0.04]}, "2019-12-31", live="上線（daytrade 推播）",
                       hyp="族群裡跟漲但漲不多的，隔天沒有龍頭的買盤支撐，開高容易被賣"), dt_run("gWeak"), False),
    "exhaust": (Spec(id="live_exhaust", name="早盤力竭反轉（盤中當沖空）", kind="daytrade", hypothesis="散戶擁擠股早盤急拉後量能衰竭，追價買盤用完就回落",
                     universe="散戶擁擠（週轉前 50、當沖比 ≥ 60%、收漲沒漲停、收紅K；2026-12-20 起不做高週轉那組）", entry="開盤後到 09:00+last 分鐘內出現力竭型態就空",
                     exit="13:25 前回補", stop="昨收 +7.5%", sizing="每筆 1 單位", execution="1 分 K 訊號出現的下一分鐘開盤成交；開高 ≥ 3% 不做",
                     data=["data/research/intraday_1m（2020-03 起，只有熱門股，有選樣偏差）"], start="2020-03-01", is_end="2023-12-31",
                     params={"last": SC.EX_LAST}, grid={"last": [30, 45, 60]}, cost="stock_daytrade", capital_note="每筆 1 單位",
                     live="上線（盤中推播）", script="scripts/research_live_sop.py", oos_clean=False), ex_run, False),
    "exdiv": (Spec(id="live_exdiv", name="除息黑K放空（波段 4 天）", kind="swing", hypothesis="高殖利率股除息前被買高，除息後填息買盤不足，短線回落",
                   universe="殖利率 ≥ 4%、除息前 20 日均成交 ≥ 5000 萬、除息前 30 天總公司淨買超 ≥ 2%", entry="除息日開盤空", exit="第 4 個交易日收盤補",
                   stop="不設停損", sizing="每筆 1 單位", execution="除息日開盤成交；有個股期成本 0.10%、沒有用融券 0.60%",
                   data=["data/research/yahoo_adj", "data/strategy/exdiv_hq_hist.json（總公司買超，2021-11 起，所以只能從 2022 測）", "data/strategy/stockfutures.json"],
                   start="2022-01-01", is_end="2024-06-30", params={"hold": 4}, grid={"hold": [2, 3, 4]}, cost="stock_swing",
                   capital_note="每筆 1 單位，本金＝同時持有 p90 × 1 單位", live="上線（除息前一天推播）", script="scripts/research_live_sop.py",
                   oos_clean=False), sw_run("exdiv"), False),
    "newHigh": (Spec(id="live_newhigh", name="創新高動能（波段 11 天）", kind="swing", hypothesis="放量突破一年新高的族群龍頭，回測不破前高＝籌碼換手完成，續漲",
                     universe="族群龍頭、加權 > 60 日線", entry="放量長紅突破一年新高，1～3 天內收黑或十字星、守住前高、在 5 日線上（13:15 判斷）→ 當天收盤買",
                     exit="訊號日 +12 個交易日開盤賣（hold 比 12 短的變體在當天收盤賣）", stop="不設停損", sizing="最多同時 10 檔、每檔 1 單位（2026-12-27 使用者決定）；同一天超過空格照分數（20 日、5 日漲幅）排", execution="13:15 判斷、當天收盤成交，開盤賣出",
                     data=["data/research/yahoo_adj", "data/fund/revenue（營收加速濾網）"], start="2012-01-01", is_end="2019-12-31",
                     params={"hold": 12}, grid={"hold": [5, 8, 12]}, cost="stock_swing", capital_note="每筆 1 單位、最多 10 檔，本金＝同時持有 p90（10）× 1 單位",
                     live="上線（2026-12-23 使用者改買賣時點：13:15 判斷當天收盤買、到期隔天開盤賣；2026-12-27 使用者決定最多同時 10 檔，有空格才補；推播交給營運）", script="scripts/research_live_sop.py", oos_clean=False), sw_run("newHigh"), False),
    "theme": (Spec(id="live_theme", name="族群點火（波段 120 天）", kind="swing", hypothesis="族群相對強度第一次創一年新高＝資金開始輪動進來，趨勢會延續幾個月",
                   universe="一檔一個主要業務的族群（config/main_business.json，用現在的成分股，有偏差）", entry="族群 RS 第一次創 250 日新高且量比 ≥ 1.5 或站上 MA50 成員 ≥ 80% → 隔天收盤買最強 3 檔等權",
                   exit="抱滿 120 個交易日、第 121 天開盤賣（hold 比 120 短的變體在當天收盤賣）", stop="不設停損", sizing="每個族群 1 單位", execution="訊號隔天收盤成交，開盤賣出",
                   data=["data/research/yahoo_adj", "config/main_business.json（現在的族群成分）"], start="2012-01-01", is_end="2019-12-31",
                   params={"hold": 120}, grid={"hold": [60, 90, 120]}, cost="stock_swing", capital_note="每個族群 1 單位，本金＝同時持有 p90 × 1 單位",
                   live="上線・部位減半（族群點火推播）", script="scripts/research_live_sop.py", oos_clean=False), sw_run("theme", index=True), True),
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
                      execution="1 分 K；每口來回 3 點", data=["data/futures/day（2020 起）"], start="2020-01-01", is_end="2023-12-31", params=_REG,
                      grid={"narrow": sorted({0.25, 0.30, 0.34, 0.40, _REG["narrow"]}), "cGap": sorted({0.0, 0.1, 0.2, _REG["cGap"]}), "dPlan": ["MR", "BO", "不做"]}, cost="TX", capital_note="1 口原始保證金", live="小量（regime 推播）", script="scripts/research_live_sop.py",
                      oos_clean=False), tx_run("txRegime"), False),
    "txNight": (Spec(id="live_tx_night", name="台指期夜盤美股段突破", kind="futures", hypothesis="美股開盤後的區間突破反映美股方向，夜盤跟著走",
                     universe="台指期夜盤", entry="美股開盤後 orb 分鐘的區間，先突破哪邊做哪邊（BO1）", exit="夜盤收盤前", stop="區間另一端", sizing="大台 1 口",
                     execution="1 分 K；每口來回 3 點", data=["data/futures/night"], start="2020-01-01", is_end="2023-12-31", params={"orb": 20}, grid={"orb": [15, 20, 30, 45]},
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


# 交易想法／經濟意涵（2026-12-12 起必填，舊策略重新回報也要有）
IDEA = {
    "g85": ("短線急漲的熱門股（5 天漲很多、前一天沒收漲停、成交金額排前面、離 20 日線不太遠），隔天如果小幅開高，開盤放空、收盤回補。",
            "誰虧錢給你：隔天開盤追價的散戶（看到前一天大漲、排行榜、新聞就追），以及前一天買進、等隔天開高賣的隔日沖。急漲後的追價買盤在開盤一次用完，"
            "盤中供給（獲利了結、隔日沖賣單）大於需求，所以開高走低。為什麼沒被套利掉：放空有券源、平盤下不得空、處置股等限制，"
            "昨收 +7.5% 停損常被洗掉、每筆只有 +0.3%，大資金做不了。什麼情況會失效：題材股連續噴出、追價買盤持續（強勢多頭）時會被軋；當沖稅率調回 0.3% 會吃掉大部分報酬。"),
    "dtFade": ("前一天當沖比很高、收黑 K、漲幅不小、成交夠大的股票，隔天如果開高，開盤放空、收盤回補。",
               "當沖比高＝成交大部分是當天進出的短線客，沒有長線買盤承接；收黑 K 表示買盤當天已經退潮。隔天開高時，沒走掉的短線客和隔日沖趁高賣，"
               "價格容易回落。誰虧錢給你：隔天開盤追高的人。為什麼沒被套利掉：和 85g 一樣（券源、停損、單筆小）。什麼情況會失效：題材發酵、"
               "短線客變成波段持有（連續漲停）時會被軋。"),
    "luLock": ("收盤鎖漲停、而且買超集中在單一分點（主鎖佔買超 ≥ 6 成、不是外資）的股票，隔天開高 2～5% 時開盤放空、收盤回補。",
               "單一分點大買鎖漲停，多半是隔日沖大戶或主力拉抬，目的就是隔天開高賣給追價散戶；你跟主力在同一時間賣（放空），"
               "賺的是散戶追在開盤高點、盤中主力出貨的跌幅。為什麼沒被套利掉：分點資料每天收盤後才有、隔天要即時判斷開盤跳空，"
               "昨收 +7.5% 停損常被洗（約 4 成停損）。什麼情況會失效：主力改成續拉（題材夠強、大盤很熱）、隔日沖大戶改變手法、處置或監管變化。"),
    "gWeak": ("族群龍頭漲停那天，同族群裡跟著漲、但只漲 2%～9%、和龍頭高度連動的股票，隔天開高 0～3% 時開盤放空、收盤回補。",
              "題材發動時資金先集中在龍頭，跟漲的二線股是被聯想買盤帶上去的、本身沒有主力；隔天龍頭的追價買盤不會延伸到它，開高就是賣點。"
              "誰虧錢給你：隔天以為會補漲而追進二線股的散戶。為什麼沒被套利掉：單筆小、要放空、要每天整理族群。"
              "什麼情況會失效：題材擴散期（資金從龍頭外溢、補漲輪動）二線股反而續強。"),
    "exhaust": ("散戶擁擠股（週轉率高、當沖比高）開盤後一小時內急拉、但量能開始衰竭時，盤中放空、收盤前回補。",
                "擁擠股早盤急拉靠的是當沖客和追價散戶，買盤是一次性的；量能衰竭（拉不上去、量縮）後，當沖客必須在收盤前平倉，"
                "賣壓集中出現、價格回落。誰虧錢給你：早盤追高、收盤前被迫賣的當沖客。為什麼沒被套利掉：要盤中 1 分 K 即時判斷、要放空、單筆小、"
                "擁擠股波動大停損常被掃。什麼情況會失效：真的有利多的強勢股（力竭只是休息）；當沖量萎縮時訊號變少。"),
    "exdiv": ("高殖利率股（殖利率 ≥ 4%、成交夠大、除息前一個月總公司大買）在除息日開盤放空，抱 4 個交易日後回補。",
              "除息前有人為了領息、存股、節稅或 ETF 換股買進，把價格墊高；除息後這股需求消失、填息買盤不足，短線回落。"
              "總公司（自營、券商總公司）除息前大買多半是避險或股利套利部位，除息後會賣。誰虧錢給你：除息後還在等填息的買方。"
              "為什麼沒被套利掉：除息前有停券期，只能用個股期或除息日當天融券，成本高（融券約 0.6%）。什麼情況會失效：大多頭時填息很快；高股息 ETF 大額申購期。"),
    "newHigh": ("族群龍頭放量長紅突破一年新高，接下來 1～3 天收黑或十字星、守住前高、站在 5 日線上，13:15 確認後當天收盤買進、訊號日 +12 個交易日開盤賣；大盤要在 60 日線上。",
                "突破一年新高代表套牢賣壓都解掉了，突破後回測不破＝籌碼換手完成（短線客出場、長線資金承接）。誰給你錢：突破後太早賣的人，"
                "以及之後才追進的趨勢資金（基金、外資的動能配置）。為什麼沒被套利掉：動能是公認的風險溢酬（動能崩盤時大虧），要等型態確認，"
                "大資金不好進出中小型龍頭。什麼情況會失效：大盤轉空（所以加 60 日線）、急殺後的反彈期（過去強勢股反而跌最多）。"),
    "theme": ("族群相對強度第一次創一年新高（而且量放大或族群 8 成成員站上 50 日線），隔天收盤買最強 3 檔等權，抱 120 個交易日、第 121 天開盤賣。",
              "產業題材（AI、重電、航運…）起漲時，資金從少數龍頭開始、再擴散到整個族群，法人報告、基金調整持股、散戶跟進都要時間，"
              "所以會延續幾個月。誰給你錢：後來才進場的資金。為什麼沒被套利掉：要長抱、波動大、題材結束時跌很深；機構調整持股慢。"
              "什麼情況會失效：炒作型短命題材、大盤系統性下跌。注意：族群成分用現在的名單，有後見偏差。"),
    "bottom": ("加權指數深跌後，出現美股大漲、或 VIX 從高檔回落＋台股止跌，收盤買進加權（0050 或台指期），抱 20 個交易日。",
               "深跌時價格由被迫賣出（融資斷頭、基金贖回、風控減碼）主導，跌過頭；外部恐慌消退（美股大漲、VIX 回落）後被迫賣壓結束，價格修正回來。"
               "誰虧錢給你：恐慌底部被迫賣出的人。為什麼沒被套利掉：底部時大家缺錢又怕，敢買的人少；一年只有 1～2 次，大資金不能只靠這個。"
               "什麼情況會失效：真正的大空頭（2008）第一次訊號會買太早。"),
    "txTrial": ("台指期日盤：看 09:15 價格在開盤區間的位置——在中間（30%～73%）＝方向不明，做區間 2:1（S21）；偏一邊＝趨勢日，09:15 起順勢（M30）；收盤前平倉。",
                "開盤 15 分鐘消化了隔夜消息：停在區間中間代表多空拉鋸，接下來容易來回（均值回歸）；偏到一邊代表一方佔優，容易延續（趨勢）。"
                "誰給你錢：在錯的盤勢用錯方法的短線交易者（趨勢日逆勢摸頭、盤整日追突破）。為什麼沒被套利掉：日內型態雜訊大、勝率不高，"
                "要嚴格停損；大資金會影響價格。什麼情況會失效：夜盤先把消息消化掉、程式交易讓區間變窄等市場結構改變。"),
    "txRegime": ("台指期日盤：09:15 判斷今天是趨勢日（做突破 BO）還是盤整日（做均值回歸 MR），一天只做一筆，收盤前平倉。",
                 "和試行規則同一個想法：先分類盤勢、再用對應的方法，賺用錯方法的人的錢。為什麼沒被套利掉：分類有雜訊、一天一筆、報酬波動大。"
                 "什麼情況會失效：分類錯誤率升高（例如消息面主導、盤中反轉多的時期）。"),
    "txNight": ("台指期夜盤：美股開盤後 20 分鐘（2026-12-13 前是 30 分鐘）的高低點形成區間，之後先突破哪一邊就做哪一邊，停損在區間另一端，夜盤收盤前平倉。",
                "美股開盤後頭 20～30 分鐘是機構調整部位的時間，突破代表當晚美股方向確立；台指期夜盤參與者少、跟著美股走。"
                "誰給你錢：夜盤逆勢摸頭摸底的人、以及隔天才反應的日盤參與者。為什麼沒被套利掉：夜盤流動性差、滑價大、要熬夜。"
                "什麼情況會失效：美股盤中反轉（假突破）多的時期。"),
    "txRebound": ("台指期日盤開盤後急殺，之後反彈超過 ATR 的 15% 而且量縮，做多，停損在低點、收盤平倉。",
                  "開盤急殺多半是隔夜壞消息的一次性賣壓（停損、避險單），量縮代表賣壓用完，價格修正回來。誰虧錢給你：開盤恐慌殺在低點的人。"
                  "為什麼沒被套利掉：要即時判斷、一年只有十幾次。什麼情況會失效：真正的趨勢下跌日（反彈只是中繼）。"),
}

# 第二輪優化點（2026-12-12，scratchpad opt_live.py：同一份逐筆交易套條件，看每筆平均；「前一天」＝訊號日）
NEW_OPT = {
    "g85": [
        ("前一天加權漲跌（第二輪）", "跌 ≥ 1%：每筆 +0.84%（774 筆；≤2020 +0.67%、2021 起 +0.96%）；漲 ≥ 1%：+0.07%（2021 起 −0.04%）；其他 +0.32% → 大盤大跌後的開高最該空，大漲後的開高少做"),
        ("前一晚費半（第二輪）", "漲 ≥ 1% +0.46%、跌 ≥ 1% +0.15%"),
        ("大盤季線（第二輪）", "季線上 +0.27%、季線下 +0.45%（兩段一樣）"),
        ("同產業一天最多 1 檔（第二輪）", "+0.31%（沒差）"),
        ("前一天融資買進佔成交（2021-12 起，第二輪）", "≥ 15% +0.36%（134 筆）、5～15% +0.28%、< 5% +0.27% → 沒差"),
        ("前一天當沖比（第二輪）", "≥ 50% +0.40%（4,574 筆）、< 20% +0.29%"),
        ("前一晚 VIX（第二輪）", "≥ 20 +0.36%、< 20 +0.30%"),
        ("星期（第二輪）", "一 +0.17%、二 +0.60%、三 +0.16%、四 +0.32%、五 +0.30%（不採用）"),
        ("連漲天數（換掉「08:59 試撮開高幅度提前判斷」：試撮價 2026-12-14 起才有紀錄，缺歷史沒辦法回測）", "不採用（2026-12-26 補測，data/research/round7/opt_fill.json）：開盤空口徑，現行夏普 2.03、每筆 +0.35%、DD −18.8%。昨天為止連漲 0～1 天 +0.27%（4,090 筆）、2～3 天 +0.43%（2,925 筆）、≥ 4 天 +0.37%（1,775 筆）。只做連漲 ≥ 2 天：全期 2.08、樣本內 1.67 → 1.81，但樣本外 1.90 → 1.76、DD −24.1%"),
    ],
    "dtFade": [
        ("前一天融資買進佔成交（2021-12 起，第二輪）", "≥ 15%：每筆 −0.08%（137 筆）；5～15%：+0.08%；< 5%：+0.65%（905 筆）→ 融資追價多的不要空"),
        ("前一天加權漲跌（第二輪）", "跌 ≥ 1% +0.56%（2021 起 +0.33%）；漲 ≥ 1% +0.13%"),
        ("前一晚費半（第二輪）", "漲 ≥ 1% +0.37%；跌 ≥ 1% +0.08%（2021 起 −0.08%）"),
        ("大盤季線（第二輪）", "季線上 +0.27%、季線下 +0.42%"),
        ("同產業一天最多 1 檔（第二輪）", "+0.29%（沒改善）"),
        ("前一晚 VIX（第二輪）", "≥ 20 +0.44%、< 20 +0.27%（2021 起 +0.17%）"),
        ("星期（第二輪）", "一 +0.13%、二 +0.33%、三 −0.07%、四 +0.56%、五 +0.71%（不採用）"),
        ("和 85g 同一檔重疊時只做一次", "幾乎沒差（2026-12-26 補測，data/research/round7/opt_fill.json）：重疊只有 196 筆（占高當沖比 3,220 筆的 6.1%）。兩個策略合起來，重疊做兩次夏普 1.92、DD −22.4%；只做一次 1.96、DD −21.8%。重疊的那些高當沖比每筆 +0.17%、沒重疊的 +0.29% → 同一檔做一次就好，不必加碼"),
    ],
    "luLock": [
        ("前一天融資買進佔成交（第二輪）", "≥ 15%：每筆 +0.13%（104 筆）；5～15%：+1.11%；< 5%：+1.83%（165 筆）→ 散戶融資追進的漲停股隔天比較不會跌，建議排除 ≥ 15%"),
        ("前一天加權漲跌（第二輪）", "跌 ≥ 1% +2.03%（72 筆）；漲 ≥ 1% +1.11%；其他 +0.99%"),
        ("前一晚費半（第二輪）", "漲 ≥ 1% +1.08%、跌 ≥ 1% +1.39%"),
        ("大盤季線（第二輪）", "季線上 +1.02%、季線下 +1.40%"),
        ("同產業一天最多 1 檔（第二輪）", "+1.16%（837 筆，略好）"),
        ("前一天當沖比（第二輪）", "≥ 50% +1.21%、< 20% +1.61%"),
        ("前一晚 VIX（第二輪）", "≥ 20 +1.50%（180 筆）、< 20 +1.01%"),
        ("星期（第二輪）", "一 +1.10%、二 +1.10%、三 +1.36%、四 +0.58%、五 +1.55%（不採用）"),
        ("和「漲停打開回測」（sw_luunlock）對沖", "有分散效果、但不是對沖（2026-12-26 補測，data/research/round7/opt_fill.json）：2022 起每日損益相關只有 0.03，同一檔先買後空只有 5 筆。開盤空口徑：只做黑K 夏普 2.53、DD −14.2%、年化 +73.9%；只做打開回測 1.46、DD −15.7%、+26.9%；資金各一半 2.87、DD −8.3%、+50.4%。2022-23 混合沒比較好（3.28 → 3.13），2024 起較好（2.43 → 3.01）。打開回測還沒上線；它的 1 分 K 涵蓋率：收盤鎖漲停 88%、碰到沒鎖 96%（抽樣校正過）"),
    ],
    "gWeak": [
        ("前一天加權漲跌（第二輪）", "跌 ≥ 1%：每筆 +1.03%（349 筆，兩段都 +1.0%）；漲 ≥ 1%：+0.16%（≤2020 −0.02%）；其他 +0.47% → 大漲日的跟漲股隔天少做"),
        ("前一晚費半（第二輪）", "漲 ≥ 1% +0.40%、跌 ≥ 1% +0.44%（沒差）"),
        ("大盤季線（第二輪）", "季線上 +0.46%、季線下 +0.29%"),
        ("同產業一天最多 1 檔（第二輪）", "+0.43%（略好）"),
        ("前一天融資買進佔成交（2021-12 起，第二輪）", "≥ 15% +0.23%（256 筆）、< 5% +0.49%"),
        ("前一天當沖比（第二輪）", "≥ 50% +0.38%、< 20% +0.43%"),
        ("前一晚 VIX（第二輪）", "≥ 20 +0.26%、< 20 +0.49%"),
        ("星期（第二輪）", "一 −0.01%、二 +0.69%、三 +0.24%、四 +0.50%、五 +0.54%（不採用）"),
        ("龍頭隔天開低（族群轉弱）時加碼", "不採用（2026-12-26 補測，09:20 口徑，現行夏普 1.98、每筆 +0.35%、DD −11.8%）：龍頭開低就放 2 倍 1.91、+0.35%、DD −12.8%，樣本內 1.79 → 1.64、樣本外 2.25 → 2.21，只贏過 25% 的隨機加碼；開低 ≥ 1% 才放 2 倍 1.89。分組每筆：龍頭開低 ≥ 1% +0.06%（439 筆）、開低 0～1% +0.49%（489 筆）、平盤～開高 3% +0.36%、開高 3～7% +0.38%、開高 ≥ 7% +0.31%。改成龍頭開低不做也沒比較好（1.92）。開盤空口徑下開低 ≥ 1% 有 +0.35%，到 09:20 只剩 +0.06% → 跌幅多半在 09:20 前走完（data/research/round7/gweak_leader.json）"),
    ],
    "exdiv": [
        ("前一天加權漲跌（第二輪）", "漲 ≥ 1%：每筆 +1.71%（82 筆）；跌 ≥ 1%：+0.20%（62 筆）；其他 +1.56% → 除息前大盤大跌的那次少做（已經先跌了）"),
        ("前一晚費半（第二輪）", "漲 ≥ 1% +2.11%（126 筆）、跌 ≥ 1% +1.16%"),
        ("前一晚 VIX（第二輪）", "≥ 20 +1.84%（116 筆）、< 20 +1.19%"),
        ("大盤季線（第二輪）", "季線上 +1.32%、季線下 +1.52%"),
        ("同產業一天最多 1 檔（第二輪）", "+1.36%（沒差）"),
        ("前一天融資買進佔成交（第二輪）", "< 5% +1.33%、5～15% +1.37%（≥ 15% 只有 5 筆）→ 沒差"),
        ("星期（第二輪）", "一 +1.11%、二 +0.55%、三 +1.10%、四 +2.20%、五 +1.26%（不採用）"),
    ],
    "newHigh": [
        ("大盤季線（第二輪）", "前一天加權在季線下的 50 筆每筆 −0.44%（2021 起 −6.08%）；季線上 +2.02% → 進場前一天再確認一次大盤在季線上"),
        ("前一天加權漲跌（第二輪）", "漲 ≥ 1% +4.15%（141 筆；兩段都好）；跌 ≥ 1% +2.30%（2021 起 +0.98%）；其他 +1.63%"),
        ("前一晚費半（第二輪）", "漲 ≥ 1% +3.07%（2021 起 +5.39%）；跌 ≥ 1% +1.65%（2021 起 +0.86%）"),
        ("前一晚 VIX（第二輪）", "≥ 20 +2.02%、< 20 +1.92%（沒差）"),
        ("同產業一天最多 1 檔（第二輪）", "+1.98%（略好）"),
        ("前一天當沖比（第二輪）", "≥ 50% +2.36%、< 20% +1.71%"),
        ("前一天融資買進佔成交（2021-12 起，第二輪）", "≥ 15% +3.82%（26 筆）、< 5% +2.13%、5～15% +2.18%"),
        ("星期（第二輪）", "一 +1.83%、二 +2.30%、三 +2.39%、四 +0.63%、五 +2.23%（不採用）"),
    ],
    "txTrial": [
        ("結算日（每月第 3 個星期三，第二輪）", "47 天每天 +88.6 點（≤2023 +81.0、2024 起 +97.3）；非結算日 +29.0 點 → 結算日效果更好（兩段都是）"),
        ("前一晚 VIX（第二輪）", "≥ 20 每天 +42.3 點（≤2023 +13.3、2024 起 +137.0）；< 20 +25.1 點"),
        ("前一晚 S&P500 漲跌 ≥ 1%（第二輪）", "+40.9 點（≤2023 +1.6、2024 起 +107.6）；< 1% +28.4 點 → 不穩"),
        ("大盤季線（第二輪）", "季線上 +18.9 點、季線下 +63.0 點（≤2023 兩邊一樣，2024 起季線下 +160.4）"),
        ("星期（第二輪）", "一 +23.3、二 +67.7、三 +39.7、四 +29.3、五 −7.6 點（星期五最差）"),
    ],
    "txRegime": [
        ("前一天加權漲跌 ≥ 1%（第二輪）", "每天 +23.9 點（≤2023 +4.0、2024 起 +41.6）；< 1% +5.9 點（≤2023 +3.6）→ 2024 前沒差，不採用"),
        ("前一晚 VIX（第二輪）", "≥ 20 +14.9 點（≤2023 +1.5）；< 20 +10.3 點"),
        ("結算日（第二輪）", "+17.4 點 vs 非結算日 +11.8 點"),
        ("大盤季線（第二輪）", "季線上 +7.9 點、季線下 +22.0 點（≤2023 +4.6 vs +2.2）"),
        ("星期（第二輪）", "一 +15.8、二 +24.3、三 +5.6、四 −4.6、五 +19.7 點"),
    ],
    "txNight": [
        ("結算日晚上（第 3 個星期三，第二輪）", "74 天每天 −18.8 點（≤2023 +5.7、2024 起 −47.5）；非結算日 +7.6 點 → 2024 起結算日晚上最好不做（換月、新近月合約）"),
        ("前一晚 VIX（第二輪）", "≥ 20 每天 +10.3 點（兩段都較好）；< 20 +3.5 點"),
        ("前一晚 S&P500 漲跌 ≥ 1%（第二輪）", "+11.7 點（≤2023 +3.1）；< 1% +4.2 點"),
        ("大盤季線（第二輪）", "季線上 +1.4 點、季線下 +17.6 點（兩段都是季線下較好）→ 多空不明、波動大時突破較有效"),
        ("星期（第二輪）", "一 +0.1、二 +8.6、三 −7.6、四 +23.0、五 +7.6 點"),
    ],
    "txRebound": [
        ("前一天加權漲跌 ≥ 1%（第二輪）", "13 天每天 +106.4 點；< 1% 45 天 +15.0 點（2024 起 −14.9）→ 樣本太少"),
        ("大盤季線（第二輪）", "季線上 +26.3 點（39 天）、季線下 +54.4 點（19 天）"),
        ("前一晚 VIX（第二輪）", "≥ 20 +30.9 點、< 20 +38.7 點"),
        ("星期（第二輪）", "三 +151.2 點、二 −28.2 點（每組只有 10 幾天，不採用）"),
    ],
    "exhaust": [
        ("前一天加權跌 ≥ 1%、融資買進佔比（其他當沖空單都有效的兩個條件）", "已測（第三輪因子掃描，樣本內三分位切）：前一天加權方向一致但不顯著（漲的那組比跌的那組差 0.08%／0.23%，t −0.3／−0.8）；融資買進佔比樣本內外方向相反（高的那組 −0.60%／+0.06%）→ 都不採用；評分改用 20 日漲幅、昨天收盤位置（scripts/strat_score.py）"),
        ("09:00～09:30 力竭 vs 09:30 後力竭分開看", "越早越好，09:45 前都賺（2026-12-26 補測，data/research/round7/opt_fill.json）：09:00～09:30 每筆 +0.89%、夏普 2.07（679 筆；樣本內 +1.10%、樣本外 +0.72%）；09:30～09:45 +0.55%、1.26（466 筆；+0.76%、+0.33%）；09:45～10:00 只剩 +0.16%、0.30（295 筆）。兩段合做 2.36，比只做 09:30 前高 → 維持 09:45。1 分 K 涵蓋率：候選股 2020 年 92%、2021 年起 96～99%；只看涵蓋率 ≥ 90% 的 81 個月結果一樣（合計 2.35）"),
    ],
    "theme": [
        ("族群成交占全市場比重放大才買（換掉「社群／新聞熱度」：沒有歷史社群資料）", "不採用（2026-12-26 補測，data/research/round7/opt_fill.json）：現行夏普 1.13、每筆 +13.07%、DD −36.4%。近 20 日比重 ÷ 近 120 日比重 ≥ 1.2 才買 1.01、+13.35%、DD −41.3%（411 筆）；≥ 1.5 0.97（290 筆）；反過來 < 1.2 的 1.07、DD −23.7%（196 筆）→ 資金熱度高沒有加分"),
        ("和動能輪動重疊時只做一個", "幾乎沒差（2026-12-26 補測，data/research/round7/opt_fill.json）：點火選的 1,789 檔次裡，只有 46 檔次（2.6%）動能輪動當時也持有。這些不買：夏普 1.13 → 1.16、每筆 +13.07% → +13.47%、DD −36.4% → −37.2%。重疊的那些平均 −3.5%（43 次，樣本少）"),
        ("改買族群成交值最大的 10 檔（換掉「族群 ETF」：repo 沒有 00891、00881 的長期日線，用大型股一籃子近似）", "差不多（2026-12-26 補測，data/research/round7/opt_fill.json）：夏普 1.13 → 1.18、每筆 +13.07% → +12.68%、DD −36.4% → −33.9%；樣本內 0.78 → 0.78、樣本外 1.23 → 1.30。改善小，但要多買 7 檔 → 不改"),
    ],
    "bottom": [
        ("加大盤融資維持率（< 140% 才算深跌）", "樣本太少、不採用（2026-12-26 補測，data/research/round7/opt_fill.json）：2013 年起才算得出維持率，38 次訊號只有 17 次有值。< 140% 只有 3 次（平均 +8.3%）、≥ 140% 14 次（+4.2%）；< 150% 11 次 +5.7%、≥ 150% 6 次 +3.5%。方向是維持率越低反彈越大，但加 < 140% 會只剩 3 次。2021-11 前是推算值，和每日公式平均差 8 個百分點"),
        ("恐慌開盤日（dt_panic）收盤買、抱 20 天", "不建議（2026-12-26 補測，data/research/round7/opt_fill.json）：2012 起 59 次，每筆 +0.80%、夏普 0.24、DD −45.1%（樣本外 0.09），比隨機挑日子買（平均 +0.90%）還差；同期間現行訊號 18 次 +4.91%、0.71。兩種都做 0.33 → 恐慌開盤只適合當沖"),
        ("改用台指期 1 口，或每日 2 倍槓桿（0050 正 2 沒有歷史價，用加權每日 2 倍、扣內扣費用近似）", "槓桿只放大、沒有變好（2026-12-26 補測，data/research/round7/opt_fill.json）：每日 2 倍每筆 +3.31% → +6.65%，夏普 0.56 → 0.57，DD −33.7% → −66.0%。大台 1 口：38 次裡 9 次在 20 天內跌超過 7.5%，最慘 −19.6%；照 2026-12-24 加權 38,040 點，1 口合約約 761 萬元，撐過最慘那次約要準備 219 萬元（虧損 149 萬＋原始保證金 70.1 萬）"),
    ],
}
NEW_SUM = {
    "theme": "2026-12-13 使用者同意：每個點火族群改成只買點火日前 60 天漲最多的 3 檔（第六輪：夏普 0.95 → 1.05、樣本內外 1.18／1.07；docs/research/round4_2026-12-13.md 第 9 節）；輪動版另見第 3 節。2026-12-25 使用者決定族群改成一檔只歸一個主要業務（夏普 1.07 → 1.13、回撤 −32.3% → −36.4%）。",
    "g85": "前一天加權跌 ≥ 1% 後的開高最該空（每筆 +0.84%，兩段都好）；前一天加權漲 ≥ 1% 後只有 +0.07% → 前一天大漲後減半。",
    "dtFade": "前一天融資買進佔成交 < 5% 的每筆 +0.65%、≥ 15% 的 −0.08%（2021-12 起）→ 融資追價多的不要空；前一天加權跌 ≥ 1% +0.56%。",
    "luLock": "前一天融資買進佔成交 ≥ 15% 的只有 +0.13%（104 筆）、< 5% 的 +1.83% → 建議排除融資追價 ≥ 15% 的；前一天加權跌 ≥ 1% +2.03%、VIX ≥ 20 +1.50%。",
    "gWeak": "前一天加權跌 ≥ 1% 後每筆 +1.03%（兩段都 +1.0%）、漲 ≥ 1% 後只有 +0.16% → 大盤大漲那天的跟漲股隔天少做。2026-12-13 使用者同意相關係數門檻 0.5 → 0.4（第四輪：夏普 1.74 → 2.03、三段子期間都變好；新增的 3,085 筆每筆 +0.37%，2015 起每年都正；docs/research/round4_2026-12-13.md）。2026-12-25 試過族群改成一檔只歸一個主要業務：09:20 進場口徑夏普 1.98 → 1.80、開盤空口徑 2.00 → 1.81，使用者決定換回。",
    "exdiv": "前一天加權跌 ≥ 1% 的只有 +0.20%（62 筆）、漲 ≥ 1% 的 +1.71% → 除息前大盤已經大跌的少做；前一晚費半漲 ≥ 1% +2.11%。2026-12-13 使用者同意：除息前一天加權跌 ≥ 1% 改成不做（第六輪：夏普 1.85 → 2.22；docs/research/round4_2026-12-13.md 第 9 節）。",
    "newHigh": "進場前一天大盤在季線下的 50 筆每筆 −0.44%（2021 起 −6.08%）→ 進場前一天再確認季線；前一天加權漲 ≥ 1% +4.15%。",
    "txTrial": "每月結算日（第 3 個星期三）每天 +88.6 點、其他日子 +29.0 點，兩段都是；星期五 −7.6 點最差。",
    "txNight": "2024 起結算日晚上每天 −47.5 點（之前 +5.7）；季線下 +17.6 點 vs 季線上 +1.4 點（兩段都是）。2026-12-13 使用者同意開盤區間 30 → 20 分鐘（第四輪：夏普 0.91 → 1.18、三段子期間都變好、近 250 天 0.12 → 0.82；鄰近值不平滑，部分可能是運氣；docs/research/round4_2026-12-13.md）。",
}

# docs/strategies.md 的段落（舊研究的結論、10 個優化點、應用、歷史案例）搬進制式報告
OLD_TITLE = {"luLock": "漲停隔日黑K（一家主鎖）", "exhaust": "早盤力竭反轉（盤中當沖）", "exdiv": "除息黑 K 放空（波段 4 天）",
             "g85": "85g 當沖放空", "gWeak": "強勢族群中的弱勢股（當沖空）", "txTrial": "台指期試行規則（09:15 位置在中間做 2:1，其他順勢）",
             "txRegime": "台指期 Regime 一天一筆", "theme": "族群點火（波段 120 天）", "txNight": "台指期夜盤美股段突破",
             "newHigh": "創新高動能（波段 11 天）", "dtFade": "高當沖比反轉（當沖空）", "txRebound": "台指期開盤下殺量縮反彈（做多）",
             "bottom": "底部訊號（加權指數 20 天）"}


def old_texts(name: str) -> dict:
    import re
    s = (Path(__file__).resolve().parent.parent / "docs" / "strategies.md").read_text(encoding="utf-8")
    for sec in re.split(r"\n## ", s)[1:]:
        if sec.split("\n", 1)[0].strip() != OLD_TITLE.get(name):
            continue

        def para(tag):
            m = re.search(r"\*\*" + tag + r"\*\*[：:]\s*(.+?)(?:\n\n|\Z)", sec, re.S)
            return m.group(1).strip() if m else None
        m = re.search(r"\*\*10 個優化點\*\*\s*\n(.+?)(?:\n\n\*\*|\Z)", sec, re.S)
        opts = []
        for line in (m.group(1).split("\n") if m else []):
            mm = re.match(r"\s*\d+\.\s*(.+)", line)
            if mm:
                t = mm.group(1).strip()
                k = re.split(r"[：:]", t, maxsplit=1)
                opts.append((k[0].strip() + "（原研究）", k[1].strip()) if len(k) == 2 else ("原研究", t))
        return {"conclusion": para("結論"), "app": para("應用"), "cases": para("歷史案例"), "opts": opts}
    return {}


def data_check(name: str) -> str:
    if name in ("g85", "dtFade", "luLock", "gWeak", "exdiv", "newHigh"):
        return checks.fmt(checks.series_check({c: [[r[0], r[4]] for r in d] for c, d in SC.px().items()}))
    return "沿用原研究程式的資料處理（未另外檢核）"


def main():
    import json
    import re
    md_only = "--md" in sys.argv
    want = {a for a in sys.argv[1:] if not a.startswith("--")} or set(JOBS)
    for name in [k for k in JOBS if k in want]:
        spec, run, _ = JOBS[name]
        spec.idea, spec.economics = IDEA[name]
        rp = report.DATA / "research" / "reports" / f"{spec.id}.json"
        print(f"===== {name}")
        if md_only and rp.exists():
            out = json.loads(rp.read_text(encoding="utf-8"))
            out["spec"] = spec.__dict__
            prev = (report.DOCS / f"{spec.id}.md").read_text(encoding="utf-8") if (report.DOCS / f"{spec.id}.md").exists() else ""
            m = re.search(r"每天平均 ([0-9.]+) 筆、最多 ([0-9]+) 筆", prev)
            x = {"perDayAvg": float(m.group(1)), "perDayMax": int(m.group(2))} if m else {}
        else:
            out = run_pipeline(spec, run, n_random=5, walk_forward=bool(spec.grid), train_years=3 if spec.start >= "2014" else 5)
            x = out["steps"].get("base_extra") or {}
        g = out["gate"]
        bad = [c["name"] for c in g["checks"] if c["ok"] is False]
        old = old_texts(name)
        md = report.build(
            out,
            conclusion=f"制式流程判定「{g['verdict']}」" + (f"，沒過：{'、'.join(bad)}" if bad else "，門檻全部通過")
            + "。這些規則都是看過全期資料才定的，樣本外不乾淨，實盤紀錄才是真正的樣本外。"
            + (f" 每天平均 {x['perDayAvg']:.1f} 筆、最多 {x['perDayMax']} 筆。" if x.get("perDayAvg") else "")
            + (f" 同時持有平均 {x['concAvg']:.1f} 筆、最多 {x['concMax']}。" if x.get("concAvg") else "")
            + (f"\n\n原研究結論（docs/strategies.md）：{old['conclusion']}" if old.get("conclusion") else "")
            + (f"\n\n第二輪優化（2026-12-12）：{NEW_SUM[name]}" if NEW_SUM.get(name) else ""),
            optimizations=[(f"參數 {k}", "見第 5 節參數表") for k in spec.grid] + old.get("opts", []) + NEW_OPT.get(name, []),
            application=(old.get("app") or "規則與推播照現在線上程式（見上線狀態）。") + " 本報告只重算數值與驗證，沒有改線上規則。",
            cases=[old["cases"]] if old.get("cases") else None,
            data_check=data_check(name), survivorship=BIAS.get(name, SV))
        print(report.save(out, md), g["verdict"], f"{out.get('elapsed')}s")


if __name__ == "__main__":
    main()
