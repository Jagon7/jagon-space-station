#!/usr/bin/env python3
"""
股性黑K「偏黑分數 vs 現行（照黑K幅度）」並排紙上紀錄（2026-12-29 使用者先選「並排記錄 60 個交易日」，同日決定直接換上線：12-30 進場起 blackk2_live.py 用這裡的 feats／rank 排線上名單，舊版改當對照）
  股池兩邊相同：成交 > 5000 萬、收盤 ≥ 10 元、60 日黑K平均幅度 Z > 1、昨天收紅，扣掉今天不能先賣後買的
  新：19 個前一晚因子的當日排名 × 固定權重（data/research/blackk3/model.json，2026-12-29 訂死，60 天內不改），前 10 檔
  舊：黑K平均幅度最大的 10 檔
  09:05 那根 1 分 K 開盤放空、停損昨收 +7.5%、收盤回補；扣 0.23% ＋ 滑價 0.10%（和 dt50_paper 同一套 replay）
用法：need 清單檔（併進去）｜run 1分K資料夾 [quotes.json]（dt50-paper.yml 23:10）
      fit（從研究資料訂權重，只跑一次）｜check（近 60 天日線重算，和研究的分數、名單比對）
規格 docs/research/blackk3_live.md
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_live as R  # noqa: E402

OUT = R.DATA / "strategy" / "blackbody_score_paper.json"
MODEL = Path(__file__).resolve().parent.parent / "data" / "research" / "blackk3" / "model.json"
START, TARGET, TOP = os.environ.get("BKS_START", "2026-12-30"), 60, 10     # 環境變數只給試跑用
_j = R.V._json


def load() -> dict:
    """R.load ＋ 融資、融券、法人（張）、同族群"""
    M = R.load(100)
    S, ci = M["C"].shape, {c: j for j, c in enumerate(M["codes"])}
    for k in ("MG", "SH", "FI", "IT"):
        M[k] = np.full(S, np.nan)
    for i, d in enumerate(M["days"]):
        for c, r in (_j(R.DATA / "daily" / f"{d}.json", {}).get("m") or {}).items():
            if c in ci:
                M["MG"][i, ci[c]], M["SH"][i, ci[c]] = r[0], r[2]
        z = _j(R.DATA / "insti" / f"{d}.json", {})
        if z:
            M["FI"][i], M["IT"][i] = 0.0, 0.0
        for c, r in z.items():
            if c in ci:
                M["FI"][i, ci[c]], M["IT"][i, ci[c]] = r[2], r[3]
    L = set()
    for v in json.loads((R.DATA / "industry" / "moneydj.json").read_text(encoding="utf-8"))["industries"].values():
        L |= {tuple(sorted({ci[c] for c in lf["codes"] if c in ci})) for lf in v["leaves"].values()}
    M["groups"] = [np.array(g) for g in sorted(L) if len(g) >= 5]
    return M


def feats(M: dict, t: int) -> tuple[np.ndarray, dict]:
    """t 收盤後的 (股池, 19 個因子)；定義照 research_blackk3.factors"""
    O, H, L, C, V, r1, body = (M[k] for k in ("O", "H", "L", "C", "V", "r1", "intr"))
    w = slice(t - 59, t + 1)
    b = body[w]
    ok = np.isfinite(b)
    n = ok.sum(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        hl = np.where(np.isfinite(C[w]), (H[w] - L[w]) / O[w], np.where(ok, 0.0, np.nan))      # 停牌日當平盤
        few = n < 54
        mean = lambda x: np.where(few, np.nan, np.nansum(x, 0) / n)  # noqa: E731
        amp = np.where(few, np.nan, np.nansum(np.where(b < 0, -b, 0.0), 0) / np.maximum((b < 0).sum(0), 1))
        u = (M["VAL"][t] > 5e7) & np.isfinite(C[t])
        y = amp[u & np.isfinite(amp)]
        # Z 的股池：研究用成交 > 5000 萬且收盤 ≥ 10 元
        p = u & (C[t] >= 10)
        y = amp[p & np.isfinite(amp)]
        z = (amp - y.mean()) / y.std(ddof=1)
        pool = p & (z > 1) & (C[t] > O[t])
        r = lambda k: np.exp(np.log1p(np.nan_to_num(r1[t - k + 1:t + 1])).sum(0)) - 1  # noqa: E731
        liq = (M["val20"][t] >= 5e7) & (C[t] >= 10) & np.isfinite(r1[t])
        peer = np.full(C.shape[1], np.nan)
        x1 = np.where(liq, r1[t], 0.0)
        for g in M["groups"]:
            m = liq[g].sum() - liq[g]
            peer[g] = np.fmin(peer[g], np.where(m >= 4, (x1[g].sum() - x1[g]) / m, np.nan))
        cap = lambda q: np.where(np.abs(q) <= 1, q, np.nan)  # noqa: E731
        f = {"量比": V[t] / M["v20"][t - 1], "昨量比前量": V[t] / V[t - 1], "成交值": M["VAL"][t], "T日實體": body[t], "T日漲跌": r1[t],
             "收盤位置": np.where(H[t] > L[t], (C[t] - L[t]) / (H[t] - L[t]), np.nan), "上影線": (H[t] - np.fmax(O[t], C[t])) / (C[t] / (1 + r1[t])),
             "5日漲幅": r(5), "20日漲幅": r(20), "當沖比": M["dtr"][t], "融資5日變化": M["MG"][t] / M["MG"][t - 5] - 1, "券資比": M["SH"][t] / np.where(M["MG"][t] > 0, M["MG"][t], np.nan),
             "外資占量": cap(M["FI"][t] / V[t]), "投信占量": cap(M["IT"][t] / V[t]), "同族漲跌": peer, "收黑比例60": mean((b < 0).astype(float)),
             "同向度60": np.nansum(np.abs(b), 0) / np.nansum(hl, 0), "平均實體60": mean(np.abs(b)), "黑K平均幅度60": amp}
    return pool, f


def block(M: dict, t: int, j: int) -> str:
    """和研究同一組「不能做」；開盤高低不限"""
    b = R.block(M, t, j)
    return "" if b == "開盤不在 0～+5%" else b


def rank(x: np.ndarray) -> np.ndarray:
    """百分位 − 0.5，同分取平均、缺值 0（和研究的 rank(pct=True) 相同）"""
    ok = np.isfinite(x)
    v, o = x[ok], np.zeros(len(x))
    o[ok] = [((v < a).sum() + ((v == a).sum() + 1) / 2) / len(v) - 0.5 for a in v]
    return o


def lists(M: dict, t: int) -> dict:
    """交易日 t 的兩份名單 {"new": [(j, 分數)], "old": [(j, 幅度)]}、股池檔數、沒做的原因、缺的資料"""
    m = json.loads(MODEL.read_text(encoding="utf-8"))["weights"]
    pool, f = feats(M, t - 1)
    why, js = {}, []
    for j in np.flatnonzero(pool):
        b = block(M, t, j)
        if b:
            why[b] = why.get(b, 0) + 1
        else:
            js.append(j)
    js = np.array(js, int)
    miss = [k for k in m if len(js) and np.isfinite(f[k][js]).mean() < 0.5]
    sc = sum(w * rank(f[k][js]) for k, w in m.items()) if len(js) else np.array([])
    top = lambda v: [(int(js[i]), float(v[i])) for i in np.argsort(-v, kind="stable")[:TOP]]  # noqa: E731
    return {"n": len(js), "why": why, "missing": miss, "new": top(sc), "old": top(f["黑K平均幅度60"][js]) if len(js) else []}


def pending(M: dict, days: dict) -> list[int]:
    N = len(M["days"])
    return [t for t, d in enumerate(M["days"]) if d >= START and t >= 61 and (d not in days or (days[d]["missing"] and t >= N - 5))]


def need(p: Path):
    M, days = load(), (_j(OUT, {}) or {}).get("days") or {}
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    have, add = {(x[0], x[1]) for x in old}, []
    for t in pending(M, days):
        L = lists(M, t)
        for j in sorted({j for k in ("new", "old") for j, _ in L[k]}):
            if (M["days"][t], M["codes"][j]) not in have:
                add.append([M["days"][t], M["codes"][j], round(float(M["C"][t - 1, j]), 4)])
    p.write_text(json.dumps(old + add), encoding="utf-8")
    print(f"偏黑分數並排：多抓 {len(add)} 個股票日")


def stat(days: dict, k: str) -> dict:
    r = [x["ret"] for d in days.values() for x in d[k]]
    s = [x["quoteSlip"] for d in days.values() for x in d[k] if x.get("quoteSlip") is not None]
    v = np.array([sum(x["ret"] for x in d[k]) / TOP for _, d in sorted(days.items())])
    e = np.cumsum(v)
    f = lambda q, nd=3: None if q is None else round(float(q), nd)  # noqa: E731
    return {"n": len(r), "avg": f(np.mean(r)) if r else None, "win": f(np.mean([a > 0 for a in r]) * 100, 1) if r else None, "sumPct": f(e[-1], 2) if len(e) else None,
            "mdd": f((e - np.maximum(np.maximum.accumulate(e), 0)).min(), 2) if len(e) else None, "slip": f(np.mean(s)) if s else None, "slipN": len(s)}


def run(bd: Path, qp: Path | None = None):
    doc = _j(OUT, {}) or {}
    days = doc.setdefault("days", {})
    M, B, Q = load(), R.V.bars_dir(bd), _j(qp, {}) if qp else {}
    for t in pending(M, days):
        d, L = M["days"][t], lists(M, t)
        rec = {"asof": M["days"][t - 1], "pool": L["n"], "why": L["why"], "skip": {}, "missing": [f"因子 {k}" for k in L["missing"]]}
        if M["nosell"][t] is None:
            rec["missing"].append("當天暫停先賣後買名單")
        for k in ("new", "old"):
            rec[k] = []
            for i, (j, s) in enumerate(L[k], 1):
                c = M["codes"][j]
                r = R.replay(M, t, j, B.get(f"{d}|{c}"))
                if r is None:
                    rec["missing"].append(f"{c} 1 分 K")
                elif "skip" in r:
                    rec["skip"][c] = r["skip"]
                else:
                    q = Q.get(f"{d}|{c}") or {}
                    rec[k].append({"code": c, "name": M["names"].get(c, ""), "rank": i, "score": round(s, 6), **{x: r[x] for x in ("at", "px", "outPx", "why", "ret", "stop")},
                                   "quoteSlip": round((r["px"] - q["bid"]) / r["px"] * 100, 3) if q.get("bid") else None})
        rec["missing"] = sorted(set(rec["missing"]))
        if d not in days or len(rec["missing"]) <= len(days[d]["missing"]):
            days[d] = rec
    df = np.array([(sum(x["ret"] for x in r["new"]) - sum(x["ret"] for x in r["old"])) / TOP for _, r in sorted(days.items())])
    doc["summary"] = {"days": len(days), "target": TARGET, "new": stat(days, "new"), "old": stat(days, "old"), "diffPerDay": round(float(df.mean()), 3) if len(df) else None,
                      "diffT": round(float(df.mean() / df.std(ddof=1) * len(df) ** 0.5), 2) if len(df) > 5 and df.std() > 0 else None}
    doc["note"] = ("股性黑K 並排：new＝偏黑分數前 10、old＝照黑K幅度前 10（舊版；兩份都用收盤資料重算，和盤中定案可能差一兩檔）；ret＝每筆淨報酬 %（扣 0.23%＋滑價 0.10%）；"
                   "slip＝估計進場滑價 %；只記錄、不下單、不推播。滿 60 個交易日回研究檢討（規格 docs/research/blackk3_live.md）")
    doc["updatedAt"] = datetime.now(R.TPE).isoformat(timespec="minutes")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
    print(json.dumps(doc["summary"], ensure_ascii=False), {d: r["missing"] for d, r in list(days.items())[-2:]})


def fit():
    from research_blackk3_model import DEF, FEAT, cur, ranks
    x = cur()
    dy = sorted(x.d.unique())[-DEF["win"]:]
    x = x[x.d.isin(dy)]
    y = x.S.clip(-.075, .10)
    y = (y - y.groupby(x.d).transform("mean")).values
    A, ok = ranks(x, FEAT), ~np.isnan(y)
    b = np.linalg.solve(A[ok].T @ A[ok] + DEF["ridge"] * np.eye(len(FEAT)), A[ok].T @ y[ok])
    MODEL.write_text(json.dumps({"note": "偏黑分數固定權重；最近 500 個交易日訂的，2026-12-29 起 60 個交易日內不改", "from": dy[0], "to": dy[-1], "n": int(ok.sum()),
                                 "weights": {f: round(float(v), 6) for f, v in zip(FEAT, b)}}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(MODEL.read_text(encoding="utf-8"))


def check():
    from research_blackk3_model import cur
    M, x, W = load(), cur(), json.loads(MODEL.read_text(encoding="utf-8"))["weights"]
    ci, res, cor = {c: j for j, c in enumerate(M["codes"])}, [], {k: [] for k in W}
    for t in range(62, len(M["days"])):
        g = x[x.d == M["days"][t]]
        if len(g) < 5:
            continue
        L = lists(M, t)
        pool, f = feats(M, t - 1)
        a = {M["codes"][j] for j in np.flatnonzero(pool) if not block(M, t, j)}
        s = sum(w * rank(g[k].values.astype(float)) for k, w in W.items())
        n1, n0 = set(g.c.values[np.argsort(-s)[:TOP]]), set(g.nlargest(TOP, "黑K平均幅度60").c)
        res.append([len(a), len(g), len(a & set(g.c)), len(n1), len(n1 & {M["codes"][j] for j, _ in L["new"]}), len(n0), len(n0 & {M["codes"][j] for j, _ in L["old"]})])
        js = [ci[c] for c in g.c if c in ci]
        for k in W:
            u, v = f[k][js], g[k].values[[c in ci for c in g.c]].astype(float)
            q = np.isfinite(u) & np.isfinite(v)
            if q.sum() >= 5 and u[q].std() > 0 and v[q].std() > 0:
                cor[k].append(np.corrcoef(rank(u[q]), rank(v[q]))[0, 1])
    r = np.array(res)
    z = r.sum(0)
    print(f"{len(r)} 天；股池 即時 {z[0]}、研究 {z[1]}、共同 {z[2]}；新名單重疊 {z[4]}/{z[3]}；舊名單重疊 {z[6]}/{z[5]}")
    print({k: round(float(np.mean(v)), 3) for k, v in cor.items() if v})


if __name__ == "__main__":
    a = sys.argv
    {"need": lambda: need(Path(a[2])), "run": lambda: run(Path(a[2]), Path(a[3]) if len(a) > 3 else None), "fit": fit, "check": check}[a[1]]()
