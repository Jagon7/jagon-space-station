#!/usr/bin/env python3
"""
隔夜強日內弱（H1+）、剛被列注意股（R2+）、當沖比暴增＋等力竭（V1X）、全市場人氣王收紅＋週轉率 ≥ 10%（HOT）每日紙上追蹤：只記錄，不下單、不調參（推播由營運 dt50_live.py 讀名單另外發，2026-12-27 起，R2 不推）；規格 docs/research/dt50_live.md
收盤後重播當天（T+1）：只讀 data/daily、處置與暫停先賣後買名單、注意股公告、發行股數、當天 1 分 K
  notice             抓最近 25 天注意股公告（證交所、櫃買公開網頁）→ 併進 dt50_paper.json
  need 清單檔        列出要抓 1 分 K 的股票日（給 fetch_intraday_1m.py --need）
  quotes 清單檔 輸出 抓進場前最後一筆的買一、賣一（永豐歷史逐筆，只查行情）；V1X 的進場時間要看 1 分 K，從清單檔旁邊的 research/intraday_1m 讀
  run  1分K資料夾 [報價檔]   記當天逐筆 → data/strategy/dt50_paper.json，並存明天的名單（事前紀錄）
  check              用 repo 既有的 1 分 K 重播歷史，和回測逐筆比對（不存檔）
V1X：前 10 檔只是候選，09:45 前拉高力竭才空；同一批候選「09:05 直接空」的結果另外記在 days[].s.V1X.base905 當對照，不算成績
每筆都記 weak＝前一天加權收跌；成績同時算「全部」和「加權收跌才做」
"""
from __future__ import annotations

import gzip
import json
import math
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ovndip_live as V  # noqa: E402  （日線矩陣、處置名單）
from bt import costs  # noqa: E402
from build_strategy import tick  # noqa: E402

DATA = V.DATA
OUT = DATA / "strategy" / "dt50_paper.json"
START, TARGET = os.environ.get("DT50_START", "2026-12-28"), 60          # 環境變數只給試跑用
TOP, SHOW, STOP, WIN, ENTRY, SLIP = 10, 20, 0.075, 60, 5, 0.001
COST = costs.cost("stock_daytrade")
NAMES = {"H1": "隔夜強、日內弱的股性", "R2": "剛被列注意股", "V1X": "當沖比突然暴增＋等力竭", "HOT": "全市場人氣王收紅＋週轉率 ≥ 10%"}
BT = {"H1": "回測 2020-06 起：夏普 1.65、每筆 +0.18%、勝率 57%、最大回撤 −22%", "R2": "回測 2020-06 起：夏普 1.20、每筆 +0.30%、勝率 56%、最大回撤 −5%（2024 起夏普 0.41）",
      "V1X": "回測 2020-06 起：夏普 1.41、每筆 +0.41%、勝率 58%、最大回撤 −12%（2022、2023 每筆是虧的；進場方式是看過 2020 年後資料才改的）",
      "HOT": "回測 2020-06 起：夏普 1.58、每筆 +0.65%、勝率 60%、最大回撤 −5%（週轉率條件是看過 2020 年後資料才加的；2014～2019 只有 316 筆，證據偏弱）"}
HOT_N, HOT_UP, HOT_TURN = 10, 0.03, 0.10                                # 成交值前幾名、漲幅、週轉率；不調
EXH_LAST, EXH_UP, EXH_LO, EXH_HI = 45, 0.02, 0.03, 0.09                 # 和現行早盤力竭同一組，不調
TPE = timezone(timedelta(hours=8))


def state() -> dict:
    st = V._json(OUT, None) or {"start": START, "note": "紙上紀錄；隔夜強日內弱、人氣王收紅、當沖比暴增 2026-12-27 起上線推播（scripts/dt50_live.py），剛被列注意股只記錄；都不下單；收盤後用 1 分 K 重播", "notices": {}, "watch": {}, "days": {}, "trades": []}
    return {**st, "names": NAMES, "backtest": BT}


def save(st: dict):
    st["updatedAt"] = datetime.now(TPE).isoformat(timespec="minutes")
    OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


