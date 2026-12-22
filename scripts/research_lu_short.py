#!/usr/bin/env python3
"""
漲停隔日黑K × 券差／借券研究（研究用，只讀公開資料，不下單）

模式：
  probe  看證交所 TWT92U（平盤下可融借券名單＋暫停融券／借券）、TWT93U（信用額度總量管制餘額表）、櫃買 sbl 的欄位
  fetch  抓 2022-01-03 起每天的融券＋借券賣出（上市 TWT93U、上櫃 sbl）與暫停融券／借券（上市 TWT92U）
         → data/research/lu_short/sbl_<年>.json.gz {日期: {代號: [融券當日賣出, 融券餘額, 借券當日賣出, 借券餘額, 次日可借券賣出限額]}}（張）
           data/research/lu_short/susp_<年>.json {日期: {"m": [暫停融券賣出代號], "b": [暫停借券賣出代號]}}
         已有的日子跳過；--minutes 時間到就存檔停下（下次接著抓）
  study  漲停隔日黑K × 券差／借券：
         ① 全部鎖漲停（成交 ≥ 1 億、2022 起）：漲停日「新增空單佔量」越大 → 隔天開越高、黑K 越大根？（使用者假設）
         ② 黑K候選（主鎖 ≥ 60%、非外資、隔天開高 2～5%）：各券／借券因子分組的放空損益
         ③ 5 分 K（dt_stop_bars，前一天成交前 50 名）：停損 +7.5% 買不到、收盤鎖漲停（真券差）的比例
         ④ 10 個優化點（全部實測）
         → data/research/lu_short.json、docs/research/lu_short.md、docs/research/img/lu_short.png、data/research/reports/lu_short_trades.csv
用法：python scripts/research_lu_short.py probe｜fetch [--minutes 280] [--start 2022-01-03]｜study
"""
from __future__ import annotations

import gzip
import json
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import requests

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"


def get(url, params):
    for i in range(3):
        try:
            r = S.get(url, params=params, timeout=60)
            print(f"  GET {url} {params} → {r.status_code} {len(r.content)}B", flush=True)
            if r.status_code == 200:
                return r.text
        except requests.RequestException as e:
            print(f"  失敗 {e!r}", flush=True)
        time.sleep(4 * (i + 1))
    return None


def show(txt):
    if not txt:
        print("  （沒有內容）")
        return
    try:
        d = json.loads(txt)
    except ValueError:
        print("  非 JSON：", txt[:500].replace("\n", " "))
        return
    if isinstance(d, list):
        print(f"  list {len(d)} 筆；第一筆：", d[0] if d else None)
        return
    print("  keys:", list(d)[:12], "stat:", d.get("stat"), "date:", d.get("date"))
    for t in (d.get("tables") or [d]):
        if not isinstance(t, dict):
            continue
        print("  title:", t.get("title"), "fields:", t.get("fields"))
        rows = t.get("data") or []
        print(f"  rows {len(rows)}")
        for r in rows[:4]:
            print("   ", r)


def probe2():
    """證交所 BFIF8U（應付現股當日沖銷券差借券費率，2014-05-05 起）＋櫃買 OpenAPI 找券差"""
    for d in ("20261218", "20241011", "20140506"):
        for path in ("rwd/zh/dayTrading/BFIF8U", "exchangeReport/BFIF8U", "rwd/zh/afterTrading/BFIF8U"):
            print(f"== {path} {d}", flush=True)
            show(get(f"https://www.twse.com.tw/{path}", {"date": d, "response": "json"}))
            time.sleep(3)
    txt = get("https://www.tpex.org.tw/openapi/swagger.json", {})
    try:
        sw = json.loads(txt or "{}")
        for path, v in (sw.get("paths") or {}).items():
            for m, op in v.items():
                summ = f"{op.get('summary', '')} {op.get('description', '')}"
                if any(k in summ for k in ("券差", "借券", "當日沖銷", "當沖")):
                    print("  TPEX", path, summ[:120], flush=True)
    except ValueError:
        print("  swagger 解析失敗", (txt or "")[:200])
    for path in ("www/zh-tw/intraday/sbl", "www/zh-tw/intraday/sblFee", "www/zh-tw/margin/sblFee", "www/zh-tw/intraday/shortage"):
        print(f"== tpex {path}", flush=True)
        show(get(f"https://www.tpex.org.tw/{path}", {"date": "2026/12/18", "response": "json"}))
        time.sleep(2)


def _pct(x) -> float:
    try:
        return float(str(x).replace("%", "").replace(",", "").strip())
    except ValueError:
        return float("nan")


def fetch8u(start: str = "2015-06"):
    """證交所 BFIF8U 每月 → data/research/lu_short/bfif8u.json.gz
    {券差日期: {代號: [借券股數合計, 加權平均費率%, 最高費率%, 筆數]}}；同一檔同一天有多個費率（多筆標借）"""
    import gzip
    out_p = LS / "bfif8u.json.gz"
    out = json.loads(gzip.decompress(out_p.read_bytes())) if out_p.exists() else {}
    y, m = int(start[:4]), int(start[5:7])
    now = time.strftime("%Y-%m")
    while f"{y}-{m:02d}" <= now:
        key = f"{y}-{m:02d}"
        have = [d for d in out if d.startswith(key)]
        if have and key < now[:7] and key < "2026-12":
            print(f"  {key} 已有 {len(have)} 天，跳過", flush=True)
        else:
            d = jget("https://www.twse.com.tw/rwd/zh/dayTrading/BFIF8U", {"date": f"{y}{m:02d}01", "response": "json"})
            rows = (d or {}).get("data") or []
            if d and m == 12 and y == 2026:
                print("  hints:", d.get("hints"), "notes:", d.get("notes"), flush=True)
            agg = {}
            for r in rows:
                try:
                    ry, rm, rd = str(r[0]).strip().split("/")
                    day = f"{int(ry) + 1911}-{int(rm):02d}-{int(rd):02d}"
                except ValueError:
                    continue
                code = str(r[1]).strip()
                sh, fee = num(r[3]), _pct(r[4])
                a = agg.setdefault(day, {}).setdefault(code, [0, 0.0, 0.0, 0])
                a[0] += sh
                a[1] += sh * (fee if fee == fee else 0)
                a[2] = max(a[2], fee if fee == fee else 0)
                a[3] += 1
            for day, dd in agg.items():
                out[day] = {c: [v[0], round(v[1] / v[0], 3) if v[0] else 0, v[2], v[3]] for c, v in dd.items()}
            print(f"  {key}: {len(rows)} 列、{len(agg)} 天、最後 {max(agg) if agg else '-'}", flush=True)
            time.sleep(3)
        m += 1
        if m > 12:
            y, m = y + 1, 1
    LS.mkdir(parents=True, exist_ok=True)
    out_p.write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False, sort_keys=True).encode()))
    print(f"寫入 {out_p}：{len(out)} 天，{min(out) if out else '-'}～{max(out) if out else '-'}", flush=True)
    print("== 公布時間：", time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "最新券差日期", max(out) if out else "-")
    # 櫃買：OpenAPI 只有最新一天；歷史頁網址用猜的
    show(get("https://www.tpex.org.tw/openapi/v1/tpex_intraday_fee", {}))
    for path in ("www/zh-tw/intraday/fee", "www/zh-tw/intraday/lending", "www/zh-tw/intraday/sbl-fee",
                 "www/zh-tw/intraday/borrow", "web/stock/trading/intraday_fee/intraday_fee_result.php"):
        print(f"== tpex {path}", flush=True)
        show(get(f"https://www.tpex.org.tw/{path}", {"date": "2026/12/18", "response": "json", "l": "zh-tw", "d": "115/12/18"}))
        time.sleep(2)


