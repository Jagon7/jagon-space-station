#!/usr/bin/env python3
"""
每日策略想法 2026-12-17（研究聊天室，凌晨排程）：3 個當沖＋3 個波段，照 docs/BACKTEST_SOP.md 跑八步驗證
  dt1  融資攤平股（3 天跌 ≥ dn、融資 3 天增 ≥ mg）隔天開盤放空、收盤回補（個股融資 2013 起）
  dt2  低當沖比漲停（真買盤漲停，當沖比 < r）隔天開盤買、收盤賣（當沖歷史 2014 起）
  dt3  台指期尾盤急殺（cut→13:30 跌 ≥ thr）隔天開盤買成交值前 10 大、收盤賣（台指期 1 分 K 2020-03 起）
  sw1  低當沖比的 60 日新高爆量突破（當沖比 < r）隔天開盤買、抱 H 天
  sw2  費半領先：費半 20 天漲幅比台股半導體股中位數多 ≥ gap → 隔天開盤買成交值前 10 大半導體股、抱 H 天
  sw3  大盤去槓桿：市場融資餘額 20 天減 ≥ x → 隔天開盤買成交值前 10 大、抱 H 天
用法：python scripts/research_ideas_20261217.py dt1|dt2|dt3|sw1|sw2|sw3
結果：data/research/ideas/20261217.json（每個想法一個鍵；八步驗證、變體、案例、bt.report 產生的報告文字）
個股日線 yahoo_adj 只在 Actions 快取裡；沙盒只能用假資料試跑（假資料結果不能用）
"""
from __future__ import annotations

import glob
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_ideas_20261215 as I15  # noqa: E402  （共用：個股融資 margin、_summ、_cases）
import research_newstrat_lib as N  # noqa: E402
from bt import Spec, report, run_pipeline  # noqa: E402

G = N.G
DATE = "20261217"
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


def _yearly_count(mask_by_t) -> dict:
    out = defaultdict(int)
    for t, d in enumerate(G["days"]):
        if mask_by_t[t]:
            out[d[:4]] += 1
    return dict(sorted(out.items()))