def load(n: int = 85) -> dict:
    M = V.load(n)
    dt = V._json(DATA / "strategy" / "daytrade.json", {}).get("days") or {}
    fs = sorted((DATA / "daily").glob("20*.json"))[-n:]
    M["twr"] = [(V._json(f, {}).get("ix") or [None, None])[1] for f in fs]
    M["nosell"] = [set(dt[d].get("x") or []) if d in dt and "tw" in dt[d] and "tp" in dt[d] else None for d in M["days"]]
    with np.errstate(invalid="ignore", divide="ignore"):
        M["pool"] = (M["VAL"] > 5e7) & (M["C"] >= 10)
        on, intr = M["O"] / M["REF"] - 1, M["C"] / M["O"] - 1
        r1 = np.where(M["EX"], intr, M["C"] / M["REF"] - 1)
        halt = ~np.isfinite(M["C"]) & (np.cumsum(np.isfinite(M["C"]), axis=0) > 0)      # 停牌日當平盤（回測的 Yahoo 日線就是這樣）
        on[halt], intr[halt] = 0.0, 0.0
        on[np.abs(on) > 0.11], intr[np.abs(intr) > 0.25] = np.nan, np.nan
        M["dtr"] = np.full(on.shape, np.nan)                    # 當沖比；和回測同口徑：當沖金額 < 3,000 萬的只知道上限，上限 ≤ 5% 記 0、否則不知道
        for i, d in enumerate(M["days"]):
            z = dt.get(d) or {}
            if z.get("tw") and z.get("tp"):
                sh = np.array([float(z["tw"].get(c, z["tp"].get(c, 0)) or 0) for c in M["codes"]])
                amt = sh * M["VAL"][i] / (M["V"][i] * 1000)
                M["dtr"][i] = np.where(amt >= 3e7, sh / (M["V"][i] * 1000), np.where(3e7 / M["VAL"][i] <= 0.05, 0.0, np.nan))
        M["r5"] = np.full(on.shape, np.nan)
        cum = np.cumsum(np.log1p(np.nan_to_num(r1)), axis=0)
        M["r5"][5:] = np.exp(cum[5:] - cum[:-5]) - 1
        shr = V._json(DATA / "strategy" / "shares.json", {}).get("shares") or {}
        M["turn"] = M["V"] * 1000 / np.array([float(shr.get(c) or np.nan) for c in M["codes"]])       # 用現在的發行股數（回測用上個月底的）
    M["on"], M["intr"], M["r1"] = on, intr, r1
    return M


def top_value(M: dict, t: int) -> list[int]:
    """t 收盤後全市場（4 碼普通股）成交值前 10 名，大到小"""
    return [int(j) for j in np.argsort(-np.nan_to_num(M["VAL"][t]), kind="stable")[:HOT_N]]


def signals(M: dict, t: int, notices: dict) -> dict:
    """T＝t 收盤後的名單 {策略: [(j, 分數)] 分數大到小}；注意股資料缺日 → R2 是 None、當天當沖比還沒公布 → V1X 是 None、沒有發行股數 → HOT 是 None"""
    red = (M["C"][t] > M["O"][t]) & M["pool"][t] & ~(M["C"][t] >= M["lu"][t])           # 排除 T 日收漲停
    out = {"H1": None, "R2": None, "V1X": None, "HOT": None}
    if t >= WIN - 1:
        a, b = M["on"][t - WIN + 1:t + 1], M["intr"][t - WIN + 1:t + 1]
        with np.errstate(invalid="ignore", divide="ignore"):
            f = lambda x: np.where(np.isfinite(x).sum(0) >= int(WIN * 0.9), np.nansum(x, 0) / np.isfinite(x).sum(0), np.nan)  # noqa: E731
            d = f(a) - f(b)
            y = d[M["pool"][t] & np.isfinite(d)]
            z = (d - y.mean()) / y.std(ddof=1) if len(y) >= 30 else np.full(d.shape, np.nan)
            js = np.flatnonzero(red & (z > 1))
        out["H1"] = sorted(((int(j), float(z[j])) for j in js), key=lambda x: -x[1])
    ds = M["days"][max(0, t - 10):t + 1]
    if len(ds) == 11 and all(d in notices for d in ds):
        old = {c for d in ds[:-1] for c in notices[d]}
        js = [j for j in np.flatnonzero(red) if M["codes"][j] in notices[ds[-1]] and M["codes"][j] not in old]
        out["R2"] = sorted(((int(j), float(np.nan_to_num(M["r5"][t, j]))) for j in js), key=lambda x: -x[1])
    if t >= 20 and np.isfinite(M["dtr"][t]).any():
        w = M["dtr"][t - 20:t]
        with np.errstate(invalid="ignore", divide="ignore"):
            n = np.isfinite(w).sum(0)
            x = M["dtr"][t] - np.where(n >= 10, np.nansum(w, 0) / n, np.nan)
            js = np.flatnonzero(red & (x >= 0.15))
        out["V1X"] = sorted(((int(j), float(x[j])) for j in js), key=lambda x: -x[1])
    if np.isfinite(M["turn"][t]).any():
        with np.errstate(invalid="ignore"):
            js = [j for j in top_value(M, t) if red[j] and M["r1"][t, j] >= HOT_UP and M["turn"][t, j] >= HOT_TURN]
        out["HOT"] = [(j, float(M["VAL"][t, j]) / 1e8) for j in js]
    return out


