#!/usr/bin/env python3
"""
補測台指期五個策略和底部訊號報告裡空白／未測的優化點（2026-12-26；只測，不改上線規則；只用 repo 現有資料）
  txNight 夜盤美股段突破、txRebound 開盤下殺量縮反彈、txRegime 一天一筆、txTrial 試行規則、txS21、txMomo、bottom 底部訊號
數字口徑同策略總表 research_scorecard.tx_report（報酬＝點數 × 200 ÷ 當時保證金；已扣每口 3 點）；樣本內 ≤ 2023、樣本外 2024 起
口數依 ATR：口數＝過去所有日子的平均 ATR% ÷ 今天 ATR%，夾在 0.5～2 倍（只用當天以前的資料）
輸出 data/research/round7/opt_fill_tx.json；用法：python scripts/research_opt_fill_tx.py [策略…]
"""
from __future__ import annotations

import json
import statistics as st
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_scorecard as S  # noqa: E402
import research_tx_regime as rr  # noqa: E402

OUT = S.DATA / "research" / "round7" / "opt_fill_tx.json"
SPLIT = "2024"


def rep(day_pts: dict, traded=None):
    """{日: 點數}（沒做的日子 0）→ 夏普、每筆點數、DD；traded＝有做的日子（預設：點數不是 0 的）"""
    out = {}
    for lab, f in (("全期", lambda d: True), ("樣本內", lambda d: d < SPLIT), ("樣本外", lambda d: d >= SPLIT)):
        dd = {d: v for d, v in day_pts.items() if f(d)}
        tr = [(d, v) for d, v in dd.items() if (d in traded if traded is not None else v != 0)]
        if len(tr) < 5:
            out[lab] = {"n": len(tr)}
            continue
        r = S.tx_report(dd, tr, "")
        out[lab] = {"n": len(tr), "pts": r["ptsAvg"], "win": sum(v > 0 for _, v in tr) / len(tr) * 100, "sharpe": r["sharpe"], "mdd": r["mdd"], "yr": r["perYearPct"]}
    return out


def generic(base: dict, atr: dict, gap: dict | None = None):
    """每個策略都做得到的：成本、口數、連虧後休息、跳空、波動；base＝{日: 點數}"""
    tw = S._twii()
    tws = sorted(tw)
    ds = sorted(base)
    on = {d for d in ds if base[d]}
    out = {"成本加倍（每口 6 點）": rep({d: v - 3 if v else 0.0 for d, v in base.items()})}
    hist, sized = [], {}
    for d in ds:
        if d in atr:
            k = tw.get(d) or tw[max(x for x in tws if x <= d)]
            a = atr[d] / k
            sized[d] = base[d] * (min(2.0, max(0.5, st.mean(hist) / a)) if len(hist) >= 60 else 1.0)
            hist.append(a)
        else:
            sized[d] = base[d]
    out["口數依 ATR 調整"] = rep(sized)
    skip, prev, two = {}, 0.0, {}
    hist2 = [0.0, 0.0]
    for d in ds:
        skip[d] = 0.0 if prev < 0 else base[d]
        two[d] = 0.0 if hist2[-1] < 0 and hist2[-2] < 0 else base[d]
        if base[d]:   # 看「照規則本來會做」的上一筆結果
            prev = base[d]
            hist2.append(base[d])
    out["上一筆虧就休息一次"], out["連虧兩筆就休息一次"] = rep(skip), rep(two)
    av = [atr[d] / (tw.get(d) or tw[max(x for x in tws if x <= d)]) for d in ds if d in atr and d < SPLIT]
    m = st.median(av)
    hi = {d for d in ds if d in atr and atr[d] / (tw.get(d) or tw[max(x for x in tws if x <= d)]) >= m}
    out["ATR% 高的日子才做"], out["ATR% 低的日子才做"] = rep({d: base[d] if d in hi else 0.0 for d in ds}), rep({d: 0.0 if d in hi else base[d] for d in ds})
    if gap:
        g = st.median(abs(gap[d]) for d in on if d in gap and d < SPLIT)
        out["跳空大才做"] = rep({d: base[d] if abs(gap.get(d, 0)) >= g else 0.0 for d in ds})
        out["跳空小才做"] = rep({d: base[d] if abs(gap.get(d, 0)) < g else 0.0 for d in ds})
        out["跳空門檻（ATR 倍數）"] = g
    return out


