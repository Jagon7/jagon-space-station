#!/usr/bin/env python3
"""
當沖進場優化（research_dtentry.py）的前置資料：把 13 個現行當沖策略 2020-06 起的訊號補上日線價格、大盤與類股特徵，並列出缺的 1 分 K
  events  四個開盤事件策略（除息日放空、狂歡開盤、恐慌開盤、連跌開低掛單）用各自研究程式的 run(SPEC.params) 取逐筆 → /tmp/dtentry_ev.json
  feat    全部訊號 → data/research/dtentry/feat.json.gz、need_1m.json（要 yahoo_adj，只有 Actions 有）
時點：T＝訊號日（收盤後知道的），t＝T+1 交易日。欄位名「今開」開頭的 09:00 開盤後才知道，其他都是前一天收盤就知道
類股兩種：K＝每月初用過去 120 天扣掉大盤後的日報酬相關找最像的 10 檔（只用當時資料）；M＝config/main_business.json 主要業務（現在的分類，有後見偏差，當對照）
用法：python scripts/research_dtentry_pre.py events；python scripts/research_dtentry_pre.py feat（分開跑，記憶體）
"""
from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUTD = ROOT / "data" / "research" / "dtentry"
EV, FROM, PEERS, WIN = Path("/tmp/dtentry_ev.json"), "2020-06-01", 10, 120


def events():
    import research_dt_euphoria as E
    import research_dt_exday as D
    import research_dt_margincall_pre as M
    import research_dt_panic as P
    out = {}
    for k, m in (("D", D), ("E", E), ("P", P), ("M", M)):
        r = m.run(m.SPEC.params)
        out[k] = [[x["in"], x["code"]] for x in r.trades if x["in"] >= FROM]
        print(k, len(r.trades), "2020-06 起", len(out[k]), flush=True)
    EV.write_text(json.dumps(out))


