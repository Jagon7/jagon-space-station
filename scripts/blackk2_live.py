#!/usr/bin/env python3
"""
試行（紙上、不下單）：股性黑K（dt_blackbody）、弱勢股急漲（dt_weakpop，回測「不建議」、只記錄）
2026-12-25 使用者決定兩個都試行，網頁＋推播。規格 docs/research/blackk2_live.md（研究 #631）；
選股直接用研究的 scripts/research_blackk2_live.py watch()（只讀 data/daily；和回測比 74 天：A 98.3%、B 96.3%）。
  2026-12-29 使用者「先改成新的方式」：股性黑K 12-30 進場起改用「偏黑分數」排名單（19 個前一晚因子 × 固定權重，和 blackbody_score_paper.py 同一份程式；
    規格 docs/research/blackk3_live.md）；推播、網頁、永豐模擬單都讀同一份名單。融資、當沖比約 20:30～22:00 才公布 → 每次重算，到齊才推；
    22:10 後還沒到齊就照推並寫缺哪項（缺的那項不計分）；分數算不出來 → 退回照黑K幅度排並寫明
  營運補的：除權息日 data/daily 的漲跌欄是 0 → 用 data/fund/events.json 的現金股利／配股算參考價改寫漲跌（算不出就當缺值）
流程：
  晚上（dt-evening，19:00 起）：build → data/strategy/blackk2_today.json（隔天 flow_live 用的完整名單）、blackk2_live.json（網站／dt_preview）
                               alert → 前 20 檔（分數、收盤、停損價、✅ 進場條件），0 檔寫原因
  隔天 09:01（flow_live → dt_open_live.TRIAL）：照名單順序往下，扣掉不能先賣後買（處置、暫停先賣後買、沒有融資融券、明天除權息）、開盤漲跌停／沒開盤、
                               開盤 ≥ 停損價、（B）開盤位階不在 −3%～+7%，取前 10 檔推定案；之後不遞補
  09:05：記進場價（永豐快照現價、買一賣一）；09:05 前已碰停損或現價 ≥ 停損 → 不做；09:07 以後才判斷 → 不做（標⏰）
  盤中：碰昨收 +7.5% 即時推停損
  收盤後（dt-evening 那次）：fill → data/strategy/dt_trial.json（網站紙上紀錄）＋推當天逐筆損益與累計
紙上損益：空單 = −(出場 ÷ 進場 − 1) − 成本（bt/costs.py stock_daytrade ≈ 0.23%）；另算多付 0.1%、0.2% 滑價；
  停損用停損價；收盤鎖漲停補不回 → 隔天開盤價（標「鎖漲停」）。券源、實際成交價：不下單量不到 →「不知道」
用法：python scripts/blackk2_live.py build [--dry-run]｜alert [--dry-run]｜fill [--push] [--dry-run]
"""
from __future__ import annotations

import argparse
import functools
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bt import costs  # noqa: E402
from build_strategy import DT_STOP, next_trading_day, tick  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
OUT = DATA / "strategy" / "blackk2_live.json"
TODAY = DATA / "strategy" / "blackk2_today.json"
FILLS = DATA / "strategy" / "blackk2_fills.json"
TRIAL = DATA / "strategy" / "dt_trial.json"
STATE = DATA / "notify" / "blackk2-sent.json"
COST = costs.cost("stock_daytrade")
KEYS = {"A": "blackbody", "B": "weakpop"}
# 2026-12-27 使用者「取消弱勢股急漲」：推播全部停（晚上名單、09:01 定案、停損、收盤損益），紙上紀錄照留
PUSH = ("blackbody",)
NAMES = {"blackbody": "股性黑K", "weakpop": "弱勢股急漲"}
TAG = {"blackbody": "上線", "weakpop": "不建議・只記錄"}   # 2026-12-27 使用者：股性黑K 上線（規則、時間不變；只推播，模擬單照舊）
TOP, SHOW = 10, 20
GAP = (-3.0, 7.0)   # 弱勢股急漲：開盤位階（開盤 ÷ 參考價 − 1）要 > −3% 且 < +7%
SWITCH = "2026-12-30"  # 股性黑K 改用偏黑分數的第一個進場日；成績從這天重新累計，之前的另存 summary.prev
LAST_CALL = (22, 10)   # 這個時間以後資料還沒到齊也照推
START = "2026-12-28"   # 試行第一個交易日（12-25 決定；12-25 休市、12-26／27 週末）
BT = {"blackbody": "回測 2021-06～2026-12、09:05 放空：夏普 2.00、每筆 +0.27%（已扣成本 0.23%、滑價 0.10%）、勝率 56%、最大回撤 −22%，2025 年虧 13%；"
                   "舊版（照黑K幅度排）同期夏普 1.40、每筆 +0.19%。滑價到 0.3% 每筆只剩 +0.07%（研究判定小量試行；使用者 2026-12-29 決定改用）",
      "weakpop": "回測 2020-06 起 09:05 放空：夏普 0.98、每筆 +0.12%、勝率 54%、最大回撤 −63.1%（拖 1,027 天）；多付 0.1% 滑價剩 +0.02%（研究判定：不建議，只記錄）"}