def block(M: dict, t: int, j: int) -> str:
    """T+1＝t 早上不能做的原因；空字串＝可以。t 可以是還沒發生的明天（只查處置以外查得到的）"""
    c, o, ref = M["codes"][j], M["O"][t, j], M["REF"][t, j]
    ban = M["nosell"][t] if M["nosell"][t] is not None else M["nosell"][t - 1]
    if not np.isfinite(o):
        return "沒有成交"
    if M["DIS"][t, j]:
        return "處置中"
    if ban and c in ban:
        return "暫停先賣後買"
    if not np.isfinite(M["MB"][max(0, t - 10):t, j]).any():
        return "不能融資融券"
    if not np.isfinite(ref):
        return "除權息日"
    if o >= M["lu"][t, j] or o <= M["ld"][t, j]:
        return "開盤漲跌停"
    if M["C"][t - 1, j] <= M["ld"][t - 1, j]:
        return "前一天跌停"
    return "" if 0 <= o / ref - 1 <= 0.05 else "開盤不在 0～+5%"


def picks(M: dict, t: int, notices: dict) -> dict:
    """交易日 t 要做的 {策略: [(j, 分數)]}（最多 10 檔）和沒做的原因"""
    out = {}
    for k, v in signals(M, t - 1, notices).items():
        if v is None:
            out[k] = None
            continue
        why = {}
        ok = []
        for j, s in v:
            b = block(M, t, j)
            if b:
                why[b] = why.get(b, 0) + 1
            else:
                ok.append((j, s))
        out[k] = {"list": ok[:TOP], "n": len(v), "why": why, "cut": max(0, len(ok) - TOP)}
    return out


def exhaust(a: np.ndarray, ref: float) -> int | None:
    """拉高 ≥ 2%（昨收的 2%）、最高 +3%～+9%，第一根 5 分 K 收盤跌破前一根最低 → 下一分鐘那根的位置；09:45 前沒有＝None"""
    o, lo, hi = a[0, 1], None, 0.0
    for s in range(0, EXH_LAST, 5):
        w = a[(a[:, 0] >= s) & (a[:, 0] < s + 5)]
        if not len(w):
            continue
        if lo is not None and hi - o >= EXH_UP * ref and EXH_LO <= hi / ref - 1 <= EXH_HI and w[-1, 4] < lo:
            i = int(np.searchsorted(a[:, 0], s + 5))
            return i if i < len(a) else None
        hi, lo = max(hi, w[:, 2].max()), w[:, 3].min()
    return None


