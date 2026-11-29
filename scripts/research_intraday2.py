#!/usr/bin/env python3
"""
盤中 1 分 K 當沖研究（第二批；data/research/intraday_1m，2025/6 起；樣本＝熱門股／策略日／族群成員，有偏差）
停損一律：漲到前一天收盤 +7.5%；出場 13:25；成本 0.23%；t＝依月份平均

① 個股早盤力竭反轉放空（台指期「頂部反轉」搬到個股）
   5 分 K（09:00 起）；前 60 分鐘內：盤中最高比開盤高 ≥ 2% 且最高漲幅 +3%～+9%（還沒漲停）；
   最後一段連續創高的 5 分 K ≥ 2 根，量逐根遞減（mono）／最後一根 ≤ 最大量 60%（ratio）／不看量（none，對照）
   之後第一根收盤跌破前一根 5 分 K 低點 → 下一分鐘開盤空；停損＝當天最高（不超過 +7.5%）
   散戶佔比代理：前一天當沖比（≥ 50%＝散戶多）、前一天週轉率排名
② 族群最弱勢，延遲進場（使用者：強勢股鎖漲停後等 30 秒，讓弱勢股被拉一下再空）
   族群＝MoneyDJ 併寬；強勢股「第一次碰到漲停且該分鐘收在漲停」的分鐘 t0
   進場：t0 收盤（≈ 30 秒）／t0+1 開盤／t0+2／t0+5；弱勢股在進場那一刻重新挑（族群裡漲最少、< +7.5%、不是已鎖漲停）
   另看：弱勢股從 t0 到進場被拉了多少（≥ +0.5%＝「被拉一下」）、族群當下平均漲幅
③ 盤中向上暫緩撮合放空 ＋ 族群氣氛過濾（research_halt 的偵測）
   族群當下平均漲幅 ≥ N%（氣氛好）就不做；另看「開出來之後跌破開出那根低點」才空（確認轉弱）
輸出 data/research/intraday2.json
"""
from __future__ import annotations

import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_intraday as ri  # noqa: E402
import theme_groups as tg  # noqa: E402

END = ri.END


def lim_bp(pc):
    return round((ri.tick_limit(pc) / pc - 1) * 1e4)


def short_from(m, entry_t, entry_px=None, stop_bp=750):
    """entry_px（bp，相對昨收）給了就用它當進場價，否則 entry_t 開盤；停損 stop_bp"""
    e = entry_px if entry_px is not None else (m.get(entry_t) or [None])[0]
    if e is None:
        ks = [k for k in m if k >= entry_t]
        if not ks:
            return None
        entry_t = min(ks)
        e = m[entry_t][0]
    if e >= stop_bp:
        return None
    to = lambda p: ((1 + e / 1e4) - (1 + p / 1e4)) / (1 + e / 1e4) * 100  # noqa: E731
    for t in sorted(m):
        if t < entry_t or t > END:
            continue
        if m[t][1] >= stop_bp and not (entry_px is not None and t == entry_t):
            return to(stop_bp) - ri.COST, True
    return to(ri.px_at(m, END)) - ri.COST, False


def five(m):
    out = []
    for k in range(0, 54):
        bs = [m[t] for t in range(k * 5, k * 5 + 5) if t in m]
        out.append([bs[0][0], max(b[1] for b in bs), min(b[2] for b in bs), bs[-1][3], sum(b[4] for b in bs), k * 5 + 4] if bs else None)
    return out


def exhaust(m, pc, vol_rule):
    f = five(m)
    if not f[0]:
        return None
    op = f[0][0]
    lim = lim_bp(pc)
    ext = ext_i = None
    run, best = [], []
    for i in range(12):
        b = f[i]
        if not b:
            continue
        if ext is None or b[1] > ext:
            run = run + [i] if (ext_i is not None and ext_i == i - 1 and run) else [i]
            ext, ext_i, best = b[1], i, list(run)
            continue
        if i == 0 or not f[i - 1] or not (b[3] < f[i - 1][2]):
            continue
        if ext - op < 200 or not (300 <= ext < min(900, lim - 10)) or len(best) < 2:
            continue
        vols = [f[k][4] for k in best]
        if vol_rule == "mono" and not all(vols[k] < vols[k - 1] for k in range(1, len(vols))):
            continue
        if vol_rule == "ratio" and not vols[-1] <= max(vols[:-1]) * 0.6:
            continue
        return b[5] + 1, min(ext + 10, 750)
    return None