COND = {"blackbody": "✅ 進場條件：成交 > 5000 萬、股價 ≥ 10 元、近 60 日收黑時平均跌幅明顯比其他股票深、今天收紅K；照偏黑分數排名，明早扣掉不能先賣後買、開盤漲跌停、"
                     "開盤 ≥ 停損價的，取前 10 檔（不遞補）；09:05 放空（最晚 09:07），09:05 前已碰停損不做；停損昨收 +7.5%；沒停損收盤回補",
        "weakpop": "✅ 進場條件：成交 > 5000 萬、之前 20 日平均報酬比股池弱、今天漲幅 Z > 1；明早照 Z 往下扣掉不能先賣後買、開盤漲跌停、"
                   "開盤 ≥ 停損價、開盤位階不在 −3%～+7% 的，取前 10 檔（不遞補）；09:05 放空（最晚 09:07）；停損昨收 +7.5%；沒停損收盤回補"}


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _w(p: Path, doc):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")


def _holidays() -> set:
    return set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))


def _tick_floor(p: float) -> float:
    t = tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def limit_up(ref: float) -> float:
    return _tick_floor(ref * 1.1)


def limit_down(ref: float) -> float:
    dn = ref * 0.9
    t = tick(dn)
    return round(math.ceil(dn / t - 1e-6) * t, 2)


def _exdiv_fix():
    """除權息日：漲跌改成 收盤 − 參考價（參考價＝(前收 − 現金股利) ÷ (1 + 配股率/10)）；算不出（權但沒有配股率）→ None 當缺值"""
    ev = (_load(DATA / "fund" / "events.json", {}) or {}).get("exdiv") or []
    fix = {}
    files = sorted((DATA / "daily").glob("20*.json"))
    idx = {f.stem: i for i, f in enumerate(files)}
    for r in ev:
        d, code, kind, cash, stock = r[0], r[1], r[4], float(r[5] or 0), float(r[6] or 0)
        i = idx.get(d)
        if i is None or i == 0:
            continue
        prev = ((_load(files[i - 1], {}) or {}).get("q") or {}).get(code)
        if not prev or not prev[5]:
            continue
        if "權" in str(kind) and stock <= 0:
            fix[(d, code)] = None
            continue
        fix[(d, code)] = (float(prev[5]) - cash) / (1 + stock / 10)
    return fix


def watch(T: str) -> dict:
    """研究的 watch()（同一套算法），除權息日的漲跌欄先改好"""
    import research_blackk2_live as R
    fix = _exdiv_fix()
    orig = R.day.__wrapped__ if hasattr(R.day, "__wrapped__") else R.day

    @functools.lru_cache(maxsize=None)
    def day(f: Path) -> dict:
        q = orig(f)
        d = f.stem
        hit = {c for (dd, c) in fix if dd == d}
        if not hit:
            return q
        q = dict(q)
        for c in hit:
            r = q.get(c)
            if not r or not r[5]:
                continue
            ref = fix[(d, c)]
            r = list(r)
            r[6] = (float(r[5]) - ref) if ref else float("nan")   # nan → 研究程式算報酬時當缺值
            q[c] = r
        return q
    R.day = day
    if DATA != ROOT / "data":
        R.DAILY = DATA / "daily"
    return R.watch(T)