def feat():
    import research_newstrat_lib as N
    import theme_groups as tg
    G, F = N.G, N.feats()
    days, codes, di = G["days"], G["codes"], G["di"]
    ci = {c: j for j, c in enumerate(codes)}
    base = json.loads(gzip.decompress((OUTD / "base.json.gz").read_bytes()))
    base.update(json.loads(EV.read_text()))
    want: dict = {}
    for k, v in base.items():
        for d, c in v:
            if d in di and c in ci and di[d] > 260:
                want.setdefault((d, c), []).append(k)
    O, C, REF, BAD = G["O"], G["C"], G["REF"], G["BAD"]
    liq = np.nan_to_num(F["val20"]) >= 5e7
    with np.errstate(invalid="ignore", divide="ignore"):
        r1 = np.where(BAD, np.nan, F["r1"])
        body = np.where(BAD, np.nan, C / O - 1)
        gap = np.where(BAD, np.nan, O / REF - 1)
    nan = lambda f, x, **k: float(f(x, **k)) if np.isfinite(x).any() else np.nan  # noqa: E731
    tw, otc = G["TW"], G["OTC"]
    ma = {n: N.P.ma1(tw, n) for n in (5, 20, 60)}
    f_ = lambda v, n=5: None if v is None or not np.isfinite(v) else round(float(v), n)  # noqa: E731
    main_of, mem = {}, {}
    for g, cs in tg.main_groups().items():
        js = np.array([ci[c] for c in cs if c in ci])
        mem[g] = js
        for j in js:
            main_of[int(j)] = g
    t0 = di[next(d for d in days if d >= FROM)]
    mk = {}
    for t in range(t0, len(days)):
        T, u = t - 1, liq[t - 1]
        mk[days[t]] = {"加權1日": f_(tw[T] / tw[T - 1] - 1), "櫃買1日": f_(otc[T] / otc[T - 1] - 1), "加權5日": f_(tw[T] / tw[T - 5] - 1), "加權20日": f_(tw[T] / tw[T - 20] - 1),
                       **{f"加權離{n}日線": f_(tw[T] / ma[n][T] - 1) for n in ma}, "加權收": f_(tw[T], 2), "加權今收": f_(tw[t], 2),
                       "上漲家數比": f_(nan(np.nanmean, np.where(np.isfinite(r1[T, u]), r1[T, u] > 0, np.nan))), "股池1日": f_(nan(np.nanmean, r1[T, u])), "股池實體1日": f_(nan(np.nanmean, body[T, u])),
                       "今開股池跳空": f_(nan(np.nanmean, gap[t, u])), "今開高2%比": f_(nan(np.nanmean, np.where(np.isfinite(gap[t, u]), gap[t, u] >= .02, np.nan))),
                       "結果股池實體": f_(nan(np.nanmean, body[t, u]))}          # 「結果」＝當天收盤才知道，只當對照，不能當條件
    with np.errstate(invalid="ignore"):
        ex = r1 - np.nanmean(np.where(liq, r1, np.nan), axis=1, keepdims=True)
    have = set()
    for f in sorted((ROOT / "data/research/intraday_1m").glob("*.json.gz")):
        have |= set(json.loads(gzip.decompress(f.read_bytes())))
    rows, need, peers, ym = [], [], {}, ""
    X = None
    for (d, c), ks in sorted(want.items()):
        t, j = di[d], ci[c]
        T = t - 1
        if d[:7] != ym:                                   # 每月初重算相關（只用上個月底以前 120 天）
            ym, peers = d[:7], {}
            m0 = next(i for i in range(t, 0, -1) if days[i - 1][:7] != ym)
            w = ex[m0 - WIN:m0]
            ok = (np.isfinite(w).sum(0) >= WIN * .9) & liq[m0 - 1]
            X = np.where(np.isfinite(w), w, 0.0)
            X = (X - X.mean(0)) / np.maximum(X.std(0), 1e-9)
            X[:, ~ok] = 0
        if j not in peers:
            q = X.T @ X[:, j] / WIN
            q[j] = -9
            p = np.argsort(-q, kind="stable")[:PEERS]
            peers[j] = p[q[p] > .1]
        o = {}
        for lab, js in (("K", peers[j]), ("M", np.array([x for x in mem.get(main_of.get(j), []) if x != j and liq[T, x]], int))):
            if len(js) < 3:
                continue
            o |= {f"{lab}類股1日": f_(nan(np.nanmean, r1[T, js])), f"{lab}類股5日": f_(nan(np.nanmean, G["A"][T, js] / G["A"][T - 5, js] - 1)),
                  f"{lab}類股實體": f_(nan(np.nanmean, body[T, js])), f"{lab}類股上漲比": f_(nan(np.nanmean, np.where(np.isfinite(r1[T, js]), r1[T, js] > 0, np.nan))),
                  f"今開{lab}類股跳空": f_(nan(np.nanmean, gap[t, js])), f"結果{lab}類股實體": f_(nan(np.nanmean, body[t, js]))}
        ma20 = F["ma20"][T, j]
        rows.append([d, c, "".join(ks), *[f_(G[q][t, j], 4) for q in ("REF", "O", "H", "L", "C")], main_of.get(j), f_(F["val20"][T, j] / 1e8, 2), f_(G["VAL"][T, j] / 1e8, 2),
                     f_(r1[T, j]), f_(F["r5"][T, j]), f_(F["r20"][T, j]), f_(body[T, j]), f_(G["A"][T, j] / ma20 - 1), f_(G["V"][T, j] / F["v20"][T, j], 3),
                     f_(nan(np.nanmean, np.abs(r1[T - 19:T + 1, j]))), int(bool(BAD[t, j])), o])
        if f"{d}|{c}" not in have and not BAD[t, j]:
            need.append([d, c, f_(C[T, j], 4)])
    cols = "d c ks REF O H L C 主業 量20 成交值 個股1日 個股5日 個股20日 個股實體 離20日線 量比 波動 BAD 類".split()
    (OUTD / "feat.json.gz").write_bytes(gzip.compress(json.dumps({"cols": cols, "mk": mk, "events": json.loads(EV.read_text()), "last": days[-1], "rows": rows}, ensure_ascii=False, separators=(",", ":")).encode()))
    (OUTD / "need_1m.json").write_text(json.dumps(sorted(need, reverse=True), separators=(",", ":")), encoding="utf-8")
    print("列", len(rows), "缺 1 分 K", len(need), "最後一天", days[-1], flush=True)


if __name__ == "__main__":
    {"events": events, "feat": feat}[sys.argv[1]]()
