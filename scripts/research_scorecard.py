#!/usr/bin/env python3
"""
策略總表：把目前在推播的策略用「線上同一套規則」重跑出逐筆交易，再用 strat_metrics 算同一套數值
（夏普、每筆平均、勝率、最大回撤、資金、持倉天數…；見 AGENTS.md 回報規則）

當沖空單（隔天空、收盤補；85g、黑K 09:05、空族群弱勢 09:20 空（2026-12-19 起，有 1 分 K 才用延後價、其餘用開盤價），高當沖比開高走低開盤空；停損一律昨收 +7.5%；開盤已超過停損價或開跌停不做；成本 0.23%）：
  g85 85g 開高走低、（tvLimit 高週轉＋漲停 2026-12 刪除）dtFade 高當沖比＋開高走低、luLock 漲停隔日黑K（一家主鎖）、gWeak 空族群弱勢
  參數＝data/strategy/daytrade_params.json 目前值
  資料：data/research/yahoo_adj 原始日線（2012 起）、dt_hist（當沖量 2014 起）、limitup_brokers（分點 2022 起）、
       data/industry/moneydj.json（族群，用現在的成分股）、data/strategy/shares.json（股本，用現在的）
  資金曲線：每檔固定金額（1 單位）、本金＝「9 成的日子夠用」的檔數 × 1 單位（超過的日子照做，等於偶爾加碼），不複利
  沒辦法重現的：歷史處置股、暫停先賣後買清單（線上會排除）、券源、盤中滑價
輸出 data/research/scorecard.json；用法：python scripts/research_scorecard.py [策略名…]
"""
from __future__ import annotations

import glob
import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import strat_metrics as M  # noqa: E402
from build_strategy import DT_STOP, limit_up  # noqa: E402
import dt_entry as DE  # noqa: E402  （停損價往下取到一檔，和推播一致；2027-01-02 使用者同意，DT_STOP_RAW=1 回舊口徑）

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "research" / "scorecard.json"
DT_COST = 0.23
EX_FROM = "2020-02"   # 早盤力竭從哪個月開始算（1 分 K 2020-03 起；候選用前一天，所以從 2020-02 底起）
EX_LAST = 45   # 早盤力竭：只做 09:45 前進場的訊號（使用者 2026-12-11 指定；12-06～12-11 是 09:30、之前 10:00）
FROM = "2012-01-01"
PARTS = (("2012-18", "2012", "2019"), ("2019-22", "2019", "2023"), ("2023+", "2023", "2100"))

_PX = None


def px():
    """{代號: [[日期, 開, 高, 低, 收, 量(股)], ...]}（原始價，只留普通股）"""
    global _PX
    if _PX is None:
        last = sorted(Path(x).stem for x in glob.glob(str(DATA / "daily" / "20*.json")))[-1]
        _PX = {}
        for f in glob.glob(str(DATA / "research" / "yahoo_adj" / "*.json")):
            j = json.loads(Path(f).read_text(encoding="utf-8"))
            c = j["code"]
            if len(c) == 4 and c.isdigit() and c[0] != "0":
                _PX[c] = [r[:6] for r in j["d"] if r[0] <= last and all(r[1:5])]
    return _PX


def by_day():
    out = defaultdict(list)
    for c, d in px().items():
        for i in range(61, len(d) - 1):
            if d[i][0] >= FROM and d[i][5]:
                out[d[i][0]].append((c, i))
    return out


_DAYS = None


def all_days():
    global _DAYS
    if _DAYS is None:
        _DAYS = sorted({r[0] for d in px().values() for r in d})
    return _DAYS


def is_lu(cl, pc):
    return pc > 0 and cl >= limit_up(pc) - 0.006


def short(d, i, gap_lo=-99.0, gap_hi=99.0):
    """第 i 天訊號 → i+1 開盤空、收盤補；回傳 (淨報酬 %, 停損了沒) 或 None（沒觸發）"""
    cl = d[i][4]
    o1, h1, l1, c1 = d[i + 1][1:5]
    if abs(c1 / cl - 1) > 0.11:   # 壞資料（分割、減資）
        return None
    gap = round((o1 / cl - 1) * 100, 2)
    if gap <= -9.5 or gap >= DT_STOP or not (gap_lo <= gap < gap_hi):
        return None
    stop = DE.stop_price(cl, DT_STOP)
    ex = stop if h1 >= stop else c1
    return -(ex / o1 - 1) * 100 - DT_COST, h1 >= stop


def params():
    return (json.loads((DATA / "strategy" / "daytrade_params.json").read_text(encoding="utf-8")).get("current") or {})


# ---------------- 當沖空單：訊號 ----------------

def sig_g85(P):
    p = P["g85"]
    out = []
    for t, xs in by_day().items():
        xs = sorted(xs, key=lambda ci: -(px()[ci[0]][ci[1]][4] * px()[ci[0]][ci[1]][5]))[:int(p["top"])]
        for c, i in xs:
            d = px()[c]
            cl, pc, c5 = d[i][4], d[i - 1][4], d[i - 5][4]
            prev, p5 = (cl / pc - 1) * 100, (cl / c5 - 1) * 100
            if abs(prev) > 11 or not (prev >= 9.5 or p5 >= p["run5"]):
                continue
            if p.get("noLimit") and prev >= 9.5:
                continue
            if p.get("extMax", 99) < 99 and (cl / st.mean(x[4] for x in d[i - 19:i + 1]) - 1) * 100 >= p["extMax"]:
                continue
            out.append((t, c, i, p["gapLo"], p["gapHi"]))
    return out


def sig_dtfade(P):
    p = P["dtFade"]
    dt = {}
    for f in glob.glob(str(DATA / "research" / "dt_hist" / "20*.json")):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v.get("tw") or v.get("tp"):
                # 2014-06-27 以前櫃買的欄位是金額不是股數（比值會變成幾千 %，全部誤判成高當沖比），不用
                dt[d] = {**(v.get("tw") or {}), **((v.get("tp") or {}) if d >= "2014-06-30" else {})}
    out = []
    for t, xs in by_day().items():
        x = dt.get(t)
        if not x:
            continue
        for c, i in xs:
            d = px()[c]
            o, cl, v, pc = d[i][1], d[i][4], d[i][5], d[i - 1][4]
            if cl * v / 1e8 < p["minVal"] or not (cl < o) or abs(cl / pc - 1) > 0.11:
                continue
            if (cl / pc - 1) * 100 < p["minRet"] or min(100.0, x.get(c, 0) / v * 100) < p["dtMin"]:
                continue
            out.append((t, c, i, p.get("gapMin", -99), p.get("gapMax", 99)))
    return out, min(dt) if dt else None


def sig_lulock(P):
    import limitup_lock as LL
    p = P["luLock"]
    recs = {}
    for f in glob.glob(str(DATA / "research" / "limitup_brokers" / "20*.json")):
        recs.update(json.loads(Path(f).read_text(encoding="utf-8")))
    out = []
    for t, xs in by_day().items():
        for c, i in xs:
            d = px()[c]
            cl, pc = d[i][4], d[i - 1][4]
            if not (is_lu(cl, pc) and abs(d[i][2] - cl) < 0.006 and cl * d[i][5] >= LL.MIN_VALUE):
                continue
            rec = recs.get(f"{t}|{c}")
            f = LL.features(rec) if rec else None
            if f and f["top1"] >= p["top1"] and not f["foreign"]:
                out.append((t, c, i, p["gapMin"], p["gapMax"]))
    first = min(k.split("|")[0] for k in recs) if recs else None
    return out, first


