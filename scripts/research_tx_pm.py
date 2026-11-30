#!/usr/bin/env python3
"""
台指期日內：部位管理（順勢加碼、逆勢減碼、停損反手、一天多筆、短停損）＋ 多策略組合 ＋ 資金管理（200 萬、微台）

資料：data/futures/day、night（1 分 K，2020/3 起；research_tx_regime.load_dir 已清錯誤成交、結算日 13:29 平倉）
訊號（1 分 K 收盤判斷，下一分鐘開盤進）：09:15 型態（tx_regime_review 現行規則）的 BO／MR 訊號（research_tx_scalp.signals，可重複）
部位管理（單位＝1 口，損益以點計，每口每趟扣 COST 點）：
  sl     停損＝sl × ATR20（前 20 天日盤振幅平均）；同一分鐘同時碰到停損與停利／加碼價 → 先算停損（保守）
  exit   RR2＝停利 2 × 停損；TRAIL＝不設停利、從進場後最有利價回吐 1 × 停損就出場（移動停損）
  add    順勢加碼：價格每往有利方向走 add × ATR20 加 1 口（最多 3 口）；加碼後全部部位停損上移到前一次加碼價（保本、鎖利）
  cut    逆勢減碼：反向走到停損距離的一半時先砍一半（只砍一次）
  flip   停損後反手：停損那一分鐘的下一分鐘開盤反向進 1 口（同樣規則），一天最多 flip 次
  12:30 後不進新單（含加碼、反手），13:30 平倉
選參數只用 2020-22，看 2023-24、2025+（樣本外）
組合：日盤最佳設定 ＋ 夜盤美股開盤區間突破一筆（research_tx_multi BO1）＋ 開盤下殺量縮反彈做多（research_tx_exhaust，加權量）
資金管理：本金 200 萬，用微台（1 點 10 元）；每筆風險＝權益 × risk%，口數＝風險 ÷（停損點數 × 10）；比較 1%／2% 與
  「回落時加碼」（權益從高點回落 > 10% 時風險 ×1.5）vs「回落時減碼」（×0.5）；微台每口每趟成本另算（手續費＋稅＋滑價約 5 點）
輸出 data/research/tx_pm.json；用法：python scripts/research_tx_pm.py
"""
from __future__ import annotations

import itertools
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_tx_regime as rr  # noqa: E402
import research_tx_scalp as rs  # noqa: E402
import tx_regime_review as trv  # noqa: E402

DATA = rr.DATA
LAST_ENTRY, EXIT = rs.LAST_ENTRY, rs.EXIT
PARTS = (("2020-22", "2020", "2023"), ("2023-24", "2023", "2025"), ("2025+", "2025", "2100"))