def probe():
    for d in ("20261218", "20240611", "20220104"):
        for path in ("rwd/zh/marginTrading/TWT92U", "exchangeReport/TWT92U", "rwd/zh/marginTrading/TWT93U"):
            print(f"== {path} {d}", flush=True)
            show(get(f"https://www.twse.com.tw/{path}", {"date": d, "response": "json"}))
            time.sleep(3)
    for d in ("2026/12/18", "2022/01/04"):
        print(f"== tpex sbl {d}", flush=True)
        show(get("https://www.tpex.org.tw/www/zh-tw/margin/sbl", {"date": d, "response": "json"}))
        time.sleep(3)


ROOT = Path(__file__).resolve().parent.parent
LS = ROOT / "data" / "research" / "lu_short"
CODE = re.compile(r"\d{4}")


def jget(url, params):
    for i in range(4):
        try:
            r = S.get(url, params=params, timeout=60)
            if r.status_code == 200 and r.text.strip()[:1] == "{":
                return r.json()
        except (requests.RequestException, ValueError):
            pass
        time.sleep(5 * (i + 1))
    return None


def num(x) -> int:
    try:
        return int(str(x).replace(",", "").strip() or 0)
    except ValueError:
        return 0


def parse93(fields, rows):
    """信用額度總量管制餘額表：前半融券（前日餘額、賣出、買進、現券、今日餘額、限額），後半借券賣出（前日餘額、當日賣出、當日還券、當日調整、當日餘額、次一營業日可限額）"""
    out = {}
    if not fields or not rows:
        return out
    prev = [i for i, x in enumerate(fields) if str(x).startswith("前日餘額")]
    if len(prev) < 2:
        return out
    a, b = prev
    for r in rows:
        c = str(r[0]).strip()
        if not CODE.fullmatch(c):
            continue
        v = [num(r[a + 1]) // 1000, num(r[a + 4]) // 1000, num(r[b + 1]) // 1000, num(r[b + 4]) // 1000, num(r[b + 5]) // 1000]
        if any(v):
            out[c] = v
    return out


def fetch(minutes: float, start: str):
    LS.mkdir(parents=True, exist_ok=True)
    t_end = time.time() + minutes * 60
    store, susp, dirty = {}, {}, set()

    def load(y):
        if y not in store:
            f = LS / f"sbl_{y}.json.gz"
            store[y] = json.loads(gzip.decompress(f.read_bytes())) if f.exists() else {}
            g = LS / f"susp_{y}.json"
            susp[y] = json.loads(g.read_text(encoding="utf-8")) if g.exists() else {}
        return store[y], susp[y]

    def save():
        for y in dirty:
            (LS / f"sbl_{y}.json.gz").write_bytes(gzip.compress(json.dumps(store[y], separators=(",", ":")).encode()))
            (LS / f"susp_{y}.json").write_text(json.dumps(susp[y], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        dirty.clear()

    d = date.fromisoformat(start)
    last = date.today() - timedelta(days=1)
    n = 0
    while d <= last and time.time() < t_end:
        if d.weekday() < 5:
            ds, y = d.isoformat(), str(d.year)
            sb, su = load(y)
            if ds not in sb:
                tw = jget("https://www.twse.com.tw/rwd/zh/marginTrading/TWT93U", {"date": d.strftime("%Y%m%d"), "response": "json"})
                time.sleep(2.5)
                if tw and tw.get("stat") == "OK" and str(tw.get("date")) == d.strftime("%Y%m%d"):
                    day = parse93(tw.get("fields"), tw.get("data"))
                    ot = jget("https://www.tpex.org.tw/www/zh-tw/margin/sbl", {"date": d.strftime("%Y/%m/%d"), "response": "json"})
                    time.sleep(2.5)
                    for t in (ot or {}).get("tables") or []:
                        day.update(parse93(t.get("fields"), t.get("data")))
                    s92 = jget("https://www.twse.com.tw/rwd/zh/marginTrading/TWT92U", {"date": d.strftime("%Y%m%d"), "response": "json"})
                    time.sleep(2.5)
                    m_, b_ = [], []
                    for r in (s92 or {}).get("data") or []:
                        c = str(r[0]).strip()
                        if CODE.fullmatch(c):
                            if str(r[2]).strip():
                                m_.append(c)
                            if str(r[3]).strip():
                                b_.append(c)
                    sb[ds] = day
                    su[ds] = {"m": m_, "b": b_, "ok": bool(s92)}
                    dirty.add(y)
                    n += 1
                    if n % 20 == 0:
                        save()
                        print(f"{ds} 已抓 {n} 天（{len(day)} 檔、暫停融券 {len(m_)}、暫停借券 {len(b_)}）", flush=True)
        d += timedelta(days=1)
    save()
    print(f"完成：本次抓 {n} 天，停在 {d}", flush=True)


COST = 0.23          # 當沖成本（bt/costs.py stock_daytrade ≈ 0.23%）
IS_END = "2024-12-31"
STOP = 7.5


def _sbl():
    sb, su = {}, {}
    for f in sorted(LS.glob("sbl_*.json.gz")):
        sb.update(json.loads(gzip.decompress(f.read_bytes())))
    for f in sorted(LS.glob("susp_*.json")):
        su.update(json.loads(f.read_text(encoding="utf-8")))
    return sb, su


def build_rows():
    sys.path.insert(0, str(ROOT / "scripts"))
    import numpy as np
    import limitup_lock as LL
    import research_newstrat_lib as N
    G, F = N.G, N.feats()
    br = {}
    for f in sorted((ROOT / "data" / "research" / "limitup_brokers").glob("20*.json")):
        br.update(json.loads(f.read_text(encoding="utf-8")))
    sb, su = _sbl()
    shares = (json.loads((ROOT / "data" / "strategy" / "shares.json").read_text(encoding="utf-8")) or {}).get("shares", {})
    ci = {c: j for j, c in enumerate(G["codes"])}
    di = G["di"]
    O, H, C, V, VAL, REF, BAD = G["O"], G["H"], G["C"], G["V"], G["VAL"], G["REF"], G["BAD"]
    rows = []
    for k, rec in br.items():
        d, code = k.split("|")
        t, j = di.get(d), ci.get(code)
        if t is None or j is None or t + 1 >= len(G["days"]) or BAD[t + 1, j] or not (O[t + 1, j] > 0):
            continue
        f = LL.features(rec)
        if not f:
            continue
        vol = V[t, j] / 1000
        if not vol > 0:
            continue
        o1, h1, c1, ref1, lu1 = O[t + 1, j], H[t + 1, j], C[t + 1, j], REF[t + 1, j], F["lu"][t + 1, j]
        gap = (o1 / ref1 - 1) * 100
        stop_px = ref1 * (1 + STOP / 100)
        hit = h1 >= stop_px
        exitp = max(o1, stop_px) if hit else c1
        pnl = (o1 - exitp) / o1 * 100 - COST
        vol20 = np.nanmean(V[max(0, t - 19):t + 1, j]) / 1000
        x = sb.get(d, {}).get(code)
        n1 = G["days"][t + 1]
        sus = su.get(n1, {})
        v_ = [None] * 9
        v_[7], v_[8] = vol, VAL[t, j]
        sc = LL.score(rec, v_, shares, code)
        r20 = (G["A"][t, j] / G["A"][t - 20, j] - 1) * 100 if t >= 20 else None
        row = {"d": d, "n1": n1, "c": code, "top1": f["top1"], "foreign": f["foreign"], "main": f["main"], "sc": sc["score"],
               "gap": round(gap, 2), "black": bool(c1 < o1), "o2c": round((c1 / o1 - 1) * 100, 2), "hi": round((h1 / o1 - 1) * 100, 2),
               "c2c": round((c1 / C[t, j] - 1) * 100, 2), "hit": bool(hit), "lockc": bool(c1 >= lu1 - 1e-9), "pnl": round(pnl, 3),
               "vol": round(vol), "r20": round(r20, 1) if r20 is not None and np.isfinite(r20) else None,
               "has": x is not None, "suspM": code in sus.get("m", []), "suspB": code in sus.get("b", []), "suspOk": bool(sus.get("ok"))}
        if x is not None or d in sb:
            ms, mb, bs, bb, cap = x or [0, 0, 0, 0, 0]
            row.update(ms=round(ms / vol * 100, 2), ml=round(mb / vol * 100, 2), bs=round(bs / vol * 100, 2),
                       bl=round(bb / vol20 * 100, 2) if vol20 > 0 else None, cap=round(cap / vol * 100, 2),
                       short=round((ms + bs) / vol * 100, 2))
        rows.append(row)
    rows.sort(key=lambda r: (r["d"], r["c"]))
    return rows


def _st(rs, key="pnl"):
    import numpy as np
    if not rs:
        return {"n": 0}
    v = np.array([r[key] for r in rs], dtype=float)
    out = {"n": len(rs), "avg": round(float(v.mean()), 3), "win": round(float((v > 0).mean() * 100), 1),
           "gap": round(float(np.mean([r["gap"] for r in rs])), 2), "black": round(float(np.mean([r["black"] for r in rs]) * 100), 1),
           "o2c": round(float(np.mean([r["o2c"] for r in rs])), 2), "hit": round(float(np.mean([r["hit"] for r in rs]) * 100), 1),
           "lockc": round(float(np.mean([r["lockc"] for r in rs]) * 100), 1)}
    bl = [r["o2c"] for r in rs if r["black"]]
    out["blackBody"] = round(float(np.mean(bl)), 2) if bl else None
    return out


def _split(rs):
    return {"all": _st(rs), "IS": _st([r for r in rs if r["d"] <= IS_END]), "OOS": _st([r for r in rs if r["d"] > IS_END])}


def _daily(rs, days):
    """每天候選等權、資金 1 → 每日報酬（沒有交易＝0）；夏普年化 √245"""
    import numpy as np
    by = {}
    for r in rs:
        by.setdefault(r["n1"], []).append(r["pnl"])
    v = np.array([np.mean(by[d]) / 100 if d in by else 0.0 for d in days])
    eq = np.cumprod(1 + v)
    peak = np.maximum.accumulate(eq)
    sh = float(v.mean() / v.std() * np.sqrt(245)) if v.std() > 0 else None
    yrs = len(days) / 245
    return {"sharpe": round(sh, 2) if sh else None, "ann": round((eq[-1] ** (1 / yrs) - 1) * 100, 1), "mdd": round(float((eq / peak - 1).min() * 100), 1),
            "days": int(sum(1 for d in days if d in by))}, v, eq


def _quint(rs, key, cuts=None):
    import numpy as np
    xs = [r for r in rs if r.get(key) is not None]
    if not xs:
        return [], None
    if cuts is None:
        ins = sorted(r[key] for r in xs if r["d"] <= IS_END)
        if len(ins) < 25:
            return [], None
        cuts = sorted(set(float(np.percentile(ins, q)) for q in (20, 40, 60, 80)))
    out = []
    edges = [-1e18] + cuts + [1e18]
    for lo, hi in zip(edges, edges[1:]):
        g = [r for r in xs if lo < r[key] <= hi] if lo > -1e18 else [r for r in xs if r[key] <= hi]
        lab = f"≤ {hi:g}" if lo == -1e18 else (f"> {lo:g}" if hi == 1e18 else f"{lo:g}～{hi:g}")
        out.append({"lab": lab, **_split(g)})
    return out, cuts


def _spear(rs, a, b):
    import numpy as np
    xs = [(r[a], r[b]) for r in rs if r.get(a) is not None and r.get(b) is not None]
    if len(xs) < 30:
        return None
    x, y = (np.argsort(np.argsort(np.array(v, dtype=float))) for v in zip(*xs))
    return round(float(np.corrcoef(x, y)[0, 1]), 3)


def bars_check():
    """③ 5 分 K：前一天漲停、隔天開高 2～5% → 停損 +7.5% 那根 5 分 K 就鎖在漲停（買不到）、收盤鎖漲停（真券差）"""
    import math
    bars = json.loads(gzip.decompress((ROOT / "data" / "research" / "dt_stop_bars.json.gz").read_bytes()))
    ev = json.loads((ROOT / "data" / "research" / "dt_stop_events.json").read_text(encoding="utf-8"))

    def tick(p):
        return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5

    def lu(prev):
        raw = prev * 1.1
        tk = tick(raw)
        return math.floor(raw / tk + 1e-9) * tk
    out = []
    for d, c, mk, rk, gap, pchg, r5, pc in ev:
        if pchg < 9.3 or not 2 <= gap <= 5:
            continue
        b = bars.get(f"{d}|{c}")
        if not b:
            continue
        L = round((lu(pc) / pc - 1) * 1e4)
        res = {"d": d, "c": c, "lockEnd": bool(b.get("lockEnd"))}
        for stp in (650, 750, 850):
            hit = unf = False
            slip = 0
            for bo, bh, bl, bc, v in [x for x in b["b"] if x]:
                if bh >= stp:
                    hit, unf = True, bo >= L - 1 and bl >= L - 1
                    slip = 0 if unf else max(bo, stp) - stp
                    break
            res[str(stp)] = [hit, unf, slip]
        out.append(res)
    return out


def study():
    import numpy as np
    sys.path.insert(0, str(ROOT / "scripts"))
    import research_newstrat_lib as N
    rows = build_rows()
    G = N.G
    days = [d for d in G["days"] if "2022-01-04" <= d]
    have = [r for r in rows if "short" in r]
    print(f"鎖漲停（有分點）{len(rows)} 筆；有融券／借券資料 {len(have)} 筆", flush=True)
    cand = [r for r in have if r["top1"] >= 0.6 and not r["foreign"] and 2 <= r["gap"] <= 5]
    out = {"n_all": len(have), "n_cand": len(cand), "base": _split(cand)}
    # ① 使用者假設：新增空單佔量（融券賣出＋借券賣出 ÷ 當天量）越大 → 隔天開越高、黑K 越大根
    hyp = {}
    for key in ("short", "ms", "bs", "ml", "bl", "cap"):
        q, cuts = _quint(have, key)
        hyp[key] = {"q": q, "cuts": cuts, "rho_gap": _spear(have, key, "gap"), "rho_o2c": _spear(have, key, "o2c"),
                    "rho_c2c": _spear(have, key, "c2c")}
    out["hyp"] = hyp
    out["susp_all"] = {"停券": _split([r for r in have if r["suspM"]]), "可融券": _split([r for r in have if r["suspOk"] and not r["suspM"]])}
    # ② 候選分組
    cq = {}
    for key in ("short", "ms", "bs", "ml", "bl", "cap"):
        q, cuts = _quint(cand, key, hyp[key]["cuts"])
        cq[key] = q
    out["cand_q"] = cq
    # ③ 5 分 K
    bc = bars_check()
    br = {}
    for stp in ("650", "750", "850"):
        n = len(bc)
        hit = sum(x[stp][0] for x in bc)
        unf = sum(x[stp][1] for x in bc)
        true = sum(1 for x in bc if x[stp][1] and x["lockEnd"])
        sl = [x[stp][2] for x in bc if x[stp][0] and not x[stp][1]]
        br[stp] = {"n": n, "hit": hit, "unf": unf, "true": true, "slip": round(float(np.mean(sl)) / 100, 3) if sl else None}
    ck = {(r["n1"], r["c"]) for r in cand}
    bcc = [x for x in bc if (x["d"], x["c"]) in ck]
    br["cand"] = {"n": len(bcc), "unf": sum(x["750"][1] for x in bcc), "true": sum(1 for x in bcc if x["750"][1] and x["lockEnd"]),
                  "hit": sum(x["750"][0] for x in bcc), "lockEnd": sum(x["lockEnd"] for x in bcc)}
    out["bars"] = br
    # ④ 10 個優化點（每項只改一個條件；短期資料 → 看每筆平均、勝率、樣本內外、每日等權夏普）
    def opt(label, rs):
        dd, _, _ = _daily(rs, days)
        out.setdefault("opt", {})[label] = {**_split(rs), "daily": dd}
    base_dd, vb, eqb = _daily(cand, days)
    out["base_daily"] = base_dd
    opt("0 現行（主鎖 ≥ 60%、非外資、開高 2～5%）", cand)
    c80 = hyp["short"]["cuts"][-1] if hyp["short"]["cuts"] else 0
    opt(f"1a 只做新增空單佔量前 20%（> {c80:g}%）", [r for r in cand if r["short"] > c80])
    opt(f"1b 排除新增空單佔量前 20%", [r for r in cand if r["short"] <= c80])
    for th in (1, 3):
        opt(f"2 排除漲停日融券賣出佔量 ≥ {th}%", [r for r in cand if r["ms"] < th])
    for th in (1, 3):
        opt(f"3 排除漲停日借券賣出佔量 ≥ {th}%", [r for r in cand if r["bs"] < th])
    for th in (5, 10, 20):
        opt(f"4 融券餘額 ≥ 量 {th}% 排除（現行 10% 降 C）", [r for r in cand if r["ml"] < th])
    opt("5 隔天暫停融券賣出 排除", [r for r in cand if not r["suspM"]])
    opt("5b 只做隔天暫停融券賣出", [r for r in cand if r["suspM"]])
    for th in (50, 100):
        opt(f"6 次日可借券賣出限額 < 量 {th}% 排除（券源少）", [r for r in cand if r["cap"] >= th])
    for th in (5, 20):
        opt(f"7 借券餘額 ≥ 20 日均量 {th}% 排除", [r for r in cand if (r["bl"] or 0) < th])
    for stp in (6.5, 8.5):
        alt = []
        for r in cand:
            rr = dict(r)
            o1 = 1.0
            ref1 = 1 / (1 + r["gap"] / 100)
            sp = ref1 * (1 + stp / 100)
            h1 = 1 + r["hi"] / 100
            c1 = 1 + r["o2c"] / 100
            ex = max(o1, sp) if h1 >= sp else c1
            rr["pnl"] = round((o1 - ex) / o1 * 100 - COST, 3)
            rr["hit"] = h1 >= sp
            alt.append(rr)
        opt(f"8 停損改昨收 +{stp:g}%（現行 +7.5%）", alt)
    opt("9 只做開高 2～4%", [r for r in cand if r["gap"] <= 4])
    opt("9b 只做開高 2～3%", [r for r in cand if r["gap"] <= 3])
    opt("10 集中分 ≥ 3（現行 A／B 級）", [r for r in cand if r["sc"] >= 3])
    opt("10b 集中分 ≥ 3＋排除融券餘額 ≥ 量 10%", [r for r in cand if r["sc"] >= 3 and r["ml"] < 10])
    (ROOT / "data" / "research" / "lu_short.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
    # 明細
    rep = ROOT / "data" / "research" / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    import csv
    with (rep / "lu_short_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["漲停日", "放空日", "代號", "主鎖", "主鎖佔買超", "集中分", "開高%", "收黑K", "開→收%", "碰停損", "收盤鎖漲停", "損益%（扣成本）",
                    "融券賣出佔量%", "借券賣出佔量%", "新增空單佔量%", "融券餘額佔量%", "隔天暫停融券"])
        for r in cand:
            w.writerow([r["d"], r["n1"], r["c"], r["main"], r["top1"], r["sc"], r["gap"], int(r["black"]), r["o2c"], int(r["hit"]), int(r["lockc"]),
                        r["pnl"], r["ms"], r["bs"], r["short"], r["ml"], int(r["suspM"])])
    # 圖：權益曲線（現行 vs 最好的券因子版 vs 加權）、回撤、逐年
    try:
        import datetime as dt
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from bt import report as R
        R.plt_setup()
        X = [dt.date.fromisoformat(d) for d in days]
        tw = G["TW"][[G["di"][d] for d in days]]
        fig, ax = plt.subplots(3, 1, figsize=(10, 9), gridspec_kw={"height_ratios": [3, 1.3, 1.5]})
        ax[0].plot(X, eqb, color="#1f6feb", lw=1.6, label="漲停隔日黑K（現行候選，每天等權）")
        ax[0].plot(X, tw / tw[0], color="#8b949e", lw=1.2, label="加權指數（不含息）")
        ax[0].set_yscale("log"); ax[0].legend(loc="upper left"); ax[0].set_title("漲停隔日黑K × 券差：權益曲線（起點＝1）")
        pk = np.maximum.accumulate(eqb)
        ax[1].fill_between(X, (eqb / pk - 1) * 100, 0, color="#d1242f", alpha=.4); ax[1].set_title(f"回撤（最大 {base_dd['mdd']}%）")
        yr = {}
        for d, x in zip(days, vb):
            yr.setdefault(d[:4], []).append(x)
        ys = sorted(yr)
        vals = [(np.prod([1 + x for x in yr[y]]) - 1) * 100 for y in ys]
        ax[2].bar(ys, vals, color=["#1a7f37" if v >= 0 else "#d1242f" for v in vals]); ax[2].set_title("逐年報酬")
        for i, v in enumerate(vals):
            ax[2].text(i, v, f"{v:+.0f}%", ha="center", va="bottom" if v >= 0 else "top", fontsize=8)
        fig.tight_layout()
        (ROOT / "docs" / "research" / "img").mkdir(parents=True, exist_ok=True)
        fig.savefig(ROOT / "docs" / "research" / "img" / "lu_short.png", dpi=110)
        out["yearly"] = dict(zip(ys, [round(v, 1) for v in vals]))
    except Exception as e:  # noqa: BLE001
        print("畫圖失敗", repr(e), flush=True)
    (ROOT / "data" / "research" / "lu_short.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
    md(out)
    print(json.dumps({k: out[k] for k in ("n_all", "n_cand", "base", "base_daily", "bars")}, ensure_ascii=False), flush=True)


# ================================================================== 真實券差（證交所 BFIF8U，2026-12-22）
IS8 = "2021-12-31"   # 全上市漲停樣本：2015-06～2021 樣本內、2022 起樣本外（事前定好）


def _b8u():
    return json.loads(gzip.decompress((LS / "bfif8u.json.gz").read_bytes()))


def _mkt():
    """yahoo_adj 的 mkt：0 上市、1 上櫃（BFIF8U 只有上市）"""
    out = {}
    for f in (ROOT / "data" / "research" / "yahoo_adj").glob("*.json"):
        try:
            j = json.loads(f.read_text(encoding="utf-8"))
            out[j["code"]] = j.get("mkt")
        except (ValueError, KeyError):
            pass
    return out


def _sp8(rs, cut=IS8):
    return {"all": _st(rs), "IS": _st([r for r in rs if r["d"] <= cut]), "OOS": _st([r for r in rs if r["d"] > cut])}


def rows8u(b8, mk):
    """上市、T 日收盤漲停（股池：20 日均成交 ≥ 5000 萬、收盤 ≥ 10）→ T+1 開盤放空、停損昨收 +7.5%、收盤出"""
    import numpy as np
    sys.path.insert(0, str(ROOT / "scripts"))
    import research_newstrat_lib as N
    G, F = N.G, N.feats()
    U = N.liquid(False)
    O, H, C, V, REF, BAD = G["O"], G["H"], G["C"], G["V"], G["REF"], G["BAD"]
    days, codes = G["days"], G["codes"]
    rows = []
    t0 = next(i for i, d in enumerate(days) if d >= "2015-06-01")
    for t in range(t0, len(days) - 1):
        d = days[t]
        if d > max(b8):
            break
        q8 = b8.get(d, {})
        prev8 = b8.get(days[t - 1], {})
        js = np.flatnonzero((C[t] >= F["lu"][t] - 1e-9) & U[t])
        for j in js:
            c = codes[j]
            if mk.get(c) != 0 or BAD[t + 1, j] or not (O[t + 1, j] > 0) or not V[t, j] > 0:
                continue
            o1, h1, c1, ref1, lu1 = O[t + 1, j], H[t + 1, j], C[t + 1, j], REF[t + 1, j], F["lu"][t + 1, j]
            gap = (o1 / ref1 - 1) * 100
            sp = ref1 * (1 + STOP / 100)
            hit = h1 >= sp
            ex = max(o1, sp) if hit else c1
            vol20 = np.nanmean(V[max(0, t - 19):t + 1, j])
            x = q8.get(c)
            rows.append({"d": d, "n1": days[t + 1], "c": c, "gap": round(gap, 2), "black": bool(c1 < o1), "o2c": round((c1 / o1 - 1) * 100, 2),
                         "hi": round((h1 / o1 - 1) * 100, 2), "c2c": round((c1 / C[t, j] - 1) * 100, 2), "hit": bool(hit),
                         "lockc": bool(c1 >= lu1 - 1e-9), "pnl": round((o1 - ex) / o1 * 100 - COST, 3),
                         "has": x is not None, "q": round(x[0] / V[t, j] * 100, 3) if x else 0.0, "fee": x[1] if x else 0.0,
                         "feemax": x[2] if x else 0.0, "prev": c in prev8, "flat": bool(O[t, j] >= F["lu"][t, j] - 1e-9),
                         "vr": round(float(V[t, j] / vol20), 2) if vol20 > 0 else None})
    return rows


def study8u():
    import numpy as np
    sys.path.insert(0, str(ROOT / "scripts"))
    import research_newstrat_lib as N
    G = N.G
    b8, mk = _b8u(), _mkt()
    print(f"BFIF8U {len(b8)} 天（{min(b8)}～{max(b8)}）；上市 {sum(1 for v in mk.values() if v == 0)} 檔", flush=True)
    # TPEx：OpenAPI 只有最新一天；試幾個歷史頁網址
    show(get("https://www.tpex.org.tw/openapi/v1/tpex_intraday_fee", {}))
    for path in ("www/zh-tw/intraday/lendingFee", "www/zh-tw/intraday/feeRate", "www/zh-tw/intraday/dayTradingFee"):
        print("== tpex", path, flush=True)
        show(get(f"https://www.tpex.org.tw/{path}", {"date": "2026/12/18", "response": "json"}))
    out = {"b8": {"days": len(b8), "from": min(b8), "to": max(b8)}}
    # ① 全上市漲停（2015-06 起）：有券差 vs 沒有、券差佔量分組
    R = rows8u(b8, mk)
    hs = [r for r in R if r["has"]]
    print(f"上市收盤漲停 {len(R)} 筆，有券差 {len(hs)} 筆", flush=True)
    out["broad"] = {"n": len(R), "n_has": len(hs), "has": _sp8(hs), "none": _sp8([r for r in R if not r["has"]])}
    for key in ("q", "fee"):
        ins = sorted(r[key] for r in hs if r["d"] <= IS8)
        cuts = sorted(set(float(np.percentile(ins, x)) for x in (20, 40, 60, 80))) if len(ins) >= 50 else []
        edges = [-1e18] + cuts + [1e18]
        q = []
        for lo, hi in zip(edges, edges[1:]):
            g = [r for r in hs if lo < r[key] <= hi]
            q.append({"lab": (f"≤ {hi:.3g}" if lo == -1e18 else f"> {lo:.3g}" if hi == 1e18 else f"{lo:.3g}～{hi:.3g}"), **_sp8(g)})
        out["broad"][f"q_{key}"] = q
        out["broad"][f"rho_{key}"] = {k: _spear(hs, key, k) for k in ("gap", "o2c", "c2c", "pnl")}
    # 控制：成交量比（T 日量 ÷ 20 日均量）三分、一字鎖 vs 非一字
    ctrl = {}
    vrs = sorted(r["vr"] for r in R if r["vr"] is not None and r["d"] <= IS8)
    c1, c2 = (float(np.percentile(vrs, 33)), float(np.percentile(vrs, 67))) if vrs else (0, 0)
    for lab, f in ((f"量比 ≤ {c1:.2f}", lambda r: r["vr"] is not None and r["vr"] <= c1),
                   (f"量比 {c1:.2f}～{c2:.2f}", lambda r: r["vr"] is not None and c1 < r["vr"] <= c2),
                   (f"量比 > {c2:.2f}", lambda r: r["vr"] is not None and r["vr"] > c2),
                   ("一字鎖（開盤就漲停）", lambda r: r["flat"]), ("非一字", lambda r: not r["flat"])):
        g = [r for r in R if f(r)]
        ctrl[lab] = {"has": _st([r for r in g if r["has"]]), "none": _st([r for r in g if not r["has"]])}
    out["broad"]["ctrl"] = ctrl
    # 開高 2～5%（現行進場條件）的全上市漲停
    g25 = [r for r in R if 2 <= r["gap"] <= 5]
    out["broad"]["g25"] = {"has": _sp8([r for r in g25 if r["has"]]), "none": _sp8([r for r in g25 if not r["has"]])}
    # ② 現行候選（主鎖 ≥ 60%、非外資、開高 2～5%；2022 起；只看上市才有券差）
    rows = build_rows()
    have = [r for r in rows if "short" in r]
    cand = [r for r in have if r["top1"] >= 0.6 and not r["foreign"] and 2 <= r["gap"] <= 5]
    for r in cand:
        x = b8.get(r["d"], {}).get(r["c"])
        r["twse"] = mk.get(r["c"]) == 0
        r["has8"] = x is not None
        r["q"] = x[0] / (r["vol"] * 1000) * 100 if x and r["vol"] else 0.0
        r["fee"] = x[1] if x else 0.0
        r["feemax"] = x[2] if x else 0.0
        di = G["di"].get(r["d"])
        r["prev8"] = bool(di) and r["c"] in b8.get(G["days"][di - 1], {})
    tw = [r for r in cand if r["twse"]]
    days = [d for d in G["days"] if "2022-01-04" <= d <= max(b8)]
    out["cand"] = {"n": len(cand), "n_twse": len(tw), "n_has": sum(r["has8"] for r in tw)}

    def opt(label, rs):
        dd, _, _ = _daily(rs, days)
        out.setdefault("opt", {})[label] = {**_split(rs), "daily": dd}
    opt("0a 現行候選（上市＋上櫃）", cand)
    opt("0b 現行候選・只看上市（有券差資料）", tw)
    opt("1 上市：排除有券差", [r for r in tw if not r["has8"]])
    opt("2 上市：只做有券差", [r for r in tw if r["has8"]])
    for th in (0.3, 1.0):
        opt(f"3 上市：排除券差 ≥ 當天量 {th:g}%", [r for r in tw if r["q"] < th])
    for th in (3, 5):
        opt(f"4 上市：排除券差加權費率 ≥ {th}%", [r for r in tw if r["fee"] < th])
    opt("5 上市：排除最高費率 ≥ 7%（上限）", [r for r in tw if r["feemax"] < 7])
    opt("6 上市：排除前一天也有券差（連續）", [r for r in tw if not r["prev8"]])
    opt("7 上市：有券差＋融券賣出佔量 ≥ 1% 排除（雙重軋空）", [r for r in tw if not (r["has8"] and r["ms"] >= 1)])
    for stp in (6.5, 8.5):
        alt = []
        for r in tw:
            rr = dict(r)
            if r["has8"]:
                ref1 = 1 / (1 + r["gap"] / 100)
                spx = ref1 * (1 + stp / 100)
                h1, c1 = 1 + r["hi"] / 100, 1 + r["o2c"] / 100
                ex = max(1.0, spx) if h1 >= spx else c1
                rr["pnl"] = round((1 - ex) * 100 - COST, 3)
                rr["hit"] = h1 >= spx
            alt.append(rr)
        opt(f"8 上市：有券差的改停損昨收 +{stp:g}%", alt)
    opt("9 上市：有券差的只做開高 2～3%", [r for r in tw if not r["has8"] or r["gap"] <= 3])
    # 10 不看分點：全上市漲停、開高 2～5%，只做券差佔量前 20%（券差當獨立訊號）
    ins = sorted(r["q"] for r in hs if r["d"] <= IS8)
    q80 = float(np.percentile(ins, 80)) if ins else 0
    sel = [r for r in g25 if r["has"] and r["q"] > q80 and r["d"] >= "2022-01-01"]
    opt(f"10 不看分點：上市漲停開高 2～5%、券差佔量 > {q80:.2g}%（2022 起）", sel)
    opt("10b 不看分點：上市漲停開高 2～5%、全部（2022 起）", [r for r in g25 if r["d"] >= "2022-01-01"])
    # 存檔、明細、圖
    rep = ROOT / "data" / "research" / "reports"
    rep.mkdir(parents=True, exist_ok=True)
    import csv
    with (rep / "lu_short_8u_trades.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["漲停日", "放空日", "代號", "上市", "主鎖佔買超", "開高%", "收黑K", "開→收%", "碰停損", "收盤鎖漲停", "損益%（扣成本）",
                    "有券差", "券差佔量%", "券差費率%", "最高費率%", "前一天也有券差", "融券賣出佔量%"])
        for r in cand:
            w.writerow([r["d"], r["n1"], r["c"], int(r["twse"]), r["top1"], r["gap"], int(r["black"]), r["o2c"], int(r["hit"]), int(r["lockc"]),
                        r["pnl"], int(r["has8"]), round(r["q"], 3), r["fee"], r["feemax"], int(r["prev8"]), r["ms"]])
    try:
        import datetime as dt
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from bt import report as RP
        RP.plt_setup()
        X = [dt.date.fromisoformat(d) for d in days]
        twi = G["TW"][[G["di"][d] for d in days]]
        _, v0, e0 = _daily(tw, days)
        _, v1, e1 = _daily([r for r in tw if not r["has8"]], days)
        _, v2, e2 = _daily(cand, days)
        fig, ax = plt.subplots(3, 1, figsize=(10, 9), gridspec_kw={"height_ratios": [3, 1.3, 1.5]})
        ax[0].plot(X, e2, color="#1f6feb", lw=1.6, label="現行候選（上市＋上櫃，每天等權）")
        ax[0].plot(X, e0, color="#8250df", lw=1.2, label="現行候選・只看上市")
        ax[0].plot(X, e1, color="#bf8700", lw=1.2, label="只看上市・排除有券差")
        ax[0].plot(X, twi / twi[0], color="#8b949e", lw=1.2, label="加權指數（不含息）")
        ax[0].set_yscale("log"); ax[0].legend(loc="upper left", fontsize=8); ax[0].set_title("漲停隔日黑K × 真實券差（證交所 BFIF8U）：權益曲線")
        pk = np.maximum.accumulate(e2)
        ax[1].fill_between(X, (e2 / pk - 1) * 100, 0, color="#d1242f", alpha=.4); ax[1].set_title("回撤（現行候選）")
        yr = {}
        for d, x in zip(days, v2):
            yr.setdefault(d[:4], []).append(x)
        ys = sorted(yr)
        vals = [(np.prod([1 + x for x in yr[y]]) - 1) * 100 for y in ys]
        ax[2].bar(ys, vals, color=["#1a7f37" if v >= 0 else "#d1242f" for v in vals]); ax[2].set_title("逐年報酬（現行候選）")
        for i, v in enumerate(vals):
            ax[2].text(i, v, f"{v:+.0f}%", ha="center", va="bottom" if v >= 0 else "top", fontsize=8)
        fig.tight_layout()
        fig.savefig(ROOT / "docs" / "research" / "img" / "lu_short_8u.png", dpi=110)
        out["yearly"] = dict(zip(ys, [round(v, 1) for v in vals]))
    except Exception as e:  # noqa: BLE001
        print("畫圖失敗", repr(e), flush=True)
    (ROOT / "data" / "research" / "lu_short_8u.json").write_text(json.dumps(out, ensure_ascii=False, default=float), encoding="utf-8")
    md8u(out)
    print(json.dumps({k: out[k] for k in ("b8", "cand")}, ensure_ascii=False), flush=True)
    print(json.dumps(out["broad"]["has"], ensure_ascii=False), json.dumps(out["broad"]["none"], ensure_ascii=False), flush=True)


def md8u(o):
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    st = lambda s: f"{s.get('n', 0)} | {f2(s.get('gap'))}% | {f2(s.get('black'), 0)}% | {f2(s.get('blackBody'))}% | {f2(s.get('o2c'))}% | {f2(s.get('c2c') if 'c2c' in s else None)} | {f2(s.get('hit'), 0)}% | {f2(s.get('avg'))}% | {f2(s.get('win'), 0)}%"  # noqa: E731
    hdr = "| 組 | 段 | 筆數 | 隔天開高 | 收黑K 比例 | 黑K 實體（開→收） | 開→收 | — | 碰停損 | 開盤空損益（扣成本） | 勝率 |\n|---|---|---|---|---|---|---|---|---|---|---|"
    b = o["broad"]
    L = ["# 漲停隔日黑K × 真實券差（證交所 BFIF8U）（lu_short_8u）", "",
         "> `scripts/research_lu_short.py study8u`・資料 data/research/lu_short/bfif8u.json.gz・產生日 " + date.today().isoformat(), "",
         "## 1. 結論", "", "（待補）", "",
         "## 2. 資料：證交所「應付現股當日沖銷券差借券費率」（BFIF8U）", "",
         f"- 欄位：券差日期、證券代號、名稱、投資人借券股數、投資人借券費率；同一檔同一天可能有好幾個費率（分批借），本研究加總股數、費率用股數加權",
         f"- 期間：{o['b8']['from']}～{o['b8']['to']}（{o['b8']['days']} 天；網站只給 2015-05-29 起）；只有上市，上櫃要另外找",
         "- 「券差日期」＝當沖那一天（收盤鎖漲停的股票，同一天出現在名單的比例 36%，盤中碰漲停 13%、沒碰 12%）",
         "- 公布時間：2026-12-22 台灣 08:55 抓到的最新券差日期是 12-21（前一個交易日）→ 隔天開盤前就拿得到；確切幾點公布不知道", "",
         "## 3. 假設檢驗：全上市收盤漲停（2015-06 起；樣本內 ≤ 2021、樣本外 2022 起）", "", hdr]
    for lab, k in (("有券差", "has"), ("沒券差", "none")):
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            L.append(f"| {lab} | {sl} | {st(b[k][s])} |")
    L += ["", f"- 全上市收盤漲停 {b['n']} 筆，有券差 {b['n_has']} 筆", ""]
    for key, nm in (("q", "券差股數 ÷ 漲停日成交量（%）"), ("fee", "券差借券費率（%，股數加權）")):
        L += [f"### 有券差的依「{nm}」分五組（切點用樣本內）", "", hdr]
        for g in b[f"q_{key}"]:
            L.append(f"| {g['lab']} | 全期 | {st(g['all'])} |")
            L.append(f"| 〃 | 樣本外 | {st(g['OOS'])} |")
        rh = b[f"rho_{key}"]
        L += ["", f"- Spearman 相關：對隔天開高 {rh['gap']}、開→收 {rh['o2c']}、收→收 {rh['c2c']}、空單損益 {rh['pnl']}", ""]
    L += ["### 控制變數（同一組裡比有券差 vs 沒券差，全期）", "", hdr]
    for lab, v in b["ctrl"].items():
        L.append(f"| {lab}・有券差 | 全期 | {st(v['has'])} |")
        L.append(f"| {lab}・沒券差 | 全期 | {st(v['none'])} |")
    L += ["", "### 現行進場條件（隔天開高 2～5%）下", "", hdr]
    for lab, k in (("有券差", "has"), ("沒券差", "none")):
        for s, sl in (("all", "全期"), ("IS", "樣本內"), ("OOS", "樣本外")):
            L.append(f"| {lab} | {sl} | {st(b['g25'][k][s])} |")
    c = o["cand"]
    L += ["", "## 4. 現行候選（主鎖 ≥ 60%、非外資、開高 2～5%；2022 起）：10 個優化點全部實測", "",
          f"- 候選 {c['n']} 筆，其中上市 {c['n_twse']} 筆、有券差 {c['n_has']} 筆（上櫃沒有券差資料）", "",
          "| 版本 | 筆數 | 每筆（扣成本） | 勝率 | 碰停損 | 樣本內每筆 | 樣本外每筆 | 每日等權夏普 | 年化 | DD |", "|---|---|---|---|---|---|---|---|---|---|"]
    for k, v in o["opt"].items():
        a, i, x, d = v["all"], v["IS"], v["OOS"], v["daily"]
        L.append(f"| {k} | {a.get('n', 0)} | {f2(a.get('avg'))}% | {f2(a.get('win'), 0)}% | {f2(a.get('hit'), 0)}% | {f2(i.get('avg'))}% | {f2(x.get('avg'))}% | {f2(d.get('sharpe'))} | {f2(d.get('ann'), 1)}% | {f2(d.get('mdd'), 1)}% |")
    L += ["", "![權益曲線、回撤、逐年](img/lu_short_8u.png)", "",
          "- 逐筆明細：`data/research/reports/lu_short_8u_trades.csv`", "",
          "## 5. 破壞與重建", "", "（待補）", "", "## 6. 十輪交易實務攻防＋SOP", "", "（待補）", ""]
    fp = ROOT / "docs" / "research" / "lu_short_8u.md"
    if fp.exists() and "（待補）" not in fp.read_text(encoding="utf-8"):
        print("報告已補過文字，不覆蓋（只更新圖、明細、json）", flush=True)
        return
    fp.write_text("\n".join(L), encoding="utf-8")


def md(o):
    f = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    L = ["# 漲停隔日黑K × 券差／借券研究（lu_short）", "", "> 程式 `scripts/research_lu_short.py study`；資料 2022 起（上市 TWT93U／TWT92U、上櫃 sbl、富邦分點、還原日線、5 分 K）", "",
         "## 1. 結論", "", "（待補）", "", "## 2. 關鍵數值（現行黑K候選）", "",
         "| 段 | 筆數 | 每筆（扣 0.23%） | 勝率 | 平均開高 | 收黑K | 開→收 | 碰停損 | 收盤鎖漲停 |", "|---|---|---|---|---|---|---|---|---|"]
    for k, lab in (("all", "全期"), ("IS", "樣本內 2022-24"), ("OOS", "樣本外 2025+")):
        x = o["base"][k]
        if x.get("n"):
            L.append(f"| {lab} | {x['n']} | {f(x['avg'])}% | {x['win']}% | {f(x['gap'])}% | {x['black']}% | {f(x['o2c'])}% | {x['hit']}% | {x['lockc']}% |")
    bd = o["base_daily"]
    L += ["", f"- 每天候選等權（資金 1）：夏普 {bd['sharpe']}、年化 {bd['ann']}%、最大回撤 {bd['mdd']}%、有交易 {bd['days']} 天",
          f"- 逐年：" + "、".join(f"{y} {v:+.0f}%" for y, v in (o.get("yearly") or {}).items()), "",
          "![權益曲線](img/lu_short.png)", "", "- 逐筆明細：`data/research/reports/lu_short_trades.csv`", "",
          "## 3. 使用者假設：漲停日新增空單佔量越大 → 隔天開越高、黑K 越大根", "",
          "新增空單佔量＝漲停日（融券賣出＋借券賣出）÷ 當天成交量。全部鎖漲停（成交 ≥ 1 億、有分點）樣本；切點用樣本內（2022-24）五分位。", ""]
    names = {"short": "新增空單佔量%（融券＋借券賣出 ÷ 量）", "ms": "融券賣出佔量%", "bs": "借券賣出佔量%", "ml": "融券餘額佔量%", "bl": "借券餘額 ÷ 20 日均量%", "cap": "次日可借券賣出限額 ÷ 量%"}
    for key, v in o["hyp"].items():
        L += [f"### {names[key]}（順位相關：開高 {v['rho_gap']}、開→收 {v['rho_o2c']}、收→收 {v['rho_c2c']}）", "",
              "| 分組 | 段 | 筆數 | 平均開高 | 收黑K | 開→收 | 黑K 平均實體 | 放空每筆 |", "|---|---|---|---|---|---|---|---|"]
        for q in v["q"]:
            for k, lab in (("IS", "樣本內"), ("OOS", "樣本外")):
                x = q[k]
                if x.get("n"):
                    L.append(f"| {q['lab']} | {lab} | {x['n']} | {f(x['gap'])}% | {x['black']}% | {f(x['o2c'])}% | {f(x['blackBody'])}% | {f(x['avg'])}% |")
        L.append("")
    L += ["### 隔天暫停融券賣出（停券）", "", "| 組 | 段 | 筆數 | 平均開高 | 收黑K | 開→收 |", "|---|---|---|---|---|---|"]
    for g, v in o["susp_all"].items():
        for k, lab in (("IS", "樣本內"), ("OOS", "樣本外")):
            x = v[k]
            if x.get("n"):
                L.append(f"| {g} | {lab} | {x['n']} | {f(x['gap'])}% | {x['black']}% | {f(x['o2c'])}% |")
    b = o["bars"]
    L += ["", "## 4. 停損買不到、變券差的比例（5 分 K，前一天成交前 50 名的前日漲停、開高 2～5%）", "",
          "| 停損（昨收 +） | 事件 | 碰到 | 那根就鎖漲停（買不到） | 而且收盤鎖漲停（真券差） | 停損滑價（平均） |", "|---|---|---|---|---|---|"]
    for stp in ("650", "750", "850"):
        x = b[stp]
        L.append(f"| {int(stp) / 100:g}% | {x['n']} | {x['hit']} | {x['unf']} | {x['true']} | {x['slip']}% |")
    c = b["cand"]
    L += ["", f"- 其中符合黑K候選（主鎖 ≥ 60%、非外資）{c['n']} 筆：碰停損 {c['hit']}、買不到 {c['unf']}、真券差 {c['true']}、收盤鎖漲停 {c['lockEnd']}", "",
          "## 5. 10 個優化點（全部實測，每項只改一個條件）", "",
          "| 版本 | 筆數 | 每筆 | 勝率 | 樣本內每筆 | 樣本外每筆 | 每日夏普 | 年化 | DD |", "|---|---|---|---|---|---|---|---|---|"]
    for k, v in o["opt"].items():
        a, i, s_, d = v["all"], v["IS"], v["OOS"], v["daily"]
        if a.get("n"):
            L.append(f"| {k} | {a['n']} | {f(a['avg'])}% | {a['win']}% | {f(i.get('avg'))}% | {f(s_.get('avg'))}% | {d['sharpe']} | {d['ann']}% | {d['mdd']}% |")
    L += ["", "## 6. 破壞與重建", "", "（待補）", "", "## 7. 十輪交易實務攻防＋SOP", "", "（待補）", ""]
    (ROOT / "docs" / "research" / "lu_short.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    arg = dict(zip(sys.argv[2::2], sys.argv[3::2]))
    if mode == "probe":
        probe()
    elif mode == "probe2":
        probe2()
    elif mode == "fetch8u":
        fetch8u(arg.get("--start", "2015-06"))
    elif mode == "fetch":
        fetch(float(arg.get("--minutes", 280)), arg.get("--start", "2022-01-03"))
    elif mode == "study8u":
        study8u()
    elif mode == "study":
        study()
