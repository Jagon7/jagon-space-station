#!/usr/bin/env python3
"""
題材起漲點研究：族群（一檔一個主要業務，theme_groups.main_groups；2026-12-25 前是 MoneyDJ 併寬）什麼時候「開始」強？能不能事先抓到下一個翻倍題材？
個案：2025～26 年的記憶體、銅箔基板（CCL）、被動元件、PCB（都從 2025/4/9 關稅低點起漲，但真正「點火」時間不同）
族群指數：成員等權（還原日線，單日 > 11% 視為壞資料不算）；相對強弱 RS＝族群指數 ÷ 全市場等權指數（加權被台積電主導，不適合當等權族群的基準）
點火（起漲點）候選定義：RS 創 250 日新高，且之前 120 天都沒有創過（第一次轉強）
點火當下的因子：
  價：族群 60 日漲幅、RS 60 日變化、族群離 250 日高點
  廣度：成員收盤創 60 日新高的比例、站上 MA50 的比例
  量：族群成交金額 20 日 ÷ 120 日
  營收（基本面／題材）：成員最新月營收年增率的中位數、年增率比 3 個月前加速多少（M 月營收 M+1 月 11 日後才算）
  外部：銅價（HG=F）60 日漲跌、美光（MU）60 日漲跌（data/intel/us.json，只有約 1 年，個案用）
系統驗證（2013 起所有族群）：點火事件之後 60／120 日族群相對加權的超額報酬、之後翻倍（族群漲 ≥ 100%）的比例，
  和「所有族群日」比；依廣度／量／營收加速分組，找能提高命中率的條件
輸出 data/research/theme_start.json；用法：python scripts/research_theme_start.py
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_big_move as bm  # noqa: E402
import theme_groups as tg  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
CASES = {"記憶體": ["記憶體"], "銅箔基板（CCL）": ["電路板材料"],
         "被動元件": ["被動元件"], "PCB": ["印刷電路板", "IC載板", "軟板"]}


def load_px(codes):
    px = {}
    for c in codes:
        f = DATA / "research" / "yahoo_adj" / f"{c}.json"
        if f.exists():
            rows = [r for r in json.loads(f.read_text(encoding="utf-8"))["d"] if all(r[1:5]) and r[6]]
            if len(rows) > 300:
                px[c] = {r[0]: (r[6], r[4] * r[5]) for r in rows}
    return px


def rev_yoy(rev, code):
    """[(生效日, 年增率%)]"""
    out = []
    for m in sorted(rev):
        v = rev[m].get(code)
        y, mo = int(m[:4]), int(m[5:])
        p = rev.get(f"{y - 1}-{mo:02d}", {}).get(code)
        if v and p and v[0] and p[0] and p[0] > 0:
            ny, nm = (y, mo + 1) if mo < 12 else (y + 1, 1)
            out.append((f"{ny}-{nm:02d}-11", (v[0] / p[0] - 1) * 100))
    return out


def group_frame(mem, px, days, ryoy):
    """族群每天：指數、成交、創 60 日新高比例、站上 MA50 比例、營收年增中位數"""
    ser = {c: px[c] for c in mem if c in px}
    if len(ser) < 3:
        return None
    lvl, idx, tv, br60, ab50, ry = 1.0, [], [], [], [], []
    closes = {c: [] for c in ser}
    rptr = {c: 0 for c in ser}
    cur = {c: None for c in ser}
    prev = None
    for d in days:
        rs = []
        t = 0.0
        hi = ab = cnt = 0
        for c, s in ser.items():
            if d not in s:
                continue
            p, v = s[d]
            if prev and prev in s:
                r = p / s[prev][0] - 1
                if abs(r) < 0.11:
                    rs.append(r)
            t += v
            cl = closes[c]
            cl.append(p)
            if len(cl) > 60:
                cnt += 1
                hi += p >= max(cl[-61:-1])
                ab += p >= sum(cl[-50:]) / 50
            if len(cl) > 300:
                del cl[:-80]
            rr = ryoy.get(c, [])
            while rptr[c] < len(rr) and rr[rptr[c]][0] <= d:
                cur[c] = rr[rptr[c]][1]
                rptr[c] += 1
        lvl *= 1 + (st.mean(rs) if rs else 0)
        idx.append(lvl)
        tv.append(t)
        br60.append(hi / cnt if cnt else np.nan)
        ab50.append(ab / cnt if cnt else np.nan)
        ys = [cur[c] for c in ser if cur[c] is not None and abs(cur[c]) < 500]
        ry.append(st.median(ys) if len(ys) >= 3 else np.nan)
        prev = d
    return {"idx": np.array(idx), "tv": np.array(tv), "br60": np.array(br60), "ab50": np.array(ab50), "ry": np.array(ry), "n": len(ser)}


def main():
    _, _, rev, _, _ = bm.load()
    tw = {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    days = [d for d in sorted(tw) if d >= "2011-06"]
    T = np.array([tw[d] for d in days])
    G = tg.main_groups()   # 2026-12-25 起跟上線一致
    allc = sorted({c for cs in G.values() for c in cs})
    px = load_px(allc)
    ryoy = {c: rev_yoy(rev, c) for c in px}
    us = (json.loads((DATA / "intel" / "us.json").read_text(encoding="utf-8")) or {}).get("series", {})
    ext = {k: {r[0]: r[1] for r in us.get(k, [])} for k in ("HG=F", "MU", "^SOX")}
    out = {"cases": {}, "events": [], "split": {}}
    frames = {}
    for g, cs in list(G.items()) + [(k, sorted({c for x in v for c in G.get(x, [])})) for k, v in CASES.items()]:
        fr = group_frame(cs, px, days, ryoy)
        if fr:
            frames[g] = fr
    # 對照基準改成全市場等權指數（2023 起加權被台積電帶著走，等權族群對加權會系統性落後）
    mk = group_frame(sorted(px), px, days, {})
    T = mk["idx"]
    print(f"{len(frames)} 個族群（含個案合併族群），{days[0]}～{days[-1]}；RS／超額報酬都相對「全市場等權」")

    def feats(fr, i):
        idx, tv = fr["idx"], fr["tv"]
        rs = idx / T
        return {"r60": (idx[i] / idx[i - 60] - 1) * 100, "rs60": (rs[i] / rs[i - 60] - 1) * 100, "hi250": idx[i] / idx[i - 250:i + 1].max(),
                "br60": fr["br60"][i] * 100, "ab50": fr["ab50"][i] * 100,
                "vol": tv[i - 19:i + 1].mean() / tv[i - 119:i + 1].mean() if tv[i - 119:i + 1].mean() else np.nan,
                "ry": fr["ry"][i], "racc": fr["ry"][i] - fr["ry"][i - 63] if i >= 63 else np.nan}

    # ---------- 個案 ----------
    print("\n■ 個案：RS（族群÷加權）第一次創 250 日新高（點火）")
    for name in CASES:
        fr = frames[name]
        rs = fr["idx"] / T
        ign = []
        last = -999
        for i in range(260, len(days)):
            if days[i] < "2025-01":
                continue
            if rs[i] >= rs[i - 250:i].max() and i - last > 120 and all(rs[k] < rs[k - 250:k].max() for k in range(max(260, i - 120), i)):
                ign.append(i)
                last = i
        i0 = next(i for i, d in enumerate(days) if d >= "2025-04-09")
        rows = []
        for i in ign[:2]:
            later = fr["idx"][i:].max() / fr["idx"][i] - 1
            f = feats(fr, i)
            e = {k: (round((ext[k].get(days[i]) or 0) / (ext[k].get(days[i - 60]) or 1) * 100 - 100, 1) if ext[k].get(days[i]) and ext[k].get(days[i - 60]) else None) for k in ext}
            rows.append({"date": days[i], "fromLow": round((fr["idx"][i] / fr["idx"][i0] - 1) * 100), "after": round(later * 100), **{k: round(float(v), 1) for k, v in f.items() if v == v}, "ext": e})
            print(f"  {name}：點火 {days[i]}（離 4/9 低點已漲 {rows[-1]['fromLow']}%，之後再漲 {rows[-1]['after']}%）"
                  f"｜族群60日 {f['r60']:+.0f}%、RS60 {f['rs60']:+.0f}%、創60日高 {f['br60']:.0f}%、站上MA50 {f['ab50']:.0f}%、量比 {f['vol']:.2f}、"
                  f"營收年增中位 {f['ry']:.0f}%（3 個月加速 {f['racc']:+.0f}）｜銅 {e['HG=F']}、MU {e['MU']}、SOX {e['^SOX']}")
        # 月營收年增中位數走勢
        mon = []
        for i, d in enumerate(days):
            if "2024-10" <= d and d[8:10] == "15" or (d[8:10] in ("14", "16", "17") and not any(x.startswith(d[:7]) for x, _ in mon)):
                if not any(x.startswith(d[:7]) for x, _ in mon) and d >= "2024-10":
                    mon.append((d[:7], fr["ry"][i]))
        print("     營收年增中位數（每月 15 日看到的）：" + " ".join(f"{m[2:]}:{v:+.0f}" for m, v in mon if v == v))
        out["cases"][name] = {"ignitions": rows, "revYoy": [(m, round(float(v), 1)) for m, v in mon if v == v]}

    # ---------- 系統驗證 ----------
    print("\n■ 系統驗證（2013 起所有族群）：RS 第一次創 250 日新高之後")
    ev, base = [], []
    for g, fr in frames.items():
        if g in CASES:
            continue
        idx = fr["idx"]
        rs = idx / T
        last = -999
        for i in range(380, len(days) - 120):
            if days[i] < "2013":
                continue
            ex60 = (idx[i + 60] / idx[i] - T[i + 60] / T[i]) * 100
            ex120 = (idx[i + 120] / idx[i] - T[i + 120] / T[i]) * 100
            dbl = idx[i + 1:i + 241].max() / idx[i] >= 2 if i + 241 <= len(days) else None
            if i % 10 == 0:
                base.append({"d": days[i], "ex60": ex60, "ex120": ex120, "dbl": dbl, **feats(fr, i)})
            if rs[i] >= rs[i - 250:i].max() and i - last > 120:
                prior = rs[i - 120:i] >= np.array([rs[k - 250:k].max() for k in range(i - 120, i)])
                last = i
                if prior.any():
                    continue
                ev.append({"d": days[i], "g": g, "ex60": ex60, "ex120": ex120, "dbl": dbl, **feats(fr, i)})

    # 營收先轉強：成員營收年增中位數從 < 10% 升到 ≥ 20%（3 個月內），價格還沒點火
    rv = []
    for g, fr in frames.items():
        if g in CASES:
            continue
        idx, ry = fr["idx"], fr["ry"]
        last = -999
        for i in range(380, len(days) - 120):
            if days[i] < "2013" or not (ry[i] == ry[i]) or ry[i] < 20 or i - last < 120:
                continue
            if np.nanmin(ry[i - 63:i]) < 10:
                last = i
                ex60 = (idx[i + 60] / idx[i] - T[i + 60] / T[i]) * 100
                ex120 = (idx[i + 120] / idx[i] - T[i + 120] / T[i]) * 100
                dbl = idx[i + 1:i + 241].max() / idx[i] >= 2 if i + 241 <= len(days) else None
                rv.append({"d": days[i], "g": g, "ex60": ex60, "ex120": ex120, "dbl": dbl, **feats(fr, i)})

    def summ(xs):
        if not xs:
            return None
        d = [x["dbl"] for x in xs if x["dbl"] is not None]
        return {"n": len(xs), "ex60": round(st.mean(x["ex60"] for x in xs), 2), "ex120": round(st.mean(x["ex120"] for x in xs), 2),
                "win120": round(sum(x["ex120"] > 0 for x in xs) / len(xs) * 100), "dbl": round(sum(d) / len(d) * 100, 1) if d else None}

    def by_part(xs):
        return {lab: summ([x for x in xs if a <= x["d"] < b]) for lab, a, b in (("2013-18", "2013", "2019"), ("2019-22", "2019", "2023"), ("2023+", "2023", "2100"))}

    fmt = lambda r: "｜".join(f"{k} 超額60日 {v['ex60']:+.1f}%／120日 {v['ex120']:+.1f}%（{v['n']}，勝 {v['win120']}%，一年內翻倍 {v['dbl']}%）" if v else f"{k} —" for k, v in r.items())  # noqa: E731
    out["base"] = by_part(base)
    out["ignite"] = by_part(ev)
    print("  對照（所有族群日）：" + fmt(out["base"]))
    print("  點火事件　　　　　：" + fmt(out["ignite"]))
    for name, f in (("創 60 日高比例 ≥ 40%", lambda e: e["br60"] >= 40), ("創 60 日高比例 < 20%", lambda e: e["br60"] < 20),
                    ("站上 MA50 ≥ 80%", lambda e: e["ab50"] >= 80), ("量比 ≥ 1.5", lambda e: e["vol"] >= 1.5), ("量比 < 1", lambda e: e["vol"] < 1),
                    ("營收年增中位 ≥ 20%", lambda e: e["ry"] == e["ry"] and e["ry"] >= 20), ("營收年增中位 < 0", lambda e: e["ry"] == e["ry"] and e["ry"] < 0),
                    ("營收加速 ≥ +10", lambda e: e["racc"] == e["racc"] and e["racc"] >= 10), ("營收減速", lambda e: e["racc"] == e["racc"] and e["racc"] < 0),
                    ("族群 60 日漲 ≥ 30%", lambda e: e["r60"] >= 30), ("族群 60 日漲 < 10%", lambda e: e["r60"] < 10),
                    ("★ 廣度 ≥ 40%＋量比 ≥ 1.5＋營收加速 ≥ 0", lambda e: e["br60"] >= 40 and e["vol"] >= 1.5 and e["racc"] == e["racc"] and e["racc"] >= 0)):
        r = by_part([e for e in ev if f(e)])
        out["split"][name] = r
        print(f"    {name}：" + fmt(r))
    out["revFirst"] = by_part(rv)
    print("  營收先轉強（年增中位 <10% → ≥20%）：" + fmt(out["revFirst"]))
    for name, f in (("　且 RS 已在 250 日高 5% 內", lambda e: e["hi250"] >= 0.95), ("　且族群 60 日漲 < 10%（價格還沒動）", lambda e: e["r60"] < 10)):
        r = by_part([e for e in rv if f(e)])
        out["split"]["營收先轉強" + name] = r
        print(f"    {name}：" + fmt(r))
    out["events"] = [{k: (round(float(v), 2) if isinstance(v, (float, np.floating)) else v) for k, v in e.items()} for e in ev if e["d"] >= "2024"]
    (DATA / "research" / "theme_start.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":"), default=str), encoding="utf-8")


if __name__ == "__main__":
    main()