def _blocked(nxt: str, T: str):
    disp = {x["code"] for x in ((_load(DATA / "disposition.json", {}) or {}).get("data") or []) if (x.get("endDate") or "") >= nxt}
    dt = ((_load(DATA / "strategy" / "daytrade.json", {}) or {}).get("days") or {}).get(T) or {}
    return disp, set(dt.get("x") or []), ("tw" in dt and "tp" in dt)


# 每個因子「加分」時代表什麼（權重正負不會變：model.json 固定）
WHY = {"量比": "量沒放大", "昨量比前量": "量比前一天大", "成交值": "成交金額大", "T日實體": "紅K不長", "T日漲跌": "今天漲得多", "收盤位置": "收在高點附近", "上影線": "上影線短",
       "5日漲幅": "近 5 日漲多", "20日漲幅": "近 20 日漲多", "當沖比": "當沖比高", "融資5日變化": "融資沒增加", "券資比": "券資比高", "外資占量": "外資沒買", "投信占量": "投信沒買",
       "同族漲跌": "同族群沒跟漲", "收黑比例60": "常收黑", "同向度60": "日內常來回", "平均實體60": "平常K棒不長", "黑K平均幅度60": "收黑時跌得深"}


def scored(T: str, nxt: str, blocked) -> tuple[list, list]:
    """偏黑分數名單 [[代號, 名稱, Z, 收盤, 成交億, 分數, 加分原因, 不能做的原因], ...] 高到低、還沒公布的資料。
    分數 × 100＝模型估計每筆比名單平均多賺幾 %；只在能做的股票裡排名（同研究），不能做的放最後、不計分"""
    import blackbody_score_paper as B
    M = B.load()
    if M["days"][-1] != T:
        raise ValueError(f"日線最後一天是 {M['days'][-1]}，不是 {T}")
    t = len(M["days"]) - 1
    W = json.loads(B.MODEL.read_text(encoding="utf-8"))["weights"]
    pool, f = B.feats(M, t)
    amp, u = f["黑K平均幅度60"], (M["VAL"][t] > 5e7) & (M["C"][t] >= 10)
    y = amp[u & np.isfinite(amp)]
    ex = {r[1] for r in (_load(DATA / "fund" / "events.json", {}) or {}).get("exdiv") or [] if r[0] == nxt}
    _n = lambda v: int(((v != 0) & np.isfinite(v)).sum())  # noqa: E731  有數字的檔數：不到前 5 天平均的 8 成＝還沒到齊
    miss = [zh for zh, k in (("融資融券", "MG"), ("法人買賣超", "FI")) if _n(M[k][t]) < 0.8 * np.mean([_n(v) for v in M[k][t - 5:t]])]
    if M["nosell"][t] is None:
        miss.append("當沖比")
    ok, no = [], []
    for j in np.flatnonzero(pool):
        c = M["codes"][j]
        b = blocked(c) or ("明天除權息" if c in ex else "" if np.isfinite(M["MB"][max(0, t - 9):t + 1, j]).any() else "沒有融資融券資格")
        (no if b else ok).append((j, b))
    js = np.array([j for j, _ in ok], int)
    part = {k: w * B.rank(f[k][js]) * 100 for k, w in W.items()}
    sc = sum(part.values()) if len(js) else np.array([])
    row = lambda j: [M["codes"][j], M["names"].get(M["codes"][j], ""), round(float((amp[j] - y.mean()) / y.std(ddof=1)), 2), float(M["C"][t, j]), round(float(M["VAL"][t, j]) / 1e8, 2)]  # noqa: E731
    out = []
    for i in np.argsort(-sc, kind="stable"):
        top = sorted(((v[i], k) for k, v in part.items() if v[i] > 0), reverse=True)[:3]
        out.append(row(js[i]) + [round(float(sc[i]), 2), "、".join(WHY[k] for _, k in top), ""])
    return out + [row(j) + [None, "", b] for j, b in sorted(no, key=lambda x: -amp[x[0]])], miss


