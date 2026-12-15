#!/usr/bin/env python3
"""
每日策略想法 2026-12-16（研究聊天室，凌晨排程）：3 個當沖＋3 個波段，照 docs/BACKTEST_SOP.md 跑八步驗證
  dt1  尾盤急拉（13:00→收盤漲 ≥ tail、沒收漲停）隔天開盤放空、收盤回補（1 分 K，2020-03 起）
  dt2  ADR 隔夜錯價：台積電／聯電／日月光／中華電開盤跳空和 ADR 隱含跳空差太多 → 09:02 進場賭收斂（1 分 K，2024 起）
  dt3  大盤出貨日（成交值爆量、加權收黑）隔天開盤放空近 20 天最強的熱門股
  sw1  快速填息：除權息後 win 天內收盤回到除權息前收盤 → 隔天開盤買、抱 H 天
  sw2  台幣急升值（20 天升 ≥ fx）時買成交值前 10 大、抱 H 天
  sw3  股價在一年低點附近、月營收連 2 個月年增 ≥ g（低檔高成長）→ 10 日後買、抱 H 天
用法：python scripts/research_ideas_20261216.py dt1|dt2|dt3|sw1|sw2|sw3
結果：data/research/ideas/20261216.json（每個想法一個鍵；八步驗證、變體、案例、bt.report 產生的報告文字）
個股日線 yahoo_adj 只在 Actions 快取裡；沙盒只能用假資料試跑（假資料結果不能用）
"""
from __future__ import annotations

import glob
import gzip
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261215 as I15  # noqa: E402  （共用：除權息日偵測、月營收年增、_summ、_cases）
import research_newstrat_lib as N  # noqa: E402
from bt import Result, Spec, costs, report, run_pipeline  # noqa: E402

G = N.G
DATE = "20261216"
OUT = N.P.DATA / "research" / "ideas" / f"{DATE}.json"
SCRIPT = f"scripts/research_ideas_{DATE}.py"


def _save(key: str, obj: dict):
    OUT.parent.mkdir(parents=True, exist_ok=True)
    doc = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    doc[key] = obj
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("→", OUT, key)


def go(key: str, spec: Spec, run, variants: dict, surv: str, walk=True, train_years=5, extra=None):
    out = run_pipeline(spec, run, n_random=5, walk_forward=walk, train_years=train_years)
    base = run(spec.params)
    var = {}
    for lab, fn in variants.items():
        try:
            var[lab] = I15._summ(fn())
        except Exception as e:  # noqa: BLE001
            var[lab] = {"error": str(e)}
        print("  變體", lab, var[lab], flush=True)
    md = report.build(out, conclusion=f"（見 docs/research/ideas/{DATE}.md）", optimizations=[], application="未上線（每日想法，只是研究）",
                      cases=None, data_check=N.data_check_px(), survivorship=surv)
    g = out["gate"]
    print(key, g["verdict"], f"pass {g['pass']} fail {g['fail']}")
    for c in g["checks"]:
        print("  ", "✅" if c["ok"] else "❌" if c["ok"] is False else "—", c["name"], c["detail"])
    ex = extra() if callable(extra) else (extra or {})
    if ex:
        print("  extra", json.dumps(ex, ensure_ascii=False, default=str)[:2000])
    _save(key, {"spec": spec.__dict__, "steps": out["steps"], "gate": g, "untested": out.get("untested"),
                "variants": var, "cases": I15._cases(base), "extra": ex, "md": md})


SURV = "只有現在還掛牌的股票（Yahoo 還原日線）：期間內下市、被併購的不在樣本 → 實際會比回測差"
COMMON = dict(data=["data/research/yahoo_adj（Yahoo 日線原始價＋還原價，只有現在還掛牌的普通股）", "data/research/px_cache.npz"],
              script=SCRIPT, live="未上線（每日想法研究）", oos_clean=True)