def sim_or(bars, orh, orl, start, end, kind, stopx=1.0, tp=None, last=None, same_bar=False, cost=3.0):
    """開盤區間一筆：BO 停損＝進場價外 stopx × 區間寬（1＝區間另一側）、tp＝停利幾倍風險；MR 目標中點、停損＝區間外 stopx × 0.5 寬。回傳 (點數, 方向)"""
    w, mid = orh - orl, (orh + orl) / 2
    pos, c = None, None
    for m in range(start, end + 1):
        b = bars.get(m)
        if not b:
            continue
        o, h, lo, c = b[:4]
        if pos is None:
            if last is not None and m > last:
                return None
            if kind == "BO":
                if h > orh:
                    pos = [1, max(o, orh), orh - stopx * w]
                elif lo < orl:
                    pos = [-1, min(o, orl), orl + stopx * w]
                if pos:
                    pos.append(pos[1] + pos[0] * tp * abs(pos[1] - pos[2]) if tp else None)
            elif h >= orh:
                pos = [-1, max(o, orh), orh + 0.5 * stopx * w, mid]
            elif lo <= orl:
                pos = [1, min(o, orl), orl - 0.5 * stopx * w, mid]
            if pos is None or not same_bar:
                continue
        d, e, s, t = pos
        if (d > 0 and lo <= s) or (d < 0 and h >= s):
            return (s - e) * d - cost, d
        if t is not None and ((d > 0 and h >= t) or (d < 0 and lo <= t)):
            return (t - e) * d - cost, d
    return ((c - pos[1]) * pos[0] - cost, pos[0]) if pos else None


def pts(res):
    return {d: (r[0] if r else 0.0) for d, r in res.items()}


def side(res, k):
    return {d: (r[0] if r and r[1] == k else 0.0) for d, r in res.items()}


def tx_night():
    import research_tx_multi as mu
    ses = [(d, b, s0, end) for d, b, s0, _, end in mu.sessions()["夜盤美股段"]]
    N = S.NIGHT_ORB

    def go(exitm=None, lastm=None, **k):
        out = {}
        for d, b, s0, end in ses:
            orb = [b[m] for m in range(s0, s0 + N) if m in b]
            if len(orb) < N * 2 // 3:
                continue
            out[d] = sim_or(b, max(x[1] for x in orb), min(x[2] for x in orb), s0 + N, min(end, exitm or end), "BO",
                            last=s0 + N + lastm if lastm else None, same_bar=True, **k)
        return out
    base = go()
    ref = S.tx_night()
    out = {"現行": rep(pts(base)), "核對總表（合計點數）": [sum(pts(base).values()), ref["ptsSum"]]}
    for x in (0.5, 0.75, 1.5):
        out[f"停損 {x} 倍區間寬（現行 1）"] = rep(pts(go(stopx=x)))
    for t in (1, 2, 3):
        out[f"停利 {t} 倍風險"] = rep(pts(go(tp=t)))
    for lab, m in (("01:00", 600), ("03:00", 720)):
        out[f"{lab} 就平倉"] = rep(pts(go(exitm=m)))
    for m in (30, 60, 120):
        out[f"開盤區間後 {m} 分鐘內沒突破就不做"] = rep(pts(go(lastm=m)))
    out["只做多"], out["只做空"] = rep(side(base, 1)), rep(side(base, -1))
    atr, pre, w, hist, hw = {}, {}, {}, [], []
    for d, b, s0, end in ses:
        if d not in base:
            continue
        orb = [b[m] for m in range(s0, s0 + N) if m in b]
        ww = max(x[1] for x in orb) - min(x[2] for x in orb)
        if len(hw) >= 20:
            w[d], atr[d] = ww / st.median(hw[-20:]), st.mean(hist[-20:])
        hw.append(ww)
        hist.append(max(x[1] for x in b.values()) - min(x[2] for x in b.values()))
        fr = [b[m] for m in range(0, s0) if m in b]
        pre[d] = 1 if fr[-1][3] > fr[0][0] else -1
    out["區間比近 20 天窄才做"] = rep({d: v if w.get(d, 9) <= 1 else 0.0 for d, v in pts(base).items()})
    out["區間比近 20 天寬才做"] = rep({d: v if w.get(d, 0) > 1 else 0.0 for d, v in pts(base).items()})
    out["和夜盤前段（15:00 起）同方向才做"] = rep({d: r[0] if r and r[1] == pre[d] else 0.0 for d, r in base.items()})
    out["和夜盤前段反方向才做"] = rep({d: r[0] if r and r[1] != pre[d] else 0.0 for d, r in base.items()})
    out.update(generic(pts(base), atr))
    return out


