#!/usr/bin/env python3
"""
鎖漲停打開低接隔日沖（sw_ovndip）每日紙上追蹤：只記錄，不下單、不調參數（2026-12-27 起推播由營運 ovndip_live.py／ovndip_intraday.py 另外發）；規格 docs/research/sw_ovndip_live.md
收盤後重播當天：只讀 data/daily、data/strategy/disposition.json、data/research/disposal_hist.json 和當天的 1 分 K
  need 清單檔        列出還缺 1 分 K 的股票日（給 fetch_intraday_1m.py --need）
  run  1分K資料夾    記當天進場、結算前一天的出場 → data/strategy/ovndip_paper.json
  check              用 repo 既有的 1 分 K 重播 2026-08～12，和回測逐筆比對（不存檔）
開關關著的日子也照規則記（gate=false，只當對照），成績只算 gate=true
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
import research_ovndip as R  # noqa: E402
from research_px import limits  # noqa: E402

DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA / "strategy" / "ovndip_paper.json"
START, TARGET = "2026-12-28", 60
K, X, GATE, TOP, GWIN, TOL = 30, 0.02, 0.0033, 10, 20, 0.005
COST = R.CS + R.SLIP


def _json(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def load(n: int = 70) -> dict:
    """最近 n 天日線（天 × 檔）；除權息、減資日的漲跌欄是 0，參考價不知道 → REF 留空"""
    fs = sorted((DATA / "daily").glob("20*.json"))[-n:]
    docs = [json.loads(f.read_text(encoding="utf-8")) for f in fs]
    codes = sorted({c for x in docs for c in x["q"] if len(c) == 4 and c.isdigit() and c[0] != "0"})
    ci, S = {c: j for j, c in enumerate(codes)}, (len(fs), len(codes))
    m = {k: np.full(S, np.nan) for k in ("O", "H", "L", "C", "G", "V", "VAL", "MB")}
    names = {}
    for i, x in enumerate(docs):
        for c, r in x["q"].items():
            if c in ci and r[2] and r[5]:
                names[c] = r[0]
                for k, v in zip(("O", "H", "L", "C", "G", "V", "VAL"), r[2:9]):
                    m[k][i, ci[c]] = v or 0.0
        for c, r in (x.get("m") or {}).items():
            if c in ci:
                m["MB"][i, ci[c]] = r[0]
    C = m["C"]
    pc = np.full(S, np.nan)                                     # 最後一個成交日的收盤
    for i in range(1, S[0]):
        pc[i] = np.where(np.isfinite(C[i - 1]), C[i - 1], pc[i - 1])
    with np.errstate(invalid="ignore", divide="ignore"):
        ref = C - m["G"]
        ex = np.isfinite(pc) & np.isfinite(C) & (np.abs(ref / pc - 1) > 0.002)
        ref[ex] = np.nan
        r1 = np.where(ex, C / m["O"] - 1, C / ref - 1)
        up, dn = limits(ref, 0.10)
        cum = np.cumsum(np.log1p(np.nan_to_num(r1)), axis=0)
        r20 = np.full(S, np.nan)
        r20[20:] = np.exp(cum[20:] - cum[:-20]) - 1
        r20[~np.isfinite(C)] = np.nan
        val20, v20 = np.full(S, np.nan), np.full(S, np.nan)
        for i in range(S[0]):
            for a, q in ((val20, m["VAL"]), (v20, m["V"])):
                w = np.nan_to_num(q[max(0, i - 19):i + 1])
                a[i] = np.where(np.isfinite(q[max(0, i - 19):i + 1]).sum(0) >= 15, w.mean(0), np.nan)
        U = (val20 >= 5e7) & (C >= 10)
    D = np.zeros(S, bool)
    days = [f.stem for f in fs]
    spans = [r[:3] for r in _json(DATA / "strategy" / "disposition.json", {}).get("items", [])]
    spans += [[r[1], r[3], r[4]] for r in _json(DATA / "research" / "disposal_hist.json", {}).get("rows", [])]
    for c, a, b in spans:
        if c in ci and b >= days[0]:
            D[np.array([a <= d <= b for d in days]), ci[c]] = True
    return {**m, "days": days, "codes": codes, "names": names, "REF": ref, "EX": ex, "lu": up * (1 - TOL), "ld": dn * (1 + TOL), "U": U, "DIS": D,
            "r20": r20, "val20": val20, "v20": v20}


def premium(M: dict) -> np.ndarray:
    """每天早上開盤後就知道：最近 20 晚強勢股（前一天為止 20 天漲幅前 20%、非處置、收盤沒鎖漲停）隔夜平均"""
    T = len(M["days"])
    v = np.full(T, np.nan)                                      # v[t]＝t−1 收盤 → t 開盤
    for t in range(22, T):
        u = M["U"][t - 2] & np.isfinite(M["r20"][t - 2])
        x = np.where(u, M["r20"][t - 2], np.nan)
        rk = np.full(x.shape, np.nan)
        rk[u] = (np.argsort(np.argsort(x[u])) + 1) / u.sum()
        with np.errstate(invalid="ignore"):
            on = M["O"][t] / M["REF"][t] - 1
            h = (rk >= 0.8) & ~M["DIS"][t - 1] & (M["C"][t - 1] < M["lu"][t - 1]) & np.isfinite(on) & (np.abs(on) < 0.106)
        v[t] = on[h].mean() if h.any() else np.nan
    g = np.full(T, np.nan)
    for t in range(GWIN - 1, T):
        w = v[t - GWIN + 1:t + 1]
        g[t] = w.mean() if np.isfinite(w).all() else np.nan
    return g


def cands(M: dict, t: int) -> list[int]:
    with np.errstate(invalid="ignore"):
        return list(np.flatnonzero(M["U"][t - 1] & ~M["DIS"][t] & (M["O"][t] < M["lu"][t]) & (M["H"][t] >= M["lu"][t])))


def bars_dir(p: Path) -> dict:
    B: dict = {}
    for f in sorted(p.glob("20*.json.gz")):
        B.update(json.loads(gzip.decompress(f.read_bytes())))
    return B


def entries(M: dict, t: int, B: dict) -> tuple[list[dict], list[str], list[str]]:
    """當天所有觸發（先觸發在前，seq＝當天第幾檔；規則只買前 TOP 檔）、缺 1 分 K 的代號、1 分 K 太少的代號"""
    rows, miss, thin = [], [], []
    for j in cands(M, t):
        c = M["codes"][j]
        key = f"{M['days'][t]}|{c}"
        if key not in B:
            miss.append(c)
            continue
        v = B[key]
        if not v or not v[1]:
            thin.append(c)
            continue
        b = np.array(v[1], float)
        q = np.column_stack([b[:, 0], v[0] * (1 + b[:, 1:5] / 1e4), b[:, 5]])
        q[:, 1:5] *= M["O"][t, j] / q[0, 1]
        z = R.unlock(q, M["lu"][t, j], K, X)
        if z is None:
            continue
        i, e = z
        lk = q[:, 4] >= q[:, 2].max() * (1 - 1e-4)
        ok = np.isfinite(M["v20"][t - 1, j]) and M["v20"][t - 1, j] > 0
        rows.append({"code": c, "name": M["names"].get(c, ""), "in": M["days"][t], "min": int(q[i, 0]), "time": f"{9 + int(q[i, 0]) // 60:02d}:{int(q[i, 0]) % 60:02d}",
                     "px": round(float(e), 2), "close": round(float(M["C"][t, j]), 2), "opens": int((lk[:i][:-1] & ~lk[:i][1:]).sum()), "relock": bool(M["C"][t, j] >= M["lu"][t, j]), "lockMin": int(lk[:i].sum()),
                     "barWan": round(float(e * q[i, 5] / 10), 1), "val20Yi": round(float(M["val20"][t - 1, j]) / 1e8, 2),
                     "marginDays": round(float(M["MB"][t - 1, j] / M["v20"][t - 1, j]), 2) if ok and np.isfinite(M["MB"][t - 1, j]) else None,
                     "luPrev": bool(M["C"][t - 1, j] >= M["lu"][t - 1, j])})
    rows.sort(key=lambda r: (r["min"], r["code"]))
    for n, r in enumerate(rows, 1):
        r["seq"] = n
    return rows, miss, thin


def settle(M: dict, r: dict) -> bool:
    """隔天開盤賣；開盤跌停 → 收盤 → 再隔天開盤。回傳有沒有結算"""
    if r["in"] not in M["days"] or r["code"] not in M["codes"]:  # 停牌太久或下市
        return False
    t, j = M["days"].index(r["in"]), M["codes"].index(r["code"])
    ts = [s for s in range(t + 1, len(M["days"])) if np.isfinite(M["C"][s, j])]
    if not ts:
        return False
    s = ts[0]
    if M["EX"][s, j]:
        r["note"] = "出場日除權息，報酬沒有含股利"
    if not M["O"][s, j] <= M["ld"][s, j]:
        d, p, why = s, M["O"][s, j], "隔天開盤"
    elif M["C"][s, j] > M["ld"][s, j]:
        d, p, why = s, M["C"][s, j], "開盤跌停，收盤賣"
    elif len(ts) > 1:
        d, p, why = ts[1], M["O"][ts[1], j], "整天跌停，再隔天開盤"
    else:
        return False
    r.update(out=M["days"][d], outPx=round(float(p), 2), ret=round((float(p) / r["px"] - 1 - COST) * 100, 2), why=why)
    return True


def pending(M: dict, st: dict) -> list[int]:
    """START 起還沒記完的日子：沒記過，或上次缺 1 分 K（只補最近 5 個交易日，免得一檔抓不到就一直重抓）"""
    return [t for t, d in enumerate(M["days"]) if d >= START and t >= 1 and (d not in st["days"] or (st["days"][d]["missing"] and t >= len(M["days"]) - 5))]


def state() -> dict:
    return _json(OUT, None) or {"start": START, "params": {"k": K, "x": X, "gate": GATE, "delay": 1, "top": TOP}, "note": "紙上紀錄；2026-12-27 起上線推播（scripts/ovndip_live.py、ovndip_intraday.py），不下單；收盤後用 1 分 K 重播",
                                "days": {}, "trades": []}


def run(bd: Path):
    M, st, B = load(), state(), bars_dir(bd)
    if M["days"][-1] < START:
        print(f"資料只到 {M['days'][-1]}，{START} 才開始記")
        return
    g = premium(M)
    age = [0] * len(g)                                          # 開關連續開了幾天（只看得到最近約 28 天，更久的會少算）
    for t in range(1, len(g)):
        age[t] = age[t - 1] + 1 if g[t] > GATE else 0
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
    for t in pending(M, st):
        d, on = M["days"][t], bool(g[t] > GATE)
        rows, miss, thin = entries(M, t, B)
        rows = [{**r, "gate": on, "gateAge": age[t]} for r in rows]
        rows, over = rows[:TOP], rows[TOP:]                      # over：超過檔數上限沒買的，只當對照
        st["over"] = [r for r in st.get("over", []) if r["in"] != d] + over
        st["trades"] = [r for r in st["trades"] if r["in"] != d] + rows
        st["days"][d] = {"recordedAt": now, "premium": None if np.isnan(g[t]) else round(float(g[t]) * 100, 3), "gate": on, "touched": len(cands(M, t)), "n": len(rows),
                         "missing": miss, "thin": thin, "why": f"缺 {len(miss)} 檔 1 分 K，下次補" if miss else "" if on and rows else ("隔夜溢價不夠，不進場（只記對照）" if not on else "沒有股票符合")}
    for r in st["trades"] + st.get("over", []):
        if "ret" not in r:
            settle(M, r)
    st["trades"].sort(key=lambda r: (r["in"], r["min"]))
    f = lambda w: {"closed": len(w), "avg": round(float(np.mean(w)), 2) if w else None, "win": round(float(np.mean(np.array(w) > 0) * 100)) if w else None}  # noqa: E731
    on, off = ([r["ret"] for r in st["trades"] if "ret" in r and r["gate"] is x] for x in (True, False))
    st["summary"] = {"asof": M["days"][-1], "target": TARGET, **f(on), "shadow": f(off),
                     "note": f"有開關的已出場 {len(on)} 筆；滿 {TARGET} 筆轉回研究評估（回測每筆 +0.71%、勝率 59%）"}
    st["updatedAt"] = now
    OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(st["summary"], ensure_ascii=False), st["days"].get(M["days"][-1]))


def need(p: Path):
    M, st = load(), state()
    L = [[M["days"][t], M["codes"][j], round(float(M["REF"][t, j]), 4)] for t in pending(M, st) for j in cands(M, t)]
    p.write_text(json.dumps(L), encoding="utf-8")
    print(f"要抓 {len(L)} 個股票日")


def check():
    M = load(200)
    g, P = premium(M), R.premium()
    T = [t for t, d in enumerate(M["days"]) if "2026-08-01" <= d <= "2026-12-17"]
    a, b = np.array([g[t] for t in T]), np.array([P.get(M["days"][t], np.nan) for t in T])
    ok = np.isfinite(a) & np.isfinite(b)
    print(f"開關：{ok.sum()} 天，差距中位 {np.median(np.abs(a - b)[ok]) * 100:.3f}%、最大 {np.abs(a - b)[ok].max() * 100:.3f}%，開關不同 {[M['days'][t] for t, x, y in zip(T, a, b) if (x > GATE) != (y > GATE)]}")
    E = R.load("touch")
    E = {k: v[E["d"] >= "2026-08-01"] if len(v) == len(E["t"]) else v for k, v in E.items()}
    ref = {(str(E["d"][v[0]]), str(E["codes"][E["j"][v[0]]])): (v[1], v[3] * 100) for v in R.u_trades(E, R.bars_of(E)[0]) if E["d"][v[0]] <= "2026-12-17"}
    mine, miss = {}, 0
    for ym in sorted({M["days"][t][:7] for t in T}):
        B = json.loads(gzip.decompress((DATA / "research" / "intraday_1m" / f"{ym}.json.gz").read_bytes()))
        for t in (t for t in T if M["days"][t][:7] == ym):
            rows, ms, _ = entries(M, t, B)
            miss += len(ms)
            for r in rows[:TOP]:
                settle(M, r)
                mine[r["in"], r["code"]] = (r["min"], r.get("ret"))
    both = set(ref) & set(mine)
    df = [abs(ref[k][1] - mine[k][1]) for k in both if mine[k][1] is not None]
    print(f"逐筆（不分開關）：回測 {len(ref)}、重播 {len(mine)}、相同 {len(both)}；缺 1 分 K {miss}；同一筆進場分鐘不同 {sum(ref[k][0] != mine[k][0] for k in both)}、報酬差 > 0.1 個百分點 {sum(x > .1 for x in df)}")
    print("只有回測有", sorted(set(ref) - both), "\n只有重播有", sorted(set(mine) - both))
    print("報酬差大的", [(k, ref[k], mine[k]) for k in both if mine[k][1] is not None and abs(ref[k][1] - mine[k][1]) > .1])
    print(f"平均每筆 回測 {np.mean([v[1] for v in ref.values()]):+.2f}%、重播 {np.mean([v[1] for v in mine.values() if v[1] is not None]):+.2f}%")


if __name__ == "__main__":
    cmd = sys.argv[1]
    check() if cmd == "check" else {"need": need, "run": run}[cmd](Path(sys.argv[2]))