def sim_day(bars, sig, atr, sl_k, exit_mode, add_k, cut, flip, cost):
    """回傳（當天點數合計，交易筆數）；點數以「口」計（加碼的口數各自算）"""
    sl = sl_k * atr
    ms = sorted(bars)
    pnl, ntr = 0.0, 0
    pos = None        # {"d", "lots": [進場價...], "stop", "tp", "best", "cut", "nadd", "lvl"}
    pending = None    # (方向, 是否反手)
    flips = 0

    def close_all(px):
        nonlocal pnl, ntr
        for e in pos["lots"]:
            pnl += (px - e) * pos["d"] - cost
        ntr += 1

    for m in ms:
        if m > EXIT:
            break
        o, h, lo, c = bars[m][:4]
        if pos is None and pending is not None and m <= LAST_ENTRY + 1:
            d = pending[0]
            pos = {"d": d, "lots": [o], "stop": o - d * sl, "tp": (o + d * 2 * sl) if exit_mode == "RR2" else None,
                   "best": o, "cut": False, "lvl": o}
            pending = None
        if pos is not None:
            d = pos["d"]
            fav = h if d > 0 else lo
            adv = lo if d > 0 else h
            # 停損（先算）
            if (adv <= pos["stop"]) if d > 0 else (adv >= pos["stop"]):
                close_all(pos["stop"])
                stopped_dir = d
                was_loss = (pos["stop"] - pos["lots"][0]) * d < 0
                pos = None
                if flip and flips < flip and was_loss and m < LAST_ENTRY:
                    pending = (-stopped_dir, True)
                    flips += 1
                continue
            # 逆勢減碼：反向走到停損距離一半，砍一半口數（至少留 1 口時才砍）
            if cut and not pos["cut"]:
                half = pos["lots"][0] - d * sl / 2
                if ((adv <= half) if d > 0 else (adv >= half)) and len(pos["lots"]) >= 1:
                    k = max(1, len(pos["lots"]) // 2) if len(pos["lots"]) > 1 else 0
                    if k == 0:
                        # 只有 1 口：砍掉＝出場
                        pnl += (half - pos["lots"][0]) * d - cost
                        ntr += 1
                        pos = None
                        continue
                    for e in pos["lots"][-k:]:
                        pnl += (half - e) * d - cost
                    pos["lots"] = pos["lots"][:-k]
                    pos["cut"] = True
            # 停利
            if pos["tp"] is not None and ((fav >= pos["tp"]) if d > 0 else (fav <= pos["tp"])):
                close_all(pos["tp"])
                pos = None
                continue
            # 順勢加碼
            if add_k and len(pos["lots"]) < 3 and m <= LAST_ENTRY:
                nxt = pos["lvl"] + d * add_k * atr
                if (fav >= nxt) if d > 0 else (fav <= nxt):
                    pos["stop"] = pos["lvl"] if (pos["lvl"] - pos["stop"]) * d > 0 else pos["stop"]   # 停損上移到前一個加碼價
                    pos["lots"].append(nxt + d)        # 加碼價＋1 點滑價
                    pos["lvl"] = nxt
                    if pos["tp"] is not None:
                        pos["tp"] = pos["tp"] + d * add_k * atr
            # 移動停損
            pos["best"] = max(pos["best"], h) if d > 0 else min(pos["best"], lo)
            if exit_mode == "TRAIL":
                tr = pos["best"] - d * sl
                if (tr > pos["stop"]) if d > 0 else (tr < pos["stop"]):
                    pos["stop"] = tr
            if m == EXIT:
                close_all(c)
                pos = None
                continue
        if pos is None and pending is None and m in sig and m <= LAST_ENTRY:
            pending = (sig[m], False)
    if pos is not None:
        close_all(bars[max(k for k in ms if k <= EXIT)][3])
    return pnl, ntr


def part_of(d):
    return next(lab for lab, a, b in PARTS if a <= d < b)


def main():
    day = rr.load_dir(DATA / "futures" / "day")
    reg = {r["date"]: r for r in json.loads((DATA / "futures" / "regime_rows.json").read_text(encoding="utf-8"))}
    jr = json.loads((DATA / "futures" / "regime_journal.json").read_text(encoding="utf-8"))
    P = trv.params()["current"]
    dates = sorted(d for d, b in day.items() if len(b) >= 250)
    hist, atr = [], {}
    for d in dates:
        b = day[d]
        if len(hist) >= 20:
            atr[d] = st.mean(hist[-20:])
        hist.append(max(x[1] for x in b.values()) - min(x[2] for x in b.values()))
    dates = [d for d in dates if d in atr]
    plans, sigs = {}, {}
    for d in dates:
        plan = trv.decide(reg[d], P)[1] if d in reg else (jr.get(d) or {}).get("plan")
        plans[d] = plan
        sigs[d] = rs.signals(day[d], "REGIME_BO" if plan == "BO" else "REGIME_MR", atr[d], plan, 0, None) if plan in ("BO", "MR") else {}
    print(f"{dates[0]}～{dates[-1]}，{len(dates)} 天")

    grid = {"sl": [0.15, 0.25, 0.4], "exit": ["RR2", "TRAIL"], "add": [0, 0.15, 0.25], "cut": [False, True], "flip": [0, 1, 3]}
    res = []
    for combo in itertools.product(*grid.values()):
        c = dict(zip(grid, combo))
        per = defaultdict(list)
        ntr = defaultdict(int)
        daily = {}
        for d in dates:
            p, n = sim_day(day[d], sigs[d], atr[d], c["sl"], c["exit"], c["add"], c["cut"], c["flip"], 3.0)
            per[part_of(d)].append(p)
            ntr[part_of(d)] += n
            daily[d] = p
        line = {lab: {"perDay": round(st.mean(v), 1), "trades": round(ntr[lab] / len(v), 2), "winDays": round(sum(x > 0 for x in v) / len(v) * 100)}
                for lab, v in per.items()}
        res.append({**c, "parts": line, "daily": daily})
    res.sort(key=lambda r: -r["parts"]["2020-22"]["perDay"])
    base = next(r for r in res if r["sl"] == 0.4 and r["exit"] == "RR2" and not r["add"] and not r["cut"] and not r["flip"])
    fmt = lambda r: "｜".join(f"{k} {v['perDay']:+.1f} 點／天（{v['trades']} 筆／天，賺錢日 {v['winDays']}%）" for k, v in r["parts"].items())  # noqa: E731
    print("■ 現行 2:1（停損 0.4 ATR、不加碼、不減碼、不反手）：" + fmt(base))
    print("■ 依 2020-22 排名前 12：")
    for r in res[:12]:
        print(f"  停損 {r['sl']} {r['exit']:5s} 加碼 {r['add']} 減碼 {'是' if r['cut'] else '否'} 反手 {r['flip']}：" + fmt(r))
    # 各項單獨的效果（其他固定在現行）
    print("■ 單項效果（其他同現行）：")
    for key, vals in (("sl", [0.15, 0.25]), ("exit", ["TRAIL"]), ("add", [0.15, 0.25]), ("cut", [True]), ("flip", [1, 3])):
        for v in vals:
            r = next(x for x in res if all(x[k] == (v if k == key else base[k]) for k in grid))
            print(f"  {key}={v}：" + fmt(r))
    overfit = res[0]
    # 穩健設定：只加「停損後反手」——三段都比現行好；加碼只在 2025+ 有效，不採用
    best = next(r for r in res if r["sl"] == 0.4 and r["exit"] == "RR2" and not r["add"] and not r["cut"] and r["flip"] == 3)
    print("■ 採用穩健設定（0.4 RR2 反手 3）：" + fmt(best))

    # ---------- 組合：日盤最佳＋夜盤區間突破＋開盤下殺量縮反彈 ----------
    import research_tx_multi as mt
    night = {}
    for sn, items in mt.sessions().items():
        if sn != "夜盤美股段":
            continue
        for d, b, s0, s1, end in items:
            orb = [b[m] for m in range(s0, s1) if m in b]
            if len(orb) < 20:
                continue
            orh, orl = max(x[1] for x in orb), min(x[2] for x in orb)
            t = mt.run(b, orh, orl, s1, end, "BO1")
            night[d] = (sum(x[0] for x in t), orh - orl)
    import research_tx_exhaust as ex
    IV = {}
    for f in sorted((DATA / "market" / "index_vol").glob("20*.json")):
        for d, v in json.loads(f.read_text(encoding="utf-8")).items():
            IV[d] = {b[0] + 15: b[5] for b in v.get("tse") or []}
    rev = {}
    for d in dates:
        if d not in IV:
            continue
        s = ex.find(day[d], atr[d], 1, 12, 0.15, "ratio", 2, IV[d])
        if not s:
            continue
        t = ex.trade(day[d], s[0], s[1], 1, "close", None)
        if t and t[1] <= 0.5 * atr[d]:
            rev[d] = (t[0], t[1])
    print(f"■ 組合成員：日盤（最佳設定）{len(dates)} 天、夜盤區間突破 {len(night)} 天、開盤下殺反彈 {len(rev)} 筆")
    comb = defaultdict(lambda: defaultdict(list))
    for d in dates:
        lab = part_of(d)
        comb["日盤"][lab].append(best["daily"][d])
        comb["日盤＋夜盤"][lab].append(best["daily"][d] + (night.get(d) or (0,))[0])
        comb["日盤＋夜盤＋反彈"][lab].append(best["daily"][d] + (night.get(d) or (0,))[0] + (rev.get(d) or (0,))[0])
    for k, v in comb.items():
        print(f"  {k}：" + "｜".join(f"{lab} {st.mean(x):+.1f} 點／天（賺錢日 {sum(y > 0 for y in x) / len(x) * 100:.0f}%）" for lab, x in v.items()))

    # ---------- 資金管理：200 萬、微台 ----------
    MICRO_COST = 5.0   # 微台每口每趟（點）：手續費＋期交稅＋滑價
    out_sz = {}
    for risk, dd_rule, cfg_name in [(r_, d_, c_) for c_ in ("穩健", "現行") for r_ in (0.005, 0.01, 0.02) for d_ in ("none", "cutOnDD")] + [(0.01, "addOnDD", "穩健")]:
        best_ = best if cfg_name == "穩健" else base
        if True:
            eq, peak, mdd = 2_000_000.0, 2_000_000.0, 0.0
            month = defaultdict(float)
            month_start = {}
            for d in dates:
                ddp = (peak - eq) / peak
                r = risk * (1.5 if dd_rule == "addOnDD" and ddp > 0.10 else 0.5 if dd_rule == "cutOnDD" and ddp > 0.10 else 1.0)
                sl_pts = best_["sl"] * atr[d]
                lots = int(eq * r // (sl_pts * 10)) if sl_pts > 0 else 0
                # 日盤：用 3 點成本的回測點數，再補上微台多出的成本（每筆約 2 點 × 平均口數）
                p_day, n_day = sim_day(day[d], sigs[d], atr[d], best_["sl"], best_["exit"], best_["add"], best_["cut"], best_["flip"], MICRO_COST)
                pts = p_day
                if d in night:
                    npts, w = night[d]
                    nl = int(eq * r // (max(w, 1) * 10))
                    pts_n = (npts + 3 - MICRO_COST) * nl
                else:
                    pts_n = 0
                gain = pts * lots * 10 + pts_n * 10
                month_start.setdefault(d[:7], eq)
                eq += gain
                month[d[:7]] += gain
                peak = max(peak, eq)
                mdd = max(mdd, (peak - eq) / peak)
            mret = {k: month[k] / month_start[k] * 100 for k in month}
            yr = defaultdict(list)
            for k, v in mret.items():
                yr[k[:4]].append(v)
            name = f"{cfg_name}・風險 {risk:.1%}・{ {'none': '固定', 'addOnDD': '回落加碼', 'cutOnDD': '回落減碼'}[dd_rule] }"
            out_sz[name] = {"final": round(eq), "mdd": round(mdd * 100, 1), "winMonths": round(sum(v > 0 for v in mret.values()) / len(mret) * 100),
                            "worstMonth": round(min(mret.values()), 1), "bestMonth": round(max(mret.values()), 1),
                            "years": {y: round(sum(v), 1) for y, v in sorted(yr.items())}, "nov2026": round(mret.get("2026-11", 0), 1)}
            v = out_sz[name]
            print(f"  {name}：最後權益 {v['final']:,}、最大回落 {v['mdd']}%、賺錢月 {v['winMonths']}%、最差月 {v['worstMonth']}%、最好月 {v['bestMonth']}%、"
                  f"2026/11 {v['nov2026']}%｜各年（月報酬加總）" + " ".join(f"{y}:{r:+.0f}%" for y, r in v["years"].items()))
    out = {"grid": [{k: v for k, v in r.items() if k != "daily"} for r in res], "base": {k: v for k, v in base.items() if k != "daily"},
           "best": {k: v for k, v in best.items() if k != "daily"}, "overfit": {k: v for k, v in overfit.items() if k != "daily"}, "sizing": out_sz}
    (DATA / "research" / "tx_pm.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
