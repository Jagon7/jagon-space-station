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
資料：data/research/yahoo_adj（本機還原日線）或 data/research/theme_px.json.gz（精簡快取，Actions 用 actions/cache 保存、第一次用
      fetch_yahoo_adj.py 抓近 3 年建立）打底＋ data/daily（之後的日子用官方漲跌接上，除權息不會跳）
輸出：today（今天點火）、recent（近 120 個交易日點火的族群與之後表現）、near（RS 離一年新高 3% 內、還沒點火）、
      groups（全部族群＋成員依「噴出分數」排序）
"""
from __future__ import annotations

import gzip
import json
import shutil
import statistics as st
from datetime import datetime
from pathlib import Path

from build_strategy import TPE, _load

# 噴出分數：各因子「之後 60 日漲 ≥ 50%」的倍數（scripts/research_big_move.py，只用 2012-18 的值）相乘；
# 驗證（樣本外 2019-22／2023+）：分數最高 1/10 的股票之後 60 日漲 ≥ 50% 機率 14.0%／19.6%，最低 1/10 只有 2.3%／5.9%；
# 族群內分數前 3 名 8.3%／13.1%，族群平均 6.1%／11.6%
LIFT = {"r60": ([-1e9, -10, 0, 10, 30, 60, 1e9], [0.83, 0.57, 0.65, 1.05, 2.03, 3.73]),
        "hi250": ([0, 0.7, 0.85, 0.95, 1e9], [0.94, 0.68, 1.02, 1.35]),
        "vol50": ([0, 1, 1.5, 3, 1e9], [0.9, 0.97, 1.24, 1.67]),
        "mcap": ([0, 50, 200, 1000, 1e12], [1.83, 1.17, 0.61, 0.17]),
        "yoy": ([-1e9, -10, 10, 30, 100, 1e9], [0.8, 0.74, 1.02, 1.56, 1.28])}


def _lift(k, x):
    if x is None:
        return 1.0
    b, v = LIFT[k]
    for i in range(len(v)):
        if b[i] <= x < b[i + 1]:
            return v[i]
    return 1.0


WIN = 650          # 往回算的交易日（250 日新高＋120 日「之前沒創過」＋60 日變化，留餘裕）
NEAR = 0.97


def _cache_path(data_dir: Path) -> Path:
    """精簡價格快取（不進 Git；GitHub Actions 用 actions/cache 保存）：{代號: [[日期, 還原收盤, 成交金額], ...]}，每檔最近 WIN+60 天"""
    return data_dir / "research" / "theme_px.json.gz"


def _series(data_dir: Path, codes: set[str]):
    """{代號: {日期: (還原收盤, 成交金額)}}；打底用 yahoo_adj（本機研究資料）或精簡快取（Actions），之後用 data/daily 的官方漲跌接上"""
    cache = {}
    ydir = data_dir / "research" / "yahoo_adj"
    if _cache_path(data_dir).exists():          # yahoo_adj 有的先用 yahoo_adj，沒有的才用快取
        try:
            cache = json.loads(gzip.decompress(_cache_path(data_dir).read_bytes()))
        except (OSError, ValueError):
            cache = {}
    daily = []
    for f in sorted((data_dir / "daily").glob("20*.json")):
        q = (_load(f, {}) or {}).get("q") or {}
        if q:
            daily.append((f.stem, q))
    px, names, raw = {}, {}, {}
    for c in codes:
        f = ydir / f"{c}.json"
        s = {}
        if f.exists():
            rows = [r for r in (_load(f, {}) or {}).get("d", []) if all(r[1:5]) and r[6]]
            s = {r[0]: (r[6], r[4] * r[5]) for r in rows[-WIN - 50:]}
        elif c in cache:
            s = {r[0]: (r[1], r[2]) for r in cache[c]}
        last = max(s) if s else None
        lvl = s[last][0] if last else None
        for d, q in daily:
            v = q.get(c)
            if not v or v[5] is None:
                continue
            names[c] = v[0]
            raw[c] = v[5]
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
    # 存回精簡快取（下次在沒有 yahoo_adj 的地方也能算）
    try:
        out = {c: [[d, round(v[0], 4), round(v[1])] for d, v in sorted(s.items())[-(WIN + 60):]] for c, s in px.items()}
        _cache_path(data_dir).parent.mkdir(parents=True, exist_ok=True)
        _cache_path(data_dir).write_bytes(gzip.compress(json.dumps(out, separators=(",", ":")).encode()))
    except OSError:
        pass
    return px, names, raw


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
        br60.append(hi / cnt * 100 if cnt else 0.0)
        ab50.append(ab / cnt * 100 if cnt else 0.0)
        prev = d
    return {"idx": idx, "tv": tv, "br60": br60, "ab50": ab50}


def compute(data_dir: Path, main: bool = False, series=None):
    """main=False：族群點火（上線策略）；main=True：每檔只歸一個主要業務的族群（首頁交易推薦用）。series：先算好的 _series()"""
    import theme_groups as tg
    G = tg.main_groups() if main else tg.groups(data_dir, filter_only=True)   # 排除本業不符成員（2026-12-14 使用者同意；重測 live_theme_clean 夏普 1.05→1.11、回撤 −42.7%→−34.7%）
    if not G:
        return None
    codes = {c for cs in G.values() for c in cs}
    px, names, raw = series or _series(data_dir, codes)
    px = {c: s for c, s in px.items() if c in codes}      # 大盤基準只用這份分類的股票，兩份互不影響
    shares = (_load(data_dir / "strategy" / "shares.json", {}) or {}).get("shares", {})
    yoy = {}
    revs = sorted((data_dir / "fund" / "revenue").glob("20*.json"))
    for fp in revs[-2:]:   # 最新公布的月營收（年增率）
        for c, v in (_load(fp, {}) or {}).items():
            if isinstance(v, list) and len(v) > 4 and v[3] and v[4]:
                yoy[c] = round((v[3] / v[4] - 1) * 100, 1)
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
    stock = {}
    for c, sr in px.items():
        cl = [sr[d][0] for d in days if d in sr]
        vv = [sr[d][1] for d in days if d in sr]
        if len(cl) < 260 or days[-1] not in sr:
            continue
        p = cl[-1]
        r60 = (p / cl[-61] - 1) * 100
        hi = p / max(cl[-250:])
        v50 = sum(vv[-50:]) / 50
        volr = vv[-1] / v50 if v50 else None
        mc = shares.get(c, 0) * (raw.get(c) or 0) / 1e8 or None
        ma = lambda k: sum(cl[-k:]) / k  # noqa: E731
        align = p > ma(10) > ma(20) > ma(50)
        new60 = p >= max(cl[-61:-1])
        y = yoy.get(c)
        sc = _lift("r60", r60) * _lift("hi250", hi) * _lift("vol50", volr) * _lift("mcap", mc) * _lift("yoy", y) * (1.37 if align else 0.87) * (1.62 if new60 else 0.94)
        stock[c] = {"code": c, "name": names.get(c, c), "score": round(sc, 2), "r20": round((p / cl[-21] - 1) * 100, 1), "r60": round(r60, 1),
                    "hi250": round(hi * 100, 1), "volr": round(volr, 2) if volr else None, "mcap": round(mc) if mc else None, "yoy": y,
                    "align": align, "newHigh": new60, "valYi": round(last_val.get(c, 0), 1)}
    groups = []
    today, recent, near = [], [], []
    for g, cs in G.items():
        fr = _frame(cs, px, days)
        if fr is None:
            continue
        idx, tv = fr["idx"], fr["tv"]
        rs = [a / b for a, b in zip(idx, M)]
        rmax = [max(rs[k - 250:k]) if k >= 250 else float("inf") for k in range(n)]
        newhi = [a >= b for a, b in zip(rs, rmax)]

        def feat(i):
            t20, t120 = sum(tv[i - 19:i + 1]) / 20, sum(tv[i - 119:i + 1]) / 120
            vol = t20 / t120 if t120 else None
            return {"r20": round((idx[i] / idx[i - 20] - 1) * 100, 1), "r60": round((idx[i] / idx[i - 60] - 1) * 100, 1),
                    "rs60": round((rs[i] / rs[i - 60] - 1) * 100, 1), "ab50": round(float(fr["ab50"][i])), "br60": round(float(fr["br60"][i])),
                    "vol": round(float(vol), 2) if vol else None}

        def members(i=None):
            # 成交太少（20 日均 < 3,000 萬，研究時沒納入）不給分數、排最後
            ms = [stock[c] for c in cs if c in stock]
            return sorted(ms, key=lambda x: (x["valYi"] < 0.3, -x["score"]))

        for i in range(n - 120, n):
            if i < 370 or not newhi[i] or any(newhi[i - 120:i]):
                continue
            f = feat(i)
            strong = (f["vol"] or 0) >= 1.5 or f["ab50"] >= 80
            ev = {"group": g, "date": days[i], "n": len(cs), **f, "strong": strong,
                  "since": round((idx[-1] / idx[i] - 1) * 100, 1), "exSince": round(((idx[-1] / idx[i]) - (M[-1] / M[i])) * 100, 1),
                  "maxSince": round((max(idx[i:]) / idx[i] - 1) * 100, 1)}
            recent.append(ev)
            if i == n - 1:
                today.append({**ev, "members": members()[:12]})
        i = n - 1
        if not any(newhi[i - 120:i + 1]) and rs[i] >= NEAR * rmax[i]:
            near.append({"group": g, "n": len(cs), "gap": round((rs[i] / rmax[i] - 1) * 100, 1), **feat(i), "members": members()[:6]})
        ig = [e for e in recent if e["group"] == g]
        groups.append({"group": g, "n": len(cs), "gap": round((rs[i] / rmax[i] - 1) * 100, 1), **feat(i),
                       "ignited": ig[0]["date"] if ig else None, "strongIg": bool(ig and ig[0]["strong"]), "members": members()})
    today.sort(key=lambda x: (not x["strong"], -(x["vol"] or 0)))
    recent.sort(key=lambda x: x["date"], reverse=True)
    near.sort(key=lambda x: x["gap"], reverse=True)
    return {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "asof": days[-1],
            "rule": {"rsHigh": 250, "quiet": 120, "volStrong": 1.5, "ab50Strong": 80, "near": NEAR},
            "backtest": {"base120": [0.4, 0.6, 1.4], "ignite120": [2.1, 3.1, 5.5], "vol120": [3.6, 6.4, 6.1], "ab50120": [2.7, 6.7, 9.2],
                         "dblBase": [1.5, 4.7, 4.8], "dblIgnite": [2.0, 5.9, 9.8], "dblVol": [5.9, 6.5, 15.5], "dblAb50": [1.8, 7.8, 14.8],
                         "parts": ["2013-18", "2019-22", "2023+"]},
            "today": today, "recent": recent[:80], "near": near[:30],
            "groups": sorted(groups, key=lambda x: -x["gap"]),
            "scoreNote": {"top10": [14.0, 19.6], "bottom10": [2.3, 5.9], "inGroupTop3": [8.3, 13.1], "inGroupAll": [6.1, 11.6], "parts": ["2019-22", "2023+"]}}


def missing(data_dir: Path) -> list:
    """主要業務分類有、但精簡價格快取沒有的股票（fetch.yml 用來補抓歷史）"""
    import theme_groups as tg
    try:
        have = set(json.loads(gzip.decompress(_cache_path(data_dir).read_bytes())))
    except (OSError, ValueError):
        return []
    return sorted({c for cs in tg.main_groups().values() for c in cs} - have)


def build_main(data_dir: Path, series=None):
    """主要業務族群 → data/strategy/main_groups.json（trade_picks.py 的族群五檔讀這份；不影響族群點火）"""
    doc = compute(data_dir, main=True, series=series)
    if doc:
        out = {"updatedAt": doc["updatedAt"], "asof": doc["asof"], "groups": doc["groups"]}
        (data_dir / "strategy" / "main_groups.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def build(data_dir: Path, public_dir: Path):
    cache = data_dir / "strategy" / "theme_ignite.json"
    last = sorted(p.stem for p in (data_dir / "daily").glob("20*.json"))
    last = last[-1] if last else None
    doc = _load(cache, {}) or {}
    if not doc or doc.get("asof") != last or (_load(data_dir / "strategy" / "main_groups.json", {}) or {}).get("asof") != last:
        import theme_groups as tg
        G, M = tg.groups(data_dir, filter_only=True), tg.main_groups()
        series = _series(data_dir, {c for g in (G, M) for cs in g.values() for c in cs}) if G else None
        new = compute(data_dir, series=series)
        try:
            build_main(data_dir, series)
        except Exception as e:  # noqa: BLE001  首頁名單算不出來不能影響族群點火
            print(f"主要業務族群失敗：{type(e).__name__} {e}")
        if new:
            doc = new
        elif not doc:
            print("族群點火：沒有價格資料（yahoo_adj 或 theme_px 快取），略過")
            return
        else:
            print(f"族群點火：沒有價格資料可以重算，沿用 {doc.get('asof')} 的結果")
            shutil.copy(cache, public_dir / "theme_ignite.json")
            return
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.copy(cache, public_dir / "theme_ignite.json")
    print(f"族群點火：{doc['asof']} 今天點火 {len(doc['today'])} 個（強 {sum(x['strong'] for x in doc['today'])}）、近 120 天 {len(doc['recent'])} 次、接近 {len(doc['near'])} 個")