def sig_gweak(P, lead=None):
    """lead：給一個 dict 就順便記下每筆的龍頭 {(訊號日, 代號): (龍頭代號, 龍頭在 px 的位置)}（研究用，不影響訊號）"""
    from theme_groups import weak_groups
    p = P.get("gWeak", {})
    mem_of = defaultdict(list)
    for g, cs in weak_groups().items():   # 跟上線一致
        for c in cs:
            mem_of[c].append(g)
    out = []
    for t, xs in by_day().items():
        grp = defaultdict(list)
        for c, i in xs:
            if c not in mem_of:
                continue
            d = px()[c]
            r = d[i][4] / d[i - 1][4] - 1
            if abs(r) > 0.11:
                continue
            for g in mem_of[c]:
                grp[g].append((c, i, r))
        best = {}
        for g, mem in grp.items():
            leaders = [(c, i) for c, i, r in mem if is_lu(px()[c][i][4], px()[c][i - 1][4]) and px()[c][i][4] >= px()[c][i][2] * 0.999]
            if not leaders:
                continue
            lc, li = max(leaders, key=lambda x: px()[x[0]][x[1]][4] * px()[x[0]][x[1]][5])
            L = px()[lc]
            lr = [L[k][4] / L[k - 1][4] - 1 for k in range(li - 60, li)]
            for c, i, r in mem:
                d = px()[c]
                if c == lc or not (p.get("rMin", 0.02) <= r < 0.09) or d[i][4] * d[i][5] < 5e7:
                    continue
                try:
                    cor = st.correlation(lr, [d[k][4] / d[k - 1][4] - 1 for k in range(i - 60, i)])
                except st.StatisticsError:
                    continue
                if cor >= p.get("corr", 0.4) and (c not in best or cor > best[c][0]):
                    best[c] = (cor, i, lc, li)
        top = sorted(best.items(), key=lambda kv: -(px()[kv[0]][kv[1][1]][4] * px()[kv[0]][kv[1][1]][5]))[:int(p.get("top", 10))]
        for c, (_, i, lc, li) in top:
            out.append((t, c, i, p.get("gapMin", 0.0), p.get("gapMax", 99.0)))
            if lead is not None:
                lead[(t, c)] = (lc, li)
    return out


EX_SEEN: dict = {}   # 每週復盤診斷用：{(交易日, 代號): 有沒有 1 分 K}（exhaust_trades 跑過才有）


EX_POOL: dict = {}   # 隨機對照用：{日期: [(代號, 1 分 K)]}＝當天有 1 分 K、開高 < 3% 的全部候選
EX_TIMES: list = []  # 每筆真實進場的 (日期, 代號, 分鐘)


def exhaust_trades():
    """早盤力竭反轉（research_intraday2 ①，不看量、停損昨收 +7.5%、開高 ≥ 3% 不做）；樣本＝intraday_1m 有的股票（熱門股為主，有偏差）"""
    import research_crowd_short as cs
    import research_intraday as ri
    import research_intraday2 as r2
    # 候選（build_exhaust）：A 散戶擁擠＝週轉前 50、當沖比 ≥ 60%、收漲沒漲停、收紅K；B 高週轉＝週轉前 20、當沖比 ≥ 30%
    byd = defaultdict(list)
    for r in cs.rows_all():
        if r["d"] >= EX_FROM and r["turn"] and r["dt"] is not None:
            byd[r["d"]].append(r)
    cand = set()
    for d, xs in byd.items():
        xs.sort(key=lambda r: -r["turn"])
        for k, r in enumerate(xs, 1):
            a = k <= 50 and r["dt"] >= 60 and 0 < r["ret"] < 9.5 and not r["black"]
            if a:   # 2026-12-20 使用者：只推藍燈 A（散戶擁擠），白燈 B 高週轉不做（docs/research/exhaust_ab.md）
                cand.add((r["n"], r["code"]))
    EX_SEEN.clear()
    EX_SEEN.update({k: False for k in cand})
    EX_POOL.clear()
    EX_TIMES.clear()
    out = []
    for d, stocks in ri.load_bars(cand).items():   # 只載候選，不然隨機對照會吃光記憶體
        for c, s in stocks.items():
            if (d, c) not in cand:
                continue
            EX_SEEN[(d, c)] = True
            m = s["m"]
            if not m or m[min(m)][0] >= 300:
                continue
            EX_POOL.setdefault(d, []).append((c, m))
            x = r2.exhaust(m, s["pc"], "none")
            if not x or x[0] >= EX_LAST:
                continue
            r = r2.short_from(m, x[0], stop_bp=750)
            if r is not None:
                out.append((d, c, r[0], r[1]))
                EX_TIMES.append((d, c, x[0]))
    return out


def exhaust_random(pool, times, rnd, same_stock=False):
    """早盤力竭的隨機對照：同一天、同樣筆數，進場分鐘從真實進場分鐘裡隨機抽（同一套停損、收盤補、成本）
    same_stock=False：股票從當天全部候選隨機抽（檢查「力竭型態」有沒有用）；True：股票不變、只有時間隨機"""
    import research_intraday2 as r2
    ts = [t for *_, t in times]
    out = []
    for d, c, _ in times:
        xs = pool[d]
        for _k in range(20):   # 抽到已經漲過停損價（+7.5%）的分鐘就重抽
            c1, m = next(x for x in xs if x[0] == c) if same_stock else rnd.choice(xs)
            r = r2.short_from(m, rnd.choice(ts), stop_bp=750)
            if r is not None:
                out.append((d, c1, r[0], r[1]))
                break
    return out


def euphoria_trades():
    """狂歡開盤放空（dt_euphoria，2026-12-17 上線）：直接用研究程式的回測（research_dt_euphoria.run，參數＝SPEC.params，跟上線一致）
    需要 data/research/yahoo_adj（只有 Actions 有）→ [(日期, 代號, 每筆 %（扣成本）, 是否停損)]"""
    import research_dt_euphoria as eu
    res = eu.run(eu.SPEC.params)
    return [(t["in"], t["code"], t["ret"] * 100, t.get("why") == "停損") for t in res.trades]


def intraday_report(rows, name):
    trades, byd = [], defaultdict(list)
    for d, c, r, stopped in rows:
        trades.append({"in": d, "out": d, "ret": r / 100, "hold": 0, "code": c, "stopped": stopped})
        byd[d].append(r)
    return _dt_rep(trades, byd, name)


def daytrade_report(sigs, name, since=None):
    trades, byd = [], defaultdict(list)
    for t, c, i, lo, hi in sigs:
        if since and t < since:
            continue
        d = px()[c]
        r = short(d, i, lo, hi)
        if r is None:
            continue
        d1 = d[i + 1][0]
        trades.append({"in": d1, "out": d1, "ret": r[0] / 100, "hold": 0, "code": c, "stopped": r[1]})
        byd[d1].append(r[0])
    return _dt_rep(trades, byd, name)


DELAY = {"g85": 5, "luLock": 1, "gWeak": 20}   # luLock 2026-12-28 起 09:01（使用者同意，docs/research/dtentry.md）；g85 改看進場分數，用 live_entry_report   # 2026-12-19 使用者同意延後放空：85g、黑K 09:01～09:05（總表取 09:05 保守）、空族群弱勢 09:20