def replay(M: dict, t: int, j: int, v, exh: bool = False, entry: int = ENTRY) -> dict | None:
    """entry＝09:00 起第幾分鐘。進場那根 1 分 K 的開盤放空（09:05；exh＝力竭後下一分鐘）；昨收 +7.5% 停損；沒停損收盤補 → 欄位；None＝不能算（1 分 K 不完整）"""
    if not v or not v[1] or v[1][0][0] != 0:
        return None
    a = np.array(v[1], float)
    a[:, 1:5] = M["O"][t, j] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
    ref, sp = M["REF"][t, j], M["REF"][t, j] * (1 + STOP)
    if exh:
        i = exhaust(a, ref)
        if i is None:
            return {"skip": "09:45 前沒有力竭"}
    else:
        i = int(np.searchsorted(a[:, 0], entry))
        if i >= len(a) or a[i, 0] > entry + 2:
            return {"skip": f"09:{entry:02d}～09:{entry + 2:02d} 沒有成交"}
    e, hm = a[i, 1], lambda m: f"{9 + int(m) // 60:02d}:{int(m) % 60:02d}"
    k = tick(sp)
    hit = math.floor(sp / k + 1e-6) * k - k / 2   # 實際掛的停損價往下取到一檔（450×1.075＝483.75 → 483.5）；再容許半檔，避開 1 分 K 從萬分比還原的小數誤差（2027-01-02：12/31 冠西電）
    if (i and a[:i, 2].max() >= hit) or e >= hit:
        return {"skip": "進場前已到停損價"}
    q = np.flatnonzero(a[i:, 2] >= hit)
    x, why, tm = M["C"][t, j], "收盤回補", "13:30"
    if len(q):
        z = i + int(q[0])
        x, why, tm = max(sp, a[z, 1]) if z > i else sp, "停損", hm(a[z, 0])
    elif M["C"][t, j] >= M["lu"][t, j]:
        why = "收盤鎖漲停，實際可能補不回"
    g = -(x / e - 1)
    return {"ref": round(float(ref), 2), "stop": round(float(sp), 2), "open": round(float(M["O"][t, j]), 2), "at": hm(a[i, 0]), "px": round(float(e), 2), "outPx": round(float(x), 2), "outTime": tm, "why": why,
            "ret": round((g - COST - SLIP) * 100, 3), "retNoSlip": round((g - COST) * 100, 3), "ret02": round((g - COST - 0.002) * 100, 3)}


def pending(M: dict, st: dict) -> list[int]:
    """START 起還沒記完的日子；缺資料的只補最近 5 個交易日"""
    return [t for t, d in enumerate(M["days"]) if d >= START and t >= WIN and (d not in st["days"] or (st["days"][d]["missing"] and t >= len(M["days"]) - 5))]


def need(p: Path):
    M, st = load(), state()
    L = sorted({(M["days"][t], M["codes"][j], round(float(M["C"][t - 1, j]), 4)) for t in pending(M, st) for v in picks(M, t, st["notices"]).values() if v for j, _ in v["list"]})
    p.write_text(json.dumps(L), encoding="utf-8")
    print(f"要抓 {len(L)} 個股票日")


def quotes(p: Path, o: Path):
    import shioaji as sj
    from fetch_tx_night import sj_login
    L, out = json.loads(p.read_text(encoding="utf-8")), {}
    ask = {f"{d}|{c}": (d, c, "09:05") for d, c, _ in L}                    # 鍵 → 日期、代號、進場時間
    M, st, B = load(), state(), V.bars_dir(p.parent / "research" / "intraday_1m")
    for t in pending(M, st):
        for j, _ in (picks(M, t, st["notices"])["V1X"] or {}).get("list", []):
            d, c = M["days"][t], M["codes"][j]
            r = replay(M, t, j, B.get(f"{d}|{c}"), True)
            if r and "at" in r:
                ask[f"{d}|{c}|V1X"] = (d, c, r["at"])
    if ask:
        api = sj_login()
        for key, (d, c, at) in ask.items():
            t0 = datetime.strptime(at, "%H:%M")
            try:
                k = api.ticks(contract=api.Contracts.Stocks[c], date=d, query_type=sj.TicksQueryType.RangeTime,
                              time_start=max("09:00:00", (t0 - timedelta(minutes=5)).strftime("%H:%M:%S")), time_end=at + ":59")
                rows = [(datetime.fromtimestamp(ts / 1e9, timezone.utc).strftime("%H:%M:%S"), float(px), float(b), float(a)) for ts, px, b, a in zip(k.ts, k.close, k.bid_price, k.ask_price)]
            except Exception as ex:  # noqa: BLE001
                print(d, c, "報價抓不到", repr(ex)[:200])
                continue
            pre, post = [r for r in rows if r[0] < at + ":00"], [r for r in rows if r[0] >= at + ":00"]
            if pre:
                out[key] = {"t": pre[-1][0], "bid": pre[-1][2], "ask": pre[-1][3], "next": post[0][:3] if post else None}
            time.sleep(0.1)
    o.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(f"報價 {len(out)}/{len(ask)}（V1X {sum(k.endswith('|V1X') for k in out)}）", list(out.items())[:2])
    sys.stdout.flush()
    os._exit(0)