# ------------------------------------------------------------------ 1 分 K（data/research/intraday_1m）
def m1() -> dict:
    """{(t, j): {...}}：每筆只留需要的幾個價格（原始價）
    bar 格式 [分鐘序（0＝09:00）, 開, 高, 低, 收, 量]，價格是對前一天收盤 pc 的萬分比"""
    if "M1" in G:
        return G["M1"]
    out = {}
    ci = {c: i for i, c in enumerate(G["codes"])}
    for f in sorted(glob.glob(str(N.P.DATA / "research" / "intraday_1m" / "*.json.gz"))):
        doc = json.loads(gzip.decompress(Path(f).read_bytes()))
        for k, v in doc.items():
            if not v or not v[1]:
                continue
            d, c = k.split("|")
            t, j = G["di"].get(d), ci.get(c)
            if t is None or j is None:
                continue
            pc, bars = v[0], v[1]
            px = lambda x: pc * (1 + x / 10000)  # noqa: E731
            rec = {"pc": pc, "n": len(bars), "last": bars[-1][0]}
            # 各個截止時間（分鐘序 ≤ cut）最後一根的收盤
            for cut in (210, 240, 255):
                bs = [b for b in bars if b[0] <= cut]
                rec[f"p{cut}"] = px(bs[-1][4]) if bs and bs[-1][0] >= cut - 10 else None
            if bars[0][0] == 0:
                rec["o0"] = px(bars[0][1])
                for kk in (1, 4, 14):
                    bs = [b for b in bars if b[0] <= kk]
                    rec[f"c{kk}"] = px(bs[-1][4]) if bs else None
                    after = [b for b in bars if b[0] > kk]
                    rec[f"hi{kk}"] = px(max(b[2] for b in after)) if after else None
                    rec[f"lo{kk}"] = px(min(b[3] for b in after)) if after else None
            out[(t, j)] = rec
        del doc
    G["M1"] = out
    return out


def m1_cover() -> dict:
    m = m1()
    per = defaultdict(int)
    for (t, _j) in m:
        per[G["days"][t][:4]] += 1
    days = defaultdict(set)
    for (t, _j) in m:
        days[G["days"][t][:4]].add(t)
    return {y: {"股票日": per[y], "天數": len(days[y]), "每天平均檔數": round(per[y] / max(1, len(days[y])), 1)} for y in sorted(per)}