def build(dry: bool) -> int:
    files = sorted((DATA / "daily").glob("20*.json"))
    if not files:
        return 0
    T = files[-1].stem
    try:
        W = watch(T)
    except SystemExit as e:
        print(f"名單算不出：{e}")
        return 0
    nxt = next_trading_day(T, _holidays())
    qT = (_load(files[-1], {}) or {}).get("q") or {}
    disp, nos, dt_ok = _blocked(nxt, T)
    nob = lambda c: "處置中" if c in disp else ("暫停先賣後買" if c in nos else "")  # noqa: E731
    mode, miss = "score", []
    try:
        W["A"], miss = scored(T, nxt, nob)
    except Exception as e:  # noqa: BLE001
        mode = "z"
        print(f"⚠ 偏黑分數算不出來，退回照黑K幅度排：{type(e).__name__} {e}")
    both = {r[0] for r in W["A"]} & {r[0] for r in W["B"]}
    lists, today = {}, {"date": nxt, "asof": T, "dtReady": dt_ok, "mode": mode, "missing": miss}
    for kk, rows in W.items():
        k = KEYS[kk]
        out = []
        for i, (code, name, z, close, valyi, *new) in enumerate(rows, 1):
            q = qT.get(code) or []
            try:
                chg = float(q[6])
                lut = float(q[5]) >= limit_up(float(q[5]) - chg) - 1e-6 and chg > 0
            except (TypeError, ValueError, IndexError):
                chg, lut = None, False
            r = {"code": code, "name": name, "rank": i, "z": z, "close": close, "valYi": valyi,
                 "stop": _tick_floor(close * (1 + DT_STOP / 100)), "lu": limit_up(close), "ld": limit_down(close),
                 "limitUpT": bool(lut), "dup": code in both,
                 "block": (new[2] if new else "") or nob(code),
                 # 網站 dt_preview 欄位（跟網站 thread 對好）
                 "score": z, "belowThreshold": False, "ev": None,
                 "sig": {"bodyZ": z} if k == "blackbody" else {"retZ": z},
                 "scoreWhy": f"Z {z:+.2f}（第 {i} 名）" + ("・兩策略重複" if code in both else "")}
            if new:   # 偏黑分數；_why／_score 是盤中推播（dt_open_live）顯示和紀錄用
                sc, why = new[:2]
                lab = "不能做，沒算分" if sc is None else f"偏黑分數 {sc:+.2f}（第 {i} 名）" + (f"：{why}" if why else "")
                r.update({"score": sc, "why": why, "scoreWhy": lab, "_why": lab, "_score": sc})
            if k == "weakpop":
                r.update({"gapMin": GAP[0], "gapMax": GAP[1]})
                if chg is not None and close - chg > 0:
                    r["sig"]["chg"] = round(chg / (close - chg) * 100, 2)
            out.append(r)
        lists[k] = out
        today[k] = out   # 完整名單（09:01 照順序往下取前 10 檔）
        print(f"{NAMES[k]}：{T} 收盤 → {nxt}，名單 {len(out)} 檔：" + "、".join(f"{r['name']}{r['code']}（{r['score'] if r['score'] is not None else r['block']}）" for r in out[:12]) + (f"；還沒公布：{'、'.join(miss)}" if miss and k == "blackbody" else ""))
    doc = {"asof": T, "next": nxt, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "dtReady": dt_ok, "mode": mode, "missing": miss,
           "tag": TAG, "backtest": BT, "cond": COND, "top": TOP,
           "cand": {k: {"list": v[:SHOW], "n": len(v)} for k, v in lists.items()},
           "note": "只推播、記錄，不下單。blackbody＝股性黑K、weakpop＝弱勢股急漲（回測不建議、只記錄）。list＝前 20 檔；blackbody 照偏黑分數由高到低（score＝估計每筆比名單平均多賺幾 %；mode=z 時退回照黑K幅度），missing＝還沒公布、沒計分的資料；"
                   "隔天 09:01 照順序往下扣掉不能先賣後買／開盤漲跌停／開盤 ≥ 停損價（弱勢股另要開盤位階 −3%～+7%）取前 10 檔。"
                   "block＝已知不能先賣後買的原因（dtReady=false 時暫停先賣後買還沒公布）；暫停融券、券源不知道"}
    if not dry:
        _w(OUT, doc)
        _w(TODAY, today)
    return 0


def _send(m):
    import notify
    return notify.send_telegram(m)