def notice():
    """注意股公告：整段抓成功才寫，交易日沒公告記空名單；抓不到就不寫，R2 那天記缺資料"""
    import research_swing50_fetch as N
    st, days = state(), [f.stem for f in sorted((DATA / "daily").glob("20*.json"))][-25:]
    a, b = days[0], days[-1]
    got: dict = {d: set() for d in days}
    for mk, url, prm in (("上市", N.TW + "rwd/zh/announcement/notice", {"querytype": "1", "selectType": "", "stockNo": "", "sortKind": "DATE", "startDate": a.replace("-", ""), "endDate": b.replace("-", ""), "response": "json"}),
                         ("上櫃", N.TP + "bulletin/attention", {"startDate": a.replace("-", "/"), "endDate": b.replace("-", "/"), "response": "json"})):
        rows, n, last = [r for x in N.tables(N.FS.get_json(url, prm)) for r in x.get("data") or []], 0, ""
        for r in rows:
            c = next((str(v).strip() for v in r[:4] if N.STOCK.match(str(v).strip())), None)
            m = next((N.ROC.search(N.re.sub(r"<[^>]+>", "", str(v))) for v in r if len(str(v)) < 14 and N.ROC.search(str(v))), None)
            if c and m:
                d = date(int(m[1]) + 1911, int(m[2]), int(m[3])).isoformat()
                n, last = n + 1, max(last, d)
                if d in got:
                    got[d].add(c)
        print(mk, "注意股", n, "筆，最後", last)
        if last != b:                      # 25 天一筆都沒有＝沒抓到；最後一天沒有任何公告＝今天的還沒公布
            print(mk, f"{b} 還沒有公告")
            got.pop(b, None)
        if not n:
            print(f"{mk}抓不到，這次不更新注意股")
            return
        time.sleep(3)
    st["notices"] = {d: sorted(v) for d, v in sorted({**{k: set(v) for k, v in st["notices"].items()}, **got}.items())[-40:]}
    save(st)


def stat(R: list[dict], days: list[str]) -> dict:
    if not R:
        return {"n": 0, "days": len(days)}
    p = dict.fromkeys(days, 0.0)
    for r in R:
        p[r["d"]] += r["ret"] / TOP
    v = np.array([p[d] for d in days])
    c = np.r_[0.0, np.cumsum(v)]
    f = lambda k: round(float(np.mean([r[k] for r in R])), 3)  # noqa: E731
    q = [r["quoteSlip"] for r in R if r.get("quoteSlip") is not None]
    return {"n": len(R), "days": len(days), "avg": f("ret"), "avgNoSlip": f("retNoSlip"), "avg02": f("ret02"), "win": round(float(np.mean([r["ret"] > 0 for r in R])) * 100, 1), "total": round(float(v.sum()), 2),
            "mdd": round(float((c - np.maximum.accumulate(c)).min()), 2), "sharpe": round(float(v.mean() / v.std(ddof=1) * 245 ** .5), 2) if len(v) >= 20 and v.std() > 0 else None,
            "quoteSlip": round(float(np.mean(q)), 3) if q else None, "quoteN": len(q)}


