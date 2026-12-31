#!/usr/bin/env python3
"""
改良版 EP 跳空（好營收＋跳空 5%＋過開盤 5 分鐘高點）每日紙上追蹤：只記錄，不下單、不推播、不調參數；規格 docs/research/sw_qm_ep_live.md
規則、進場、出場、帳戶都直接呼叫 research_qulla_lib（和回測同一份程式），這裡只把 data/daily 整理成它要的陣列
  need 清單檔        列出還缺 1 分 K 的股票日（給 fetch_intraday_1m.py --need）
  run  1分K資料夾    收盤後重播當天進場、更新還在場上的部位 → data/strategy/qm_ep_paper.json
  check              用 repo 既有 1 分 K 重播 2026-08-03 起，和回測（Yahoo 還原日線，只有 Actions 有）逐筆比對 → data/research/qulla/live_check.json
"""
from __future__ import annotations

import gzip
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_qulla as M  # noqa: E402
from research_px import limits  # noqa: E402

Q, L, G = M.Q, M.Q.L, M.Q.G
DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA / "strategy" / "qm_ep_paper.json"
START, TARGET, DAYS, RETRY = "2026-12-28", 100, 60, 10           # 滿 100 筆而且滿 60 個交易日才檢討（訊號常擠在大漲那幾天）
P, STOP = M.LEAD["ep"]
DELAYS = {"晚 3 分鐘": 3, "晚 10 分鐘": 10}                          # 對照：1＝規則版（看到突破的下一分鐘）
BT = {"sharpe": 1.27, "avg": 2.09, "win": 35, "mdd": -33.6, "hold": 10, "late3": 1.93, "late10": 0.73, "close": 2.64}


def _json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# ------------------------------------------------------------------ 日線（data/daily，最近 140 天）→ 回測用的陣列
def hist_refs() -> dict:
    """{日期|代號: 參考價}：交易所公布的除權息與減資參考價（研究抓過的歷史檔，到 2026-12-24）"""
    def iso(s):
        y, m, d = s.replace("年", "/").replace("月", "/").replace("日", "").split("/")
        return f"{int(y) + 1911}-{m}-{d}"
    out = {}
    for f in ("exright", "redu"):
        for blocks in L._gz(L.SW / f"{f}.json.gz").values():
            for bk in blocks:
                for r in bk["rows"]:
                    try:
                        out[f"{iso(r[0])}|{r[1].strip()}"] = float(r[4].replace(",", ""))
                    except (ValueError, IndexError):
                        pass
    return out


