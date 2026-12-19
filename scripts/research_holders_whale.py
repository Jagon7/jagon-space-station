#!/usr/bin/env python3
"""
大戶買組（集保股權分散表，400 張以上大戶週增）做成策略（2026-12-19 使用者：「試著做成策略」；籌碼透視鏡 PR 460 的成績單只有 9 週）

資料：
  集保「股權分散表查詢」qryStock 只提供最近約 1 年的週別（官方網頁下拉選單），開放資料只有最新一週 → 公開資料最多約 52 週。
  更長的歷史（FinMind 等）要付費或帳號，不用（不爬付費內容）→ 樣本只有約 1 年，結論要保守。
  python scripts/research_holders_whale.py fetch [--minutes 280] [--top 300]
    → data/research/holders_hist/<資料日>.json.gz：{代號: [股東人數, 千張%, 400張以上%, 50張以下%, 千張人數, 集保總股數]}
       每週抓「當週」20 日均成交值前 --top 名（用當時的成交值，不是今天的，避免前視）；data/holders 已有的直接併入（沒有總股數）
  python scripts/research_holders_whale.py → 8 步驗證、docs/research/sw_holders_whale.md

策略（看結果前寫死，Spec）：
  股池：當週 20 日均成交值前 300 名、收盤 ≥ 10 元、兩週都有集保資料；總股數變 > 1%（增減資）剔除
  訊號：資料日 t（週五）大戶（400 張以上）持股比例比上週增 ≥ th 百分點，依增幅排序取前 k 檔，加上過濾 filt
  進場：資料日之後第一個交易日開盤買（集保週五晚上公布）；開盤漲停買不到
  出場：持有 H 個交易日收盤賣；不設停損（另測 −10%）
  資金：k 格等權（N＝k），複利
  樣本內 ≤ 2026-06-30，樣本外 2026-07-01 起（約各半）
"""
from __future__ import annotations

import gzip
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

HIST = ROOT / "data" / "research" / "holders_hist"
OLD = ROOT / "data" / "holders"

FILTS = ("none", "streak", "k1000", "retail", "holders", "flat", "streak_flat")
FILT_NAME = {"none": "無", "streak": "續買（上週也增）", "k1000": "千張同步（千張增 ≥ 0.5pp）", "retail": "散戶減（50 張以下比例減）",
             "holders": "股東人數減", "flat": "價沒漲（資料週漲幅 ≤ 0）", "streak_flat": "續買＋價沒漲"}


# ---------------- 抓資料 ----------------

def _load_week(d: str) -> dict:
    p = HIST / f"{d}.json.gz"
    try:
        return json.loads(gzip.decompress(p.read_bytes()))
    except (OSError, ValueError):
        return {}


def _save_week(d: str, doc: dict):
    HIST.mkdir(parents=True, exist_ok=True)
    (HIST / f"{d}.json.gz").write_bytes(gzip.compress(json.dumps(doc, separators=(",", ":")).encode(), mtime=0))


def fetch(minutes: float, top: int):
    import fetch_holders as FH
    import research_newstrat_lib as N
    G = N.G
    F = N.feats()
    deadline = time.time() + minutes * 60
    tok, dates = FH.qry_session()
    state = {"tok": tok, "first": dates[0] if dates else ""}
    print(f"集保可查週別 {len(dates)} 週：{dates[-1] if dates else '—'}～{dates[0] if dates else '—'}", flush=True)
    n = 0
    for week in dates:
        d = f"{week[:4]}-{week[4:6]}-{week[6:]}"
        t = max((i for i, x in enumerate(G["days"]) if x <= d), default=None)
        if t is None:
            continue
        v20 = np.nan_to_num(F["val20"][t], nan=0.0)
        codes = [G["codes"][j] for j in np.argsort(-v20)[:top]]
        doc = _load_week(d)
        old = json.loads((OLD / f"{d}.json").read_text(encoding="utf-8")) if (OLD / f"{d}.json").exists() else {}
        for c in codes:
            if c not in doc and c in old:
                doc[c] = old[c] + [None]
        todo = [c for c in codes if c not in doc]
        k = 0
        for c in todo:
            if time.time() > deadline:
                break
            lv = FH.qry(c, week, state, raw=True)
            if lv:
                s = FH.summarize({kk: (x[0], x[2]) for kk, x in lv.items()})
                doc[c] = s + [int(lv.get(17, (0, 0, 0))[1])]
                k += 1
                n += 1
                if k % 50 == 0:
                    _save_week(d, doc)
            time.sleep(0.6)
        _save_week(d, doc)
        print(f"  {d}：本次抓 {k} 檔、共 {len(doc)} 檔（還缺 {len([c for c in codes if c not in doc])}）", flush=True)
        if time.time() > deadline:
            print("時間到，下次接著抓", flush=True)
            break
    print(f"本次共抓 {n} 筆", flush=True)


# ---------------- 回測 ----------------