def daytrade_report_delay(sigs, name, m, since=None):
    """延後放空口徑：2020-03 起有 1 分 K 的那幾筆用第 m 分鐘那根 1 分 K 開盤價空（只用之前收完的 K 棒；進場前已碰到昨收 +7.5% 就不空）、
    碰停損出場否則收盤補；沒有 1 分 K 的（2020-03 前、非熱門股）退回開盤價（同 research_dt_besttime.py／營運復盤重播口徑）"""
    import research_dt_timing as TM   # 放這裡避免循環 import
    pend, need = [], set()
    for t, c, i, lo, hi in sigs:
        if since and t < since:
            continue
        d = px()[c]
        r = short(d, i, lo, hi)
        if r is None:
            continue
        pend.append((c, i, r))
        if d[i + 1][0] >= "2020-03":
            need.add((d[i + 1][0], c))
    MM = TM.load_1m(need)
    trades, byd, n1, n0, ran = [], defaultdict(list), 0, 0, 0
    for c, i, r in pend:
        d = px()[c]
        d1 = d[i + 1][0]
        ret, hit = r
        bars = (MM.get((d1, c)) or (None, None))[1]
        if bars and bars[0][0] == 0:
            pc, (o1, h1, l1, c1) = d[i][4], d[i + 1][1:5]
            b0 = 1 + bars[0][1] / 10000
            P = lambda x: o1 * (1 + x / 10000) / b0  # noqa: E731
            stop = DE.stop_price(pc, DT_STOP)
            pre = [b for b in bars if b[0] < m]
            nb = [b for b in bars if b[0] >= m]
            if nb and nb[0][0] <= m + 2:
                ent = P(nb[0][1])
                if any(P(b[2]) >= stop for b in pre) or ent >= stop:
                    ran += 1
                    continue
                hit = any(P(b[2]) >= stop for b in nb)
                ret = -((stop if hit else c1) / ent - 1) * 100 - DT_COST
                n1 += 1
            else:
                n0 += 1
        else:
            n0 += 1
        trades.append({"in": d1, "out": d1, "ret": ret / 100, "hold": 0, "code": c, "stopped": hit})
        byd[d1].append(ret)
    rep = _dt_rep(trades, byd, name)
    rep["entry"] = {"minute": m, "time": f"09:{m:02d}", "with1m": n1, "openFallback": n0, "skippedRan": ran,
                    "note": f"有 1 分 K 的 {n1} 筆用 09:{m:02d} 進場；其餘 {n0} 筆（2020-03 前或非熱門股）用開盤價；進場前已噴到停損價不空 {ran} 筆"}
    return rep


def _dt_rep(trades, byd, name, days=None, slots=None):
    trades.sort(key=lambda x: x["in"])
    if not trades:
        return {"name": name, "n": 0}
    first = days[0] if slots else trades[0]["in"]
    alld = [x for x in (days or all_days()) if x >= first]
    per = [len(v) for v in byd.values()]
    cap = slots or sorted(per)[int(len(per) * 0.9)]   # slots：研究規則寫死「每檔 1/N 本金」的策略照 N；其他＝ 每檔固定 1 單位（100），本金＝9 成的日子夠用的檔數
    pnl = {d: sum(byd.get(d, [])) for d in alld}
    rep = M.from_daily_pnl(pnl, 100.0 * cap, trades)
    rep["perDay"] = {"avg": st.mean(per), "p90": sorted(per)[int(len(per) * 0.9)], "max": max(per), "daysWithTrade": len(per) / len(alld) * 100}
    rep["stopRate"] = sum(t["stopped"] for t in trades) / len(trades) * 100
    rep["parts"] = {}
    for p, a, b in PARTS:
        sub = {d: v for d, v in pnl.items() if a <= d < b}
        tr = [t for t in trades if a <= t["in"] < b]
        if len(sub) > 60 and tr:
            rr = M.from_daily_pnl(sub, 100.0 * cap, tr)
            rep["parts"][p] = {"sharpe": rr["sharpe"], "avg": rr["trades"]["avg"], "mdd": rr["mdd"], "n": len(tr)}
    rep["best"] = sorted(trades, key=lambda x: -x["ret"])[:3]
    rep["worst"] = sorted(trades, key=lambda x: x["ret"])[:3]
    rep["name"] = name
    return rep