def load(ex: dict):
    """ex＝{日期|代號: [現金股利, 配股率]}（存在紀錄檔裡，因為 events.json 只留約 45 天）；除權但拿不到配股率的，參考價不知道"""
    fs = sorted((DATA / "daily").glob("20*.json"))
    docs = [json.loads(f.read_text(encoding="utf-8")) for f in fs]
    days = [f.stem for f in fs]
    codes = ["0050"] + sorted({c for x in docs for c in x["q"] if len(c) == 4 and c.isdigit() and c[0] != "0"})
    ci, S = {c: j for j, c in enumerate(codes)}, (len(fs), len(codes))
    m = {k: np.full(S, np.nan) for k in ("O", "H", "L", "C", "CH", "V", "VAL")}
    names = {}
    for i, x in enumerate(docs):
        for c, r in x["q"].items():
            if c in ci and r[2] and r[5]:
                names[c] = r[0]
                for k, v in zip(m, r[2:9]):
                    m[k][i, ci[c]] = v or 0.0
    O, C = m["O"], m["C"]
    pc = L.sh(L.ff(C))                                           # 最後一個成交日的收盤
    REF, NOREF = pc.copy(), np.zeros(S, bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = np.isfinite(pc) & np.isfinite(C) & (np.abs((C - m["CH"]) / pc - 1) > 0.002) & (m["CH"] == 0)
        lone = gap & (np.abs(C / pc - 1) > 1e-9)                 # 漲跌欄是 0、收盤卻變了 → 除權息或減資
        REF[lone], NOREF[lone] = O[lone], True                   # 參考價不知道：還原時當天只算開盤到收盤，也不進場
        hist = hist_refs()
        di = {d: i for i, d in enumerate(days)}
        for key in {*hist, *ex}:
            d, c = key.split("|")
            i, j = di.get(d), ci.get(c)
            if i is None or j is None or not np.isfinite(pc[i, j]):
                continue
            cash, ratio = ex.get(key, [0, 0])
            ref = hist.get(key) or ((pc[i, j] - cash) / (1 + ratio) if cash or ratio else None)
            NOREF[i, j] = ref is None
            REF[i, j] = ref if ref else O[i, j]
        K = np.cumprod(np.where(np.isfinite(pc) & np.isfinite(REF) & (REF > 0), pc / REF, 1.0), axis=0)
        tol = 0.106
        BAD = (np.isnan(REF) | np.isnan(O) | (O <= 0) | (np.abs(O / REF - 1) > tol) | (np.abs(C / REF - 1) > tol) | (m["H"] / REF - 1 > tol) | (m["L"] / REF - 1 < -tol))
        up, dn = limits(REF, 0.10)
        A = C * K
        AF = L.ff(A)
        G.clear(), Q._F.clear(), Q.BARS.clear()
        G.update({k: m[k] for k in "OHLC"}, days=days, codes=codes, V=m["V"], K=K, A=A, AF=AF, REF=REF, BAD=BAD, NOREF=NOREF, lu=up * (1 - L.LIMIT_TOL), ld=dn * (1 + L.LIMIT_TOL),
                 r1=A / L.sh(AF) - 1, di=di, ci=ci, names=names, TW=np.array([(x.get("ix") or [np.nan])[0] or np.nan for x in docs], float))
        G["val20"], G["v20"] = L.P.rmean(m["VAL"], 20, 15), L.P.rmean(m["V"], 20, 15)
        G["U"] = (G["val20"] >= 5e7) & (C >= 10) & ~BAD
        G["U"][:, 0] = False                                     # 0050 只當對照
    G["TW"] = L.ff(G["TW"][:, None])[:, 0]
    rk = [L.pct(L.ret(n)) for n in (20, 60, 120)]
    y = L.spread({t: L.revenue()["yoy"][i] for i, t in L.rev_days().items()})
    with np.errstate(invalid="ignore"):
        Q._F.update(adr=np.zeros(S), Oa=O * K, Ha=m["H"] * K, La=m["L"] * K, U=L.shb(G["U"]), v20p=L.sh(G["v20"]), light=Q.light(G["TW"]),
                    rank=L.sh(np.fmax(np.fmax(rk[0], rk[1]), rk[2])), yoy=L.pd.DataFrame(y).ffill(limit=40).to_numpy())


def put_bars(raw: dict, ks) -> tuple[list, list]:
    """把 1 分 K 放進 Q.BARS（還原價、檢查規則同 Q.load_bars）；回傳（還沒抓的、抓了但不能用的）"""
    miss, thin = [], []
    for t, j in ks:
        v = raw.get(f"{G['days'][t]}|{G['codes'][j]}")
        if v is None:
            miss.append((t, j))
            continue
        x = np.array(v[1], float) if v and v[1] else np.empty((0, 6))
        if len(x):
            q = 1 + x[:, 1:5] / 1e4
            q = q * (Q._F["Oa"][t, j] / q[0, 0])
        if not len(x) or x[0, 0] > 10 or (x[-1, 0] >= 265 and abs(q[-1, 3] / G["A"][t, j] - 1) > 0.015):
            thin.append((t, j))
            continue
        Q.BARS[(t, j)] = np.column_stack([x[:, 0], q, x[:, 5] * 1000])
    return miss, thin


def cands(t: int) -> list[int]:
    if "NEED" not in G:
        G["NEED"] = Q.need_mask(P) & ~G["NOREF"]
    return [int(j) for j in np.flatnonzero(G["NEED"][t])]


def leg(t, j, px, mi) -> dict:
    """一種買法：原始價、分鐘、當天有沒有停損（之後不再改）"""
    k = G["K"][t, j]
    E = {"t": np.array([t]), "j": np.array([j]), "px": np.array([px * k]), "stop": np.array([px * k * (1 - STOP)]), "side": 1, "min": np.array([mi]), "intraday": True}
    d = Q.daystop(E)["day"][0] if mi < 999 else None
    return {"px": round(float(px), 3), "min": int(mi), "day": [round(float(d[0] / k), 3), d[1]] if d else None}


def entries(t: int, js) -> list[dict]:
    rows, F = [], Q._F
    for j in js:
        B = Q.BARS.get((t, j))
        if B is None:
            continue
        k = G["K"][t, j]
        z = {n: Q.entry_bo(B, P, None, G["lu"][t, j] * k, None, n) for n in (1, *DELAYS.values())}
        if z[1] is None:
            continue
        i, e, _ = z[1]
        a = leg(t, j, e / k, B[i, 0])
        alt = {nm: leg(t, j, z[n][1] / k, B[z[n][0], 0]) for nm, n in DELAYS.items() if z[n]}
        if G["C"][t, j] < G["lu"][t, j]:
            alt["收盤買"] = leg(t, j, G["C"][t, j], 999)
        c = G["codes"][j]
        rows.append({"code": c, "name": G["names"].get(c, ""), "in": G["days"][t], "time": f"{9 + a['min'] // 60:02d}:{a['min'] % 60:02d}", **a, "stop": round(a["px"] * (1 - STOP), 2),
                     "gap": round(float(G["O"][t, j] / G["REF"][t, j] - 1) * 100, 2), "yoy": round(float(F["yoy"][t, j]) * 100, 1), "light": int(F["light"][t]),
                     "rank": round(float(np.nan_to_num(F["rank"][t, j])), 4), "val20Yi": round(float(G["val20"][t - 1, j]) / 1e8, 2),
                     "barWan": round(float(a["px"] * B[i, 5] / 1e4), 1), "alt": alt})
    return sorted(rows, key=lambda r: (r["min"], -r["rank"]))


def follow(r: dict, a: dict) -> dict | None:
    """從進場日重算到最新一天；進場日或前 20 天已經不在日線視窗裡就回 None"""
    t, j = G["di"].get(r["in"]), G["ci"].get(r["code"])
    if t is None or j is None or t < 20:
        return None
    k = G["K"][t, j]
    return Q.path(t, j, a["px"] * k, a["px"] * (1 - STOP) * k, 1, P, (a["day"][0] * k, a["day"][1]) if a["day"] else None, 1.0,
                  Q.SLIP if a["min"] < 999 else 0.0, True, a["min"])


def settle(r: dict):
    """更新部位；出場以後就不再改"""
    for a in (r, *r["alt"].values()):
        if a.get("done"):
            continue
        h = follow(r, a)
        if h is None:
            r["note"] = "進場日已超出日線視窗，沒辦法再更新"
            continue
        a.update(ret=round(float(h["ret"]) * 100, 2), hold=int(h["hold"]), done=bool(h["done"]))
        if h["done"]:
            a.update(out=G["days"][h["d"][-1]], why=h["why"])
        if a is r:
            r["path"] = [[round(float(x), 5), round(float(y), 5)] for x, y in zip(h["rel"], h["rem"])]


def account(st: dict):
    """用存下來的每日路徑跑回測的帳戶：每筆風險 1%（＝淨值 10%）、不借錢、紅燈減半"""
    days, T = sorted(st["days"]), st["trades"]
    di, codes = {d: i for i, d in enumerate(days)}, sorted({r["code"] for r in T})
    T = [r for r in T if r.get("path")]
    G.update(days=days, codes=codes)
    Q._F["light"] = np.array([st["days"][d]["light"] for d in days])
    c0 = (Q.CS + Q.SLIP) / 2
    E = {"t": np.array([di[r["in"]] for r in T], int), "j": np.array([codes.index(r["code"]) for r in T], int), "px": np.array([r["px"] for r in T], float),
         "stop": np.array([r["px"] * (1 - STOP) for r in T], float), "min": np.array([r["min"] for r in T], int), "side": 1, "intraday": True}
    H = [{"rel": np.array([x[0] for x in r["path"]]), "rem": np.array([x[1] for x in r["path"]]), "d": range(len(r["path"])), "done": r["done"], "ret": r["ret"] / 100, "hold": r["hold"],
          "why": r.get("why", ""), "c0": c0, "r": 0.0} for r in T]
    R = Q.book([(E, H, P)], START, score=[np.array([r["rank"] for r in T], float)])
    got = {(x["code"], x["in"]) for x in R.trades + R.extra["open"]}
    for r in st["trades"]:
        r["acct"] = (r["code"], r["in"]) in got
    return R


# ------------------------------------------------------------------ 指令
def state() -> dict:
    st = _json(OUT, None) or {"start": START, "note": "只紙上記錄，不推播、不下單；收盤後用 1 分 K 重播", "params": {"gap": P["gap"], "rev": P["rev"], "orn": P["orn"], "stop": STOP, "ma": P["ma"], "delay": 1},
                              "backtest": BT, "days": {}, "trades": [], "ex": {}}
    for e in _json(DATA / "fund" / "events.json", {}).get("exdiv", []):
        if len(e[1]) == 4:
            st["ex"][f"{e[0]}|{e[1]}"] = [e[5] or 0, e[6] or 0]
    return st


def pending(st: dict) -> list[int]:
    n = len(G["days"])
    return [t for t, d in enumerate(G["days"]) if d >= START and (d not in st["days"] or (st["days"][d]["missing"] and t >= n - RETRY))]


def need(p: Path):
    st = state()
    load(st["ex"])
    W = [[G["days"][t], G["codes"][j], round(float(G["REF"][t, j]), 4)] for t in pending(st) for j in cands(t)]
    p.write_text(json.dumps(W), encoding="utf-8")
    print(f"資料到 {G['days'][-1]}；要抓 {len(W)} 個股票日")


def bars_dir(p: Path) -> dict:
    B: dict = {}
    for f in sorted(p.glob("20*.json.gz")):
        B.update(json.loads(gzip.decompress(f.read_bytes())))
    return B


def stat(w: list) -> dict:
    return {"closed": len(w), "avg": round(float(np.mean(w)), 2) if w else None, "win": round(float(np.mean(np.array(w) > 0)) * 100) if w else None}


def run(bd: Path):
    st = state()
    load(st["ex"])
    if G["days"][-1] < START:
        print(f"資料只到 {G['days'][-1]}，{START} 才開始記")
        return
    raw, now = bars_dir(bd), datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
    for t in pending(st):
        d, js = G["days"][t], cands(t)
        old = st["days"].get(d)
        if old:                                                  # 補抓：只補上次缺的，已經記下的不動
            js = [j for j in js if G["codes"][j] in old["missing"]]
        miss, thin = put_bars(raw, [(t, j) for j in js])
        rows = entries(t, js)
        st["trades"] += rows
        x = old or {"recordedAt": now, "light": int(Q._F["light"][t]), "cands": len(js), "n": 0, "thin": [], "b50": round(float(np.nan_to_num(G["r1"][t, 0])), 6)}
        x.update(missing=[G["codes"][j] for _, j in miss], thin=x["thin"] + [G["codes"][j] for _, j in thin], n=x["n"] + len(rows))
        x["why"] = f"缺 {len(miss)} 檔 1 分 K（沒抓到，或流量要留給隔天盤中），之後補" if miss else "" if x["n"] else "沒有股票跳空 5% 以上又有好營收" if not x["cands"] else "有候選，但沒有過開盤 5 分鐘高點（或 1 分 K 不能用）"
        st["days"][d] = x
    st["trades"].sort(key=lambda r: (r["in"], r["min"], -r["rank"]))
    for r in st["trades"]:
        settle(r)
    first = G["days"][0]
    st["ex"] = {k: v for k, v in sorted(st["ex"].items()) if k >= first}
    R = account(st)
    eq = np.array([1.0, *R.eq.values()])
    b5 = float(np.prod([1 + v["b50"] for d, v in st["days"].items()]))
    st["nav"] = [[d, round(float(v), 5)] for d, v in R.eq.items()]
    f = lambda a: [x["ret"] for x in a if x.get("done")]  # noqa: E731
    own = stat(f(st["trades"]))
    st["summary"] = {"asof": max(st["days"]), "target": TARGET, "days": len(st["days"]), "targetDays": DAYS, **own, "open": sum(not r.get("done") for r in st["trades"]),
                     "alt": {k: stat(f([r["alt"][k] for r in st["trades"] if k in r["alt"]])) for k in (*DELAYS, "收盤買")},
                     "account": {"ret": round(float(eq[-1] - 1) * 100, 2), "mdd": round(float((eq / np.maximum.accumulate(eq) - 1).min()) * 100, 1), "closed": len(R.trades), "open": len(R.extra["open"]), "skip": R.extra["skip"],
                                 "expo": round(float(np.mean(list(R.expo.values()))) * 100, 1)},
                     "0050": round((b5 - 1) * 100, 2), "note": f"已記 {len(st['days'])} 天、出場 {own['closed']} 筆；滿 {DAYS} 天且 {TARGET} 筆，或帳戶回撤超過 34% 轉回研究評估（回測每筆 +2.09%、勝率 35%）"}
    st["updatedAt"] = now
    OUT.write_text(json.dumps(st, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(json.dumps(st["summary"], ensure_ascii=False), "\n", st["days"][max(st["days"])])


def check(a="2026-08-03", z="2026-12-17"):
    L.load()
    end = G["days"][-1]
    E = M.restop(M.events(P, "min"), STOP)
    H = Q.paths(E, P)
    ref = {(G["days"][t], G["codes"][j]): [int(m), round(float(x / G["K"][t, j]), 3), round(float(h["ret"]) * 100, 2), h["why"], G["days"][h["d"][-1]], int(Q._F["light"][t])]
           for t, j, m, x, h in zip(E["t"], E["j"], E["min"], E["px"], H) if a <= G["days"][t] <= z}
    load(state()["ex"])
    T = [t for t, d in enumerate(G["days"]) if a <= d <= z]
    mine, miss, thin = {}, 0, 0
    raw = {}
    for ym in sorted({G["days"][t][:7] for t in T}):
        raw = json.loads(gzip.decompress((DATA / "research" / "intraday_1m" / f"{ym}.json.gz").read_bytes()))
        for t in (t for t in T if G["days"][t][:7] == ym):
            js = cands(t)
            u, v = put_bars(raw, [(t, j) for j in js])
            miss, thin = miss + len(u), thin + len(v)
            for r in entries(t, js):
                settle(r)
                mine[r["in"], r["code"]] = [r["min"], r["px"], r["ret"], r.get("why", "還在場上"), r.get("out", ""), r["light"]]
    both = sorted(set(ref) & set(mine))
    pair = lambda k: [*k, ref.get(k), mine.get(k)]  # noqa: E731
    dif = [k for k in both if abs(ref[k][2] - mine[k][2]) > 0.3]
    out = {"期間": [a, z], "Yahoo 日線到": end, "每日行情到": G["days"][-1], "回測筆數": len(ref), "重播筆數": len(mine), "相同": len(both), "重播缺 1 分 K": miss, "1 分 K 不能用": thin,
           "進場分鐘不同": [pair(k) for k in both if ref[k][0] != mine[k][0]], "燈號不同的天數": len({k[0] for k in both if ref[k][5] != mine[k][5]}), "報酬差超過 0.3 個百分點": [pair(k) for k in dif],
           "每筆平均": {"回測": round(float(np.mean([v[2] for v in ref.values()])), 2), "重播": round(float(np.mean([v[2] for v in mine.values()])), 2)} if ref and mine else None,
           "只有回測有": [pair(k) for k in sorted(set(ref) - set(mine))], "只有重播有": [pair(k) for k in sorted(set(mine) - set(ref))]}
    (Q.OUT / "live_check.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False)[:6000])


if __name__ == "__main__":
    cmd = sys.argv[1]
    check(*sys.argv[2:]) if cmd == "check" else {"need": need, "run": run}[cmd](Path(sys.argv[2]))