def run(bd: Path, qp: Path | None):
    M, st = load(), state()
    B, Q = V.bars_dir(bd), V._json(qp, {}) if qp else {}
    now = datetime.now(TPE).isoformat(timespec="minutes")
    for t in pending(M, st):
        d, T, twr = M["days"][t], M["days"][t - 1], M["twr"][t - 1]
        rec = {"recordedAt": now, "asof": T, "twr": twr, "weak": None if twr is None else twr < 0, "missing": [], "s": {}}
        if M["nosell"][t] is None:
            rec["missing"].append("當天暫停先賣後買名單（先用前一天的）")
        if twr is None:
            rec["missing"].append("前一天加權漲跌")
        st["trades"] = [r for r in st["trades"] if r["d"] != d]
        for k, v in picks(M, t, st["notices"]).items():
            if v is None:
                rec["missing"].append({"R2": "注意股公告", "V1X": "前一天當沖比", "HOT": "發行股數"}.get(k, "60 天日線"))
                rec["s"][k] = {"n": None, "why": "資料不夠，不記"}
                continue
            sk, base = {}, []
            if k == "HOT":
                rec["missing"] += [f"{M['codes'][j]} 發行股數" for j in top_value(M, t - 1) if not np.isfinite(M["turn"][t - 1, j])]
            seen = [r[0] for r in (st["watch"].get(T) or {}).get(k) or []]
            for rank, (j, s) in enumerate(v["list"], 1):
                c = M["codes"][j]
                key = f"{d}|{c}"
                r = replay(M, t, j, B[key], k == "V1X") if key in B else None
                if key not in B:
                    rec["missing"].append(f"{c} 1 分 K")
                    continue
                if k == "V1X":
                    b5 = replay(M, t, j, B[key]) or {}
                    base.append([c, b5.get("ret"), bool(r and "ret" in r)])     # 代號、09:05 直接空的淨報酬 %、有沒有出現力竭進場
                if r is None or "skip" in r:
                    w = (r or {}).get("skip", "1 分 K 不完整")
                    sk[w] = sk.get(w, 0) + 1
                    continue
                q = Q.get(key + "|V1X" if k == "V1X" else key) or {}
                r["quoteSlip"] = round((r["px"] - q["bid"]) / r["px"] * 100, 3) if q.get("bid") else None
                st["trades"].append({"d": d, "k": k, "code": c, "name": M["names"].get(c, ""), "rank": rank, "score": round(s, 3), "weak": rec["weak"], **r,
                                     "bid": q.get("bid"), "ask": q.get("ask"), "quoteAt": q.get("t"), "valYi": round(float(M["VAL"][t - 1, j]) / 1e8, 2), "listed": c in seen if seen else None})
            n = sum(r["d"] == d and r["k"] == k for r in st["trades"])
            rec["s"][k] = {"signals": v["n"], "n": n, "dropped": {**v["why"], **sk}, "over": v["cut"], "why": "" if n else "缺 1 分 K，下次補" if any(f"{M['codes'][j]} 1 分 K" in rec["missing"] for j, _ in v["list"]) else ("沒有股票符合" if not v["n"] else "有候選，但 09:45 前都沒有力竭" if sk.get("09:45 前沒有力竭") else "名單有，但都不能做")}
            if k == "V1X":
                rec["s"][k]["base905"] = base
        st["days"][d] = rec
    st["trades"].sort(key=lambda r: (r["d"], r["k"], r["rank"]))
    T = len(M["days"]) - 1                                  # 明天的名單：事前存好，明天重播時核對
    if M["days"][T] >= "2026-12-24":
        f = lambda v: None if v is None else [[M["codes"][j], M["names"].get(M["codes"][j], ""), round(s, 3), round(float(M["C"][T, j]), 2), round(float(M["C"][T, j]) * (1 + STOP), 2)] for j, s in v]  # noqa: E731
        w = {k: f(v) for k, v in signals(M, T, st["notices"]).items()}
        if M["days"][T] not in st["watch"] or any(st["watch"][M["days"][T]].get(k) is None and w[k] is not None for k in w):
            st["watch"][M["days"][T]] = {"savedAt": now, "twr": M["twr"][T], **w}
        st["watch"] = dict(sorted(st["watch"].items())[-10:])
    st["summary"] = {"asof": M["days"][-1], "target": TARGET, "strategies": {}}
    for k in NAMES:
        ds = [d for d, r in sorted(st["days"].items()) if r["s"].get(k, {}).get("n") is not None]
        R = [r for r in st["trades"] if r["k"] == k]
        st["summary"]["strategies"][k] = {"all": stat(R, ds), "weakOnly": stat([r for r in R if r["weak"]], ds)}
        if k == "V1X":
            b = [x for d in ds for x in st["days"][d]["s"][k].get("base905", []) if x[1] is not None]
            f = lambda q: {"n": len(q), "avg": round(float(np.mean([x[1] for x in q])), 3) if q else None}  # noqa: E731
            st["summary"]["strategies"][k]["base905"] = {"all": f(b), "exhausted": f([x for x in b if x[2]]), "notExhausted": f([x for x in b if not x[2]])}
    st["summary"]["note"] = f"已記 {len(st['days'])} 個交易日；滿 {TARGET} 個轉回研究檢討"
    save(st)
    print(json.dumps(st["summary"], ensure_ascii=False), "\n", json.dumps(st["days"].get(M["days"][-1]), ensure_ascii=False), "\n明天名單", {k: v if v is None or isinstance(v, (str, float)) else len(v) for k, v in (st["watch"].get(M["days"][-1]) or {}).items()})


