"""
85g 策略（開高走低當沖）→ public/data/85g.json
  cand     明日觀察名單：今天成交金額前 TOP 名、今天漲停或前 5 日漲 ≥ RUN5% 的熱門股（明天開高 GAP_LO～GAP_HI% 就是 A 打法的標的），
           附族群、開高區間的價位、今天是否暫停先賣後買（noShort）、明天是否處置中（disposed）；推播會排除這兩種
           TOP／RUN5／GAP_LO／GAP_HI 由 daytrade_lab.py 每週自動調整（data/strategy/daytrade_params.json），下面的常數只是預設值
  hot      今天成交金額前 100 名（指數大跌開低時 B 打法從這裡挑）
  recent   近 60 天每天符合 A 條件的股票，開盤賣、收盤買回的結果
  trades   85g 公開對帳單的逐筆解析（data/strategy/85g_trades.json，含當天 5 分 K）
  backtest data/strategy/85g_bt.json（scripts/backtest_85g.py）
"""
from __future__ import annotations

import json
import statistics as st
from datetime import datetime
from pathlib import Path

import math

from build_strategy import TPE, _load, next_trading_day, tick

TOP, GAP_LO, GAP_HI, RUN5, LIMIT, COST = 100, 0.0, 4.0, 10.0, 9.5, 0.24
# 進一步篩選（scripts/research_85g_pick.py，2022～2026/11 日線、停損 +7.5%、扣 0.23%）：
#   全部照做每筆 +0.24%；排除「昨天漲停」（隔天開高反而續強，−0.18%）與「離 20 日均線 ≥ 20%」→ +0.37%、每年都賺、每天約 2.5 檔
#   ★ 精選：再符合「昨天量縮（量 < 20 日均量）」+0.73% 或「昨天漲 7～9.5%（差一點漲停）」+0.71%
NO_LIMIT, EXT_MAX = 1, 15.0   # 離 20 日線上限：2026-12-19 使用者同意 20 → 15（PR 450）


