#!/usr/bin/env python3
"""
現行黑K／當沖放空策略的重疊率，以及「越多策略選到同一檔是否越好」（2026-12-25 使用者提問；只評估，不改任何上線設定、不下單）

跑之前寫死（2026-12-25）：
  策略：A 股性黑K、B 弱勢股急漲、L 漲停隔日黑K、G 85g、W 空族群弱勢、F 高當沖比、X 散戶擁擠力竭（盤中）；D 除權息黑K、E 狂歡開盤放空只比重疊
  「名單」＝前一晚符合條件；「成交」＝隔天開盤條件也過、實際會做的（A、B 是定案的前 10 檔；條件口徑則是全部符合的）
  共識數＝同一天同一檔被 A B L G W F 幾個策略選到（X 是盤中才知道，另外看）
  比較用同一個口徑：T+1 09:05 放空、收盤補、停損昨收 +7.5%、成本 0.23%；共識的效果要扣掉「同一天」和「同波動」才算數
  主要期間 2022 起（漲停分點 2022 起才有）；分段 2022-23、2024、2025 起
用法：python scripts/research_blackk_overlap.py pre_scorecard、pre_exhaust、pre_divid、dump（Actions，要 yahoo_adj，四次分開跑）｜m1（本機）
輸出：data/research/blackk2/overlap_signals.json.gz、overlap_need_1m.json、overlap.json
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "blackk2"
SIG = OUTD / "overlap_signals.json.gz"


def pre(which):
    """各策略的訊號（分開跑：日線、1 分 K 同時載入會把 Actions 的記憶體用完）→ /tmp/ov_*.json，每列 [交易日, 代號, 策略, 1 名單／4 成交, 早盤力竭報酬%]"""
    import research_scorecard as S
    out, since = [], {}
    if which == "scorecard":
        P = S.params()
        lu, since["L"] = S.sig_lulock(P)
        df, since["F"] = S.sig_dtfade(P)
        for k, sg in (("G", S.sig_g85(P)), ("W", S.sig_gweak(P)), ("L", lu), ("F", df)):
            for t, c, i, lo, hi in sg:
                d = S.px()[c]
                out.append((d[i + 1][0], c, k, 4 if S.short(d, i, lo, hi) else 1, None))
    elif which == "exhaust":
        out = [(d, c, "X", 4, r) for d, c, r, _ in S.exhaust_trades()] + [(d, c, "X", 1, None) for d, c in S.EX_SEEN]
        since["X"] = min(x[0] for x in out)
    else:
        for k, fn in (("D", lambda: [(x["path"][0][0], x["code"]) for x in S.exdiv_trades()]), ("E", lambda: [(x[0], x[1]) for x in S.euphoria_trades()])):
            xs = fn()
            since[k] = min(x[0] for x in xs)
            out += [(d, c, k, 4, None) for d, c in xs]
    Path(f"/tmp/ov_{which}.json").write_text(json.dumps({"since": since, "put": out}))
    print(which, len(out), since, flush=True)


def dump():
    import research_blackk2 as K
    G, N, PH, b = K.G, K.N, K.PH, K.b
    F, ci = N.feats(), {c: j for j, c in enumerate(G["codes"])}
    R0, _ = K.gross(("prev", K.STOP), "short")
    pm = N.prev(K.pool(5e7)) & K.tradable() & np.isfinite(R0)
    vol = N.prev(K.amp("abs", 60))
    t0 = G["di"][next(d for d in G["days"] if d >= K.START)]
    ctl, pool = np.full(R0.shape, np.nan), np.full(len(G["days"]), np.nan)
    volq = np.full(R0.shape, np.nan)
    for t in range(t0, len(G["days"])):          # 同一天、同波動（20 組）的股池平均：對照組
        js = np.flatnonzero(pm[t] & np.isfinite(vol[t]))
        if len(js) < 50:
            continue
        pool[t] = R0[t, js].mean()
        cut = np.quantile(vol[t, js], np.arange(1, 20) / 20)
        q = np.searchsorted(cut, vol[t, js])
        m = np.array([R0[t, js[q == g]].mean() if (q == g).any() else np.nan for g in range(20)])
        ok = np.isfinite(vol[t])
        qq = np.searchsorted(cut, vol[t, ok])
        ctl[t, ok], volq[t, ok] = m[qq], qq
    flags: dict = {}

    def put(d, c, k, v):
        if d >= K.START and c in ci and d in G["di"]:
            f = flags.setdefault((d, c), {})
            f[k] = max(f.get(k, 0), v)
    for k in "AB":                               # 1 前一晚符合、2 前一晚前 20 檔、3 隔天條件也過、4 定案前 10 檔
        s, z = K.sig(k, K.DEF[k])
        s, z = N.prev(s), N.prev(z)
        ok = K.trade_mask(k, K.DEF[k])[0] & np.isfinite(R0)
        for t in range(t0, len(G["days"]) - 1):
            js = np.flatnonzero(s[t])
            js = js[np.argsort(-z[t, js], kind="stable")]
            n = 0
            for r, j in enumerate(js):
                v = 2 if r < 20 else 1
                if ok[t, j]:
                    n += 1
                    v = 4 if n <= 10 else 3
                put(G["days"][t], G["codes"][j], k, v)
    since, exr = {}, {}
    for w in ("scorecard", "exhaust", "divid"):
        x = json.loads(Path(f"/tmp/ov_{w}.json").read_text())
        since.update(x["since"])
        for d, c, k, v, r in x["put"]:
            put(d, c, k, v)
            if r is not None:
                exr[(d, c)] = r
    VAL, dtr, r20, red = N.prev(G["VAL"]), N.prev(PH.dt_ratio()), N.prev(F["r20"]), N.prev(K.body())
    rT, luT = N.prev(K.ret1()), N.prev(b(G["C"] >= F["lu"] - 1e-9))
    f_ = lambda v, n=4: None if not np.isfinite(v) else round(float(v), n)  # noqa: E731
    have, need, rows = set(), [], []
    for f in sorted((ROOT / "data/research/intraday_1m").glob("*.json.gz")):
        have |= set(json.loads(gzip.decompress(f.read_bytes())))
    for (d, c), fl in sorted(flags.items()):
        t, j = G["di"][d], ci[c]
        rows.append([d, c, fl] + [f_(G[q][t, j]) for q in ("REF", "O", "H", "L", "C")]
                    + [f_(VAL[t, j] / 1e8, 2), f_(dtr[t, j], 3), f_(r20[t, j]), f_(red[t, j]), f_(rT[t, j]), int(luT[t, j]), f_(vol[t, j], 5),
                       f_(volq[t, j], 0), f_(R0[t, j], 5), f_(ctl[t, j], 5), int(K.tradable()[t, j]), f_(exr.get((d, c), np.nan), 3)])
        if d >= "2022-01-01" and f"{d}|{c}" not in have and any(v >= 3 for k, v in fl.items() if k in "ABLGWF") and t:
            need.append([d, c, f_(G["C"][t - 1, j])])
    cols = "d c fl REF O H L C val dtr r20 redT rT luT vol volq R ctl trd exr".split()
    X = {"cols": cols, "since": since, "last": G["days"][-1], "days": G["days"][t0:], "pool": [f_(x, 5) for x in pool[t0:]], "tw": [f_(x, 2) for x in G["TW"][t0:]],
         "rows": rows}
    SIG.write_bytes(gzip.compress(json.dumps(X, ensure_ascii=False, separators=(",", ":")).encode()))
    (OUTD / "overlap_need_1m.json").write_text(json.dumps(sorted(need, reverse=True), separators=(",", ":")), encoding="utf-8")
    print("列數", len(rows), "since", since, "缺 1 分 K（2022 起、隔天條件過）", len(need), flush=True)


# ------------------------------------------------------------------ 分析（本機，1 分 K）
S7, NM = "ABLGWFX", {"A": "股性黑K", "B": "弱勢股急漲", "L": "漲停隔日黑K", "G": "85g", "W": "空族群弱勢", "F": "高當沖比", "X": "散戶擁擠力竭", "D": "除權息黑K", "E": "狂歡開盤放空"}
CORE, COST, STOP = "ABLGWF", 0.0023, 0.075
OWN = {"A": 5, "B": 5, "L": 5, "G": 5, "W": 20, "F": 0}       # 各策略上線的進場分鐘
FROM = "2022-01-01"
PARTS = (("2022-23", "2022-01-01", "2023-12-31"), ("2024", "2024-01-01", "2024-12-31"), ("2025+", "2025-01-01", "2099"))


def bars_of(want):
    from concurrent.futures import ProcessPoolExecutor
    fs = [str(f) for f in sorted((ROOT / "data/research/intraday_1m").glob("*.json.gz")) if f.name[:7] >= "2020-06"]
    out = {}
    with ProcessPoolExecutor(4) as ex:
        for x in ex.map(_bars, fs, [{w for w in want if w[:7] == Path(f).name[:7]} for f in fs]):
            out.update(x)
    return out


def _bars(f, want):
    return {k: np.array(v[1], float) for k, v in json.loads(gzip.decompress(Path(f).read_bytes())).items() if k in want and v and v[1] and v[1][0][0] == 0}


def short_at(r, a, m, stop=STOP, entry_stop=None, exit_m=None, high=False):
    """09:m 放空（那根 1 分 K 開盤價）；回傳毛報酬，不能做＝None。r：訊號列（dict）；a：1 分 K 萬分比"""
    q = r["O"] / (1 + a[0, 1] / 1e4)
    p = q * (1 + a[:, 1:5] / 1e4)
    i = int(np.searchsorted(a[:, 0], m))
    if i >= len(a) or a[i, 0] > m + 2:
        return None
    ent, sp = p[i, 0], r["REF"] * (1 + stop)
    if (i and p[:i, 1].max() >= sp) or ent >= sp:
        return None
    if entry_stop:
        sp = min(sp, ent * (1 + entry_stop))
    z = len(a) if exit_m is None else int(np.searchsorted(a[:, 0], exit_m))
    h = np.flatnonzero(p[i:z, 1] >= sp)
    if len(h):
        j = i + int(h[0])
        return -((p[j, 1] if high else max(sp, p[j, 0] if j > i else sp)) / ent - 1)
    return -((r["C"] if z >= len(a) else p[z, 0]) / ent - 1)


def load():
    import pandas as pd
    X = json.loads(gzip.decompress(SIG.read_bytes()))
    D = pd.DataFrame(X["rows"], columns=X["cols"])
    for k in NM:
        D[k] = [f.get(k, 0) for f in D["fl"]]
    D = D[(D.d >= "2020-06-01") & D.O.notna() & D.REF.notna()].reset_index(drop=True)
    B = bars_of(set(D.d + "|" + D.c))
    rows = D.to_dict("records")
    for m in (0, 5, 20):
        D[f"r{m}"] = [np.nan if (a := B.get(r["d"] + "|" + r["c"])) is None or (x := short_at(r, a, m)) is None else x for r in rows]
    D["bar"] = [(r["d"] + "|" + r["c"]) in B for r in rows]
    # 高價股、壞資料：和 research_blackk2 同一套條件（R 有值才算能做）
    D["ok"] = D.R.notna()
    return X, D, B


if __name__ == "__main__":
    for a in sys.argv[1:]:
        pre(a[4:]) if a.startswith("pre_") else globals()[a]()