# ================================================================== dt1 尾盤急拉隔天空
DT1 = Spec(
    id="idea_dt_tailpump", name="尾盤急拉隔天放空（1 分 K 熱門股，當沖空）", kind="daytrade",
    idea="有些股票 13:00 以後到收盤突然被拉高 ≥ 3%（但沒有拉到漲停）。尾盤拉抬常是作價（拉收盤價給融資、質押、作帳或隔日沖出貨用），"
         "不是新的消息 → 隔天開盤放空、收盤回補，賭尾盤拉的那段會吐回去。",
    economics="誰虧錢給你：隔天開盤看到「昨天收長紅」追進去的散戶，以及作價者本身要出貨（他隔天賣，我們跟著空）。"
              "為什麼沒被套利掉：尾盤 30 分鐘的分鐘資料一般投資人不會看；單檔量小、而且要放空（有券源、當沖資格限制）。"
              "什麼情況會失效：尾盤拉是因為盤中出了真消息（例如 13:00 後公告）→ 隔天會續漲；"
              "主力尾盤拉是為了隔天繼續拉（不是出貨）；收漲停的另外由 luLock 處理，這裡排除。",
    hypothesis="沒有消息的尾盤急拉是作價，隔天白天會回吐",
    universe="前一天有 1 分 K（2020-03 起熱門股；2024 起每天約 200 檔）、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元",
    entry="前一天：收盤 ÷ cut 分鐘（240＝13:00）的價格 − 1 ≥ tail、收盤沒有漲停；今天 09:00 開盤價放空（開盤漲停、跌停不做）；"
          "一天最多 5 檔，尾盤拉越多的優先",
    exit="當天收盤回補（收盤漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（使用者規定，當沖空一律）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="前一天收盤後就知道名單；09:00 開盤價空、13:30 收盤價補",
    start="2020-03-02", is_end="2023-12-31",
    params={"tail": 0.03, "cut": 240}, grid={"tail": [0.02, 0.03, 0.04, 0.05], "cut": [210, 240, 255]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬），一天最多 5 檔",
    parts=[("2020-2021", "2020-01-01", "2021-12-31"), ("2022-2023", "2022-01-01", "2023-12-31"), ("2024-2026", "2024-01-01", "2026-12-31")],
    **{**COMMON, "data": COMMON["data"] + ["data/research/intraday_1m（1 分 K，2020-03 起熱門股）"]})


def dt1_sig(p, sign=1, allow_lu=False):
    m = m1()
    F = N.feats()
    C = G["C"]
    tail = np.full(C.shape, np.nan)
    for (t, j), r in m.items():
        q = r.get(f"p{p['cut']}")
        if q and q > 0 and np.isfinite(C[t, j]):
            tail[t, j] = C[t, j] / q - 1
    with np.errstate(invalid="ignore"):
        c = (sign * tail >= p["tail"]) & N.liquid(False)
        if not allow_lu:
            c &= (C < F["lu"] - 1e-9) & (C > F["ld"] + 1e-9)
    return np.nan_to_num(N.prev(c), nan=False).astype(bool), np.nan_to_num(N.prev(sign * tail))


def dt1_run(p, cost_mult=1.0, seed=None, side="short", sign=1, allow_lu=False):
    s, sc = dt1_sig(p, sign, allow_lu)
    stop = ("prev", 0.075) if side == "short" else None
    return N.dt_sim(s, sc, side, cost_mult=cost_mult, stop=stop, top=5, start=DT1.start, seed=seed)


def dt1():
    p = DT1.params
    v = {"同訊號改做多（尾盤強勢延續？）": lambda: dt1_run(p, side="long"),
         "含收漲停的（和 luLock 重疊）": lambda: dt1_run(p, allow_lu=True),
         "尾盤急殺（≤ −3%）隔天做多（反面）": lambda: dt1_run(p, side="long", sign=-1),
         "尾盤急殺（≤ −3%）隔天放空（續跌？）": lambda: dt1_run(p, side="short", sign=-1)}
    go("dt1", DT1, dt1_run, v, SURV + "；1 分 K 只有熱門股（每天名單由當天成交決定，前一天收盤就知道，不算偷看）",
       extra=lambda: {"1分K涵蓋": m1_cover()})


# ================================================================== dt2 ADR 隔夜錯價
ADR = {"2330": "TSM", "2303": "UMC", "3711": "ASX", "2412": "CHT"}


def _ydict(sym: str, lo=None, hi=None) -> dict:
    j = json.loads((N.P.DATA / "research" / "yahoo" / f"{sym}.json").read_text(encoding="utf-8"))
    out = {}
    for r in j["d"]:
        if len(r) > 4 and r[4] and r[4] > 0 and (lo is None or lo < r[4] < hi):
            out[r[0]] = float(r[4])
    return out


def adr_implied() -> dict:
    """{(t, j): 隱含跳空（log）}＝ADR 前一個美股交易日報酬 + 匯率變化 − 台股本尊前一天還原報酬
    （台股 t−1 收盤 05:30 UTC 早於美股 t−1 收盤 21:00 UTC；兩邊溢價穩定時，溢價的變化＝台股還沒反映的部分）
    美股 t−1、t−2 兩天（台股日期）都要有收盤；匯率任一天沒有就當 0（Yahoo TWD=X 有錯誤值，只用 20～40）"""
    if "ADRI" in G:
        return G["ADRI"]
    fx = _ydict("TWD=X", 20, 40)
    days, A = G["days"], G["A"]
    ci = {c: i for i, c in enumerate(G["codes"])}
    out = {}
    for code, sym in ADR.items():
        j = ci.get(code)
        if j is None:
            continue
        ad = _ydict(sym)
        for t in range(2, len(days)):
            d1, d2 = days[t - 1], days[t - 2]
            if d1 not in ad or d2 not in ad or not (A[t - 1, j] > 0 and A[t - 2, j] > 0):
                continue
            f = math.log(fx[d1] / fx[d2]) if d1 in fx and d2 in fx else 0.0
            out[(t, j)] = math.log(ad[d1] / ad[d2]) + f - math.log(A[t - 1, j] / A[t - 2, j])
    G["ADRI"] = out
    return out


DT2 = Spec(
    id="idea_dt_adrgap", name="ADR 隔夜錯價收斂（台積電／聯電／日月光／中華電，09:02 進場當沖）", kind="daytrade",
    idea="台積電、聯電、日月光、中華電在美國有 ADR。前一晚 ADR 漲跌（換算匯率、扣掉台股昨天已經反映的）就是今天開盤「應該」跳空的幅度。"
         "如果開盤跳空比 ADR 隱含的少 ≥ thr（開盤反應不足）→ 做多；多 ≥ thr（反應過頭）→ 放空；09:00 那根 1 分 K 收完才判斷，09:02 進場，收盤出場。",
    economics="誰虧錢給你：開盤集合競價時只看盤前氣氛、沒算 ADR 的散戶掛單；外資盤中會用 ADR 溢價做價差交易，把價格推回去。"
              "為什麼沒被套利掉：ADR 溢價本身會漂移（外資買超時溢價擴大），套利要同時做兩地、有匯率與時差風險，資金有限；"
              "錯價幅度小（1% 左右）扣掉當沖成本 0.23% 後利潤薄。什麼情況會失效：錯價其實是溢價正在改變（外資大買／大賣），不會收斂；"
              "ADR 收盤後到台股開盤之間又有新消息（亞洲盤、期貨夜盤）→ 隱含跳空本來就該修正。",
    hypothesis="台股本尊開盤相對 ADR 的錯價在盤中會收斂",
    universe="2330、2303、3711、2412（有 ADR、且有 1 分 K 的日子；1 分 K 2024 起才每天有）",
    entry="09:00～09:01 那根 1 分 K 收完：開盤跳空（log，對參考價）− ADR 隱含跳空 ≤ −thr → 做多；≥ +thr → 放空；第 k 根 1 分 K 收盤價進場（k=1＝09:02）",
    exit="當天收盤（13:30）", stop="多單不停損；空單昨收 +7.5%（使用者規定）",
    sizing="每筆 1 單位，一天最多 4 檔；本金＝每天筆數 p90 × 1 單位",
    execution="ADR 收盤在台灣時間 04:00～05:00，開盤前就知道隱含跳空；開盤價要等 09:00 那根 K 收完才知道 → 決策延遲：最快 09:02 那根的收盤價成交",
    start="2024-01-02", is_end="2025-06-30",
    params={"thr": 0.01, "k": 1}, grid={"thr": [0.005, 0.01, 0.015, 0.02], "k": [1, 4, 14]},
    cost="stock_daytrade", capital_note="每筆 1 單位；權值股流動性很好",
    parts=[("2024", "2024-01-01", "2024-12-31"), ("2025", "2025-01-01", "2025-12-31"), ("2026", "2026-01-01", "2026-12-31")],
    **{**COMMON, "data": COMMON["data"] + ["data/research/yahoo（TSM、UMC、ASX、CHT 日線、TWD=X）", "data/research/intraday_1m"]})


def dt2_run(p, cost_mult=1.0, seed=None, mode="revert", sides=("long", "short"), at_open=False):
    m = m1()
    imp = adr_implied()
    REF, C, BAD = G["REF"], G["C"], G["BAD"]
    F = N.feats()
    cst = costs.cost("stock_daytrade", cost_mult)
    days = G["days"]
    rng = np.random.default_rng(seed) if seed is not None else None
    t0 = next(i for i, d in enumerate(days) if d >= DT2.start)
    pnl, trades = {d: 0.0 for d in days[t0:]}, []
    k = p["k"]
    for (t, j), g in sorted(imp.items()):
        if t < t0 or BAD[t, j] or not np.isfinite(REF[t, j]):
            continue
        r = m.get((t, j))
        if not r or "o0" not in r or not r.get(f"c{k}"):
            continue
        o0 = r["o0"]
        if abs(REF[t, j] / r["pc"] - 1) > 0.005:
            continue   # 1 分 K 的前一天收盤和日線參考價對不上（除權息日、資料錯）→ 跳過
        e = math.log(o0 / REF[t, j]) - g
        if abs(e) < p["thr"]:
            continue
        side = ("long" if e < 0 else "short") if mode == "revert" else ("short" if e < 0 else "long")
        if rng is not None:
            side = "long" if rng.random() < 0.5 else "short"
        if side not in sides:
            continue
        px = o0 if at_open else r[f"c{k}"]
        if px >= F["lu"][t, j] - 1e-9 or px <= F["ld"][t, j] + 1e-9:
            continue
        c = C[t, j]
        if side == "long":
            ex, why = c, "收盤"
            ret = ex / px - 1 - cst
        else:
            sp = REF[t, j] * 1.075
            hi = r.get(f"hi{k}") or G["H"][t, j]
            if hi >= sp > px:
                ex, why = sp, "停損"
            else:
                ex, why = c, "收盤"
            ret = -(ex / px - 1) - cst
        if not np.isfinite(ret):
            continue
        pnl[days[t]] += ret
        trades.append({"in": days[t], "out": days[t], "ret": float(ret), "hold": 0, "code": G["codes"][j], "side": side, "why": why,
                       "err": round(e * 100, 2), "implied": round(g * 100, 2)})
    cnt = defaultdict(int)
    for x in trades:
        cnt[x["in"]] += 1
    cap = float(np.percentile(list(cnt.values()), 90)) if cnt else 1.0
    return Result(pnl=pnl, capital=max(1.0, cap), trades=trades)


def dt2_extra():
    """隱含跳空 vs 實際開盤跳空：相關係數、迴歸斜率（全部有日線的日子，不需要 1 分 K，2012 起）"""
    imp = adr_implied()
    REF, O, BAD = G["REF"], G["O"], G["BAD"]
    out = {}
    for code in ADR:
        j = G["codes"].index(code) if code in G["codes"] else None
        if j is None:
            continue
        xs, ys = [], []
        for (t, jj), g in imp.items():
            if jj != j or BAD[t, j] or not (O[t, j] > 0 and REF[t, j] > 0):
                continue
            xs.append(g)
            ys.append(math.log(O[t, j] / REF[t, j]))
        if len(xs) > 30:
            x, y = np.array(xs), np.array(ys)
            out[code] = {"n": len(xs), "corr": round(float(np.corrcoef(x, y)[0, 1]), 3),
                         "slope": round(float(np.polyfit(x, y, 1)[0]), 3), "abs_err_p50": round(float(np.median(np.abs(y - x))) * 100, 2)}
    return {"開盤跳空 vs ADR 隱含（日線，全期）": out}


def dt2():
    p = DT2.params
    v = {"只做多（開盤反應不足）": lambda: dt2_run(p, sides=("long",)),
         "只做空（開盤反應過頭）": lambda: dt2_run(p, sides=("short",)),
         "反過來：順著錯價方向（延續）": lambda: dt2_run(p, mode="follow"),
         "無延遲：開盤價進場（做不到，只看延遲成本）": lambda: dt2_run(p, at_open=True)}
    go("dt2", DT2, dt2_run, v, "權值股都還在掛牌，沒有存活者偏差；但 1 分 K 2024 起才每天有，樣本只有 3 年",
       train_years=1, extra=dt2_extra)


# ================================================================== dt3 大盤出貨日隔天空強勢股
def market_turnover() -> np.ndarray:
    if "MTO" in G:
        return G["MTO"]
    m = json.loads((N.P.DATA / "research" / "market_hist.json").read_text(encoding="utf-8"))["turnover"]
    G["MTO"] = np.array([m.get(d, np.nan) for d in G["days"]], dtype=float)
    return G["MTO"]


def dist_day(vm: float, dn: float, up=False) -> np.ndarray:
    """第 t 天是不是出貨日：大盤成交值 ≥ vm × 前 20 天平均、加權指數收跌 ≥ dn（up=True：收漲 ≥ dn，對照）"""
    to = market_turnover()
    tw = G["TW"]
    avg = np.full(len(to), np.nan)
    for t in range(20, len(to)):
        w = to[t - 20:t]
        w = w[np.isfinite(w)]
        if len(w) >= 15:
            avg[t] = w.mean()
    r = np.r_[np.nan, tw[1:] / tw[:-1] - 1]
    with np.errstate(invalid="ignore"):
        x = (to >= vm * avg) & ((r >= dn) if up else (r <= -dn))
    return np.nan_to_num(x, nan=False).astype(bool)


DT3 = Spec(
    id="idea_dt_distday", name="大盤出貨日隔天放空強勢熱門股（當沖空）", kind="daytrade",
    idea="大盤成交值突然放大（≥ 前 20 天平均 × vm）而且加權指數收黑 ≥ dn，代表大資金在賣（「出貨日」）。"
         "隔天開盤放空近 20 天漲最多的熱門股（漲多的最容易被法人獲利了結），收盤回補。",
    economics="誰虧錢給你：出貨日隔天還在追強勢股的散戶；法人分好幾天賣，第二天還有賣壓。"
              "為什麼沒被套利掉：法人大部位要分批出，不能一天賣完；放空強勢股風險高（軋空），一般人不敢。"
              "什麼情況會失效：爆量收黑是恐慌性賣壓（被迫賣，隔天反彈，見線上 dt_panic 開盤搶反彈）；"
              "強勢股是有基本面的主流股，隔天被當成「錯殺」買回去；空單停損昨收 +7.5% 被軋。",
    hypothesis="大盤爆量收黑後，近期強勢股隔天續有獲利了結賣壓",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元（熱門股）；前一天近 20 天還原漲幅 ≥ mom",
    entry="前一天是出貨日（大盤成交值 ≥ vm × 前 20 天平均、加權收跌 ≥ dn）；今天 09:00 開盤價放空近 20 天漲最多的 5 檔（開盤漲停、跌停不做）",
    exit="當天收盤回補", stop="昨收 +7.5%（使用者規定）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="前一天收盤後大盤成交值公布就知道；09:00 開盤價空、收盤價補",
    start="2012-03-01", is_end="2019-12-31",
    params={"vm": 1.3, "dn": 0.01, "mom": 0.15}, grid={"vm": [1.1, 1.3, 1.5], "dn": [0.005, 0.01, 0.02], "mom": [0.05, 0.15, 0.25]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬），一天最多 5 檔；一年約 10～20 天有訊號",
    **{**COMMON, "data": COMMON["data"] + ["data/research/market_hist.json（大盤成交值，2012 起）", "data/research/yahoo/_TWII.json"]})


def dt3_run(p, cost_mult=1.0, seed=None, up=False, side="short", weakest=False):
    F = N.feats()
    dd = dist_day(p["vm"], p["dn"], up)
    r20p = N.prev(F["r20"])
    with np.errstate(invalid="ignore"):
        if weakest:
            c = N.liquid(True) & N.prev(dd)[:, None]
            sc = -np.nan_to_num(r20p, nan=9)
        else:
            c = N.liquid(True) & (r20p >= p["mom"]) & N.prev(dd)[:, None]
            sc = np.nan_to_num(r20p)
    c = np.nan_to_num(c, nan=False).astype(bool)
    stop = ("prev", 0.075) if side == "short" else None
    return N.dt_sim(c, sc, side, cost_mult=cost_mult, stop=stop, top=5, start=DT3.start, seed=seed)


def dt3():
    p = DT3.params
    v = {"不看量（只要加權收跌 ≥ 1%）": lambda: dt3_run({**p, "vm": 0.0}),
         "爆量收紅隔天放空（對照）": lambda: dt3_run(p, up=True),
         "同一批改做多（出貨日隔天反彈？）": lambda: dt3_run(p, side="long"),
         "改空近 20 天最弱的 5 檔（對照）": lambda: dt3_run(p, weakest=True)}
    go("dt3", DT3, dt3_run, v, SURV,
       extra=lambda: {"出貨日天數（每年）": {y: int(sum(1 for t, d in enumerate(G["days"]) if d[:4] == y and dist_day(p["vm"], p["dn"])[t]))
                                    for y in sorted({d[:4] for d in G["days"]})}})


# ================================================================== sw1 快速填息
def fill_sig(win: int, ymin: float, filled=True) -> tuple[np.ndarray, np.ndarray]:
    """除權息日 t_ex（還原因子跳）後 win 個交易日內（含除權息當天），原始收盤第一次 ≥ 除權息前一天原始收盤 → 那天收盤成立
    filled=False：win 天都沒回到（對照），在第 win 天收盤成立"""
    E = I15.ex_days()
    K, C = G["K"], G["C"]
    T, S = C.shape
    sig = np.zeros((T, S), bool)
    sc = np.zeros((T, S))
    ts, js = np.nonzero(E)
    for te, j in zip(ts, js):
        if te < 1 or te + win >= T:
            continue
        y = K[te, j] / K[te - 1, j] - 1
        pre = C[te - 1, j]
        if not (y >= ymin and pre > 0):
            continue
        hit = None
        for t in range(te, te + win):
            if C[t, j] >= pre - 1e-9:
                hit = t
                break
        if filled and hit is not None:
            sig[hit, j], sc[hit, j] = True, y
        elif not filled and hit is None:
            sig[te + win - 1, j], sc[te + win - 1, j] = True, y
    return sig & N.liquid(False), sc


SW1 = Spec(
    id="idea_sw_fastfill", name="快速填息續抱（除權息後幾天內填息，波段）", kind="swing",
    idea="除權息後股價會扣掉股利，很多股票要好幾個月才「填息」。如果除權息後 win 個交易日內收盤就回到除權息前的價格（快速填息），"
         "代表有人願意在除息後積極買 → 收盤確認，隔天開盤買，抱 H 個交易日。",
    economics="誰虧錢給你：為了避稅（股利併入所得、二代健保補充保費）在除息前賣掉、除息後又沒買回來的人，以及除息後急著賣的人；"
              "快速填息代表除息賣壓被吸收，之後供給少。為什麼沒被套利掉：除息旺季（6～9 月）同時幾百檔，注意力分散；"
              "很多法人除息前就換股。什麼情況會失效：填息只是大盤大漲順便帶上去（beta）；股利小（殖利率 < ymin）時填息沒意義；"
              "線上「除息黑K放空」做的是除息當天收黑的，這個是另一邊（強的）。",
    hypothesis="除權息後快速填息的股票，之後有超額報酬",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；除權息（還原因子跳 0.3%～50%）且股利率 ≥ ymin",
    entry="除權息交易日起 win 個交易日內，原始收盤第一次 ≥ 除權息前一天原始收盤 → 那天收盤確認、隔天開盤買（開盤漲停買不到）；"
          "同一天多檔股利率高的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停賣不掉順延）", stop="不設停損（停損 −10% 當變體測）",
    sizing="10 個等權格子、複利", execution="收盤確認、隔天開盤成交",
    start="2012-01-02", is_end="2019-12-31",
    params={"win": 3, "ymin": 0.02, "H": 20}, grid={"win": [1, 3, 5], "ymin": [0.01, 0.02, 0.04], "H": [10, 20, 40]},
    cost="stock_swing", capital_note="10 格等權、複利；除權息旺季（6～9 月）才有部位", **COMMON)


def sw1_run(p, cost_mult=1.0, seed=None, filled=True, stop=None):
    s, sc = fill_sig(p["win"], p["ymin"], filled)
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW1.start, seed=seed, stop=stop)


def sw1():
    p = SW1.params
    v = {"沒填息的（win 天都沒回到，對照）": lambda: sw1_run(p, filled=False),
         "停損 進場價 −10%": lambda: sw1_run(p, stop=0.10)}
    go("sw1", SW1, sw1_run, v, SURV + "；除權息日用還原因子跳動推定（2026-12-15 chk 檢核：和 2022 起實際除息日對照）")


# ================================================================== sw2 台幣急升值買成交前 10 大
def fx_series() -> np.ndarray:
    if "FX" in G:
        return G["FX"]
    fx = _ydict("TWD=X", 20, 40)
    x = np.array([fx.get(d, np.nan) for d in G["days"]], dtype=float)
    for t in range(1, len(x)):   # 往前補
        if not np.isfinite(x[t]):
            x[t] = x[t - 1]
    G["FX"] = x
    return x


def top_val(n: int) -> np.ndarray:
    """每天收盤：股池內 20 日均成交值前 n 大"""
    key = ("TOPV", n)
    if key in G:
        return G[key]
    F = N.feats()
    v = np.where(N.liquid(False), np.nan_to_num(F["val20"], nan=-1), -1)
    out = np.zeros(v.shape, bool)
    idx = np.argsort(-v, axis=1)[:, :n]
    rows = np.arange(v.shape[0])[:, None]
    out[rows, idx] = True
    out &= v > 0
    G[key] = out
    return out


SW2 = Spec(
    id="idea_sw_twdup", name="台幣急升值買成交值前 10 大（波段）", kind="swing",
    idea="台幣 20 天升值 ≥ fx（美元兌台幣跌 ≥ fx）通常是外資匯入買台股。外資買的多是成交值最大的權值股 → 匯率確認後（用前一天的匯率），"
         "收盤買成交值前 10 大，隔天開盤進、抱 H 個交易日。",
    economics="誰虧錢給你：外資匯入時把股票賣給外資的本地投資人（賣太早），以及之後跟著外資追的人。"
              "為什麼沒被套利掉：央行會平滑匯率，讓升值變成慢慢的趨勢、外資匯入分很多天；外資本身是長期資金，不在乎短線多付一點。"
              "什麼情況會失效：升值是出口商拋匯或央行政策（不是外資買股）；外資匯入是買債或存款；台幣已經升很多、外資開始獲利了結。",
    hypothesis="台幣急升值期間（外資匯入），外資偏好的大型權值股有超額報酬",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；訊號日 20 日均成交值前 10 大",
    entry="t−1 的 USD/TWD ÷ t−21 的 − 1 ≤ −fx（用前一天匯率，避免 Yahoo 匯率時間戳和台股收盤不同步）→ t 收盤決定、t+1 開盤買成交值前 10 大（開盤漲停買不到）",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利（一次買滿 10 檔）", execution="收盤決定、隔天開盤成交",
    start="2012-01-02", is_end="2019-12-31",
    params={"fx": 0.02, "H": 20}, grid={"fx": [0.01, 0.02, 0.03], "H": [10, 20, 40]},
    cost="stock_swing", capital_note="10 格等權、複利；只有台幣急升值時有部位",
    **{**COMMON, "data": COMMON["data"] + ["data/research/yahoo/TWD=X.json（Yahoo 匯率，刪掉 < 20 或 > 40 的錯誤值）"]})


def sw2_run(p, cost_mult=1.0, seed=None, sign=-1, always=False):
    fx = fx_series()
    chg = np.full(len(fx), np.nan)
    chg[21:] = fx[20:-1] / fx[:-21] - 1     # t−1 對 t−21
    with np.errstate(invalid="ignore"):
        gate = np.ones(len(fx), bool) if always else np.nan_to_num((sign * chg) >= p["fx"], nan=False).astype(bool)
    F = N.feats()
    s = top_val(10) & gate[:, None]
    return N.sw_sim(s, np.nan_to_num(F["val20"]), H=p["H"], N=10, cost_mult=cost_mult, start=SW2.start, seed=seed)


def sw2():
    p = SW2.params
    v = {"不看匯率（一直抱成交值前 10 大，每 H 天換）": lambda: sw2_run(p, always=True),
         "台幣急貶（20 天貶 ≥ 2%）時買（對照）": lambda: sw2_run(p, sign=1)}
    fx = fx_series()

    def ex():
        chg = np.full(len(fx), np.nan)
        chg[21:] = fx[20:-1] / fx[:-21] - 1
        yrs = sorted({d[:4] for d in G["days"]})
        return {"台幣急升值天數（每年）": {y: int(sum(1 for t, d in enumerate(G["days"]) if d[:4] == y and chg[t] <= -p["fx"])) for y in yrs}}
    go("sw2", SW2, sw2_run, v, SURV, extra=ex)


# ================================================================== sw3 低檔高成長
SW3 = Spec(
    id="idea_sw_lowgrowth", name="一年低點附近＋月營收連 2 個月年增 ≥ g（低檔高成長，波段）", kind="swing",
    idea="股價在一年低點附近（還原收盤 ≤ 250 日最低 × (1+near)），但月營收連 2 個月年增 ≥ g。"
         "市場還在看股價下跌的趨勢，忽略了營收已經轉強 → 營收公布截止（10 日）後第一個交易日收盤決定，隔天開盤買、抱 H 個交易日。",
    economics="誰虧錢給你：看線型停損、在低檔賣掉的人（處分效應反面、趨勢追隨者），以及年底節稅賣壓。"
              "為什麼沒被套利掉：低檔股沒人研究、法人不願意買「看起來很弱」的股票（職涯風險）；營收單月雜訊大。"
              "什麼情況會失效：營收成長但毛利下滑（股價跌是對的）；去年基期太低造成的假成長；"
              "價格動能本身很強（因子日曆：離一年高點近的反而比較好 → 低檔股平均偏弱，這個想法是在賭營收能抵銷）。",
    hypothesis="營收已經轉強但股價還在低檔的股票，之後會補漲",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；有月營收",
    entry="營收月份 m 與 m−1 年增都 ≥ g（≤ 500%）、訊號日還原收盤 ≤ 250 日最低 × (1+near)；m+1 月 10 日（含）以後第一個交易日收盤決定，隔天開盤買；"
          "年增高的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利", execution="月營收最晚 10 日公布 → 10 日（含）後第一個交易日收盤才確定全部公布，隔天開盤買（偏晚、偏保守）",
    start="2012-03-01", is_end="2019-12-31",
    params={"g": 0.30, "near": 0.15, "H": 20}, grid={"g": [0.2, 0.3, 0.5], "near": [0.10, 0.15, 0.25], "H": [20, 40, 60]},
    cost="stock_swing", capital_note="10 格等權、複利；每月一批訊號",
    **{**COMMON, "data": COMMON["data"] + ["data/research/revenue_hist.json（2011-01～2023-08）＋data/fund/revenue（2023-09 起）"]})


def sw3_sig(p, low=True, neg=False):
    days = G["days"]
    yoy = I15.revenue_yoy()
    ci = {c: j for j, c in enumerate(G["codes"])}
    if "LO250" not in G:
        G["LO250"] = N.P.rmin(G["A"], 250)
    lo = G["LO250"]
    sig = np.zeros(G["C"].shape, bool)
    sc = np.zeros(G["C"].shape)
    for m in sorted(yoy):
        y, mm = int(m[:4]), int(m[5:7]) + 1
        if mm > 12:
            y, mm = y + 1, 1
        d0 = f"{y}-{mm:02d}-10"
        t = next((i for i, d in enumerate(days) if d >= d0), None)
        if t is None or days[t][:7] != d0[:7]:
            continue
        prv = yoy.get(I15._mprev(m, 1), {})
        for c, v in yoy[m].items():
            j = ci.get(c)
            if j is None or c not in prv or v > 5:
                continue
            ok = (v < 0 and prv[c] < 0) if neg else (v >= p["g"] and prv[c] >= p["g"])
            if not ok:
                continue
            if low and not (G["A"][t, j] <= lo[t, j] * (1 + p["near"])):
                continue
            sig[t, j], sc[t, j] = True, v
    return sig & N.liquid(False), sc


def sw3_run(p, cost_mult=1.0, seed=None, low=True, neg=False):
    s, sc = sw3_sig(p, low, neg)
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW3.start, seed=seed)


def sw3():
    p = SW3.params
    v = {"不看低檔（只要連 2 月年增 ≥ 30%，對照）": lambda: sw3_run(p, low=False),
         "低檔＋營收連 2 月衰退（對照）": lambda: sw3_run(p, neg=True)}
    go("sw3", SW3, sw3_run, v, SURV + "；月營收沒有公布日期，用 10 日後第一個交易日（偏保守）")


if __name__ == "__main__":
    fn = {"dt1": dt1, "dt2": dt2, "dt3": dt3, "sw1": sw1, "sw2": sw2, "sw3": sw3}
    keys = [a for a in sys.argv[1:] if a in fn] or list(fn)
    for k in keys:
        print("=" * 20, k, flush=True)
        fn[k]()