def main() -> int:
    bars = ri.load_bars()
    out = {}
    # 前一天當沖比、週轉率排名（第 n 天的「前一天」）
    import research_crowd_short as cs
    prevf = {}
    rows = [r for r in cs.rows_all() if r["n"] >= "2025-05"]
    byd = defaultdict(list)
    for r in rows:
        byd[r["n"]].append(r)
    for n, xs in byd.items():
        rk = {r["code"]: k for k, r in enumerate(sorted((r for r in xs if r["turn"]), key=lambda r: -r["turn"]), 1)}
        for r in xs:
            prevf[(n, r["code"])] = {"dt": r["dt"], "turnRank": rk.get(r["code"], 9999)}

    # ---------- ① 個股力竭反轉 ----------
    print("■ ① 個股早盤力竭反轉放空（前 60 分鐘拉高 ≥ 2%、最高 +3～+9%，跌破前一根 5 分 K 低點空；停損當天高點／+7.5%）")
    out["exhaust"] = {}
    for vr in ("mono", "ratio", "none"):
        ev = []
        for d, stocks in bars.items():
            for c, s in stocks.items():
                x = exhaust(s["m"], s["pc"], vr)
                if not x:
                    continue
                r = short_from(s["m"], x[0], stop_bp=x[1])
                if r is None:
                    continue
                pf = prevf.get((d, c), {})
                ev.append({"d": d, "code": c, "r": r[0], "dt": pf.get("dt"), "tr": pf.get("turnRank", 9999), "T": x[0]})
        out["exhaust"][vr] = {"all": ri.report(f"量 {vr}", ev)}
        for name, f in (("前一天當沖比 ≥ 50%（散戶多）", lambda e: (e["dt"] or 0) >= 50), ("前一天當沖比 < 30%", lambda e: e["dt"] is not None and e["dt"] < 30),
                        ("前一天週轉率前 50", lambda e: e["tr"] <= 50), ("09:30 前觸發", lambda e: e["T"] < 30)):
            out["exhaust"][vr][name] = ri.report(f"  量 {vr}・{name}", [e for e in ev if f(e)])

    # ---------- ② 族群最弱勢延遲進場 ----------
    G = tg.groups()
    print("\n■ ② 族群強勢股碰漲停（收在漲停）後延遲進場，空當下族群最弱的")
    delays = (("t0 收盤（約 30 秒）", 0, "close"), ("t0+1 開盤", 1, "open"), ("t0+2 開盤", 2, "open"), ("t0+5 開盤", 5, "open"))
    ev2 = defaultdict(list)
    for d, stocks in sorted(bars.items()):
        used = set()
        for g, cs_ in G.items():
            mem = [c for c in cs_ if c in stocks]
            if len(mem) < 3:
                continue
            touch = []
            for c in mem:
                m, lim = stocks[c]["m"], lim_bp(stocks[c]["pc"])
                t = next((t for t in sorted(m) if m[t][3] >= lim - 1), None)
                if t is not None and t < END - 15:
                    touch.append((t, c))
            if not touch:
                continue
            t0, lc = min(touch)
            for lab, k, how in delays:
                te = t0 + k
                now = {}
                for c in mem:
                    if c == lc:
                        continue
                    p = ri.px_at(stocks[c]["m"], te, 3 if how == "close" else 0) if how == "open" and te in stocks[c]["m"] else ri.px_at(stocks[c]["m"], te if how == "close" else te - 1)
                    if p is not None:
                        now[c] = p
                locked = {c for t, c in touch if t <= te}
                cand = sorted((v, c) for c, v in now.items() if c not in locked and v < 750)
                if len(now) < 2 or not cand:
                    continue
                wv, wc = cand[0]
                if (d, wc, lab) in used:
                    continue
                used.add((d, wc, lab))
                m = stocks[wc]["m"]
                if how == "close":
                    r = short_from(m, t0 + 1, entry_px=wv)
                else:
                    r = short_from(m, te)
                if r is None:
                    continue
                w0 = ri.px_at(m, t0 - 1) if t0 > 0 else m[min(m)][0]
                gavg = st.mean(now.values())
                ev2[lab].append({"d": d, "r": r[0], "pull": (wv - (w0 or wv)) / 100, "gavg": gavg / 100, "w": wv / 100, "T": t0})
    out["themeDelay"] = {}
    for lab, *_ in delays:
        ev = ev2[lab]
        res = {"all": ri.report(lab, ev)}
        for name, f in (("弱勢股被拉 ≥ +0.5%", lambda e: e["pull"] >= 0.5), ("弱勢股沒被拉", lambda e: e["pull"] < 0.5),
                        ("族群平均漲 < 3%", lambda e: e["gavg"] < 3), ("族群平均漲 ≥ 5%", lambda e: e["gavg"] >= 5),
                        ("最弱的當下 +3～+7.5%", lambda e: e["w"] >= 3), ("10:00 前", lambda e: e["T"] < 60)):
            res[name] = ri.report(f"  {lab}・{name}", [e for e in ev if f(e)])
        out["themeDelay"][lab] = res

    # ---------- ③ 暫緩撮合＋族群氣氛 ----------
    print("\n■ ③ 盤中向上暫緩撮合（推定）放空＋族群氣氛過濾")
    mem_of = defaultdict(list)
    for g, cs_ in G.items():
        for c in cs_:
            mem_of[c].append(g)
    ev3 = []
    for d, stocks in sorted(bars.items()):
        for c, s in stocks.items():
            m, pc = s["m"], s["pc"]
            lim = lim_bp(pc)
            ts = sorted(m)
            for i, t in enumerate(ts[:-1]):
                if not (5 <= t <= 240) or not all(k in m for k in range(t - 5, t + 1)):
                    continue
                nxt = ts[i + 1]
                if not (2 <= nxt - t <= 3):
                    continue
                jump = ((1 + m[nxt][0] / 1e4) / (1 + m[t][3] / 1e4) - 1) * 100
                if jump < 1.5 or m[nxt][0] >= lim:
                    continue
                r = short_from(m, nxt)
                if r is None:
                    break
                # 確認轉弱：開出來那根之後，第一次跌破那根最低再空
                lo = m[nxt][2]
                tb = next((k for k in ts if nxt < k <= 240 and m[k][3] < lo), None)
                rc = short_from(m, tb + 1) if tb is not None else None
                peers = [p for g in mem_of.get(c, []) for p in G[g] if p != c and p in stocks]
                pv = [ri.px_at(stocks[p]["m"], nxt) for p in set(peers)]
                pv = [x for x in pv if x is not None]
                ev3.append({"d": d, "r": r[0], "rc": rc[0] if rc else None, "gavg": st.mean(pv) / 100 if pv else None, "np": len(pv),
                            "lvl": m[nxt][0] / 100, "T": nxt})
                break
    out["halt"] = {"all": ri.report("開出來就空", ev3), "confirm": ri.report("跌破開出那根低點才空", ev3, "rc")}
    for N in (1, 2, 3, 5):
        out["halt"][f"族群平均 < {N}%"] = ri.report(f"  族群當下平均漲 < {N}% 才做", [e for e in ev3 if e["gavg"] is not None and e["gavg"] < N])
        out["halt"][f"族群平均 < {N}%（確認）"] = ri.report(f"  族群當下平均漲 < {N}% 才做・跌破才空", [e for e in ev3 if e["gavg"] is not None and e["gavg"] < N], "rc")
    out["halt"]["沒有族群資料"] = ri.report("  沒有族群成員資料", [e for e in ev3 if e["gavg"] is None])
    (ri.DATA / "research" / "intraday2.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
