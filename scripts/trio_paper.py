#!/usr/bin/env python3
"""
「合成一個」vs 現行三個當沖空策略，並排紙上紀錄（2026-12-30 使用者選「先並排記錄 60 個交易日」；只記錄，不下單、不推播）
  合成：隔夜強日內弱名單（前 10 檔）＋昨天人擠人的熱門股（成交 ≥ 20 億、當沖比 ≥ 60%，前 10 檔），進場分數最差三成不做，09:01 空
  現行：隔夜強日內弱（09:01＋進場分數）、人氣王收紅（09:05）、當沖比暴增（等力竭）；後兩個讀 dt50_paper.json
  停損昨收 +7.5%、收盤回補；扣 0.23% ＋ 滑價 0.10%（和 dt50_paper 同一套 replay）
用法（dt50-paper.yml 23:10）：need 清單檔（併進去）｜quotes 輸出檔（09:01 買賣價，只查行情）｜run 1分K資料夾 [報價檔]
      check（近期日線重算名單，和回測逐筆 data/research/trio789/trades.csv 比，不存檔）
規格 docs/research/trio789_live.md
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import entry_score as ES  # noqa: E402
import research_dt50_live as R  # noqa: E402

OUT = R.DATA / "strategy" / "trio_paper.json"
START, TARGET, TOP = os.environ.get("TRIO_START", "2026-12-31"), 60, 10    # 環境變數只給試跑用
HOTV, HOTD = 20e8, 0.60                                                      # 60 天內不調
NOW3 = {"H1": "隔夜強日內弱", "HOT": "人氣王收紅", "V1X": "當沖比暴增"}
_j = R.V._json


def pct(x: np.ndarray, u: np.ndarray) -> np.ndarray:
    """股池內名次 0～1；缺值 0.5（和回測相同）"""
    o, js = np.full(len(x), 0.5), np.flatnonzero(u & np.isfinite(x))
    if len(js) >= 30:
        o[js] = np.argsort(np.argsort(x[js], kind="stable"), kind="stable") / (len(js) - 1)
    return o


def hot(M: dict, t: int) -> list[int] | None:
    """交易日 t 要做的熱門股（昨天成交、當沖比、週轉率名次高的先，前 10 檔）；昨天當沖比還沒公布 → None"""
    s = t - 1
    if not np.isfinite(M["dtr"][s]).any():
        return None
    u = M["pool"][s]
    with np.errstate(invalid="ignore"):
        m = u & (M["C"][s] > M["O"][s]) & ~(M["C"][s] >= M["lu"][s]) & (M["VAL"][s] >= HOTV) & (M["dtr"][s] >= HOTD)
    k = pct(M["VAL"][s], u) + pct(pct(M["turn"][s], u) / 2 + pct(M["dtr"][s], u) / 2, u)
    return sorted((int(j) for j in np.flatnonzero(m) if not R.block(M, t, int(j))), key=lambda j: -k[j])[:TOP]


def lists(M: dict, tw: list, otc: dict, t: int) -> dict:
    """{"habit": [j], "hot": [j], "score": {j: 分數}, "cut": [j], "missing": [...]}；大盤條件缺一個就不記，下次再補"""
    h, miss = [j for j, _ in R.picks(M, t, {})["H1"]["list"]], []
    y = hot(M, t)
    if y is None:
        miss, y = ["前一天當沖比"], []
    js, d = sorted(set(h) | set(y)), M["days"][t]
    E = ES.EntryScore({"date": d, **ES.pre(M, t - 1, tw, otc, [M["codes"][j] for j in js], d[:7])})
    miss += [f"大盤 {k}" for k, v in E.doc["mk"].items() if v is None]
    ok = np.flatnonzero(np.isfinite(M["O"][t]) & np.isfinite(M["REF"][t]))
    E.opens({M["codes"][j]: float(M["O"][t, j]) for j in ok}, {M["codes"][j]: float(M["REF"][t, j]) for j in ok})
    s = {j: E.passed("H1", M["codes"][j]) for j in js}
    return {"habit": h, "hot": y, "score": {j: v[1] for j, v in s.items()}, "cut": [j for j, v in s.items() if v[0] is False], "missing": miss}


def replay(M: dict, t: int, j: int, v) -> dict | None:
    """09:01 空。開盤第一分鐘沒成交的（小型股常見），第一筆成交就是開盤價：補一根平的 09:00，和回測一樣；超過 09:05 才有第一筆的不做"""
    if v and v[1] and v[1][0][0] > 0:
        f = v[1][0]
        if f[0] > 5:
            return {"skip": "09:05 前沒有成交"}
        v = [v[0], [[0, f[1], f[1], f[1], f[1], 0], *v[1]]]
    return R.replay(M, t, j, v, entry=1)


def pending(M: dict, days: dict) -> list[int]:
    N = len(M["days"])
    return [t for t, d in enumerate(M["days"]) if d >= START and t >= 61 and (d not in days or (days[d]["missing"] and t >= N - 5))]


def _all():
    days = (_j(OUT, {}) or {}).get("days") or {}
    M, tw = ES.matrix()
    P = pending(M, days)
    return M, tw, (ES.otc_closes() if P else {}), days, P


def need(p: Path):
    M, tw, otc, _, P = _all()
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    have, add = {(x[0], x[1]) for x in old}, []
    for t in P:
        L = lists(M, tw, otc, t)
        add += [[M["days"][t], M["codes"][j], round(float(M["C"][t - 1, j]), 4)] for j in L["score"] if (M["days"][t], M["codes"][j]) not in have]
    p.write_text(json.dumps(old + add), encoding="utf-8")
    print(f"三合一並排：多抓 {len(add)} 個股票日")


def quotes(o: Path):
    """09:01 前最後一筆的買一、賣一（只抓第一分鐘的逐筆）；流量低於要留給隔天盤中的就不抓"""
    M, tw, otc, _, P = _all()
    ask = [(M["days"][t], M["codes"][j]) for t in P for L in [lists(M, tw, otc, t)] for j in L["score"] if j not in L["cut"]]
    out: dict = {}
    if ask:
        import shioaji as sj
        import sj_quota
        from fetch_tx_night import sj_login
        api = sj_login()
        for n, (d, c) in enumerate(ask):
            if n % 10 == 0 and sj_quota.low(api, what="三合一 09:01 買賣價"):
                break
            try:
                k = api.ticks(contract=api.Contracts.Stocks[c], date=d, query_type=sj.TicksQueryType.RangeTime, time_start="09:00:00", time_end="09:00:59")
                q = [(datetime.fromtimestamp(ts / 1e9, timezone.utc).strftime("%H:%M:%S"), float(b), float(a)) for ts, b, a in zip(k.ts, k.bid_price, k.ask_price)]
            except Exception as ex:  # noqa: BLE001
                print(d, c, "報價抓不到", type(ex).__name__)
                continue
            q = [x for x in q if x[0] < "09:01:00" and x[1] and x[2]]
            if q:
                out[f"{d}|{c}"] = q[-1]
    o.write_text(json.dumps(out), encoding="utf-8")
    print(f"09:01 買賣價 {len(out)}/{len(ask)}")
    sys.stdout.flush()
    os._exit(0)


def day_ret(rec: dict) -> tuple[float, float]:
    """那天占本金 %：（合成：每檔 1/10、超過 10 檔均分；現行三個：各三分之一、每檔 1/10）"""
    a = [x["ret"] for x in rec["merged"]]
    return sum(a) / max(TOP, len(a)), sum(sum(x["ret"] for x in rec["now"][k]) / TOP for k in NOW3) / 3


def stat(r: list, v: np.ndarray) -> dict:
    x, e = [a["ret"] for a in r], np.r_[0.0, np.cumsum(v)]
    s = [a["quoteSlip"] for a in r if a.get("quoteSlip") is not None]
    f = lambda q, nd=3: None if q is None else round(float(q), nd)  # noqa: E731
    return {"n": len(x), "avg": f(np.mean(x)) if x else None, "win": f(np.mean([a > 0 for a in x]) * 100, 1) if x else None, "sumPct": f(e[-1], 2), "mdd": f((e - np.maximum.accumulate(e)).min(), 2),
            "sharpe": f(v.mean() / v.std(ddof=1) * 245 ** .5, 2) if len(v) >= 20 and v.std() > 0 else None, "slip": f(np.mean(s)) if s else None, "slipN": len(s)}


def run(bd: Path, qp: Path | None = None):
    M, tw, otc, _, P = _all()
    doc = _j(OUT, {}) or {}
    days, B, Q, pp = doc.setdefault("days", {}), R.V.bars_dir(bd), _j(qp, {}) if qp else {}, _j(R.OUT, {}) or {}
    for t in P:
        d, L = M["days"][t], lists(M, tw, otc, t)
        rec = {"asof": M["days"][t - 1], "missing": list(L["missing"]), "skip": {}, "merged": [], "cut": []}
        if M["nosell"][t] is None:
            rec["missing"].append("當天暫停先賣後買名單")
        for j, s in L["score"].items():
            c = M["codes"][j]
            r = replay(M, t, j, B.get(f"{d}|{c}"))
            if r is None:
                rec["missing"].append(f"{c} 1 分 K")
                continue
            if "skip" in r:
                rec["skip"][c] = r["skip"]
                continue
            q = Q.get(f"{d}|{c}")
            rec["cut" if j in L["cut"] else "merged"].append({"code": c, "name": M["names"].get(c, ""), "via": "兩個都有" if j in L["habit"] and j in L["hot"] else "習慣" if j in L["habit"] else "熱門股", "score": None if s is None else round(s, 3),
                                                              "valYi": round(float(M["VAL"][t - 1, j]) / 1e8, 1), "dtr": round(float(M["dtr"][t - 1, j]) * 100, 1) if np.isfinite(M["dtr"][t - 1, j]) else None,
                                                              **{x: r[x] for x in ("at", "px", "outPx", "why", "ret", "stop")}, "quoteSlip": round((r["px"] - q[1]) / r["px"] * 100, 3) if q else None})
        old = (pp.get("days") or {}).get(d)
        if not old or any((old["s"].get(k) or {}).get("n") is None for k in ("HOT", "V1X")):
            rec["missing"].append("人氣王、當沖比暴增的紀錄")
        elif any("1 分 K" in m for m in old["missing"]):
            rec["missing"].append("人氣王或當沖比暴增的 1 分 K")
        rec["now"] = {"H1": [x for x in rec["merged"] if x["via"] != "熱門股"],
                      **{k: [{x: r.get(x) for x in ("code", "name", "at", "px", "outPx", "why", "ret", "stop", "quoteSlip")} for r in pp.get("trades") or [] if r["d"] == d and r["k"] == k] for k in ("HOT", "V1X")}}
        rec["missing"] = sorted(set(rec["missing"]))
        if d not in days or len(rec["missing"]) <= len(days[d]["missing"]):
            days[d] = rec
    D = [r for d, r in sorted(days.items()) if not r["missing"]]              # 缺資料的日子兩邊都不算
    v = np.array([day_ret(r) for r in D]).reshape(-1, 2)
    al = lambda f: [x for r in D for x in f(r)]  # noqa: E731
    doc["summary"] = {"days": len(D), "missingDays": len(days) - len(D), "target": TARGET, "merged": stat(al(lambda r: r["merged"]), v[:, 0]), "now3": stat(al(lambda r: [x for k in NOW3 for x in r["now"][k]]), v[:, 1]),
                      "parts": {**{n: stat(al(lambda r, k=k: r["now"][k]), np.array([sum(x["ret"] for x in r["now"][k]) / TOP for r in D])) for k, n in NOW3.items()},
                                "熱門股": stat(al(lambda r: [x for x in r["merged"] if x["via"] != "習慣"]), np.array([sum(x["ret"] for x in r["merged"] if x["via"] != "習慣") / TOP for r in D])),
                                "分數擋掉的（沒做）": stat(al(lambda r: r["cut"]), np.array([sum(x["ret"] for x in r["cut"]) / TOP for r in D]))}}
    doc["note"] = ("merged＝合成一個；now3＝現行三個各拿三分之一資金；ret＝每筆淨報酬 %（扣 0.23%＋滑價 0.10%）；slip＝估計進場滑價 %；缺資料的日子兩邊都不算。用收盤後資料重算，和盤中定案可能差一兩檔。"
                   "只記錄、不下單、不推播。滿 60 個交易日回研究檢討（規格 docs/research/trio789_live.md）")
    doc["updatedAt"] = datetime.now(R.TPE).isoformat(timespec="minutes")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
    print(json.dumps(doc["summary"], ensure_ascii=False), {d: r["missing"] for d, r in list(days.items())[-2:]})


def check():
    import csv
    M, tw = ES.matrix()
    otc = {r[0]: r[4] for r in json.loads((ES.DATA / "research" / "otc_index.json").read_text(encoding="utf-8"))}
    B = {}
    ref: dict = {}
    with open(ES.ROOT / "data/research/trio789/trades.csv", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            ref.setdefault(r["日期"], {})[r["代號"]] = r
    S = [0, 0, 0]
    H, dif = [0, 0, 0], []
    for t, d in enumerate(M["days"]):
        if t < 62 or d not in ref or not np.isfinite(M["dtr"][t - 1]).any():
            continue
        L = lists(M, tw, otc, t)
        if L["missing"]:
            continue
        if d[:7] not in B:
            import gzip
            B[d[:7]] = json.loads(gzip.decompress((ES.ROOT / f"data/research/intraday_1m/{d[:7]}.json.gz").read_bytes()))
        a, b = {M["codes"][j] for j in L["score"] if j not in L["cut"]}, set(ref[d])
        ah, bh = {M["codes"][j] for j in L["hot"] if j not in L["cut"]}, {c for c, r in ref[d].items() if r["怎麼選到"] != "習慣"}
        for z, x, y in ((S, a, b), (H, ah, bh)):
            z[0], z[1], z[2] = z[0] + len(x & y), z[1] + len(x), z[2] + len(y)
        for c in a & b:
            r = replay(M, t, M["codes"].index(c), B[d[:7]].get(f"{d}|{c}"))
            if r and "ret" in r:
                dif.append(abs(r["ret"] - float(ref[d][c]["淨損益%"])))
    print(f"全部：兩邊都有 {S[0]}、即時算 {S[1]}、回測 {S[2]}；熱門股：兩邊都有 {H[0]}、即時算 {H[1]}、回測 {H[2]}；同一檔損益差：{len(dif)} 筆，中位 {np.median(dif):.3f}、差超過 0.1 的 {np.mean(np.array(dif) > .1):.1%}")


if __name__ == "__main__":
    a = sys.argv[1:]
    {"need": need, "quotes": quotes, "run": run, "check": check}[a[0]](*map(Path, a[1:]))