def tx_rebound():
    import research_tx_exhaust as ex
    import tx_rebound_live as L
    day = rr.load_dir(S.DATA / "futures" / "day")
    dates = sorted(d for d, b in day.items() if len(b) >= 250)
    hist, atr, gap, pc = [], {}, {}, None
    for d in dates:
        b = day[d]
        if len(hist) >= 20:
            atr[d] = st.mean(hist[-20:])
            gap[d] = (b[min(b)][0] - pc) / atr[d]
        hist.append(max(x[1] for x in b.values()) - min(x[2] for x in b.values()))
        pc = rr.LAST_CLOSE.get(d, b[max(b)][3])
    iv = {}
    for f in sorted((S.DATA / "market" / "index_vol").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            iv[d] = {b[0] + 15: b[5] for b in v.get("tse") or []}
    ds = [d for d in dates if d in atr and d in iv]

    def go(sd=1, win=L.WINDOW, vol=L.VOL_RULE, up=L.MIN_UP, src="tse", tgt="close", buf=0.0, half=None, exitm=None):
        out, old = {}, ex.EXIT
        if exitm:
            ex.EXIT = exitm
        try:
            for d in ds:
                out[d] = 0.0
                sg = ex.find(day[d], atr[d], sd, win, L.RISE, vol, up, iv[d] if src == "tse" else None)
                if not sg:
                    continue
                stop = sg[1] - sd * buf * atr[d]
                if half and sg[0] in day[d]:
                    e = day[d][sg[0]][0]
                    stop = e - (e - sg[1]) * half
                r = ex.trade(day[d], sg[0], stop, sd, tgt, rr.vwap_path(day[d], old) if tgt == "vwap" else None)
                if r and r[1] <= L.MAX_RISK * atr[d]:
                    out[d] = r[0]
        finally:
            ex.EXIT = old
        return out
    base = go()
    out = {"現行": rep(base), "核對總表（合計點數）": [sum(base.values()), S.tx_rebound()["ptsSum"]], "規則": [L.WINDOW, L.RISE, L.VOL_RULE, L.MIN_UP, L.MAX_RISK]}
    out["停損放寬 0.1 ATR"], out["停損縮一半"] = rep(go(buf=0.1)), rep(go(half=0.5))
    for t, n in (("2R", "停利 2 倍風險"), ("vwap", "停利在均價線"), ("open", "停利在開盤價")):
        out[n] = rep(go(tgt=t))
    for lab, m in (("11:00", 135), ("12:00", 195)):
        out[f"{lab} 就平倉"] = rep(go(exitm=m))
    for w in (6, 12, 18):
        out[f"只看開盤後 {w * 5} 分鐘"] = rep(go(win=w))
    for v, n in (("none", "不看量"), ("mono", "量逐根遞減"), ("ratio", "最後一根量 ≤ 最大量 6 成")):
        out[n] = rep(go(vol=v))
    for u in (2, 3, 4):
        out[f"至少連 {u} 根創低"] = rep(go(up=u))
    out["改看台指期自己的量"], out["鏡像：開盤急拉量縮做空"] = rep(go(src="tx")), rep(go(sd=-1))
    out.update(generic(base, atr, gap))
    return out


_R = None


def day_rows():
    """日盤每天：K 棒、ATR、型態判斷、開盤區間（同 research_tx_regime_pick.build）"""
    global _R
    if _R is None:
        import research_tx_momo as M
        import research_tx_regime_pick as rp
        import research_tx_scalp as rs
        import tx_regime_review as trv
        reg = {r["date"]: r for r in json.loads((S.DATA / "futures" / "regime_rows.json").read_text(encoding="utf-8"))}
        rows = S.tx_rows()
        for x in rows:
            b, r = M.DAY[x["d"]], reg[x["d"]]
            orb = [b[m] for m in range(0, 30) if m in b]
            x["b"], x["orh"], x["orl"] = b, max(k[1] for k in orb), min(k[2] for k in orb)
            x["sig"] = rs.signals(b, "REGIME_BO" if x["plan"] == "BO" else "REGIME_MR", x["atr"], x["plan"], 0, None) if x["plan"] in ("BO", "MR") else {}
            x["mid"] = rp.POS_MID[0] <= x["pos915"] < rp.POS_MID[1]
            x["gap"] = r.get("gapATR") or 0.0
        _R = rows
        assert trv
    return _R


def aux(rows):
    return {x["d"]: x["atr"] for x in rows}, {x["d"]: x["gap"] for x in rows}


def tx_regime():
    rows = day_rows()

    def go(bo=1.0, mr=1.0, tp=None, exitm=285, last=None, only=None, flat=False):
        out = {}
        for x in rows:
            k = x["plan"]
            if k not in ("BO", "MR") or (only and k != only):
                out[x["d"]] = None
                continue
            out[x["d"]] = sim_or(x["b"], x["orh"], x["orl"], 30, exitm, k, bo if k == "BO" else mr, tp if k == "BO" else None,
                                 (last if k == "BO" else rr.MR_LAST))
        return out
    base = go()
    out = {"現行": rep(pts(base)), "核對總表（合計點數）": [sum(pts(base).values()), S.tx_regime()["ptsSum"]]}
    for v in (0.5, 0.75):
        out[f"突破停損 {v} 倍區間寬（現行 1）"] = rep(pts(go(bo=v)))
    for v in (0.5, 2.0):
        out[f"回歸停損 {v * 0.5} 倍區間寬（現行 0.5）"] = rep(pts(go(mr=v)))
    for t in (1, 2):
        out[f"突破停利 {t} 倍風險"] = rep(pts(go(tp=t)))
    for lab, m in (("11:30", 165), ("12:30", 225)):
        out[f"{lab} 就平倉"] = rep(pts(go(exitm=m)))
    for lab, m in (("10:00", 75), ("11:00", 135)):
        out[f"突破 {lab} 後不進場"] = rep(pts(go(last=m)))
    out["只做突破日"], out["只做回歸日"] = rep(pts(go(only="BO"))), rep(pts(go(only="MR")))
    out["只做多"], out["只做空"] = rep(side(base, 1)), rep(side(base, -1))
    out.update(generic(pts(base), *aux(rows)))
    return out


def tx_trial():
    import research_tx_momo as M
    rows = day_rows()
    base = {x["d"]: x["S21"] if x["mid"] else x["M30"] for x in rows}
    out = {"現行": rep(base)}
    out.update(generic(base, *aux(rows)))
    night = rr.load_dir(S.DATA / "futures" / "night")
    extra, n = {}, 0
    for x in rows:   # 只有順勢（M30）抱到 13:30 的部位知道方向；結算日換月不抱
        extra[x["d"]] = 0.0
        nb = night.get(x["d"])
        if x["mid"] or x["d"] in rr.SETTLE or not nb or len(nb) < 600:
            continue
        ev = [e for e in M.sim(x["b"], x["atr"], {**M.LIVE, "start": 30}) if e["kind"] == "exit"]
        if ev and ev[-1]["why"] == "13:30 平倉":
            n += 1
            extra[x["d"]] = (nb[max(nb)][3] - ev[-1]["px"]) * ev[-1]["dir"] * ev[-1]["lots"]
    out["順勢部位抱到夜盤收盤：多賺的那段"] = rep(extra)
    out["現行＋順勢部位抱到夜盤收盤"] = rep({d: base[d] + extra[d] for d in base}, {d for d in base if base[d]})
    out["抱夜盤次數"] = n
    return out


def tx_s21():
    import research_tx_pm as pm
    rows = day_rows()

    def go(sl=0.4, mode="RR2", add=0, cut=False, flip=0, only=None):
        return {x["d"]: pm.sim_day(x["b"], x["sig"], x["atr"], sl, mode, add, cut, flip, 3.0)[0] if x["sig"] and (not only or x["plan"] == only) else 0.0 for x in rows}
    base = go()
    out = {"現行": rep(base)}
    for v in (0.3, 0.5, 0.6):
        out[f"停損 {v} ATR（現行 0.4）"] = rep(go(sl=v))
    out["改移動停損"], out["順勢加碼 0.25 ATR"], out["停損後反手一次"] = rep(go(mode="TRAIL")), rep(go(add=0.25)), rep(go(flip=1))
    out["只做突破日"], out["只做回歸日"] = rep(go(only="BO")), rep(go(only="MR"))
    out.update(generic(base, *aux(rows)))
    return out


def tx_momo():
    import research_tx_momo as M
    rows = day_rows()

    def go(sd=None, **k):
        return {x["d"]: sum(e["pts"] for e in M.sim(x["b"], x["atr"], {**M.LIVE, **k}) if e["kind"] == "exit" and (sd is None or e["dir"] == sd)) for x in rows}
    base = go()
    out = {"現行": rep(base), "參數": {k: v for k, v in M.LIVE.items()}}
    s = M.LIVE["s"]
    for f in (0.75, 1.25, 1.5):
        out[f"移動停損 {f} 倍（現行 {s:g}）"] = rep(go(s=s * f))
    out["不加碼（最多 1 口）"], out["反向訊號只平倉不反手"], out["09:15 起才做"] = rep(go(maxlots=1)), rep(go(flip=False)), rep(go(start=30))
    out["只做多"], out["只做空"] = rep(go(1)), rep(go(-1))
    out.update(generic(base, *aux(rows)))
    return out


def bottom():
    import research_bottom as B
    from research_opt_fill import swing
    base, days = S.bottom_trades()
    tw = S._twii()
    lo = {r[0]: r[3] for r in B.yd("^TWII") if r[3]}
    op = {r[0]: r[1] for r in B.yd("^TWII") if r[1]}
    ix = {d: i for i, d in enumerate(days)}
    rows = {r["date"]: r for r in json.loads((S.DATA / "research" / "bottom_rows.json").read_text(encoding="utf-8"))}
    sp = "2017"
    out = {"現行": swing(base, sp, days)}

    def legs(dates, stop=None, h=20, batch=None):
        r, last = [], -99
        for d in sorted(dates):
            i = ix.get(d)
            if i is None or i + h >= len(days) or i - last < 20:
                continue
            last, p0, path = i, tw[d], [(d, 0.0)]
            w, avg = (0.5, p0) if batch else (1.0, p0)   # 分批：先買一半，之後照 batch 規則買另一半
            for k in range(1, h + 1):
                x = days[i + k]
                if stop and lo.get(x, 9e9) <= p0 * (1 - stop):
                    path.append((x, (min(op.get(x, 9e9), p0 * (1 - stop)) / p0 - 1) * 100))
                    break
                if batch and w < 1 and batch(k, tw[x] / p0 - 1):
                    w, avg = 1.0, 2 / (1 / p0 + 1 / tw[x])
                path.append((x, (tw[x] / avg - 1) * 100 * w))
            path[-1] = (path[-1][0], path[-1][1] - 0.1 * (w if batch else 1))
            r.append({"code": "加權", "path": path})
        return r
    dates = [t["path"][0][0] for t in base]
    for s in (0.05, 0.08, 0.10, 0.15):
        out[f"停損 −{s * 100:.0f}%"] = swing(legs(dates, stop=s), sp, days)
    out["分批：先買一半，再跌 5% 買另一半"] = swing(legs(dates, batch=lambda k, r: r <= -0.05), sp, days)
    out["分批：先買一半，第 5 天買另一半"] = swing(legs(dates, batch=lambda k, r: k == 5), sp, days)
    A = lambda r, dd=-12, s=1.5: r["dd"] <= dd and (r["spx1"] or 0) >= s  # noqa: E731
    Bc = lambda r, dd=-12, v=22, o=10, up=True: r["dd"] <= dd and (r["vixOff"] or 0) >= o and (r["vix"] or 0) >= v and (r["upDay"] or not up)  # noqa: E731
    for lab, f in (("只用美股大漲訊號", A), ("只用 VIX 回落訊號", Bc), ("VIX 訊號不要求台股收紅", lambda r: A(r) or Bc(r, up=False)),
                   ("VIX 訊號不要求回落", lambda r: A(r) or Bc(r, o=-99)), ("深跌放寬到 −10%", lambda r: A(r, -10) or Bc(r, -10)),
                   ("深跌收緊到 −15%", lambda r: A(r, -15) or Bc(r, -15)), ("不要求深跌（只要 −8%）", lambda r: A(r, -8) or Bc(r, -8))):
        out[lab] = swing(legs([d for d, r in rows.items() if f(r)]), sp, days)

    def ma(i, n):
        return st.mean(tw[days[k]] for k in range(i - n + 1, i + 1))
    down = [d for d in dates if ix[d] >= 260 and ma(ix[d], 240) < ma(ix[d] - 20, 240)]
    out["年線往下時的訊號不做"], out["年線往下時的訊號（單獨看）"] = swing(legs([d for d in dates if d not in down]), sp, days), swing(legs(down), sp, days)
    keep, streak = [], 0
    for t in base:   # 上一次虧 → 下一次先停
        if streak < 1:
            keep.append(t["path"][0][0])
        streak = 0 if streak >= 1 else (1 if t["path"][-1][1] < 0 else 0)
    out["上一次虧損，下一次不做"] = swing(legs(keep), sp, days)
    y08 = [(t["path"][0][0], round(t["path"][-1][1], 1)) for t in base if t["path"][0][0][:4] == "2008"]
    out["2008 年各次"] = y08
    # 和台指反彈合併：反彈訊號落在底部訊號後 20 天內 vs 其他（2020 起）
    import research_tx_exhaust  # noqa: F401
    reb = S.tx_rebound
    cap = {}
    old = S.tx_report
    S.tx_report = lambda daily, trades, name: cap.setdefault("t", trades) and {}
    reb()
    S.tx_report = old
    win = {days[k] for t in base for k in range(ix[t["path"][0][0]] + 1, ix[t["path"][0][0]] + 21)}
    for lab, xs in (("台指反彈：底部訊號後 20 天內", [v for d, v in cap["t"] if d in win]), ("台指反彈：其他時候", [v for d, v in cap["t"] if d not in win])):
        out[lab] = {"n": len(xs), "pts": st.mean(xs) if xs else None, "win": sum(v > 0 for v in xs) / len(xs) * 100 if xs else None}
    return out


def main():
    from research_opt_fill import rnd4
    fns = {"txNight": tx_night, "txRebound": tx_rebound, "txRegime": tx_regime, "txTrial": tx_trial, "txS21": tx_s21, "txMomo": tx_momo, "bottom": bottom}
    for k in sys.argv[1:] or fns:
        r = rnd4(fns[k]())
        res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
        res[k] = r
        OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        print("■", k)
        for a, v in r.items():
            if isinstance(v, dict) and "全期" in v:
                print("  ", a, "｜".join(f"{p} n{x['n']} " + (f"{x.get('pts', x.get('avg')):+.1f} 夏{x['sharpe']:.2f} DD{x['mdd']:.0f} 勝{x['win']:.0f}" if "sharpe" in x else "") for p, x in v.items()))
            else:
                print("  ", a, v)


if __name__ == "__main__":
    main()
