"""
美股族群熱度 → public/data/intel/us_heat.json（盤前快報用：開盤前知道今天台股哪些族群比較會動）

資料：data/intel/us_themes.json（fetch_us_themes.py）、config/us_themes.json（主題、對應台股族群）
每個主題（等權重）：昨晚漲跌、上漲家數比例、漲 ≥ 3% 檔數、量比（今天量 ÷ 20 日均量的中位數）、5 日漲跌、
  熱度＝昨晚漲跌 ÷ 這個主題近 60 天每日漲跌的標準差（z 值；|z| ≥ 1.5 算異常強／弱，比單看漲幅公平：記憶體漲 3% 不稀奇、金融漲 3% 很少見）
對應台股：config 的 MoneyDJ 族群（theme_groups clean 模式：名稱涵蓋全部成員、排除本業不符的股票、config/industry_override.json 人工例外）→ 成員中近 20 日均成交 ≥ 3 億的股票（成交金額 ÷ 所屬族群數 大的優先）
實證（research_us_heat.py，近 2 年）：z ≥ 1.5 → 台股對應族群隔天平均開高 +1.78%、開盤後 −0.28%；z ≤ −1.5 → 開低 −2.06%、開盤後 +0.28%
  （記憶體、PCB、晶圓代工、光通訊最敏感，開高約 +2.5～+3%）→ 預告「哪些族群開盤會動」，追開盤不划算
"""
from __future__ import annotations

import json
import statistics as st
from datetime import datetime
from pathlib import Path

from build_strategy import TPE, _load

ROOT = Path(__file__).resolve().parent.parent


def theme_series(us: dict, tickers: list[str]):
    """{日期: (等權重報酬%, 上漲比例, 漲≥3%檔數, 量比中位數, 有資料檔數)}"""
    per = {}
    for t in tickers:
        rows = us.get(t) or []
        for k in range(1, len(rows)):
            d, c0, c1, v = rows[k][0], rows[k - 1][4], rows[k][4], rows[k][5]
            vs = [r[5] for r in rows[max(0, k - 20):k] if r[5]]
            vr = v / (sum(vs) / len(vs)) if vs and v else None
            per.setdefault(d, []).append(((c1 / c0 - 1) * 100 if c0 else 0.0, vr, t))
    out = {}
    for d, xs in per.items():
        rs = [x[0] for x in xs]
        vrs = [x[1] for x in xs if x[1]]
        out[d] = (st.mean(rs), sum(r > 0 for r in rs) / len(rs), sum(r >= 3 for r in rs), st.median(vrs) if vrs else None, len(xs),
                  sorted(((x[2], round(x[0], 2)) for x in xs), key=lambda z: -z[1]))
    return out


def build(data_dir: Path, public_dir: Path):
    cfg = _load(ROOT / "config" / "us_themes.json", {}) or {}
    us = _load(data_dir / "intel" / "us_themes.json", {}) or {}
    if not us or not cfg.get("themes"):
        return
    try:
        import theme_groups as tg
        G = tg.groups(data_dir, clean=True)   # 顯示用：族群名稱要和成員一致、排除本業不在族群的股票（2026-12-14 醫材混進景碩）
    except Exception:  # noqa: BLE001
        G = {}
    daily = sorted((data_dir / "daily").glob("20*.json"))[-20:]
    val, names = {}, {}
    for f in daily:
        q = (_load(f, {}) or {}).get("q") or {}
        for c, v in q.items():
            if v and len(v) > 8 and v[8]:
                val.setdefault(c, []).append(v[8])
                names[c] = v[0]
    avgv = {c: sum(v) / len(daily) / 1e8 for c, v in val.items()}
    ngrp: dict[str, int] = {}
    for cs in G.values():
        for c in cs:
            ngrp[c] = ngrp.get(c, 0) + 1
    us_date = max((rows[-1][0] for rows in us.values() if rows), default=None)
    themes = []
    for th in cfg["themes"]:
        s = theme_series(us, th["tickers"])
        if us_date not in s:
            continue
        ds = sorted(d for d in s if d <= us_date)
        hist = [s[d][0] for d in ds[-61:-1]]
        sd = st.pstdev(hist) if len(hist) >= 20 else None
        r, br, strong, vr, n, movers = s[us_date]
        r5 = sum(s[d][0] for d in ds[-5:])
        z = r / sd if sd else None
        tw = []
        for g in th.get("tw", []):
            # 成交金額 ÷ 所屬族群數：鴻海、台達電這類橫跨很多族群的不會每個族群都排第一
            mem = sorted((c for c in G.get(g, []) if avgv.get(c, 0) >= 3), key=lambda c: -avgv[c] / ngrp.get(c, 1))[:6]
            if mem:
                tw.append({"group": g, "stocks": [{"code": c, "name": names.get(c, c), "valYi": round(avgv[c], 1)} for c in mem]})
        label = "強" if (z is not None and z >= 1.5) or r >= 3 else "弱" if (z is not None and z <= -1.5) or r <= -3 else ""
        themes.append({"id": th["id"], "name": th["name"], "ret": round(r, 2), "breadth": round(br * 100), "strong": strong, "n": n,
                       "vol": round(vr, 2) if vr else None, "ret5": round(r5, 2), "z": round(z, 2) if z is not None else None,
                       "label": label, "movers": movers[:3] + (movers[-2:] if len(movers) > 4 else []), "tw": tw})
    themes.sort(key=lambda x: -(x["z"] if x["z"] is not None else x["ret"] / 2))
    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "usDate": us_date, "themes": themes}
    (public_dir / "intel").mkdir(parents=True, exist_ok=True)
    (public_dir / "intel" / "us_heat.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"美股族群熱度：{us_date}，{len(themes)} 個主題，強 {sum(t['label'] == '強' for t in themes)}、弱 {sum(t['label'] == '弱' for t in themes)}")