def weeks():
    """{資料日: {代號: [股東人數, 千張%, 400%, 50張以下%, 千張人數, 總股數或 None]}}；歷史檔優先，再併 data/holders"""
    out = {}
    for p in sorted(HIST.glob("*.json.gz")):
        out[p.name[:10]] = _load_week(p.name[:10])
    for p in sorted(OLD.glob("20*.json")):
        d = p.stem
        doc = json.loads(p.read_text(encoding="utf-8"))
        cur = out.setdefault(d, {})
        for c, v in doc.items():
            if c not in cur:
                cur[c] = list(v) + [None]
    return {d: v for d, v in sorted(out.items()) if v}


_SIG = {}


def build(p):
    """sig[t,j]、score[t,j]：t＝資料日（或之前最後一個交易日）收盤成立 → t+1 開盤買"""
    import research_newstrat_lib as N
    G = N.G
    F = N.feats()
    key = (p["th"], p["filt"], p.get("top", 300))
    if key in _SIG:
        return _SIG[key]
    W = weeks()
    ds = list(W)
    ci = {c: j for j, c in enumerate(G["codes"])}
    T, S_ = len(G["days"]), len(G["codes"])
    sig = np.zeros((T, S_), bool)
    score = np.full((T, S_), -np.inf)
    info = {}
    for a in range(1, len(ds)):
        d, pd = ds[a], ds[a - 1]
        t = max((i for i, x in enumerate(G["days"]) if x <= d), default=None)
        if t is None or t + 1 >= T:
            continue
        ppd = ds[a - 2] if a >= 2 else None
        v20 = np.nan_to_num(F["val20"][t], nan=0.0)
        uni = set(np.argsort(-v20)[:p.get("top", 300)].tolist())
        cur, prv, pp = W[d], W[pd], (W[ppd] if ppd else {})
        tp = max((i for i, x in enumerate(G["days"]) if x <= pd), default=None)
        for c, x in cur.items():
            j = ci.get(c)
            y = prv.get(c)
            if j is None or j not in uni or not y or G["C"][t, j] < 10 or G["BAD"][t, j]:
                continue
            if not x[0] or not y[0] or x[0] < 10 or y[0] < 10 or max(x[0], y[0]) / min(x[0], y[0]) > 10:
                continue
            if x[5] and y[5] and abs(x[5] / y[5] - 1) > 0.01:
                continue   # 增減資
            d400 = x[2] - y[2]
            if d400 < p["th"]:
                continue
            z = pp.get(c)
            prev400 = (y[2] - z[2]) if z else None
            wk = (G["A"][t, j] / G["A"][tp, j] - 1) if tp is not None and G["A"][tp, j] > 0 else np.nan
            f = p["filt"]
            ok = {"none": True, "streak": prev400 is not None and prev400 > 0, "k1000": x[1] - y[1] >= 0.5,
                  "retail": x[3] < y[3], "holders": x[0] < y[0], "flat": np.isfinite(wk) and wk <= 0,
                  "streak_flat": prev400 is not None and prev400 > 0 and np.isfinite(wk) and wk <= 0}[f]
            if not ok:
                continue
            sig[t, j] = True
            score[t, j] = d400
            info[(t, j)] = d400
    _SIG[key] = (sig, score)
    return sig, score


