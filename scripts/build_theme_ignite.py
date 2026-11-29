"""
族群點火掃描（題材起漲點）→ public/data/theme_ignite.json（暫存 data/strategy/theme_ignite.json，收盤資料更新才重算）

研究：scripts/research_theme_start.py（2013 起 241 個 MoneyDJ 族群；2025～26 記憶體／CCL／被動元件／PCB 個案）
族群：MoneyDJ 產業分類併寬（scripts/theme_groups.py），成員等權指數；RS＝族群指數 ÷ 全市場等權指數
點火：RS 創 250 日新高，而且之前 120 個交易日都沒創過（第一次轉強）
  強訊號：量比（族群成交 20 日 ÷ 120 日）≥ 1.5，或成員站上 MA50 ≥ 80%
  回測（之後 120 日相對全市場等權的超額報酬；2013-18／2019-22／2023+）：
    點火 +2.1／+3.1／+5.5%（對照所有族群日 +0.4／+0.6／+1.4%）；一年內翻倍 2.0／5.9／9.8%（對照 1.5／4.7／4.8%）
    ＋量比 ≥ 1.5：+3.6／+6.4／+6.1%，翻倍 5.9／6.5／15.5%；＋站上 MA50 ≥ 80%：+2.7／+6.7／+9.2%，翻倍 1.8／7.8／14.8%
  個案：CCL 2025/5/28、PCB 7/29、記憶體 9/5、被動元件 9/18 點火（都已離 4/9 低點約 +50%），之後再漲 +112%～+752%
資料：data/research/yahoo_adj（還原日線打底）＋ data/daily（之後的日子用官方漲跌接上，除權息不會跳）
輸出：today（今天點火）、recent（近 120 個交易日點火的族群與之後表現）、near（RS 離一年新高 3% 內、還沒點火）
"""
from __future__ import annotations

import json
import shutil
import statistics as st
from datetime import datetime
from pathlib import Path

import numpy as np

from build_strategy import TPE, _load

WIN = 650          # 往回算的交易日（250 日新高＋120 日「之前沒創過」＋60 日變化，留餘裕）
NEAR = 0.97


def _series(data_dir: Path, codes: set[str]):
    """{代號: {日期: (還原收盤, 成交金額)}}；yahoo_adj 打底，之後用 data/daily 的官方漲跌接上"""
    daily = []
    for f in sorted((data_dir / "daily").glob("20*.json")):
        q = (_load(f, {}) or {}).get("q") or {}
        if q:
            daily.append((f.stem, q))
    px, names = {}, {}
    for c in codes:
        f = data_dir / "research" / "yahoo_adj" / f"{c}.json"
        s = {}
        if f.exists():
            rows = [r for r in (_load(f, {}) or {}).get("d", []) if all(r[1:5]) and r[6]]
            s = {r[0]: (r[6], r[4] * r[5]) for r in rows[-WIN - 50:]}
        last = max(s) if s else None
        lvl = s[last][0] if last else None
        for d, q in daily:
            v = q.get(c)
            if not v or v[5] is None:
                continue
            names[c] = v[0]
            if last and d <= last:
                continue
            close, chg = v[5], v[6] or 0
            prev = close - chg
            if lvl is None:
                lvl = close
            elif prev > 0:
                lvl = lvl * close / prev
            s[d] = (lvl, v[8] or 0)
        if len(s) > 300:
            px[c] = s
    return px, names


def _frame(mem, px, days):
    ser = {c: px[c] for c in mem if c in px}
    if len(ser) < 3:
        return None
    lvl, idx, tv, br60, ab50 = 1.0, [], [], [], []
    closes = {c: [] for c in ser}
    prev = None
    for d in days:
        rs, t, hi, ab, cnt = [], 0.0, 0, 0, 0
        for c, s in ser.items():
            if d not in s:
                continue
            p, v = s[d]
            if prev and prev in s and s[prev][0]:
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
        lvl *= 1 + (st.mean(rs) if rs else 0)
        idx.append(lvl)
        tv.append(t)
        br60.append(hi / cnt * 100 if cnt else np.nan)
        ab50.append(ab / cnt * 100 if cnt else np.nan)
        prev = d
    return {"idx": np.array(idx), "tv": np.array(tv), "br60": np.array(br60), "ab50": np.array(ab50)}