def check():
    M = load(200)
    notices: dict = {d: [] for d in M["days"]}
    for _, c, d in json.loads(gzip.decompress((DATA / "research" / "swing50" / "notice.json.gz").read_bytes())):
        if d in notices:
            notices[d].append(c)
    O = DATA / "research" / "dt50"
    sg, tr = (json.loads(gzip.decompress((O / f).read_bytes())) for f in ("signals.json.gz", "m1_trades.json.gz"))
    B: dict = {}
    for f in sorted((DATA / "research" / "intraday_1m").glob("2026-*.json.gz")):
        if f.name[:7] >= M["days"][WIN][:7]:
            B.update(json.loads(gzip.decompress(f.read_bytes())))
    from research_dt50_deep import _exh, _short                       # V1X 沒有逐筆檔，用回測的函式現算
    ex = {}
    for x in sg["V1+"]:
        v = B.get(f"{x[0]}|{x[1]}")
        if v and v[1] and v[1][0][0] == 0:
            a = np.array(v[1], float)
            a[:, 1:5] = x[3] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
            i = _exh(a, x[2])
            y = _short(a, i, x[2], x[6]) if i is not None else None
            if y:
                ex[x[0], x[1]] = (y[0] - COST - SLIP) * 100
    sg["V1X+"], tr["V1X+"] = sg["V1+"], [[*k, None, v] for k, v in ex.items()]
    O2 = O / "second"                                                 # HOT：第二輪 BA24 的訊號，留週轉率 ≥ 10% 的
    s2, t2, ft = (json.loads(gzip.decompress((O2 / f).read_bytes()))["BA24"] for f in ("signals.json.gz", "m1_trades.json.gz", "deep_feat.json.gz"))
    hot = {tuple(x.split("|")) for x, e in ft.items() if (e["週轉率"] or 0) >= HOT_TURN}
    sg["HOT+"], tr["HOT+"] = [[*x[:7], x[7] / 1e8, *x[8:]] for x in s2 if (x[0], x[1]) in hot], [x for x in t2 if (x[0], x[1]) in hot]
    for k in NAMES:
        hi = "2026-12-18" if k == "HOT" else max(r[0] for r in sg[k + "+"])
        T = [t for t in range(WIN, len(M["days"])) if M["days"][t] <= hi]
        ds = {M["days"][t] for t in T}
        ref, rr = {(r[0], r[1]): r[7] for r in sg[k + "+"] if r[0] in ds}, {(r[0], r[1]): r[3] for r in tr[k + "+"] if r[0] in ds}
        mine, ret, why = {}, {}, {}
        for t in T:
            v, d = picks(M, t, notices)[k], M["days"][t]
            if v is None:
                ds.discard(d)
                continue
            for j, s in v["list"]:
                key = (d, M["codes"][j])
                mine[key] = s
                r = replay(M, t, j, B.get("|".join(key)), k == "V1X")
                if r and "ret" in r:
                    ret[key] = r["ret"]
            for j, s in signals(M, t - 1, notices)[k]:
                why[d, M["codes"][j]] = block(M, t, j) or "排在 10 名外"
        ref, rr = {x: v for x, v in ref.items() if x[0] in ds}, {x: v for x, v in rr.items() if x[0] in ds}
        both = set(ref) & set(mine)
        rb = set(rr) & set(ret)
        miss = {}
        for x in set(ref) - both:
            w = why.get(x, "沒訊號")
            miss.setdefault(w, []).append(x)
        print(f"{k}：{min(ds)}～{max(ds)} {len(ds)} 天；回測 {len(ref)}、重播 {len(mine)}、相同 {len(both)}；分數差 > 0.1 {sum(abs(ref[x] - mine[x]) > .1 for x in both)}；"
              f"同一筆報酬差 > 0.05 個百分點 {sum(abs(rr[x] - ret[x]) > .05 for x in rb)}/{len(rb)}；平均每筆 回測 {np.mean(list(rr.values())):+.3f}%（{len(rr)}）、同樣那幾筆重播 {np.mean([ret[x] for x in rb]):+.3f}% vs {np.mean([rr[x] for x in rb]):+.3f}%")
        print("  回測有、重播沒有的原因", {a: (len(b), b[:3]) for a, b in miss.items()})
        print("  只有重播有", len(set(mine) - both), sorted(set(mine) - both)[:12])


if __name__ == "__main__":
    c, *a = sys.argv[1:]
    {"check": check, "notice": notice, "need": lambda: need(Path(a[0])), "quotes": lambda: quotes(Path(a[0]), Path(a[1])), "run": lambda: run(Path(a[0]), Path(a[1]) if len(a) > 1 else None)}[c]()