def alert(dry: bool) -> int:
    """前一晚：兩個策略各一則（前 20 檔）；明天是交易日的晚上才發（同當沖明日預覽），每個交易日一次"""
    doc = _load(OUT, {}) or {}
    nxt = doc.get("next")
    now = datetime.now(TPE)
    if not nxt or nxt != (now.date() + timedelta(days=1)).isoformat():
        print(f"名單是 {nxt} 的，明天不是那一天，不發")
        return 0
    if nxt < START:
        print(f"試行 {START} 起")
        return 0
    st = _load(STATE, {}) or {}
    st.setdefault("sent", [])
    if nxt in st["sent"]:
        print("今天的試行名單已發過")
        return 0
    miss = doc.get("missing") or []
    if miss and (now.hour, now.minute) < LAST_CALL and not dry:
        print(f"還沒公布：{'、'.join(miss)}，等到齊再推（最晚 {LAST_CALL[0]}:{LAST_CALL[1]:02d} 後那次照推）")
        return 0
    from line_flex import Msg
    md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
    msgs = []
    for k, color in (("blackbody", "#334155"), ("weakpop", "#0F766E")):
        if k not in PUSH:
            continue
        c = doc["cand"][k]
        rows = c["list"]
        m = Msg(f"⚫ {NAMES[k]}：明天候選 {c['n']} 檔", f"{md(nxt)} 當沖空・依 {md(doc['asof'])} 收盤", accent=color)
        m.line("只推播、不下單；明早 09:01 推定案的 10 檔、碰停損即時推、收盤後推損益", color="#64748B", bold=True)
        if k == "weakpop":
            m.line("⚠️ 回測不建議：只記錄、不要照做", color="#DC2626", bold=True)
        if k == "blackbody" and doc.get("mode") == "z":
            m.line("⚠️ 偏黑分數今晚算不出來，這份暫時照舊版（黑K幅度）排", color="#DC2626", bold=True)
        elif k == "blackbody" and miss:
            m.line(f"⚠️ {'、'.join(miss)}今晚還沒公布，那幾項沒計分；每晚會再重算，明早以 09:01 定案為準", color="#D97706")
        if not doc.get("dtReady"):
            m.line("暫停先賣後買今晚還沒公布、名單還沒剔除；明早定案時會扣掉", color="#D97706")
        m.line(COND[k], bold=True)
        m.section(f"前 {min(SHOW, len(rows))} 檔（" + ("Z 由大到小" if k == "weakpop" or doc.get("mode") == "z" else "偏黑分數由高到低") + "）", f"共 {c['n']} 檔")
        for r in rows:
            m.plan(r["name"], r["code"], "空（當沖）", "09:05（最晚 09:07）", "限價掛當下成交價（不追低）", "收盤", "收盤回補",
                   f"{r['stop']:g}（昨收 {r['close']:g} +7.5%）",
                   why="・".join(x for x in (r["scoreWhy"] if k == "blackbody" else f"Z {r['z']:+.2f}", f"成交 {r['valYi']:g} 億", "兩策略重複" if r.get("dup") else "",
                                             f"不能先賣後買（{r['block']}）" if r.get("block") else "") if x), color=color)
        if not rows:
            m.line("0 檔：成交 > 5000 萬的股票裡今天沒有符合條件的" if k == "blackbody" else "0 檔：今天沒有「之前弱、今天急漲」的股票", color="#64748B")
        if k == "blackbody" and doc.get("mode") != "z":
            m.note("偏黑分數＝19 個前一晚資料合起來，估計每筆比名單平均多賺幾 %；只用來排先後，不是保證")
        m.note(BT[k])
        m.note("每檔本金 1/10；有沒有券、實際成交價：不下單量不到，不知道")
        msgs.append(m)
        print(m.text())
    if dry:
        return 0
    ok = all(_send(m) for m in msgs)
    if ok:
        st["sent"] = sorted(set(st["sent"]) | {nxt})[-60:]
        _w(STATE, st)
    return 0


def _q(d: str):
    return ((_load(DATA / "daily" / f"{d}.json", {}) or {}).get("q")) or {}


def _ret(entry, exit_, slip=0.0):
    return round((-(exit_ / entry - 1) - COST - slip) * 100, 2)