# ------------------------------------------------------------------ 當沖比（data/research/dt_hist，2014 起；只存當沖買進 ≥ 3,000 萬的）
def dt_ratio() -> np.ndarray:
    """當沖股數 ÷ 成交股數（第 t 天收盤後公布）。dt_hist 只存當沖買進金額 ≥ 3,000 萬的股票：
    當天有資料但這檔不在 → 當沖買進 < 3,000 萬 → 當沖比 < 3e7 ÷ 成交金額；這個上限 ≤ 5% 時記成 0（一定很低），否則記 NaN（不知道）
    當天整天沒資料（{}）→ NaN"""
    if "DTR" in G:
        return G["DTR"]
    di, ci = G["di"], {c: j for j, c in enumerate(G["codes"])}
    V, VAL = G["V"], G["VAL"]
    R = np.full(G["C"].shape, np.nan)
    for f in sorted(glob.glob(str(N.P.DATA / "research" / "dt_hist" / "20*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            t = di.get(d)
            if t is None or not (v.get("tw") or v.get("tp")):
                continue
            with np.errstate(invalid="ignore", divide="ignore"):
                ub = 3e7 / VAL[t]
            R[t] = np.where(ub <= 0.05, 0.0, np.nan)
            for c, x in {**(v.get("tw") or {}), **(v.get("tp") or {})}.items():
                j = ci.get(c)
                if j is not None and V[t, j] > 0:
                    R[t, j] = min(1.0, x / V[t, j])
    G["DTR"] = R
    return R


# ================================================================== dt1 融資攤平隔天空
DT1 = Spec(
    id="idea_dt_marginavg", name="融資攤平股隔天放空（3 天跌、融資 3 天增，當沖空）", kind="daytrade",
    idea="股價 3 天跌 ≥ dn，融資餘額 3 天反而增加 ≥ mg：散戶用融資「越跌越買、攤平」。這些融資多單之後要停損或被追繳，"
         "是隔天的潛在賣壓 → 隔天開盤放空、收盤回補。",
    economics="誰虧錢給你：用融資接刀、攤平的散戶（處分效應：不肯認賠還加碼）；他們隔天繼續被套、停損賣出。"
              "為什麼沒被套利掉：融資餘額是盤後（晚上）才公布的個股資料，一般人不會逐檔比對；放空下跌股要有券源與當沖資格，規模小。"
              "什麼情況會失效：融資增加的是長線投資人逢低布局（基本面好）；股價已經跌到恐慌（被迫賣完）→ 隔天反彈"
              "（線上 dt_margincall 是連跌開低做多、有效，這個想法方向相反，可能互相抵觸）；空單停損昨收 +7.5% 被軋。",
    hypothesis="越跌融資越增的股票，隔天白天還有攤平散戶的停損賣壓",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；前一天融資餘額 ≥ 1000 張",
    entry="前一天（t−1）：還原收盤 ÷ t−4 − 1 ≤ −dn，融資餘額 ÷ t−4 − 1 ≥ mg；今天 09:00 開盤價放空（開盤漲停、跌停不做）；"
          "一天最多 5 檔，融資增加最多的優先",
    exit="當天收盤回補（收盤漲停補不回 → 隔天開盤）", stop="昨收 +7.5%（使用者規定，當沖空一律）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="融資餘額 t−1 晚上公布 → 今天 09:00 開盤價空、13:30 收盤價補",
    start="2013-03-01", is_end="2019-12-31",
    params={"dn": 0.08, "mg": 0.05}, grid={"dn": [0.05, 0.08, 0.12], "mg": [0.02, 0.05, 0.10]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬），一天最多 5 檔",
    **{**COMMON, "data": COMMON["data"] + ["data/research/margin_stock_hist.json.gz（2013～2021-11）＋margin_stock.json.gz（2021-11 起）"]})


def dt1_sig(p, mg_sign=1):
    A = G["A"]
    M = I15.margin(0)
    with np.errstate(invalid="ignore", divide="ignore"):
        r3 = A / I15._shift(A, 3) - 1
        m3 = M / I15._shift(M, 3) - 1
        if mg_sign > 0:
            c = (r3 <= -p["dn"]) & (m3 >= p["mg"])
        elif mg_sign < 0:
            c = (r3 <= -p["dn"]) & (m3 <= -p["mg"])
        else:
            c = (r3 <= -p["dn"]) & np.isfinite(m3)
        c &= (M >= 1000) & N.liquid(False)
    c = np.nan_to_num(c, nan=False).astype(bool)
    return np.nan_to_num(N.prev(c), nan=False).astype(bool), np.nan_to_num(N.prev(mg_sign * m3 if mg_sign else -r3))


def dt1_run(p, cost_mult=1.0, seed=None, side="short", mg_sign=1):
    s, sc = dt1_sig(p, mg_sign)
    stop = ("prev", 0.075) if side == "short" else None
    return N.dt_sim(s, sc, side, cost_mult=cost_mult, stop=stop, top=5, start=DT1.start, seed=seed)


def dt1():
    p = DT1.params
    v = {"同訊號改做多（攤平後反彈？）": lambda: dt1_run(p, side="long"),
         "融資 3 天減 ≥ 5%（斷頭／認賠，對照）隔天放空": lambda: dt1_run(p, mg_sign=-1),
         "不看融資（只要 3 天跌 ≥ 8%）隔天放空": lambda: dt1_run(p, mg_sign=0)}
    go("dt1", DT1, dt1_run, v, SURV + "；個股融資 2013 起")


# ================================================================== dt2 低當沖比漲停隔天做多
DT2 = Spec(
    id="idea_dt_lowdtlu", name="低當沖比漲停隔天做多（真買盤漲停，當沖做多）", kind="daytrade",
    idea="收漲停的股票，如果當天當沖比很低（< r），代表買的人大多打算留倉（不是當沖客、也不是隔日沖），"
         "隔天開盤後的賣壓比較小 → 隔天開盤買、收盤賣，賭續強。",
    economics="誰虧錢給你：隔天開盤後看不懂、急著賣的人；以及放空漲停股的人。"
              "為什麼沒被套利掉：當沖比是收盤後才公布的資料，而且漲停股隔天開高時進場成本高、波動大，大資金不做。"
              "什麼情況會失效：漲停是因為一次性消息（例如收購、處置解除）→ 隔天開盤就反映完；"
              "低當沖比是因為漲停鎖死根本買不到（當沖客進不去，不是沒人想當沖）→ 隔天開高一樣會賣；"
              "已測過「漲停強鎖量縮隔日買」夏普 −1.66（docs/research/new_strategies_2026-12-12.md），這個只差在用當沖比過濾。",
    hypothesis="當沖比低的漲停股，隔天白天賣壓小、會續強",
    universe="普通股、前一天 20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；前一天收漲停、成交金額 ≥ 2 億（當沖比才算得準）",
    entry="前一天收漲停（離漲停 0.5% 內）、當沖股數 ÷ 成交股數 < r；今天 09:00 開盤價買（開盤漲停買不到）；"
          "一天最多 5 檔，當沖比低的優先；開盤跳空 > gmax 不買（開盤試撮就知道）",
    exit="當天收盤賣（收盤跌停 → 隔天開盤）", stop="不設停損（停損 開盤 −3% 當變體測）",
    sizing="每筆 1 單位，一天最多 5 檔；本金＝每天筆數 p90 × 1 單位",
    execution="當沖資料前一天收盤後公布；09:00 開盤價買（開盤跳空條件用開盤價判斷，等同開盤前試撮；實盤要用試撮價）、13:30 收盤價賣",
    start="2014-01-06", is_end="2019-12-31",
    params={"r": 0.15, "gmax": 0.05}, grid={"r": [0.10, 0.15, 0.25], "gmax": [0.03, 0.05, 0.10]},
    cost="stock_daytrade", capital_note="每筆 1 單位（5～10 萬），一天最多 5 檔",
    **{**COMMON, "data": COMMON["data"] + ["data/research/dt_hist（個股當沖股數 2014 起，只存當沖買進 ≥ 3,000 萬）"]})


def dt2_sig(p, hi=False, any_dt=False):
    F = N.feats()
    R = dt_ratio()
    C, VAL = G["C"], G["VAL"]
    with np.errstate(invalid="ignore"):
        lu = (C >= F["lu"] - 1e-9) & (VAL >= 2e8) & N.liquid(False)
        if any_dt:
            c = lu
        elif hi:
            c = lu & (R >= 0.40)
        else:
            c = lu & (R < p["r"])
    c = np.nan_to_num(N.prev(np.nan_to_num(c, nan=False).astype(bool)), nan=False).astype(bool)
    with np.errstate(invalid="ignore", divide="ignore"):
        gap = G["O"] / G["REF"] - 1
        c &= np.nan_to_num(gap <= p["gmax"], nan=False)
    return c, -np.nan_to_num(N.prev(R), nan=1.0)


def dt2_run(p, cost_mult=1.0, seed=None, hi=False, any_dt=False, stop=None, side="long"):
    s, sc = dt2_sig(p, hi, any_dt)
    st = stop if side == "long" else ("prev", 0.075)
    return N.dt_sim(s, sc, side, cost_mult=cost_mult, stop=st, top=5, start=DT2.start, seed=seed)


def dt2():
    p = DT2.params
    v = {"高當沖比（≥ 40%）漲停隔天做多（對照）": lambda: dt2_run(p, hi=True),
         "所有漲停（不看當沖比）隔天做多": lambda: dt2_run(p, any_dt=True),
         "停損 開盤 −3%": lambda: dt2_run(p, stop=("open", 0.03)),
         "同訊號改放空（昨收 +7.5% 停損）": lambda: dt2_run(p, side="short")}
    R = dt_ratio()
    go("dt2", DT2, dt2_run, v, SURV + "；當沖比：當沖買進 < 3,000 萬的股票不在 dt_hist，只能推上限，上限 > 5% 的那天不算（少算一些低當沖比漲停）",
       extra=lambda: {"有當沖資料的天數（每年）": _yearly_count(np.any(np.isfinite(R), axis=1))})


# ================================================================== dt3 台指期尾盤急殺隔天做多權值股
def tx_tail() -> dict:
    """{日期: {cut: cut→13:30 的台指期（近月）報酬}}；bar[0]＝分鐘序（0＝08:45），13:30＝285"""
    if "TXT" in G:
        return G["TXT"]
    out = {}
    for f in sorted(glob.glob(str(N.P.DATA / "futures" / "day" / "*.json"))):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            bars = (v or {}).get("bars") or []
            if len(bars) < 250:
                continue
            end = [b for b in bars if b[0] <= 284]
            if not end or end[-1][0] < 280:
                continue
            rec = {}
            for cut in (225, 255, 270):
                bs = [b for b in bars if b[0] <= cut - 1]
                if bs and bs[-1][0] >= cut - 6 and bs[-1][4] > 0:
                    rec[cut] = end[-1][4] / bs[-1][4] - 1
            out[d] = rec
    G["TXT"] = out
    return out


DT3 = Spec(
    id="idea_dt_txtaildump", name="台指期尾盤急殺隔天做多權值股（當沖做多）", kind="daytrade",
    idea="現股收盤前最後一小時（12:30～13:30）台指期突然急殺 ≥ thr，常是法人調節、期現套利平倉或避險盤，不是新消息。"
         "這種「尾盤賣壓」隔天沒了、價格會彈回 → 隔天開盤買成交值前 10 大的權值股、收盤賣。",
    economics="誰虧錢給你：尾盤殺低時恐慌賣出、隔天開盤又急著賣的人；做期現套利／避險的機構為了在收盤前完成部位調整，"
              "不在乎價格（被迫交易）。為什麼沒被套利掉：只有 30 分鐘、而且收盤後隔夜還有美股風險，願意尾盤接的資金有限。"
              "什麼情況會失效：尾盤急殺是因為盤中出現真消息（國安、政策、重大利空），或是美股期貨同步大跌（隔夜續跌）；"
              "結算日（每月第三個週三）尾盤是結算價拉扯，性質不同。",
    hypothesis="台指期尾盤急殺是流動性賣壓，隔天白天權值股會彈回",
    universe="前一天 20 日均成交值前 10 大的普通股（股池：20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元）",
    entry="前一天：台指期（近月）cut 分鐘序（225＝12:30、255＝13:00）→ 13:30 跌 ≥ thr（門檻在看結果前依訊號天數定：13:00 起跌 ≥ 0.6% 六年只有 22 天，太少）；今天 09:00 開盤價買成交值前 10 大（開盤漲停買不到）",
    exit="當天收盤賣（收盤跌停 → 隔天開盤）", stop="不設停損（停損未測）",
    sizing="每筆 1 單位，一天最多 10 檔；本金＝每天筆數 p90 × 1 單位",
    execution="前一天 13:30 就知道（台指期 1 分 K）；今天 09:00 開盤價買、13:30 收盤價賣",
    start="2020-03-02", is_end="2023-06-30",
    params={"thr": 0.004, "cut": 225}, grid={"thr": [0.003, 0.004, 0.006, 0.008], "cut": [225, 255, 270]},
    cost="stock_daytrade", capital_note="每筆 1 單位，一天 10 檔權值股；一年約 10～30 天有訊號",
    parts=[("2020-2021", "2020-01-01", "2021-12-31"), ("2022-2023", "2022-01-01", "2023-12-31"), ("2024-2026", "2024-01-01", "2026-12-31")],
    **{**COMMON, "data": COMMON["data"] + ["data/futures/day（台指期近月日盤 1 分 K，2020-03 起）"]})


def top_val(n: int) -> np.ndarray:
    key = ("TOPV", n)
    if key in G:
        return G[key]
    F = N.feats()
    v = np.where(N.liquid(False), np.nan_to_num(F["val20"], nan=-1), -1)
    out = np.zeros(v.shape, bool)
    idx = np.argsort(-v, axis=1)[:, :n]
    out[np.arange(v.shape[0])[:, None], idx] = True
    out &= v > 0
    G[key] = out
    return out


def dt3_day(p, sign=-1) -> np.ndarray:
    tt = tx_tail()
    x = np.zeros(len(G["days"]), bool)
    for t, d in enumerate(G["days"]):
        r = (tt.get(d) or {}).get(p["cut"])
        if r is not None and sign * r >= p["thr"]:
            x[t] = True
    return x


def dt3_run(p, cost_mult=1.0, seed=None, sign=-1, side="long"):
    F = N.feats()
    day = N.prev(dt3_day(p, sign))
    s = N.prev(top_val(10)) & day[:, None]
    stop = ("prev", 0.075) if side == "short" else None
    return N.dt_sim(s, np.nan_to_num(F["val20p"]), side, cost_mult=cost_mult, stop=stop, top=10, start=DT3.start, seed=seed)


def dt3():
    p = DT3.params
    v = {"尾盤急拉（≥ +0.4%）隔天放空（對照，昨收 +7.5% 停損）": lambda: dt3_run(p, sign=1, side="short"),
         "尾盤急拉（≥ +0.4%）隔天做多（延續？）": lambda: dt3_run(p, sign=1, side="long"),
         "同訊號改放空（續跌？）": lambda: dt3_run(p, side="short")}

    def ex():
        tt = tx_tail()
        return {"台指期 1 分 K 天數": len(tt), "訊號天數（每年）": _yearly_count(dt3_day(p))}
    go("dt3", DT3, dt3_run, v, "權值股都還在掛牌，存活者偏差小；台指期 1 分 K 2020-03 起", train_years=2, extra=ex)


# ================================================================== sw1 低當沖比 60 日新高爆量突破
SW1 = Spec(
    id="idea_sw_lowdtbo", name="低當沖比的 60 日新高爆量突破（波段）", kind="swing",
    idea="股票收盤創 60 日新高、量 ≥ 前 20 天平均 × vm、當天漲 ≥ 3%，而且當沖比 < r：突破是留倉資金買的，不是當沖客炒的。"
         "收盤確認，隔天開盤買、抱 H 個交易日。",
    economics="誰虧錢給你：突破時賣給買方、之後追回來的人（錨定在舊價位）；以及短線當沖客製造的假突破被過濾掉。"
              "為什麼沒被套利掉：當沖比是盤後資料，要逐檔比對；突破股波動大，法人不愛追。"
              "什麼情況會失效：突破是一次性消息；大盤轉空；已測過的「跳空突破」「收斂突破」「量縮回檔」都沒效"
              "（docs/research/new_strategies_2026-12-12.md），這個只差在用當沖比過濾，可能一樣沒效。",
    hypothesis="低當沖比的爆量突破比較真，之後會延續",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；成交金額 ≥ 2 億（當沖比才算得準）",
    entry="t 收盤：還原收盤 ≥ 60 日最高、成交量 ≥ vm × 前 20 天平均、當天漲 ≥ 3%、當沖比 < r → t+1 開盤買（開盤漲停買不到）；"
          "當沖比低的優先；最多同時 10 檔",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="不設停損（停損 −8% 當變體測）",
    sizing="10 個等權格子、複利", execution="收盤確認（當沖比當天晚上公布）、隔天開盤成交",
    start="2014-01-06", is_end="2019-12-31",
    params={"r": 0.15, "vm": 2.0, "H": 10}, grid={"r": [0.10, 0.15, 0.25], "vm": [1.5, 2.0, 3.0], "H": [5, 10, 20]},
    cost="stock_swing", capital_note="10 格等權、複利",
    **{**COMMON, "data": COMMON["data"] + ["data/research/dt_hist（個股當沖股數 2014 起）"]})


def sw1_sig(p, mode="low"):
    F = N.feats()
    R = dt_ratio()
    A, V, VAL = G["A"], G["V"], G["VAL"]
    with np.errstate(invalid="ignore", divide="ignore"):
        bo = (A >= F["hi60"] - 1e-9) & (V >= p["vm"] * F["v20p"]) & (F["r1"] >= 0.03) & (VAL >= 2e8) & N.liquid(False)
        if mode == "low":
            c = bo & (R < p["r"])
        elif mode == "high":
            c = bo & (R >= 0.40)
        else:
            c = bo
    return np.nan_to_num(c, nan=False).astype(bool), -np.nan_to_num(R, nan=1.0)


def sw1_run(p, cost_mult=1.0, seed=None, mode="low", stop=None):
    s, sc = sw1_sig(p, mode)
    return N.sw_sim(s, sc, H=p["H"], N=10, cost_mult=cost_mult, start=SW1.start, seed=seed, stop=stop)


def sw1():
    p = SW1.params
    v = {"高當沖比（≥ 40%）的突破（對照）": lambda: sw1_run(p, mode="high"),
         "不看當沖比（所有爆量突破）": lambda: sw1_run(p, mode="all"),
         "停損 進場價 −8%": lambda: sw1_run(p, stop=0.08)}
    go("sw1", SW1, sw1_run, v, SURV)


# ================================================================== sw2 費半領先、台股半導體補漲
def semi_mask() -> np.ndarray:
    import research_new_high as nh
    sec = nh.sector_map()
    return np.array([sec.get(c) == "半導體" for c in G["codes"]])


def sox_r20() -> np.ndarray:
    """第 t 天台股收盤時能看到的費半 20 日報酬：用美股日期 < 台股日期 t 的最後一個收盤（美股 t−1 收盤在台灣 t 早上）"""
    if "SOXR" in G:
        return G["SOXR"]
    j = json.loads((N.P.DATA / "research" / "yahoo" / "_SOX.json").read_text(encoding="utf-8"))
    rows = [(r[0], float(r[4])) for r in j["d"] if len(r) > 4 and r[4] and r[4] > 0]
    ds = [r[0] for r in rows]
    px = np.array([r[1] for r in rows])
    import bisect
    out = np.full(len(G["days"]), np.nan)
    for t, d in enumerate(G["days"]):
        k = bisect.bisect_left(ds, d) - 1     # 美股日期 < d
        if k >= 20:
            out[t] = px[k] / px[k - 20] - 1
    G["SOXR"] = out
    return out


def semi_gap() -> np.ndarray:
    """費半 20 日報酬 − 台股半導體股（股池內）20 日還原報酬中位數"""
    if "SGAP" in G:
        return G["SGAP"]
    F = N.feats()
    sm = semi_mask()
    r20 = np.where(N.liquid(False)[:, sm], F["r20"][:, sm], np.nan)
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(np.where(np.isfinite(r20), r20, np.nan), axis=1) if r20.size else np.full(len(G["days"]), np.nan)
    G["SGAP"] = sox_r20() - med
    return G["SGAP"]


SW2 = Spec(
    id="idea_sw_soxlead", name="費半領先、台股半導體補漲（波段）", kind="swing",
    idea="費城半導體指數近 20 天漲得比台股半導體股（中位數）多 ≥ gap：美國半導體的好消息還沒完全反映到台股。"
         "收盤確認，隔天開盤買成交值前 10 大的半導體股、抱 H 個交易日，賭台股補漲。",
    economics="誰虧錢給你：只看台股、沒跟上美國產業消息的本地投資人（太早賣、太晚買）；外資慢慢把資金移進來。"
              "為什麼沒被套利掉：跨市場、跨時區的產業比較，本地散戶很少做；外資調整部位分很多天。"
              "什麼情況會失效：落差是台灣自己的利空（匯率、地緣政治、個別公司財報），不是反應慢；"
              "費半漲是美國少數大型股（例如 AI 晶片）帶動，台股供應鏈不一定受惠；之前測過 ADR 錯價開盤只反映 1/3、盤中也不補（20261216 dt2）。",
    hypothesis="台股半導體股會補上費半 20 天領先的漲幅",
    universe="官方產業別「半導體」（用現在的分類）、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；訊號日 20 日均成交值前 10 大",
    entry="t 收盤：費半 20 日報酬（美股前一天收盤）− 台股半導體股 20 日報酬中位數 ≥ gap → t+1 開盤買成交值前 10 大半導體股（開盤漲停買不到）",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利（一次買滿）", execution="收盤決定、隔天開盤成交",
    start="2012-03-01", is_end="2019-12-31",
    params={"gap": 0.05, "H": 10}, grid={"gap": [0.03, 0.05, 0.08], "H": [5, 10, 20]},
    cost="stock_swing", capital_note="10 格等權、複利；只有費半領先時有部位",
    **{**COMMON, "data": COMMON["data"] + ["data/research/yahoo/_SOX.json（費城半導體指數）", "data/fund/revenue（官方產業別，現在的分類）"]})


def sw2_run(p, cost_mult=1.0, seed=None, sign=1, always=False):
    F = N.feats()
    g = semi_gap()
    with np.errstate(invalid="ignore"):
        gate = np.ones(len(g), bool) if always else np.nan_to_num(sign * g >= p["gap"], nan=False).astype(bool)
    sm = semi_mask()
    v = np.where(N.liquid(False) & sm[None, :], np.nan_to_num(F["val20"], nan=-1), -1)
    top = np.zeros(v.shape, bool)
    idx = np.argsort(-v, axis=1)[:, :10]
    top[np.arange(v.shape[0])[:, None], idx] = True
    top &= v > 0
    return N.sw_sim(top & gate[:, None], np.nan_to_num(F["val20"]), H=p["H"], N=10, cost_mult=cost_mult, start=SW2.start, seed=seed)


def sw2():
    p = SW2.params
    v = {"不看費半（一直抱半導體成交值前 10 大，每 H 天換）": lambda: sw2_run(p, always=True),
         "台股半導體領先費半 ≥ 5%（對照）": lambda: sw2_run(p, sign=-1)}

    def ex():
        g = semi_gap()
        return {"半導體股檔數（現在分類、有日線）": int(semi_mask().sum()),
                "訊號天數（每年）": _yearly_count(np.nan_to_num(g >= p["gap"], nan=False))}
    go("sw2", SW2, sw2_run, v, SURV + "；產業別用現在的分類（以前不是半導體、後來轉型的會被算進來）", extra=ex)


# ================================================================== sw3 大盤去槓桿
def mkt_margin() -> np.ndarray:
    if "MMG" in G:
        return G["MMG"]
    m = json.loads((N.P.DATA / "research" / "market_hist.json").read_text(encoding="utf-8"))["margin"]
    x = np.array([(m.get(d) or [np.nan])[0] or np.nan for d in G["days"]], dtype=float)
    for t in range(1, len(x)):
        if not np.isfinite(x[t]):
            x[t] = x[t - 1]
    G["MMG"] = x
    return x


SW3 = Spec(
    id="idea_sw_delever", name="大盤融資去槓桿後買權值股（波段）", kind="swing",
    idea="上市融資金額 20 天減少 ≥ x：散戶被斷頭、被追繳或主動降槓桿，賣壓大多已經出完。"
         "收盤確認，隔天開盤買成交值前 10 大、抱 H 個交易日。",
    economics="誰虧錢給你：被迫賣出（斷頭、追繳）的融資戶，以及恐慌中賣在低點的人。"
              "為什麼沒被套利掉：去槓桿通常伴隨大跌、波動高，願意接的資金少（資金限制、風控）；"
              "什麼情況會失效：去槓桿是熊市剛開始（2008 型）→ 融資繼續減、股價繼續跌；"
              "融資減是因為股價漲、散戶獲利了結（不是被迫）。線上「底部訊號」用的是美股大漲／VIX 回落，這個改用台股自己的融資。",
    hypothesis="市場融資大幅減少後，被迫賣壓結束，權值股之後會反彈",
    universe="普通股、20 日均成交 ≥ 5000 萬、收盤 ≥ 10 元；訊號日 20 日均成交值前 10 大",
    entry="t 收盤：上市融資金額（market_hist 的上市部分，上櫃不算）÷ 20 個交易日前 − 1 ≤ −x → t+1 開盤買成交值前 10 大（開盤漲停買不到）",
    exit="持有 H 個交易日、第 H 天收盤賣（跌停順延）", stop="不設停損（停損未測）",
    sizing="10 個等權格子、複利（一次買滿）", execution="融資餘額 t 晚上公布、隔天開盤成交",
    start="2012-03-01", is_end="2019-12-31",
    params={"x": 0.08, "H": 20}, grid={"x": [0.05, 0.08, 0.12], "H": [10, 20, 40]},
    cost="stock_swing", capital_note="10 格等權、複利；一年少數幾段有部位",
    **{**COMMON, "data": COMMON["data"] + ["data/research/market_hist.json（大盤融資餘額，2012 起）"]})


def sw3_gate(p, sign=-1) -> np.ndarray:
    m = mkt_margin()
    chg = np.full(len(m), np.nan)
    chg[20:] = m[20:] / m[:-20] - 1
    with np.errstate(invalid="ignore"):
        return np.nan_to_num(sign * chg >= p["x"], nan=False).astype(bool)


def sw3_run(p, cost_mult=1.0, seed=None, sign=-1, always=False):
    F = N.feats()
    gate = np.ones(len(G["days"]), bool) if always else sw3_gate(p, sign)
    return N.sw_sim(top_val(10) & gate[:, None], np.nan_to_num(F["val20"]), H=p["H"], N=10, cost_mult=cost_mult, start=SW3.start, seed=seed)


def sw3():
    p = SW3.params
    v = {"不看融資（一直抱成交值前 10 大，每 H 天換）": lambda: sw3_run(p, always=True),
         "融資 20 天增 ≥ 8%（加槓桿，對照）": lambda: sw3_run(p, sign=1)}
    go("sw3", SW3, sw3_run, v, SURV, extra=lambda: {"訊號天數（每年）": _yearly_count(sw3_gate(p))})


if __name__ == "__main__":
    fn = {"dt1": dt1, "dt2": dt2, "dt3": dt3, "sw1": sw1, "sw2": sw2, "sw3": sw3}
    keys = [a for a in sys.argv[1:] if a in fn] or list(fn)
    for k in keys:
        print("=" * 20, k, flush=True)
        fn[k]()