def compute(data_dir: Path):
    import theme_groups as tg
    G = tg.groups(data_dir)
    if not G:
        return None
    codes = {c for cs in G.values() for c in cs}
    px, names = _series(data_dir, codes)
    days = sorted({d for s in px.values() for d in s})[-WIN:]
    if len(days) < 400:
        return None
    mk = _frame(sorted(px), px, days)
    M = mk["idx"]
    n = len(days)
    last_val = {}
    for c, s in px.items():
        vs = [s[d][1] for d in days[-20:] if d in s]
        last_val[c] = sum(vs) / 20 / 1e8 if vs else 0
    today, recent, near = [], [], []
    for g, cs in G.items():
        fr = _frame(cs, px, days)
        if fr is None:
            continue
        idx, tv = fr["idx"], fr["tv"]
        rs = idx / M
        rmax = np.array([rs[k - 250:k].max() if k >= 250 else np.inf for k in range(n)])
        newhi = rs >= rmax

        def feat(i):
            vol = tv[i - 19:i + 1].mean() / tv[i - 119:i + 1].mean() if tv[i - 119:i + 1].mean() else None
            return {"r20": round((idx[i] / idx[i - 20] - 1) * 100, 1), "r60": round((idx[i] / idx[i - 60] - 1) * 100, 1),
                    "rs60": round((rs[i] / rs[i - 60] - 1) * 100, 1), "ab50": round(float(fr["ab50"][i])), "br60": round(float(fr["br60"][i])),
                    "vol": round(float(vol), 2) if vol else None}

        def members(i):
            out = []
            for c in cs:
                s = px.get(c)
                if not s or days[i] not in s:
                    continue
                k = days.index(days[i])
                p = s[days[i]][0]
                p20 = s.get(days[k - 20])
                hist = [s[d][0] for d in days[max(0, k - 60):k] if d in s]
                out.append({"code": c, "name": names.get(c, c), "r20": round((p / p20[0] - 1) * 100, 1) if p20 else None,
                            "newHigh": bool(hist and p >= max(hist)), "valYi": round(last_val.get(c, 0), 1)})
            return sorted(out, key=lambda x: -(x["r20"] if x["r20"] is not None else -99))

        for i in range(n - 120, n):
            if i < 370 or not newhi[i] or newhi[i - 120:i].any():
                continue
            f = feat(i)
            strong = (f["vol"] or 0) >= 1.5 or f["ab50"] >= 80
            ev = {"group": g, "date": days[i], "n": len(cs), **f, "strong": strong,
                  "since": round((idx[-1] / idx[i] - 1) * 100, 1), "exSince": round(((idx[-1] / idx[i]) - (M[-1] / M[i])) * 100, 1),
                  "maxSince": round((idx[i:].max() / idx[i] - 1) * 100, 1)}
            recent.append(ev)
            if i == n - 1:
                today.append({**ev, "members": members(i)[:12]})
        i = n - 1
        if not newhi[i - 120:i + 1].any() and rs[i] >= NEAR * rmax[i]:
            near.append({"group": g, "n": len(cs), "gap": round((rs[i] / rmax[i] - 1) * 100, 1), **feat(i), "members": members(i)[:6]})
    today.sort(key=lambda x: (not x["strong"], -(x["vol"] or 0)))
    recent.sort(key=lambda x: x["date"], reverse=True)
    near.sort(key=lambda x: x["gap"], reverse=True)
    return {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": days[-1],
            "rule": {"rsHigh": 250, "quiet": 120, "volStrong": 1.5, "ab50Strong": 80, "near": NEAR},
            "backtest": {"base120": [0.4, 0.6, 1.4], "ignite120": [2.1, 3.1, 5.5], "vol120": [3.6, 6.4, 6.1], "ab50120": [2.7, 6.7, 9.2],
                         "dblBase": [1.5, 4.7, 4.8], "dblIgnite": [2.0, 5.9, 9.8], "dblVol": [5.9, 6.5, 15.5], "dblAb50": [1.8, 7.8, 14.8],
                         "parts": ["2013-18", "2019-22", "2023+"]},
            "today": today, "recent": recent[:80], "near": near[:30]}


def build(data_dir: Path, public_dir: Path):
    cache = data_dir / "strategy" / "theme_ignite.json"
    last = sorted(p.stem for p in (data_dir / "daily").glob("20*.json"))
    last = last[-1] if last else None
    doc = _load(cache, {}) or {}
    if not doc or doc.get("asof") != last:
        doc = compute(data_dir)
        if not doc:
            return
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.copy(cache, public_dir / "theme_ignite.json")
    print(f"族群點火：{doc['asof']} 今天點火 {len(doc['today'])} 個（強 {sum(x['strong'] for x in doc['today'])}）、近 120 天 {len(doc['recent'])} 次、接近 {len(doc['near'])} 個")