def run(p, cost_mult=1.0, seed=None, stop=None):
    import research_newstrat_lib as N
    sig, score = build(p)
    W = list(weeks())
    start = W[1] if len(W) > 1 else "2025-01-01"
    return N.sw_sim(sig, score, H=p["H"], N=p["k"], cost_mult=cost_mult, start=start, seed=seed, stop=stop)


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        mins = float(sys.argv[sys.argv.index("--minutes") + 1]) if "--minutes" in sys.argv else 280
        top = int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 300
        fetch(mins, top)
        return
    import research_newstrat_lib as N
    from bt import Spec
    from bt import validate as V
    W = weeks()
    ds = list(W)
    cover = {d: len(v) for d, v in W.items()}
    print("週別與檔數：", cover, flush=True)
    SPEC = Spec(
        id="sw_holders_whale", name="大戶買組（集保 400 張以上大戶週增）", kind="swing",
        idea="集保股權分散表每週五公布：400 張以上的大戶這週持股比例大增的股票，下週一開盤買、抱一段時間。籌碼透視鏡的「大戶買組」。",
        economics="假設大戶（主力、投信、內部人）資訊比較多，持續吃貨的股票之後會漲，散戶慢一步。會失效的情況：大戶增加只是 ETF 申購、"
                  "法人被動買、或是市場派拉高出貨前的換手；集保資料一週一次、週五才公布，消息早就反映在價格。",
        hypothesis="大戶持股週增最多的股票，下一段時間報酬高於同樣流動性的隨機股票",
        universe="當週 20 日均成交值前 300 名、收盤 ≥ 10 元、兩週都有集保資料、集保總股數變動 ≤ 1%",
        entry="資料日（週五）大戶比例增 ≥ th pp，依增幅取前 k 檔（加過濾 filt），下一個交易日開盤買",
        exit="持有 H 個交易日收盤賣", stop="不停損（另測 −10%）", sizing="k 格等權、複利",
        execution="集保週五晚上公布 → 下一個交易日開盤成交；開盤漲停買不到；跌停賣不掉順延",
        data=["集保股權分散表 qryStock（公開，最近約 52 週）＋ data/holders", "data/research/yahoo_adj（還原日線）"],
        start=ds[1] if len(ds) > 1 else "2025-12-01", is_end="2026-06-30",
        params={"k": 10, "th": 1.0, "filt": "none", "H": 5, "top": 300},
        grid={"k": [5, 10, 20], "th": [0.5, 1.0, 2.0], "H": [5, 10, 20], "filt": list(FILTS)},
        cost="stock_swing", capital_note="k 格等權（預設 10 格），每週最多換一次", script="scripts/research_holders_whale.py")
    p = SPEC.params
    # 樣本內挑參數（寫死的選法：樣本內夏普最高；組合 3×3×3×7＝189）
    rows = []
    for k in (5, 10, 20):
        for th in (0.5, 1.0, 2.0):
            for H in (5, 10, 20):
                for f in FILTS:
                    q = {**p, "k": k, "th": th, "H": H, "filt": f}
                    r = run(q)
                    a = V.metrics(r, SPEC.start, SPEC.is_end) or {}
                    b = V.metrics(r, "2026-07-01") or {}
                    m = V.metrics(r) or {}
                    rows.append({"p": q, "is": a.get("sharpe"), "oos": b.get("sharpe"), "all": m.get("sharpe"),
                                 "isN": (a.get("trades") or {}).get("n"), "oosN": (b.get("trades") or {}).get("n"),
                                 "isAvg": (a.get("trades") or {}).get("avg"), "oosAvg": (b.get("trades") or {}).get("avg"),
                                 "isWin": (a.get("trades") or {}).get("win"), "oosWin": (b.get("trades") or {}).get("win"),
                                 "mdd": m.get("mdd")})
    good = [r for r in rows if r["is"] is not None and (r["isN"] or 0) >= 20]
    good.sort(key=lambda r: -r["is"])
    if good:
        SPEC.params = good[0]["p"]
    (ROOT / "data" / "research" / "holders_whale_grid.json").write_text(json.dumps({"cover": cover, "rows": rows}, ensure_ascii=False, default=float), encoding="utf-8")
    f2 = lambda x, n=2: "—" if x is None else f"{x:+.{n}f}"  # noqa: E731
    top10 = "\n".join(f"| k {r['p']['k']}、th {r['p']['th']}、H {r['p']['H']}、{FILT_NAME[r['p']['filt']]} | {r['isN']}／{f2(r['isAvg'])}%／{f2(r['isWin'], 0)}%／{f2(r['is'])} | "
                      f"{r['oosN']}／{f2(r['oosAvg'])}%／{f2(r['oosWin'], 0)}%／{f2(r['oos'])} | {f2(r['mdd'], 1)}% |" for r in good[:10])
    base = run({**p, "k": 10, "th": 1.0, "H": 5, "filt": "none"})
    m_stop = N.quick(run(SPEC.params, stop=0.10), "停損 −10%")
    m_lens = N.quick(run({**SPEC.params, "k": 50, "th": 0.0, "H": 5, "filt": "none"}), "籌碼透視鏡原版：週增前 50、抱 1 週")
    m_base = N.quick(base, "預設：前 10、≥ 1pp、抱 5 天")
    fm = lambda m: f"夏普 {m.get('sharpe') or 0:.2f}、每筆 {(m.get('trades') or {}).get('avg') or 0:+.2f}%、勝率 {(m.get('trades') or {}).get('win') or 0:.0f}%、DD {m.get('mdd') or 0:.1f}%"  # noqa: E731
    texts = {"conclusion": "（見下方；樣本只有約 1 年）",
             "opt": [("檔數 k、門檻 th、持有 H、過濾 filt（已測，189 組，樣本內挑）", "見下方表"),
                     ("籌碼透視鏡原版：週增前 50、抱 1 週（已測）", fm(m_lens)), ("預設：前 10、≥ 1pp、抱 5 天（已測）", fm(m_base)),
                     ("停損 −10%（已測）", fm(m_stop)), ("股池改全市場（未測，2026-10 前只有前 300～600 名的資料）", "未測"),
                     ("搭配法人買超", "未測"), ("搭配月營收", "未測"), ("大盤濾網", "未測"), ("賣組放空", "未測"), ("中大戶升格（要分級資料，2026-12-18 起才有）", "未測")],
             "app": "（待結論）",
             "extra_md": "## 參數組合（樣本內夏普前 10；樣本內 ≤ 2026-06-30，至少 20 筆）\n\n| 組合 | 樣本內 筆數／每筆／勝率／夏普 | 樣本外 筆數／每筆／勝率／夏普 | 全期 DD |\n|---|---|---|---|\n" + top10
                         + "\n\n資料週別與檔數：" + "、".join(f"{d} {n}" for d, n in cover.items())}
    N.main_for(SPEC, run, texts, N.data_check_px,
               "只有現在還掛牌的股票（沒有下市股價格）；集保資料只抓每週成交值前 300 名（用當時成交值選）；公開集保歷史只有約 52 週", walk=False)


if __name__ == "__main__":
    main()