def build(data_dir: Path, public_dir: Path):
    # 參數由 daytrade_lab.py 每週用近 120 個交易日回測調整（data/strategy/daytrade_params.json）
    global TOP, GAP_LO, GAP_HI, RUN5, NO_LIMIT, EXT_MAX
    pp = ((_load(data_dir / "strategy" / "daytrade_params.json", {}) or {}).get("current") or {}).get("g85") or {}
    TOP, GAP_LO, GAP_HI, RUN5 = int(pp.get("top", TOP)), float(pp.get("gapLo", GAP_LO)), float(pp.get("gapHi", GAP_HI)), float(pp.get("run5", RUN5))
    NO_LIMIT, EXT_MAX = int(pp.get("noLimit", NO_LIMIT)), float(pp.get("extMax", EXT_MAX))
    days = []
    for f in sorted((data_dir / "daily").glob("20*.json"))[-66:]:
        doc = _load(f, {})
        if doc.get("q"):
            days.append((doc.get("date", f.stem), doc["q"]))
    if len(days) < 7:
        return
    last, q = days[-1]
    holidays = set((_load(data_dir / "calendar.json", {}) or {}).get("holidays", []))
    sec = {}
    for name, rows in ((_load(data_dir / "sector-stocks.json", {}) or {}).get("data") or {}).items():
        for r in rows:
            sec.setdefault(r["code"], name)
    dtd = (_load(data_dir / "strategy" / "daytrade.json", {}) or {}).get("days", {})
    nox = set((dtd.get(last) or {}).get("x", []))
    nxt = next_trading_day(last, holidays)
    disp: dict[str, list] = {}
    for c_, a_, b_ in (_load(data_dir / "strategy" / "disposition.json", {}) or {}).get("items", []):
        disp.setdefault(c_, []).append((a_, b_))
    disposed = lambda c_: any(a_ <= nxt <= b_ or a_ <= last <= b_ for a_, b_ in disp.get(c_, []))  # noqa: E731

    def top(qq):
        return sorted((c for c in qq if len(c) == 4 and c.isdigit() and c[0] != "0" and qq[c][5]), key=lambda c: -(qq[c][8] or 0))[:TOP]

    def chg(qa, qb, c):
        a, b = (qa.get(c) or [0] * 9)[5], (qb.get(c) or [0] * 9)[5]
        return (a / b - 1) * 100 if a and b else None

    hot, cand = [], []
    for i, c in enumerate(top(q)):
        r = q[c]
        p5 = chg(q, days[-6][1], c)
        row = {"code": c, "name": r[0], "mk": "上櫃" if r[1] else "上市", "close": r[5], "chg": chg(q, days[-2][1], c), "p5": p5,
               "valYi": round((r[8] or 0) / 1e8, 1), "rank": i + 1, "sector": sec.get(c), "noShort": c in nox, "disposed": disposed(c)}
        hot.append(row)
        if (row["chg"] or 0) >= LIMIT or (p5 is not None and p5 >= RUN5):
            lo_raw, hi_raw = r[5] * (1 + GAP_LO / 100), r[5] * (1 + GAP_HI / 100)
            # 掛單價要符合升降單位：下緣無條件進位（確保至少開高 GAP_LO%）、上緣無條件捨去
            lo_px = round(math.ceil(lo_raw / tick(lo_raw) - 1e-6) * tick(lo_raw), 2)
            hi_px = round(math.floor(hi_raw / tick(hi_raw) + 1e-6) * tick(hi_raw), 2)
            cl20 = [(dq.get(c) or [0] * 9)[5] for _, dq in days[-20:]]
            v20 = [(dq.get(c) or [0] * 9)[7] for _, dq in days[-21:-1]]
            ext = (r[5] / st.mean(cl20) - 1) * 100 if all(cl20) else None
            volr = r[7] / st.mean(v20) if all(v20) and st.mean(v20) else None
            why = []
            if NO_LIMIT and (row["chg"] or 0) >= LIMIT:
                why.append("昨漲停（隔天開高常續強）")
            if ext is not None and ext >= EXT_MAX:
                why.append(f"離月線 +{ext:.0f}%（太遠）")
            star = not why and ((volr is not None and volr < 1) or 7 <= (row["chg"] or 0) < LIMIT)
            cand.append({**row, "lo": lo_px, "hi": hi_px, "ext": round(ext, 1) if ext is not None else None,
                         "volr": round(volr, 2) if volr is not None else None, "skip": "、".join(why), "star": star,
                         "starWhy": "、".join(x for x in (("昨量縮" if volr is not None and volr < 1 else ""),
                                                          ("差一點漲停" if 7 <= (row["chg"] or 0) < LIMIT else "")) if x) if star else ""})
    recent = []
    for i in range(6, len(days)):
        d, qq = days[i]
        qp, q5 = days[i - 1][1], days[i - 6][1]
        for k, c in enumerate(top(qp)):
            r = qq.get(c)
            p5, prev = chg(qp, q5, c), chg(qp, days[i - 2][1], c)
            if not r or not r[2] or not r[5] or p5 is None or not ((prev or 0) >= LIMIT or p5 >= RUN5):
                continue
            gap = (r[2] / qp[c][5] - 1) * 100
            if GAP_LO <= gap < GAP_HI:
                recent.append({"date": d, "code": c, "name": r[0], "gap": round(gap, 2), "p5": round(p5, 1), "prev": round(prev or 0, 1), "open": r[2], "high": r[3], "close": r[5],
                               "ret": round(-(r[5] / r[2] - 1) * 100, 2), "openHigh": r[3] <= r[2] * 1.002, "sector": sec.get(c), "rank": k + 1})
    recent.sort(key=lambda x: (x["date"], -x["gap"]), reverse=True)
    # 85g 一天通常只打 1～2 檔最熱的；另外統計每天成交金額最大的 3 檔
    top3 = {(x["date"], x["code"]) for d in {x["date"] for x in recent} for x in sorted((y for y in recent if y["date"] == d), key=lambda y: y["rank"])[:3]}
    for x in recent:
        x["top3"] = (x["date"], x["code"]) in top3

    def summ(rows):
        rr = [x["ret"] for x in rows]
        return {"n": len(rr), "avg": round(st.mean(rr), 2) if rr else None, "win": round(sum(x > 0 for x in rr) / len(rr) * 100, 1) if rr else None,
                "net": round(st.mean(rr) - COST, 2) if rr else None}
    summary = {**summ(recent), "top3": summ([x for x in recent if x["top3"]]), "days": len({x["date"] for x in recent}), "from": days[6][0], "to": last}
    tr = _load(data_dir / "strategy" / "85g_trades.json", {}) or {}
    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": last, "next": nxt,
           "rule": {"top": TOP, "gap": [GAP_LO, GAP_HI], "run5": RUN5, "limit": LIMIT, "cost": COST, "extMax": EXT_MAX}, "cand": cand, "hot": hot, "recent": recent[:400], "summary": summary,
           "trades": tr, "backtest": _load(data_dir / "strategy" / "85g_bt.json", {}) or {}}
    (public_dir / "85g.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"85g：明日觀察 {len(cand)} 檔、近 {summary['days']} 天 A 訊號 {summary['n']} 筆（平均 {summary['avg']}%）")