def _sum(al: list) -> dict:
    ts = [t for t in al if t.get("ret") is not None]
    sl = [t["slipEst"] for t in al if t.get("slipEst") is not None]
    return {"n": len(ts), "days": len({t["date"] for t in al}), "avg": round(sum(t["ret"] for t in ts) / len(ts), 2) if ts else None,
            "win": round(sum(t["ret"] > 0 for t in ts) / len(ts) * 100) if ts else None,
            "cumPerSlot": round(sum(t["ret"] for t in ts) / TOP, 2) if ts else None,
            "stopRate": round(sum(t["hitStop"] for t in ts) / len(ts) * 100) if ts else None,
            "slipEstAvg": round(sum(sl) / len(sl), 3) if sl else None}


def fill(push: bool, dry: bool) -> int:
    """收盤後：flow_live 記的 09:05 進場（blackk2_fills.json）配上收盤／停損 → dt_trial.json；push 推當天逐筆損益＋累計"""
    tr = _load(TRIAL, None) or {}
    tr.setdefault("strats", {})
    for k in NAMES:
        tr["strats"].setdefault(k, {"trades": []})
    fl = _load(FILLS, {}) or {}
    d = fl.get("date")
    hol = _holidays()
    for k in NAMES:   # 前一天收盤鎖漲停、今天開盤補的
        for t in tr["strats"][k]["trades"]:
            if t.get("pendingOpen") and t.get("nextDay"):
                q = _q(t["nextDay"]).get(t["code"])
                if q and float(q[2] or 0) > 0:
                    t["exit"] = float(q[2])
                    t["ret"], t["ret01"], t["ret02"] = _ret(t["entry"], t["exit"]), _ret(t["entry"], t["exit"], 0.001), _ret(t["entry"], t["exit"], 0.002)
                    t["exitWhy"] = "鎖漲停（隔天開盤補）"
                    t["note"] = f"{t['date']} 收盤鎖漲停補不回，{t['nextDay']} 開盤補"
                    t.pop("pendingOpen", None)
    new = {k: [] for k in NAMES}
    if d and d >= START and _q(d):
        q = _q(d)
        for k in NAMES:
            rows = (fl.get("strats") or {}).get(k) or {}
            have = {(t["date"], t["code"]) for t in tr["strats"][k]["trades"]}
            for code, x in rows.items():
                if (d, code) in have or not (x.get("picked") or x.get("skip")):
                    continue
                r = q.get(code)
                t = {"date": d, "signalDate": fl.get("asof"), "code": code, "name": x.get("name"), "z": x.get("z"), "score": x.get("score"), "rank": x.get("rank"),
                     "close0": x.get("close"), "stop": x.get("stop"), "open": x.get("open"), "gap": x.get("gap"),
                     "picked": bool(x.get("picked")), "entry": None, "entryAt": None, "bid": x.get("bid"), "ask": x.get("ask"),
                     "slipEst": x.get("slipEst"), "pushAt": x.get("pushAt"), "stopAt": x.get("stopAt"), "close": float(r[5]) if r and r[5] else None,
                     "exit": None, "exitWhy": None, "ret": None, "ret01": None, "ret02": None, "hitStop": False,
                     "borrow": "不知道", "fillPx": "不知道", "note": x.get("skip") or ""}
                if x.get("entry") and r and r[5]:
                    ent, hi, cl = float(x["entry"]), float(r[3] or 0), float(r[5])
                    t["entry"], t["entryAt"] = ent, (x.get("entryAt") or "")[:5]
                    if x.get("stopAt") or hi >= x["stop"] - 1e-6:
                        t.update({"exit": x["stop"], "hitStop": True, "exitWhy": "停損", "note": f"{(x.get('stopAt') or '')[:5]} 碰停損（用停損價）".strip()})
                    elif cl >= limit_up(float(x["close"])) - 1e-6:
                        t.update({"pendingOpen": True, "nextDay": next_trading_day(d, hol), "exitWhy": "鎖漲停（隔天開盤補）", "note": "收盤鎖漲停，隔天開盤補"})
                    else:
                        t.update({"exit": cl, "exitWhy": "收盤回補"})
                    if t["exit"]:
                        t["ret"], t["ret01"], t["ret02"] = _ret(ent, t["exit"]), _ret(ent, t["exit"], 0.001), _ret(ent, t["exit"], 0.002)
                elif x.get("picked") and not t["note"]:
                    t["note"] = "沒有 09:05 進場紀錄"
                tr["strats"][k]["trades"].append(t)
                new[k].append(t)
    for k in NAMES:
        al = tr["strats"][k]["trades"]
        cut = SWITCH if k == "blackbody" and d and d >= SWITCH else START
        tr["strats"][k]["summary"] = {**_sum([t for t in al if t["date"] >= cut]), "since": cut, "tag": TAG[k], "backtest": BT[k],
                                      "review": "滿 30 個交易日先比一次、60 天再比；估計滑價平均 > 0.2% 通知使用者決定停不停（規格第 6 節）"}
        if cut != START:
            tr["strats"][k]["summary"]["prev"] = {**_sum([t for t in al if t["date"] < cut]), "since": START, "until": cut, "rule": "舊版（照黑K幅度排）"}
    tr.update({"asof": d, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "cost": round(COST * 100, 3),
               "note": "紙上試行、不下單。entry＝09:05 永豐快照現價；exit＝停損價（昨收 +7.5%）或收盤（鎖漲停用隔天開盤）；"
                       "ret＝空單報酬扣成本 %、ret01／ret02＝再多扣 0.1%／0.2% 滑價；slipEst＝(09:05 現價 − 買一) ÷ 現價（估計）；"
                       "cumPerSlot＝每檔 1/10 本金的累計 %；borrow／fillPx 不下單量不到＝不知道"})
    for k in NAMES:
        s = tr["strats"][k]["summary"]
        print(f"{NAMES[k]} 紙上紀錄：{s['n']} 筆" + (f"、每筆 {s['avg']:+.2f}%、勝率 {s['win']}%、累計 {s['cumPerSlot']:+.2f}%" if s["n"] else ""))
    if dry:
        return 0
    _w(TRIAL, tr)
    if push and d and d >= START:
        st = _load(STATE, {}) or {}
        st.setdefault("pnl", [])
        if d not in st["pnl"]:
            from line_flex import Msg
            for k, color in (("blackbody", "#334155"), ("weakpop", "#0F766E")):
                if k not in PUSH:
                    continue
                ts = [t for t in new[k] if t["picked"] or (t.get("note") or "").startswith(("09:05", "⏰"))]
                s = tr["strats"][k]["summary"]
                done = [t for t in ts if t.get("ret") is not None]
                m = Msg(f"⚫ {NAMES[k]}：{d[5:].replace('-', '/')} 損益（照推播規則算，不是實際成交）",
                        f"做 {len(done)} 筆" + (f"・平均 {sum(t['ret'] for t in done) / len(done):+.2f}%" if done else ""), accent=color)
                for t in ts:
                    if t.get("ret") is not None:
                        m.stock(t["name"], t["code"], f"空 {t['entry']:g} → {t['exit']:g}", f"{t['ret']:+.2f}%", up=t["ret"] > 0,
                                sub=f"{t['exitWhy']}" + (f"・估計滑價 {t['slipEst'] * 100:.2f}%" if t.get("slipEst") is not None else ""))
                    else:
                        m.stock(t["name"], t["code"], "—", "明天開盤補" if t.get("pendingOpen") else "沒做", sub=t.get("note") or "")
                if not ts:
                    m.line("0 檔：今天定案沒有標的（開盤條件都不符合，或名單 0 檔）", color="#64748B")
                if s["n"]:
                    m.line(f"累計（{s['since']} 起 {s['days']} 天）：{s['n']} 筆、每筆 {s['avg']:+.2f}%、勝率 {s['win']}%、停損 {s['stopRate']}%、"
                           f"每檔 1/10 本金累計 {s['cumPerSlot']:+.2f}%", bold=True)
                m.note("這天還是舊排法（照黑K幅度排）；12-30 進場起改用偏黑分數" if k == "blackbody" and d < SWITCH else BT[k])
                if k == "weakpop":
                    m.note("回測不建議：只記錄")
                _send(m)
            st["pnl"] = sorted(set(st["pnl"]) | {d})[-60:]
            _w(STATE, st)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "fill", "alert"])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--push", action="store_true")
    a = ap.parse_args()
    return {"build": lambda: build(a.dry_run), "fill": lambda: fill(a.push, a.dry_run), "alert": lambda: alert(a.dry_run)}[a.cmd]()


if __name__ == "__main__":
    sys.exit(main())