def blackk2_report(fid, name):
    """股性黑K、弱勢股急漲試行版：讀 research_blackk2.py 的 09:05 逐筆（2020-06 起、1 分 K、每天 Z 最高 10 檔、已扣成本）"""
    import csv
    trades, byd = [], defaultdict(list)
    with open(DATA / "research" / "reports" / f"dt_{fid}_0905_trades.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            d, v = r["日期"], float(r["報酬%（扣成本）"])
            trades.append({"in": d, "out": d, "ret": v / 100, "hold": 0, "code": r["代號"], "stopped": r["出場"].startswith("停損")})
            byd[d].append(v)
    return _dt_rep(trades, byd, name, [d for d in sorted(_twii()) if d <= max(byd)])


def blackk3_report():
    """股性黑K（2026-12-30 起線上用的偏黑分數版）：讀 research_blackk3_model.py 的逐筆（2021-06-10 起、09:05 空、已扣成本 0.23%＋滑價 0.10%），每檔固定 1/10 本金"""
    import csv
    trades, byd = [], defaultdict(list)
    with open(DATA / "research" / "reports" / "dt_blackk3_trades.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            d, v = r["進場日"], float(r["報酬%（扣成本）"])
            trades.append({"in": d, "out": d, "ret": v / 100, "hold": 0, "code": r["代號"], "stopped": r["出場原因"].startswith("停損")})
            byd[d].append(v)
    rep = _dt_rep(trades, byd, "股性黑K（偏黑分數，09:05 空、收盤補，每天 10 檔）", [d for d in sorted(_twii()) if min(byd) <= d <= max(byd)], slots=10)
    rep["slots"] = 10
    return rep


def covernext_report():
    """融券最後回補日隔天放空：讀研究的逐筆明細（2015 起，股票開盤空、收盤補，已扣 0.23% 成本；個股期價差沒算）"""
    import csv
    trades, byd = [], defaultdict(list)
    with open(DATA / "research" / "reports" / "dt_covernext_trades.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            d, v = r["進場日"], float(r["報酬%（扣成本）"])
            trades.append({"in": d, "out": d, "ret": v / 100, "hold": 0, "code": r["代號"], "stopped": r["出場原因"].startswith("停損")})
            byd[d].append(v)
    return _dt_rep(trades, byd, "融券最後回補日隔天放空（用股票價格，09:00 空、收盤補，最多 10 檔）", [d for d in sorted(_twii()) if d <= max(byd)])


def fixed10_report(fid, name):
    """隔夜強日內弱、人氣王收紅、當沖比暴增：讀研究的 1 分 K 逐筆（2020-06 起，已扣成本 0.23%＋滑價 0.10%），每檔固定 1/10 本金，和研究報告同口徑"""
    import csv
    trades, byd = [], defaultdict(list)
    with open(DATA / "research" / "reports" / f"{fid}_0905_trades.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            d, v = r["日期"], float(r["報酬%（扣 0.33%）"])
            trades.append({"in": d, "out": d, "ret": v / 100, "hold": 0, "code": r["代號"], "stopped": r["出場"].startswith("停損")})
            byd[d].append(v)
    rep = _dt_rep(trades, byd, name, [d for d in sorted(_twii()) if "2020-06-01" <= d <= "2026-12-18"], slots=10)
    rep["slots"] = 10
    return rep


def live_entry_report(zh, name, slots):
    """2026-12-28 起看進場分數的兩個（隔夜強日內弱、85g）：讀 research_dtentry.py live 的逐筆（2020-06 起、已扣 0.33%）；2023 年以前的分數用另外三年的資料算"""
    import csv
    trades, byd = [], defaultdict(list)
    with open(DATA / "research" / "reports" / "dtentry_live_trades.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            if r["策略"] == zh:
                d, v = r["日期"], float(r["報酬%（扣 0.33%）"])
                trades.append({"in": d, "out": d, "ret": v / 100, "hold": 0, "code": r["代號"], "stopped": r["出場"] == "停損"})
                byd[d].append(v)
    rep = _dt_rep(trades, byd, name, [d for d in sorted(_twii()) if "2020-06-01" <= d <= "2026-12-18"], slots=slots)
    rep["slots"] = slots
    return rep


def bt_report(res, name, slots, note=None, exit_open=True):
    """用研究程式（bt.Result）的結果，數值和研究報告一致：複利的（eq）直接用報告的夏普、回撤、逐年；固定本金的（pnl）照報告的本金"""
    tr = [{**{k: t[k] for k in ("in", "out", "ret", "hold", "code")}} for t in sorted(res.trades, key=lambda t: t["in"])]
    if res.eq:
        ds = sorted(res.eq)
        rep = M.report(res.eq, tr, res.expo)
        rep["capital"], rep["compound"] = 100.0 * slots, True
        rep["perYearPct"] = rep["cagr"] if rep["years"] >= 1 else None        # 不到 1 年不年化
        cut = lambda a, b: M.report({d: res.eq[d] for d in ds if a <= d < b}, [t for t in tr if a <= t["in"] < b])  # noqa: E731
    else:
        ds, cap = sorted(res.pnl), res.capital * 100
        pn = {d: res.pnl[d] * 100 for d in ds}
        rep = M.from_daily_pnl(pn, cap, tr)
        cut = lambda a, b: M.from_daily_pnl({d: pn[d] for d in ds if a <= d < b}, cap, [t for t in tr if a <= t["in"] < b])  # noqa: E731
    ix, conc = {d: i for i, d in enumerate(ds)}, [0] * len(ds)
    for t in tr:
        for i in range(ix[t["in"]], ix[t["out"]] + (not exit_open)):                 # 開盤賣的，賣出那天不算持有
            conc[i] += 1
    act = sorted(x for x in conc if x)
    rep["conc"] = {"avg": st.mean(conc), "p90": act[int(len(act) * 0.9)], "max": max(act), "inMarket": len(act) / len(ds) * 100}
    rep["parts"] = {}
    for p, a, b in PARTS:
        if sum(a <= d < b for d in ds) > 60 and any(a <= t["in"] < b for t in tr):
            q = cut(a, b)
            rep["parts"][p] = {"sharpe": q["sharpe"], "avg": q["trades"]["avg"], "mdd": q["mdd"], "n": q["trades"]["n"]}
    pick = lambda xs: [{"in": t["in"], "code": t["code"], "ret": t["ret"]} for t in xs[:3]]  # noqa: E731
    rep["best"], rep["worst"] = pick(sorted(tr, key=lambda t: -t["ret"])), pick(sorted(tr, key=lambda t: t["ret"]))
    rep["name"], rep["slots"] = name, slots
    if note:
        rep["note"] = note
    return rep


def ovndip_report():
    """鎖漲停打開低接（research_sw_ovndip.py 同一套；資料都在 repo）"""
    import research_sw_ovndip as V
    res = V.run(V.SPEC.params)
    return bt_report(res, "鎖漲停打開低接（隔夜溢價開關打開才做，隔天開盤賣）", int(res.capital))


def disprule_report():
    """處置股下跌：2026-08-10 新制、只做處置起到進場前是跌的（research_disprule.py 的候選；和紙上追蹤同規則）；要 yahoo_adj（只有 Actions 有）"""
    import research_disprule as DR
    ev = DR.trades(flt=lambda m: m["rin"] <= 0)
    f = lambda q: {k: q[k] for k in ("sharpe", "mdd", "n", "avg", "win")}  # noqa: E731
    end = json.loads((DR.OUTD / "result.json").read_text(encoding="utf-8"))["asOf"]    # 截止日跟研究報告一樣，數字才對得起來；報告重跑就會跟著更新
    done = [m for m in ev if m["reg"] == "new" and DR.G["days"][m["x"]] <= end]       # 截止日還沒賣掉的不算，跟研究報告一樣
    rep = bt_report(DR.port(done, 5, 1.0, DR.NEW, end), "處置股下跌（新制，出關前 3 天開盤買、最後處置日收盤賣，5 檔）", 5,
                    "只有新制 2026-08-10 起約 4 個月，不年化；條件是從 18 個變體事後挑的", exit_open=False)
    rep["oldRule"] = f(DR.pstat([m for m in ev if m["reg"] == "old"], None, "2026-08-07"))          # 舊制（2012～2026-08-07）同條件，只當參考
    return rep


def earlyrev_report():
    """營收搶跑（sx_early_rev；research_swing51_final.py 同一套，要全部股票的日線，只有 Actions 有）"""
    import research_swing50_final as F
    import research_swing50_lib as L
    from research_swing51_rebuild import CANDS
    L.load()
    r = next(c for c in CANDS if c.id == "sx_early_rev")
    run = F.run_of(r)
    x = bt_report(run(r.params), "", 10)                                         # 研究主版本：當天收盤買；名單收盤後才算得出來，推播做不到，只當參考
    rep = bt_report(run(r.params, entry="open"), "營收搶跑（截止日後第 1 個交易日晚上出名單、隔天開盤買，抱 20 天、隔天開盤賣，10 檔）", 10,
                    "跟推播一致：隔天開盤買；研究主版本是當天收盤買（closeBuy）")
    rep["closeBuy"] = {**{k: x[k] for k in ("sharpe", "mdd", "cagr")}, **{k: x["trades"][k] for k in ("n", "avg", "win")}}
    return rep


# ---------------- 股票波段（每筆固定 1 單位、逐日按收盤計損益） ----------------

def swing_report(trades, name, extra=None, days=None):
    """trades：[{"code", "path": [(日期, 累計報酬 %（含成本，最後一天）)...]}]；每天損益＝累計報酬的變化"""
    pnl, conc, tr = defaultdict(float), defaultdict(int), []
    for t in trades:
        prev = 0.0
        for d, v in t["path"]:
            pnl[d] += v - prev
            conc[d] += 1
            prev = v
        tr.append({"in": t["path"][0][0], "out": t["path"][-1][0], "ret": prev / 100, "hold": len(t["path"]), "code": t["code"]})
    tr.sort(key=lambda x: x["in"])
    first = tr[0]["in"]
    alld = [x for x in (days or all_days()) if x >= first]
    cs = sorted(conc[d] for d in alld if conc[d])
    cap = cs[int(len(cs) * 0.9)]
    daily = {d: pnl.get(d, 0.0) for d in alld}
    rep = M.from_daily_pnl(daily, 100.0 * cap, tr)
    rep["name"] = name
    rep["conc"] = {"avg": st.mean(conc[d] for d in alld), "p90": cap, "max": max(cs), "inMarket": len(cs) / len(alld) * 100}
    rep["parts"] = {}
    for p, a, b in PARTS:
        sub = {d: v for d, v in daily.items() if a <= d < b}
        t2 = [t for t in tr if a <= t["in"] < b]
        if len(sub) > 60 and t2:
            rr = M.from_daily_pnl(sub, 100.0 * cap, t2)
            rep["parts"][p] = {"sharpe": rr["sharpe"], "avg": rr["trades"]["avg"], "mdd": rr["mdd"], "n": len(t2)}
    rep["best"] = [{"in": t["in"], "code": t["code"], "ret": t["ret"]} for t in sorted(tr, key=lambda x: -x["ret"])[:3]]
    rep["worst"] = [{"in": t["in"], "code": t["code"], "ret": t["ret"]} for t in sorted(tr, key=lambda x: x["ret"])[:3]]
    if extra:
        rep.update(extra)
    return rep


def exdiv_trades(skip_tw_drop: float | None = -1.0):
    """除權息黑K（build_exdiv 符合）：殖利率 ≥ 4%、除息前 20 日均成交 ≥ 5000 萬、除息前 30 天總公司淨買超 ≥ 2%；
    除息日開盤空、第 4 個交易日收盤補；有個股期用個股期成本 0.10%，沒有用融券 0.60%
    skip_tw_drop：除息前一天加權跌幅 ≤ 這個值（%）就不做（2026-12-13 使用者同意採用，第六輪：夏普 1.85 → 2.22）；None＝不過濾"""
    hist = json.loads((DATA / "strategy" / "exdiv_hq_hist.json").read_text(encoding="utf-8"))
    tw = _twii()
    twd = sorted(tw)
    twi = {d: i for i, d in enumerate(twd)}
    sf = set((json.loads((DATA / "strategy" / "stockfutures.json").read_text(encoding="utf-8")) or {}).get("codes", []))
    raw = {}
    out = []
    for k, (hq, _) in hist.items():
        c, d = k.split("_")
        if hq is None or hq < 2:
            continue
        if c not in raw:
            f = DATA / "research" / "yahoo_adj" / f"{c}.json"
            raw[c] = json.loads(f.read_text(encoding="utf-8"))["d"] if f.exists() else []
        R = [r for r in raw[c] if all(r[1:5]) and r[6]]
        idx = {r[0]: i for i, r in enumerate(R)}
        i = idx.get(d)
        if i is None or i < 21 or i + 4 > len(R):
            continue
        y = (1 - (R[i - 1][6] / R[i - 1][4]) / (R[i][6] / R[i][4])) * 100   # 還原因子跳動＝現金股利 ÷ 前一天收盤
        val = st.mean(r[4] * r[5] for r in R[i - 20:i])
        if not (4 <= y <= 30) or val < 5e7:
            continue
        j = twi.get(d)
        if skip_tw_drop is not None and j is not None and j >= 2 and (tw[twd[j - 1]] / tw[twd[j - 2]] - 1) * 100 <= skip_tw_drop:
            continue
        O = R[i][1]
        cost = 0.10 if c in sf else 0.60
        path = [(R[i + k][0], -(R[i + k][4] / O - 1) * 100) for k in range(4)]
        path[-1] = (path[-1][0], path[-1][1] - cost)
        out.append({"code": c, "path": path})
    return out


def newhigh_trades(keep_lu: bool = False, meta: bool = False, mode: str = "pullback", slots: int | None = None):
    """新高法（scan_new_high）：放量長紅突破一年新高＋龍頭＋加權 > MA60，1～3 天內 13:15 收黑／十字星、守住前高、在 5 日線上 → 當天收盤買、
    訊號日 +12 個交易日開盤賣（2026-12-23 使用者決定，原本隔天開盤買、第 11 天收盤賣）；營收加速（最新月年增 − 前 3 月平均）≥ −3.1 才買
    （沒營收資料不擋；截止日當天盤中還不算知道）；成本 0.47%
    13:15 的價格：有 1 分 K 用真的（entry_timing/px1315.json，2020-03 起），沒有的用收盤價代替（稍微樂觀，見 docs/research/entry_timing.md）"""
    import research_new_high as nh
    px_, mk = nh.load()
    sec = nh.sector_map()
    feats, top = nh.build(px_)
    mkt = nh.twii()
    rev = {}
    try:
        rev.update(json.loads((DATA / "research" / "revenue_hist.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    for fp in sorted((DATA / "fund" / "revenue").glob("20*.json")):
        doc = json.loads(fp.read_text(encoding="utf-8"))
        rev[fp.stem] = {c: [v[3], v[4]] for c, v in doc.items() if isinstance(v, list) and len(v) > 4}
    months = sorted(rev)
    try:
        r1315 = json.loads((DATA / "research" / "entry_timing" / "px1315.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        r1315 = {}
    try:   # 上線後（2026-12-24 起）用實際 13:15 判斷時的快照價，重播才會和推播一致
        live = json.loads((DATA / "strategy" / "new_high_live.json").read_text(encoding="utf-8")).get("days") or {}
    except (OSError, ValueError):
        live = {}
    for day, x in live.items():
        fp = DATA / "daily" / f"{day}.json"
        q = json.loads(fp.read_text(encoding="utf-8")).get("q", {}) if fp.exists() else {}
        for r in x.get("rows") or []:
            if r.get("px13") and q.get(r["code"]) and q[r["code"]][5]:
                r1315[f"{day}|{r['code']}"] = r["px13"] / q[r["code"]][5]

    import research_revtime as RT   # 2026-12-22：截止日＝10 日（含）後第一個交易日（遇假日順延）；2026-12-23 改 13:15 決定、當天收盤買 → d > 截止日才算知道
    _dl = RT.deadlines(mkt)

    def accel(c, day):
        lm = RT.latest_known(day, _dl, decide_close=False)
        ks = [k for k in months if k <= lm][-4:]
        if not ks or ks[-1] != lm:
            return None
        ser = [rev[k].get(c) for k in ks]
        yo = [(x[0] / x[1] - 1) * 100 if x and x[0] is not None and x[1] else None for x in ser]
        if yo[-1] is None:
            return None
        prev = [x for x in yo[:-1] if x is not None]
        return yo[-1] - st.mean(prev) if prev else None

    peers = defaultdict(list)
    for c, f in feats.items():
        s_ = sec.get(c)
        if s_:
            for i in range(250, len(f["d"])):
                if c in top.get(f["d"][i], ()):
                    peers[(f["d"][i], s_)].append((f["c"][i] / f["c"][i - 20] - 1, c))
    out, seen = [], set()
    for c, f in feats.items():
        d, o, cl, v = f["d"], f["o"], f["c"], f["v"]
        for i in range(250, len(d) - 2):
            if d[i] < FROM or i in f["bad"] or c not in top.get(d[i], ()) or not mkt.get(d[i]):
                continue
            prior = max(cl[i - 250:i])
            if cl[i] <= prior or cl[i] <= nh.ma(cl, i, 120):
                continue
            av20 = nh.ma(v, i - 1, 20)
            if not ((cl[i] / cl[i - 1] - 1) * 100 >= 4 and av20 and v[i] >= 2 * av20):
                continue
            ps = peers.get((d[i], sec.get(c)))
            if not ps or max(ps)[1] != c:
                continue
            def emit(b, tag):
                """b 天收盤買、b+12 天開盤賣；回傳有沒有買"""
                if b + 12 >= len(cl) or b in f["bad"] or (c, b) in seen:
                    return False
                seen.add((c, b))
                a = accel(c, d[b])
                if a is not None and a < -3.1:
                    return False
                lu = cl[b] / cl[b - 1] - 1 >= (0.065 if d[b] < "2015-06-01" else 0.095)   # 收盤漲停買不到
                if lu and not keep_lu:   # keep_lu 只給研究用（research_opt_fill 測漲停買不到的處理）
                    return False
                E = cl[b]
                path = [(d[b], 0.0)] + [(d[j], (cl[j] / E - 1) * 100) for j in range(b + 1, b + 12)]
                path.append((d[b + 12], (o[b + 12] / E - 1) * 100 - 0.47))
                r20 = cl[b] / cl[b - 20] - 1 if b >= 20 else 0.0
                r5 = cl[b] / cl[b - 5] - 1 if b >= 5 else 0.0
                sc = (1 if r20 >= 0.31 else -1 if r20 <= 0.20 else 0) + (1 if r5 >= 0.157 else -1 if r5 <= 0.095 else 0)   # strat_score newHigh 同一套
                out.append({"code": c, "path": path, "tag": tag, "sc": (sc, r20), **({"lu": lu, "open1": o[b + 1] / E} if keep_lu else {}),
                            **({"i": i, "b": b, "prior": prior, "f": f} if meta else {})})   # meta：給 research_exit_opt 測出場
                return True

            # 突破後 1～3 天：pull＝出現回檔買點（現行）、fell＝收盤跌破前高、none＝3 天都沒回檔、other＝資料不夠／壞價
            res_ = "none"
            for k in (1, 2, 3):
                b = i + k
                if b + 12 >= len(cl) or b in f["bad"]:
                    res_ = "other"
                    break
                p = cl[b] * r1315.get(f"{d[b]}|{c}", 1.0)
                if p >= prior and (p <= o[b] or abs(p / o[b] - 1) <= 0.003) and p > (sum(cl[b - 4:b]) + p) / 5:
                    res_ = "pull"
                    if mode in ("pullback", "combo"):
                        emit(b, "pull")
                    break
                if cl[b] < prior:
                    res_ = "fell"
                    break
            # mode（研究用，research_exit_opt entry）：breakout＝突破當天收盤買；day3＝3 天都沒回檔、第 3 天收盤買；combo＝現行＋day3
            if mode == "breakout":
                emit(i, res_)
            elif mode in ("day3", "combo") and res_ == "none":
                emit(i + 3, "none")
    if slots:   # 2026-12-27 使用者決定：最多同時 slots 檔，有空格才補；同一天超過空格照分數（strat_score newHigh）
        out = cap_slots(out, slots, key=lambda t: t["sc"])
    return out


def cap_slots(trades, n, key=None):
    """同時最多 n 檔（有空格才補）：依進場日排，同一天照 key 由大到小；出場日（開盤賣）當天收盤就空出格子"""
    tr = sorted(trades, key=lambda t: t["path"][0][0])
    if key:
        tr = sorted(tr, key=lambda t: (t["path"][0][0], tuple(-x for x in key(t)) if isinstance(key(t), tuple) else -key(t)))
    act, out = [], []
    for t in tr:
        d0 = t["path"][0][0]
        act = [e for e in act if e > d0]
        if len(act) < n:
            act.append(t["path"][-1][0])
            out.append(t)
    return out


def volsurge_trades():
    """十日波段・出量做多 試行版（2026-12-21 使用者選）：出量做多名單＋放量Z ≥ 2＋加權昨收在 60 日線上；
    依昨日成交金額取前 10 格、T 日收盤買、第 11 天開盤賣、不停損；成本 0.471%（research_volsurge_focus.py 同一套）"""
    import numpy as np
    import research_volsurge_focus as VS
    G = VS.G
    p = {**VS.BASE, "score": "val1", "N": 10, "zmin": 2, "gate": 1}
    res = VS.run(p)
    di, A = G["di"], G["A"]
    ci = {c: j for j, c in enumerate(G["codes"])}
    out = []
    for t in res.trades:
        a, b, j = di.get(t["in"]), di.get(t["out"]), ci.get(t["code"])
        if a is None or b is None or j is None:
            continue
        path = [(G["days"][k], float((A[k, j] / A[a, j] - 1) * 100)) for k in range(a + 1, b) if np.isfinite(A[k, j])]
        path.append((G["days"][b], float(t["ret"] * 100)))
        out.append({"code": t["code"], "path": path})
    return out


def climb_trades():
    """量價齊揚（2026-12-23 使用者上線）：量價階梯＋一年新高；盤中觸發後漲到 8.5% 且還沒鎖漲停就追，其他的 13:15 仍符合才掛收盤價買；
    10 格、跌破 20 日線隔天開盤賣（最多 60 天）、不設固定停損；成本 0.471%（research_climb.py live_entries 同一套；1 分 K 2020-03 起）"""
    import numpy as np
    import research_climb as CL
    ent, _ = CL.live_entries(CL.hybrid_bars())
    res = CL.live_port(ent)
    G = CL.G
    di, A = G["di"], G["A"]
    ci = {c: j for j, c in enumerate(G["codes"])}
    out = []
    for t in res.trades:
        a, b, j = di[t["in"]], di[t["out"]], ci[t["code"]]
        px = ent[(a, j)][0]
        path = [(G["days"][k], float((A[k, j] / px - 1) * 100)) for k in range(a, b) if np.isfinite(A[k, j])]
        path.append((G["days"][b], float(t["ret"] * 100)))
        out.append({"code": t["code"], "path": path})
    return out


def _twii():
    return {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}


def bottom_trades():
    """抄底訊號（bottom_watch）A 深跌＋美股大漲、B 深跌＋VIX 回落＋止跌：當天收盤買加權指數（不含息），拿 20 個交易日；
    訊號日用 research_bottom 的結果（data/research/bottom.json，2005 起；同一波 20 天內只算第一次）；成本 0.1%（ETF／期貨）"""
    b = json.loads((DATA / "research" / "bottom.json").read_text(encoding="utf-8"))["combos"]
    dates = sorted({d for k in ("深跌＋美股大漲", "深跌＋VIX 回落＋止跌") for p in ("train", "test") for d in b[k][p].get("dates", [])})
    tw = _twii()
    days = sorted(tw)
    ix = {d: i for i, d in enumerate(days)}
    out, last = [], -99
    for d in dates:
        i = ix.get(d)
        if i is None or i + 20 >= len(days) or i - last < 20:
            continue
        last = i
        path = [(days[i + k], (tw[days[i + k]] / tw[d] - 1) * 100) for k in range(1, 21)]
        path[-1] = (path[-1][0], path[-1][1] - 0.1)
        out.append({"code": "加權", "path": [(d, 0.0)] + path})
    return out, days


def theme_trades(top: int | None = 3, pickf=None):
    """族群點火（build_theme_ignite）強訊號：RS（族群等權÷全市場等權）第一次創 250 日新高（之前 120 天沒創過），
    且量比 ≥ 1.5 或成員站上 MA50 ≥ 80% → 隔天收盤買（21:00 才推播，當天收盤買不到）、
    訊號日 +121 個交易日開盤賣（2026-12-23 使用者決定，原本寫當天收盤買、第 120 天收盤賣）；成本 0.47%；族群成員用現在的（有偏差）
    pickf：研究用，傳函式改挑哪幾檔（回傳代號清單、空的＝不做；不影響上線規則）
    top：只買族群裡點火日前 60 天漲最多的 top 檔等權（2026-12-13 使用者同意採用，第六輪：夏普 0.95 → 1.05）；None＝買族群等權"""
    import numpy as np
    import research_theme_start as ts
    import theme_groups as tg
    tw = _twii()
    days = [d for d in sorted(tw) if d >= "2011-06"]
    G = tg.main_groups()   # 跟上線一致（2026-12-25 起一檔一個主要業務）
    px_ = ts.load_px(sorted({c for cs in G.values() for c in cs}))
    opens = {}

    def op(c, d):
        """還原開盤價"""
        if c not in opens:
            doc = json.loads((DATA / "research" / "yahoo_adj" / f"{c}.json").read_text(encoding="utf-8"))["d"]
            opens[c] = {r[0]: r[1] * r[6] / r[4] for r in doc if all(r[1:5]) and r[6]}
        return opens[c].get(d)
    TF = ts.group_frame(sorted(px_), px_, days, {})
    T = TF["idx"]
    out = []
    for g, cs in G.items():
        fr = ts.group_frame(cs, px_, days, {})
        if not fr:
            continue
        idx, tv = fr["idx"], fr["tv"]
        rs = idx / T
        last = -999
        for i in range(260, len(days) - 1):
            if days[i] < FROM:
                continue
            if not (rs[i] >= rs[i - 250:i].max()):
                continue
            if i - last <= 120 or any(rs[k] >= rs[k - 250:k].max() for k in range(max(260, i - 120), i)):
                continue
            last = i
            vol = tv[i - 19:i + 1].mean() / tv[i - 119:i + 1].mean() if tv[i - 119:i + 1].mean() else np.nan
            if not (vol >= 1.5 or fr["ab50"][i] >= 0.8):
                continue
            n = min(120, len(days) - 1 - i)
            if top:
                if i < 60:
                    continue
                sc = sorted(((px_[c][days[i]][0] / px_[c][days[i - 60]][0] - 1, c) for c in cs
                             if c in px_ and days[i] in px_[c] and days[i - 60] in px_[c]), reverse=True)
                pick = [c for _, c in sc[:top]]
                if pickf:
                    pick = pickf({"g": g, "i": i, "days": days, "px": px_, "tv": tv, "tvAll": TF["tv"], "sc": sc, "pick": pick})
                if not pick:
                    continue
                e = i + 1                                        # 隔天收盤買；收盤漲停的那一檔買不到
                lim = 0.065 if days[e] < "2015-06-01" else 0.095
                pick = [c for c in pick if days[e] in px_[c] and px_[c][days[e]][0] / px_[c][days[i]][0] - 1 < lim]
                if not pick:
                    continue
                path = [(days[e], 0.0)]
                for k in range(1, min(119, len(days) - 1 - e) + 1):
                    vals = [px_[c][days[e + k]][0] / px_[c][days[e]][0] for c in pick if days[e + k] in px_[c]]
                    if vals:
                        path.append((days[e + k], (st.mean(vals) - 1) * 100))
                if e + 120 < len(days):
                    vals = [op(c, days[e + 120]) / px_[c][days[e]][0] for c in pick if op(c, days[e + 120])]
                    path.append((days[e + 120], ((st.mean(vals) - 1) * 100 if vals else path[-1][1]) - 0.47))
                out.append({"code": g, "path": path, "picks": pick, "sig": days[i], "done": e + 120 < len(days)})
                continue
            else:
                path = [(days[i + k], (idx[i + k] / idx[i] - 1) * 100) for k in range(1, n + 1)]
            if n == 120:
                path[-1] = (path[-1][0], path[-1][1] - 0.47)
            out.append({"code": g, "path": [(days[i], 0.0)] + path, "picks": None, "sig": days[i], "done": n == 120})
    return out


# ---------------- 台指期（大台 1 口、點數已扣成本；資金＝期交所原始保證金） ----------------
TX_MARGIN = 701000   # 2026/12 期交所公告大台原始保證金（每口）
TX_PV = 200          # 每點 200 元
TX_PARTS = (("2020-22", "2020", "2023"), ("2023-24", "2023", "2025"), ("2025+", "2025", "2100"))
_TX = None


def tx_rows():
    global _TX
    if _TX is None:
        import research_tx_regime_pick as rp
        _TX = rp.build()
    return _TX


def tx_report(daily, trades, name):
    """daily：{日期: 當天點數}（所有交易日，沒做給 0）；trades：[(日期, 點數)]
    報酬率＝點數 × 200 ÷ 當時的保證金；當時保證金≈現在的原始保證金 × 當天加權指數 ÷ 最新加權指數（保證金大致跟指數成正比；
    不這樣換算的話，2020 年 ATR 約 200 點、現在約 1,700 點，回撤和報酬會被最近兩年主導）"""
    tw = _twii()
    tws = sorted(tw)
    last = tw[tws[-1]]

    def mg(d):
        k = tw.get(d) or tw[max(x for x in tws if x <= d)]
        return TX_MARGIN * k / last

    pnl = {d: v * TX_PV / mg(d) * 100 for d, v in daily.items()}   # 佔當時保證金 %
    tr = [{"in": d, "out": d, "ret": v * TX_PV / mg(d), "hold": 0, "pts": v} for d, v in trades]
    rep = M.from_daily_pnl(pnl, 100.0, tr)
    rep["name"], rep["unit"] = name, "元"
    rep["marginNow"] = TX_MARGIN
    rep["ptsAvg"] = st.mean(v for _, v in trades) if trades else None
    rep["ptsSum"] = sum(v for _, v in trades)
    rep["tradeDays"] = len({d for d, _ in trades})
    rep["parts"] = {}
    for p, a, b in TX_PARTS:
        sub = {d: v for d, v in pnl.items() if a <= d < b}
        t2 = [t for t in tr if a <= t["in"] < b]
        if len(sub) > 60 and t2:
            rr = M.from_daily_pnl(sub, 100.0, t2)
            rep["parts"][p] = {"sharpe": rr["sharpe"], "ptsAvg": st.mean(t["pts"] for t in t2), "mdd": rr["mdd"], "n": len(t2)}
    rep["best"] = [{"in": t["in"], "pts": t["pts"]} for t in sorted(tr, key=lambda t: -t["pts"])[:3]]
    rep["worst"] = [{"in": t["in"], "pts": t["pts"]} for t in sorted(tr, key=lambda t: t["pts"])[:3]]
    return rep


def tx_regime():
    rows = tx_rows()
    daily = {x["d"]: (x["BO"] if x["plan"] == "BO" else x["MR"] if x["plan"] == "MR" else 0.0) for x in rows}
    return tx_report(daily, [(x["d"], daily[x["d"]]) for x in rows if x["plan"] in ("BO", "MR")], "台指期日盤 09:15 型態（一筆 BO／MR）")


def tx_col(col, name, f=None):
    rows = tx_rows()
    daily = {x["d"]: (f(x) if f else x[col]) for x in rows}
    return tx_report(daily, [(d, v) for d, v in daily.items() if v != 0], name)


def tx_trial():
    import research_tx_regime_pick as rp
    lo, hi = rp.POS_MID
    return tx_col(None, "台指期試行規則（09:15 位置在中間做 2:1，其他做 09:15 起順勢）",
                  lambda x: x["S21"] if lo <= x["pos915"] < hi else x["M30"])


def tx_rebound():
    import research_tx_exhaust as ex
    import research_tx_regime as rr
    import tx_rebound_live as L
    day = rr.load_dir(DATA / "futures" / "day")
    dates = sorted(d for d, b in day.items() if len(b) >= 250)
    hist, atr = [], {}
    for d in dates:
        if len(hist) >= 20:
            atr[d] = st.mean(hist[-20:])
        hist.append(max(x[1] for x in day[d].values()) - min(x[2] for x in day[d].values()))
    iv = {}
    for f in sorted((DATA / "market" / "index_vol").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            iv[d] = {b[0] + 15: b[5] for b in v.get("tse") or []}
    daily, trades = {}, []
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
        trades.append((d, r[0]))
    return tx_report(daily, trades, "台指期開盤下殺量縮反彈（做多）")


NIGHT_ORB = 20


def tx_night():
    import research_tx_multi as mu
    S = mu.sessions()["夜盤美股段"]
    daily, trades = {}, []
    for d, b, s0, _, end in S:
        s1 = s0 + NIGHT_ORB                     # 跟上線一致：美股開盤後 20 分鐘（2026-12-13 起，原 30）
        orb = [b[m] for m in range(s0, s1) if m in b]
        if len(orb) < NIGHT_ORB * 2 // 3:
            continue
        orh, orl = max(x[1] for x in orb), min(x[2] for x in orb)
        t = mu.run(b, orh, orl, s1, end, "BO1")
        v = sum(x[0] for x in t)
        daily[d] = v
        if t:
            trades.append((d, v))
    return tx_report(daily, trades, "台指期夜盤美股段突破（一筆）")


def show_tx(rep):
    print(f"■ {rep['name']}")
    print("  " + M.fmt(rep, "%").replace("\n", "\n  "))
    print(f"  每筆（每天）平均 {rep['ptsAvg']:+.1f} 點、合計 {rep['ptsSum']:+,.0f} 點、有交易 {rep['tradeDays']} 天")
    print("  三段 " + "｜".join(f"{p} 夏普 {v['sharpe']:.2f} 每筆 {v['ptsAvg']:+.1f} 點 DD {v['mdd']:.0f}% n{v['n']}" for p, v in rep["parts"].items()))
    print("  最好 " + "、".join(f"{t['in']} {t['pts']:+.0f}" for t in rep["best"]) + "｜最差 " + "、".join(f"{t['in']} {t['pts']:+.0f}" for t in rep["worst"]))


def show(rep):
    if rep.get("unit") == "元":
        return show_tx(rep)
    if "conc" in rep:
        print(f"■ {rep['name']}")
        print("  " + M.fmt(rep).replace("\n", "\n  "))
        cc = rep["conc"]
        print(f"  同時持有 平均 {cc['avg']:.1f} 筆（9 成的日子 ≤ {cc['p90']}，最多 {cc['max']}）、有部位的天數 {cc['inMarket']:.0f}%")
        print("  三段 " + "｜".join(f"{p} 夏普 {v['sharpe']:.2f} 每筆 {v['avg']:+.2f}% DD {v['mdd']:.1f}% n{v['n']}" for p, v in rep["parts"].items()))
        print("  最好 " + "、".join(f"{t['in']} {t['code']} {t['ret'] * 100:+.1f}%" for t in rep["best"]) + "｜最差 " + "、".join(f"{t['in']} {t['code']} {t['ret'] * 100:+.1f}%" for t in rep["worst"]))
        return
    print(f"■ {rep['name']}")
    if not rep.get("trades"):
        print("  沒有交易")
        return
    print("  " + M.fmt(rep).replace("\n", "\n  "))
    pd = rep["perDay"]
    print(f"  每個有訊號的日子平均 {pd['avg']:.1f} 檔（9 成的日子 ≤ {pd['p90']}，最多 {pd['max']}）、有訊號的天數 {pd['daysWithTrade']:.0f}%、停損比例 {rep['stopRate']:.0f}%")
    print("  三段 " + "｜".join(f"{p} 夏普 {v['sharpe']:.2f} 每筆 {v['avg']:+.2f}% DD {v['mdd']:.1f}% n{v['n']}" for p, v in rep["parts"].items()))
    print("  最好 " + "、".join(f"{t['in']} {t['code']} {t['ret'] * 100:+.1f}%" for t in rep["best"]) + "｜最差 " + "、".join(f"{t['in']} {t['code']} {t['ret'] * 100:+.1f}%" for t in rep["worst"]))


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_clean(v) for v in o]
    if isinstance(o, float):
        return round(o, 4)
    return o


def main():
    want = set(sys.argv[1:])
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    P = params()
    jobs = {
        "g85": lambda: live_entry_report("85g", "85g 開高走低（09:05 空＋進場分數，最多 7 檔）", 7),
        "dtFade": lambda: (lambda s: daytrade_report(s[0], "高當沖比＋開高走低", s[1]))(sig_dtfade(P)),
        "luLock": lambda: (lambda s: daytrade_report_delay(s[0], "漲停隔日黑K（一家主鎖，09:01 空）", DELAY["luLock"], s[1]))(sig_lulock(P)),
        "gWeak": lambda: daytrade_report_delay(sig_gweak(P), "空族群弱勢（09:20 空）", DELAY["gWeak"]),
        "blackbody": blackk3_report,
        "weakpop": lambda: blackk2_report("weakpop", "弱勢股急漲（2026-12-27 已取消，09:05 空、收盤補，每天 Z 最高 10 檔）"),
        "covernext": covernext_report,
        "overnightWeak": lambda: live_entry_report("隔夜強日內弱", "隔夜強日內弱（09:01 空＋進場分數，最多 10 檔）", 10),
        "hotRed": lambda: fixed10_report("dt50b_hot", "人氣王收紅（09:05 空、收盤補，最多 10 檔）"),
        "dtSurge": lambda: fixed10_report("dt50_v1x", "當沖比暴增（09:45 前力竭才空、收盤補，最多 10 檔）"),
        "ovndip": ovndip_report,
        "dispDrop": disprule_report,
        "earlyRev": earlyrev_report,
        "exhaust": lambda: intraday_report(exhaust_trades(), "早盤力竭反轉（盤中，只做藍燈散戶擁擠）"),
        "euphoria": lambda: intraday_report(euphoria_trades(), "狂歡開盤放空（09:00 開盤空、收盤補）"),
        "exdiv": lambda: swing_report(exdiv_trades(), "除權息黑K（除息日開盤空、拿 4 天）"),
        "newHigh": lambda: swing_report(newhigh_trades(slots=10), "新高法（13:15 判斷、當天收盤買，第 13 天開盤賣，最多同時 10 檔）"),
        "bottom": lambda: (lambda r: swing_report(r[0], "抄底訊號（加權指數，拿 20 天）", days=r[1]))(bottom_trades()),
        "theme": lambda: swing_report(theme_trades(), "族群點火（買族群最強 3 檔，隔天收盤買、第 121 天開盤賣）"),
        "volsurge": lambda: swing_report(volsurge_trades(), "十日波段・出量做多 試行版（10 檔＋放量Z≥2＋大盤濾網，T 收盤買、第 11 天開盤賣）"),
        "climb": lambda: swing_report(climb_trades(), "量價齊揚（一年新高起漲，漲停前追／收盤前確認買，跌破 20 日線賣；10 檔，2020-03 起）"),
        "txRegime": tx_regime,
        "txS21": lambda: tx_col("S21", "台指期 2:1 當沖（09:15 型態挑 BO／MR 訊號）"),
        "txMomo": lambda: tx_col("MOMO", "台指期日內順勢（MOMO，09:00 起）"),
        "txTrial": tx_trial,
        "txRebound": tx_rebound,
        "txNight": tx_night,
    }
    for k, f in jobs.items():
        if want and k not in want:
            continue
        rep = f()
        show(rep)
        for t in rep.get("best", []) + rep.get("worst", []):
            t.pop("stopped", None)
        res[k] = _clean(rep)
        OUT.write_text(json.dumps(res, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
