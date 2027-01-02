#!/usr/bin/env python3
"""
每週復盤檢討（每週六）：上線中的每個策略一份報告 → 網頁「復盤檢討」（/weekly-review）＋Telegram＋docs/research/weekly/<日期>.md

每個策略：
  ① 打了什麼標的：當週實盤（推播後的實際結果：當沖 journal、台指期 journal、動能輪動換股）＋同一套規則重播的當週交易
  ② 績效：當週筆數、每筆平均、勝率、合計；近 60 天、近 250 天、全期的夏普與最大回撤 DD（research_live_sop 同一套規則重播）
  ③ 怎麼改善（規則式診斷，依據都寫出來）：
       近 60 天每筆比全期低 2 個標準誤以上 → ⚠ 偏離（族群點火以進場月份為一個樣本，2026-12-14 起）；近 60 天夏普 < 0；當週停損比例比全期高 15 個百分點以上；
       實盤每筆比重播差 0.5 個百分點以上（成交價／選股不一致）；當週最差的 3 筆
       資料檢查（2026-12-13 起）：每個策略重播用到的資料來源（日線、當沖量、1 分 K、分點、台指期 1 分 K…）逐一看最後日期，
       真的沒更新到當週才寫「資料源要補」；資料都在、只是規則這週沒有訊號，就寫「這週沒有訊號」和原因（例：候選都開低、台指期波動不夠）
  ④ 優化點：參數鄰近表每個值的全期與近 250 天夏普；兩個都比目前高 ≥ 10% 而且全期過 bt GATE → 建議換（使用者確認才換）
     當沖另有 daytrade_lab.py tune 每週六自動調（使用者指定固定的不調）
資料：data/research/weekly/<週五>.json（build_weekly_review.py 轉成 public/data/weekly-review.json）
用法：python scripts/weekly_review.py [--dry-run] [--only g85,exdiv] [--no-opt] [--week 2026-12-07]
"""
from __future__ import annotations

import argparse
import json
import math
import statistics as st
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "research" / "weekly"
DOC = ROOT / "docs" / "research" / "weekly"

# 重播策略 ↔ 實盤紀錄的鍵
G85_NEW_FROM = "2026-12-28"
LIVE_KEY = {"g85": "g85", "exhaust": "exhaust", "luLock": "luLock", "gWeak": "gWeak", "txRegime": "txRegime", "txTrial": "txTrial", "txRebound": "txRebound"}
DROPPED = {"dtFade"}   # 2026-12-27 使用者取消高當沖比反轉：週復盤 Telegram 不列
EXTRA = {"momoRotation": ("動能輪動（試行）", "momo_rotation_live.json")}   # 雙動能 2026-12-12 取消


# 每個策略重播用到的資料來源：(標籤, 來源代號, 要到哪一天：same＝當週最後一個交易日、prev＝它的前一個交易日（訊號日的資料）)
SRC = {
    "g85": [("日線", "yahoo", "same")],
    "dtFade": [("日線", "yahoo", "same"), ("當沖量 dt_hist", "dthist", "prev")],
    "luLock": [("日線", "yahoo", "same"), ("漲停分點 limitup_brokers", "lubrk", "prev")],
    "gWeak": [("日線", "yahoo", "same")],
    "exhaust": [("日線", "yahoo", "same"), ("當沖量 dt_hist", "dthist", "prev"), ("1 分 K intraday_1m", "m1", "same")],
    "exdiv": [("日線", "yahoo", "same")],
    "newHigh": [("日線", "yahoo", "same")],
    "theme": [("日線", "yahoo", "same")],
    "bottom": [("加權指數", "twii", "same")],
    "txTrial": [("台指期日盤 1 分 K", "futday", "same"), ("regime 特徵", "regime", "same")],
    "txRegime": [("台指期日盤 1 分 K", "futday", "same"), ("regime 特徵", "regime", "same")],
    "txRebound": [("台指期日盤 1 分 K", "futday", "same"), ("大盤 1 分量", "ivol", "same")],
    "txNight": [("台指期夜盤 1 分 K", "futnight", "prev")],   # 週五夜盤週六 05:00 才收、傍晚才抓 → 復盤（週六中午）只要求到週四夜盤
}
FIX = {
    "yahoo": "weekly-review.yml 每週先跑 fetch_yahoo_adj.py",
    "dthist": "weekly-review.yml 每週先跑 fetch_dt_hist.py；手動補：research.yml job=dthist",
    "m1": "weekly-review.yml 每週先補早盤力竭候選的 1 分 K（永豐，只查行情）；手動補：research.yml job=intraday",
    "lubrk": "limitup-brokers.yml",
    "twii": "fetch.yml",
    "futday": "tx-night.yml",
    "futnight": "tx-night.yml",
    "regime": "tx-night.yml",
    "ivol": "盤後資料流程（index_vol）",
}


def _src_last(key: str, replay_last: str | None) -> str | None:
    """資料來源的最後一天（有資料的）；讀不到回 None"""
    import gzip
    D = ROOT / "data"
    try:
        if key == "yahoo":
            return replay_last
        if key == "dthist":
            for p in sorted((D / "research" / "dt_hist").glob("20*.json"), reverse=True):
                ds = [d for d, v in (_load(p, {}) or {}).items() if v.get("tw") or v.get("tp")]
                if ds:
                    return max(ds)
        if key == "lubrk":
            for p in sorted((D / "research" / "limitup_brokers").glob("20*.json"), reverse=True):
                ks = [k.split("|")[0] for k in (_load(p, {}) or {})]
                if ks:
                    return max(ks)
        if key == "m1":
            for p in sorted((D / "research" / "intraday_1m").glob("20*.json.gz"), reverse=True):
                ks = [k.split("|")[0] for k, v in json.loads(gzip.decompress(p.read_bytes())).items() if v]
                if ks:
                    return max(ks)
        if key == "twii":
            return (_load(D / "research" / "yahoo" / "_TWII.json", {}) or {}).get("d", [[None]])[-1][0]
        if key in ("futday", "futnight", "ivol"):
            sub = {"futday": ("futures", "day"), "futnight": ("futures", "night"), "ivol": ("market", "index_vol")}[key]
            for p in sorted(D.joinpath(*sub).glob("20*.json"), reverse=True):
                dd = _load(p, {}) or {}
                # 夜盤只算完整的一夜（15:00～05:00 約 840 根）；盤中先抓的半夜（例：週五 17:44 只有 162 根）不算
                ks = [k for k, v in dd.items() if k[:2] == "20" and (key != "futnight" or len((v or {}).get("bars") or []) >= 600)]
                if ks:
                    return max(ks)
        if key == "regime":
            rows = _load(D / "futures" / "regime_rows.json", []) or []
            return max((r.get("date") or "" for r in rows), default=None) or None
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None
    return None


def _cal() -> list[str]:
    """交易日：加權指數日線＋每日資料檔"""
    D = ROOT / "data"
    ds = {r[0] for r in (_load(D / "research" / "yahoo" / "_TWII.json", {}) or {}).get("d", [])}
    ds |= {p.stem for p in (D / "daily").glob("20*.json")}
    return sorted(ds)


def freshness(k: str, b: str, replay_last: str | None) -> list[dict]:
    """[{label, key, last, need, ok}]：need＝這週重播要完整，這個來源至少要到哪一天"""
    cal = [d for d in _cal() if d <= b]
    if not cal:
        return []
    same = cal[-1]
    prev = cal[-2] if len(cal) >= 2 else same
    out = []
    for label, key, rule in SRC.get(k, []):
        last = _src_last(key, replay_last)
        need = same if rule == "same" else prev
        out.append({"label": label, "key": key, "last": last, "need": need, "ok": bool(last) and last >= need})
    return out


def _load(p: Path, d=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def week_of(today: date) -> tuple[str, str]:
    """週六、週日跑：這一週；平日跑：上一週"""
    mon = today - timedelta(days=today.weekday())
    if today.weekday() < 5:
        mon -= timedelta(days=7)
    return mon.isoformat(), (mon + timedelta(days=4)).isoformat()


def _stat(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0, "avg": None, "win": None, "sum": 0.0}
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs), "sum": sum(xs)}


# ------------------------------------------------------------------ ① 實盤
def live(a: str, b: str) -> dict:
    out = {}
    j = _load(ROOT / "data" / "strategy" / "daytrade_journal.json", {}) or {}
    days = sorted(d for d in j if j[d].get("result"))
    for k in ("g85", "luLock", "gWeak"):   # 高當沖比反轉 2026-12-27 取消，不列
        trades, d60 = [], []
        for d in days:
            for r in (j[d]["result"].get(k) or []):
                if r.get("trig") and r.get("net") is not None:
                    if a <= d <= b:
                        trades.append({"date": d, "code": r.get("code"), "name": r.get("name"), "ret": r["net"], "stopped": bool(r.get("stopped")),
                                       "note": r.get("status") or ""})
                    if d in days[-60:]:
                        d60.append(r["net"])
            if a <= d <= b:
                for r in (j[d]["result"].get(k) or []):
                    if not r.get("trig"):
                        trades.append({"date": d, "code": r.get("code"), "name": r.get("name"), "ret": None, "skip": True, "note": r.get("status") or "未觸發"})
        done = [t["ret"] for t in trades if t.get("ret") is not None]
        out[k] = {"unit": "%", "week": _stat(done), "d60": _stat(d60), "trades": trades}
    # 85g 2026-12-28 起改新進場規則（09:05 空、進場分數較差一半不做、一天最多 7 檔，使用者 12-27 21:27 決定）：
    # daytrade_journal 的 g85 還是舊名單（沒看進場分數）→ 12-28 起改讀 dtentry_paper 的新版（new）
    dep = _load(ROOT / "data" / "strategy" / "dtentry_paper.json", {}) or {}
    if "g85" in out:
        keep = [t for t in out["g85"]["trades"] if t["date"] < G85_NEW_FROM]
        old60 = [r["net"] for d in days[-60:] if d < G85_NEW_FROM for r in (j[d]["result"].get("g85") or []) if r.get("trig") and r.get("net") is not None]
        new = [{"date": d, "code": r.get("code"), "name": r.get("name"), "ret": r["ret"], "stopped": r.get("why") == "停損", "note": "新進場規則（看進場分數）"}
               for d, v in sorted((dep.get("days") or {}).items()) if d >= G85_NEW_FROM
               for r in ((v.get("g85New") or {}).get("new") or []) if r.get("ret") is not None]
        wk = keep + [t for t in new if a <= t["date"] <= b]
        out["g85"] = {"unit": "%", "week": _stat([t["ret"] for t in wk]), "d60": _stat(old60 + [t["ret"] for t in new]),
                      "trades": wk, "src": f"{G85_NEW_FROM} 起 dtentry_paper.json 新版名單（和推播同一套規則）"}
    # 早盤力竭：盤中推播定案的名單照規則重播（dt_review.json，2026-12-30 起才有）
    rv = (_load(ROOT / "data" / "strategy" / "dt_review.json", {}) or {}).get("days") or {}
    ex = [{"date": d, "code": r.get("code"), "name": r.get("name"), "ret": r["ret"], "stopped": bool(r.get("stopped")), "note": f"{r.get('in', '')} 進場"}
          for d, v in sorted(rv.items()) for r in (((v.get("strats") or {}).get("exhaust") or {}).get("rows") or []) if r.get("ret") is not None]
    out["exhaust"] = {"unit": "%", "week": _stat([t["ret"] for t in ex if a <= t["date"] <= b]), "d60": _stat([t["ret"] for t in ex][-200:]),
                      "trades": [t for t in ex if a <= t["date"] <= b], "src": f"dt_review.json（盤中推播名單照規則重播，{min(rv) if rv else '不知道'} 起）"}
    rj = _load(ROOT / "data" / "futures" / "regime_journal.json", {}) or {}
    tr = [{"date": d, "code": "台指期", "name": v.get("plan") or "", "ret": v["result"]["pnl"], "note": f"做 {v.get('plan')}，當天最好 {v['result'].get('best')}"}
          for d, v in sorted(rj.items()) if a <= d <= b and (v.get("result") or {}).get("pnl") not in (None, 0)]
    out["txRegime"] = {"unit": "點", "week": _stat([t["ret"] for t in tr]), "trades": tr,
                       "d60": _stat([v["result"]["pnl"] for d, v in sorted(rj.items())[-60:] if (v.get("result") or {}).get("pnl")])}
    sj = _load(ROOT / "data" / "futures" / "scalp_journal.json", {}) or {}
    for k, key in (("txTrial", "trial"), ("txRebound", "rebound")):
        tr = [{"date": d, "code": "台指期", "name": "", "ret": v[key]["pts"], "note": v[key].get("rule", "")[:30]}
              for d, v in sorted(sj.items()) if a <= d <= b and (v.get(key) or {}).get("pts")]
        out[k] = {"unit": "點", "week": _stat([t["ret"] for t in tr]), "trades": tr,
                  "d60": _stat([v[key]["pts"] for d, v in sorted(sj.items())[-60:] if (v.get(key) or {}).get("pts")])}
    for k, (nm, f) in EXTRA.items():
        doc = _load(ROOT / "data" / "strategy" / f, {}) or {}
        nav = (doc.get("vol") or {}).get("nav") or doc.get("nav") or []   # 動能輪動：用含 40% 波動控制的淨值（2026-12-12 起）
        nav = nav if isinstance(nav, list) else sorted(nav.items())
        before = [x for x in nav if x[0] < a]
        inwk = [x for x in nav if a <= x[0] <= b]
        tr = []
        for t in doc.get("trades") or []:
            d = str(t[0] if isinstance(t, list) else t.get("date", ""))[:10]
            if a <= d <= b:
                tr.append({"date": d, "code": str(t[1] if isinstance(t, list) else t.get("code", "")), "name": str(t[2] if isinstance(t, list) and len(t) > 2 else t.get("name", "") if isinstance(t, dict) else ""),
                           "ret": None, "note": json.dumps(t, ensure_ascii=False)[:80]})
        s, e = (before[-1][1] if before else nav[0][1] if nav else None), (inwk[-1][1] if inwk else None)
        out[k] = {"unit": "淨值", "navStart": s, "navEnd": e, "weekRet": (e / s - 1) * 100 if s and e else None, "trades": tr,
                  "pos": doc.get("pos"), "start": doc.get("start")}
    return out


def _err(t: str) -> str:
    """錯誤訊息只留最後一行例外（traceback 的 ^^^ 沒有意義）"""
    ls = [x.strip() for x in (t or "").splitlines() if x.strip() and not set(x.strip()) <= set("^~ ")]
    return (ls[-1] if ls else "不知道")[:200]


def _diag(name: str, params: dict, a: str, b: str) -> dict | None:
    """當週重播 0 筆時：規則在哪一步把這週的候選擋掉（只在子程序裡跑，資料已經載入）"""
    import research_live_sop as L
    import research_scorecard as SC
    from collections import Counter
    if name in ("g85", "dtFade", "luLock", "gWeak"):
        sigs, _ = L._sigs(name, params)
        px = SC.px()
        why, eg, n = Counter(), [], 0
        for t, c, i, lo, hi in sigs:
            d = px[c]
            if i + 1 >= len(d) or not (a <= d[i + 1][0] <= b):
                continue
            n += 1
            cl, o1, c1 = d[i][4], d[i + 1][1], d[i + 1][4]
            gap = (o1 / cl - 1) * 100
            if abs(c1 / cl - 1) > 0.11:
                why["價格資料異常（減資、分割）"] += 1
            elif gap <= -9.5 or gap >= SC.DT_STOP:
                why["開盤跳空已超過停損或開跌停"] += 1
            elif not (lo <= gap < hi):
                why[f"開盤跳空不在 {lo:g}～{hi:g}%"] += 1
                eg.append([c, round(gap, 1)])
            else:
                why["成交"] += 1
        eg.sort(key=lambda x: x[1])
        return {"kind": "dt", "n": n, "why": dict(why), "eg": eg[:3]}
    if name == "exhaust":
        wk = {k: v for k, v in SC.EX_SEEN.items() if a <= k[0] <= b}
        return {"kind": "exhaust", "n": len(wk), "bars": sum(wk.values()), "last": SC.EX_LAST}
    if name in ("txTrial", "txRegime"):
        import research_tx_momo as M
        rows = [x for x in SC.tx_rows() if a <= x["d"] <= b]
        out = {"kind": name, "days": len(rows), "s21": 0, "m30": 0, "weak": 0, "thr": [], "max15": []}
        for x in rows:
            if name == "txTrial":
                lo, hi = params["lo"], params["hi"]
                if lo <= x["pos915"] < hi:
                    out["s21"] += 1
                    continue
                out["m30"] += 1
                bars, atr = M.DAY.get(x["d"]) or {}, M.ATR.get(x["d"])
                ms = sorted(m for m in bars if m >= 15)
                mx = 0.0
                for j in range(15, len(ms)):
                    w = [bars[m] for m in ms[j - 15:j + 1]]
                    mx = max(mx, max(v[1] for v in w) - min(v[2] for v in w))
                if atr:
                    out["thr"].append(round(0.4 * atr))
                    out["max15"].append(round(mx))
                    out["weak"] += mx < 0.4 * atr
            else:
                out["m30"] += x["plan"] not in ("BO", "MR")
        return out
    if name in ("txRebound", "txNight"):
        return {"kind": "tx", "days": None}
    return None


# ------------------------------------------------------------------ ② 重播（每個策略開一個子程序：早盤力竭要 8GB）
# 偏離判定以「進場月份」為一個樣本的策略：持有期長、同一個月進場的交易一起漲跌，把每筆當獨立樣本會讓標準誤太小、警報太容易響
# （2026-12-14 使用者同意。族群點火「只買最強 3 檔」版本、資料到 12-04：歷史上每週檢查 554 次，每筆算法 16% 的週亮偏離、按月算 8%；
#   12-04 那次每筆算法亮（近 60 天每筆 -3.12% < 門檻 +0.59%），按月算沒亮（月平均 -2.69% > 門檻 -10.87%））
DRIFT_BY_MONTH = {"theme"}

# 當沖空單的重播口徑（2026-12-19 起，研究定；推播時間 PR 449）：dt_entry.py
#   85g 09:05、漲停隔日黑K 09:01（2026-12-28 起，原本 09:05）、空族群弱勢 09:20 的 1 分 K 開盤價；高當沖比 09:00 開盤；進場前已碰停損＝已噴出不空（不算交易）；
#   沒有 1 分 K（2020-03 以前、或還沒抓到）退回開盤價並標註。偏離基準改用 docs/research/dt_besttime.md 對應時點的每筆平均。
DT_TIMED = ("g85", "luLock", "gWeak", "dtFade")
BESTTIME = ROOT / "data" / "research" / "dt_besttime.json"


def _dt_timed_run(name: str, param_sets: list[dict]):
    import research_live_sop as L
    import research_scorecard as SC
    import dt_entry as DE
    from collections import defaultdict
    px = SC.px()
    keys = set()
    for p in param_sets:   # 只載入會用到的 1 分 K（全部載入記憶體不夠）
        for t, c, i, lo, hi in L._sigs(name, p)[0]:
            if i + 1 < len(px[c]):
                keys.add((px[c][i + 1][0], c))
    m1 = DE.M1(keys)

    def run(params: dict, cost_mult: float = 1.0, seed: int | None = None):
        sigs, since = L._sigs(name, params)
        trades, byd = [], defaultdict(list)
        for t, c, i, lo, hi in sigs:
            d = px[c]
            if (since and t < since) or i + 1 >= len(d):
                continue
            cl, (o1, h1, l1, c1) = d[i][4], d[i + 1][1:5]
            gap = round((o1 / cl - 1) * 100, 2)
            if abs(c1 / cl - 1) > 0.11 or gap <= -9.5 or gap >= SC.DT_STOP or not (lo <= gap < hi):
                continue
            d1 = d[i + 1][0]
            x = DE.short_at(name, o1, h1, c1, cl, m1.bars(d1, c) if DE.ENTRY_M.get(name) and d1 >= "2020-03" else None, SC.DT_STOP)
            if x["skip"]:
                continue
            ret = x["ret"] - SC.DT_COST * cost_mult
            trades.append({"in": d1, "out": d1, "ret": ret / 100, "hold": 0, "code": c, "stopped": x["stopped"], "basis": x["basis"]})
            byd[d1].append(ret)
        return L._pnl_result(trades, byd, SC.all_days())
    return run


def _besttime_base(name: str) -> float | None:
    """dt_besttime.json 對應時點（樣本內＋樣本外合併）的每筆平均（%，已扣成本）"""
    import dt_entry as DE
    try:
        cell = json.loads(BESTTIME.read_text(encoding="utf-8"))["strats"][name]["cells"][str(DE.ENTRY_M.get(name, 0))]
    except Exception:  # noqa: BLE001
        return None
    a, b = cell.get("IS") or {}, cell.get("OOS") or {}
    n = (a.get("n") or 0) + (b.get("n") or 0)
    return ((a.get("avg") or 0) * (a.get("n") or 0) + (b.get("avg") or 0) * (b.get("n") or 0)) / n if n else None


def _month_means(trades: list[dict]) -> dict:
    """進場月份 → 該月進場交易的平均報酬（%）"""
    g: dict[str, list[float]] = {}
    for t in trades:
        g.setdefault(t["in"][:7], []).append(t["ret"] * 100)
    return {k: st.mean(v) for k, v in sorted(g.items())}


def one(name: str, a: str, b: str, opt: bool) -> dict:
    import research_live_sop as L
    from bt import validate as V
    spec, run, _ = L.JOBS[name]
    if name in DT_TIMED:
        sets = [spec.params] + ([{**spec.params, k: v} for k, vals in (spec.grid or {}).items() for v in vals] if opt else [])
        run = _dt_timed_run(name, sets)
    base = run(spec.params)
    days = sorted(base.rets())
    full = V.metrics(base) or {}
    rec_from = days[-250] if len(days) > 250 else days[0]
    d60_from = days[-60] if len(days) > 60 else days[0]
    m60, m250 = V.metrics(base, d60_from) or {}, V.metrics(base, rec_from) or {}
    mw = V.metrics(base, a, b) or {}
    tr = base.trades
    h = (spec.params or {}).get("hold")
    if spec.kind == "swing" and h:   # 還沒抱滿的部位（出場日＝資料最後一天）是持有中、未實現，不算當週出場的交易
        for t in tr:
            t["open"] = t["out"] == days[-1] and t.get("hold", h) < h
    opens = [t for t in tr if t.get("open")]
    tr = [t for t in tr if not t.get("open")]
    wk = [t for t in tr if a <= t["out"] <= b]
    allr = [t["ret"] * 100 for t in tr]
    st_all = [t for t in tr if "stopped" in t]
    res = {"name": spec.name, "id": spec.id, "kind": spec.kind, "params": spec.params, "stop": spec.stop, "last": days[-1],
           "lastTrade": max((t["out"] for t in tr), default=None), "perWeek": len(tr) / max(len(days) / 5, 1),
           "week": _stat([t["ret"] * 100 for t in wk]), "d60": _stat([t["ret"] * 100 for t in tr if t["out"] >= d60_from]), "full": _stat(allr),
           "weekPnl": mw.get("sum"), "sharpe60": m60.get("sharpe"), "sharpe250": m250.get("sharpe"), "sharpeFull": full.get("sharpe"),
           "dd60": m60.get("mdd"), "dd250": m250.get("mdd"), "ddFull": full.get("mdd"),
           "stopWeek": (sum(t["stopped"] for t in wk if "stopped" in t) / len(wk)) if wk and st_all else None,
           "stopFull": (sum(t["stopped"] for t in st_all) / len(st_all)) if st_all else None,
           "weekTrades": [{"date": t["out"], "in": t["in"], "code": t.get("code"), "ret": t["ret"] * 100, "stopped": t.get("stopped"), "hold": t.get("hold")} for t in wk][:60],
           "openPos": [{"in": t["in"], "code": t.get("code"), "ret": t["ret"] * 100, "hold": t.get("hold")} for t in opens]}
    if name in DT_TIMED:
        import dt_entry as DE
        res["entryAt"] = DE.hm(name)
        res["noM1Week"] = sum(t.get("basis") != "1m" for t in wk) if DE.ENTRY_M.get(name) else 0
        for t, w in zip(res["weekTrades"], wk):
            t["basis"] = w.get("basis")
    if not wk:
        try:
            res["diag"] = _diag(name, spec.params, a, b)
        except Exception as e:  # noqa: BLE001
            res["diag"] = {"kind": "error", "error": _err(str(e))}
    f = res["full"]
    if res["d60"]["n"] >= 10 and f["n"] > 30:
        if name in DRIFT_BY_MONTH:
            mon_all = list(_month_means(tr).values())
            mon60 = list(_month_means([t for t in tr if t["out"] >= d60_from]).values())
            if len(mon_all) > 3 and mon60:
                se = st.pstdev(mon_all) / math.sqrt(len(mon60))
                res["drift"] = st.mean(mon60) < st.mean(mon_all) - 2 * se
                res["se2"] = 2 * se
                res["driftBy"] = {"unit": "month", "avg60": st.mean(mon60), "full": st.mean(mon_all), "n60": len(mon60), "nFull": len(mon_all)}
        elif name in DT_TIMED and _besttime_base(name) is not None:
            base_avg = _besttime_base(name)
            r1 = [t["ret"] * 100 for t in tr if t.get("basis") == "1m" or (not DE.ENTRY_M.get(name) and t["in"] >= "2020-03")]
            se = st.pstdev(r1 or allr) / math.sqrt(res["d60"]["n"])
            res["drift"] = res["d60"]["avg"] < base_avg - 2 * se
            res["se2"] = 2 * se
            res["driftBy"] = {"unit": "besttime", "full": base_avg, "at": DE.hm(name)}
        else:
            se = st.pstdev(allr) / math.sqrt(res["d60"]["n"])
            res["drift"] = res["d60"]["avg"] < f["avg"] - 2 * se
            res["se2"] = 2 * se
    if opt and spec.grid:
        sug, rows = [], []
        s0f, s0r = res["sharpeFull"], res["sharpe250"]
        for k, vals in spec.grid.items():
            for v in vals:
                if v == spec.params.get(k):
                    continue
                r = run({**spec.params, k: v})
                sf, sr = (V.metrics(r) or {}).get("sharpe"), (V.metrics(r, rec_from) or {}).get("sharpe")
                rows.append({"param": k, "value": v, "sharpeFull": sf, "sharpe250": sr})
                if sf and sr and s0f and s0r and sf >= s0f * 1.1 and sr >= s0r * 1.1 and sf >= V.GATE["sharpe_full"]:
                    sug.append({"param": k, "from": spec.params.get(k), "to": v, "sharpeFull": [s0f, sf], "sharpe250": [s0r, sr]})
        res["grid"], res["suggest"] = rows, sug
    return res


def replay(names: list[str], a: str, b: str, opt: bool) -> dict:
    out = {}
    for n in names:
        try:
            p = subprocess.run([sys.executable, "-u", __file__, "--one", n, "--from", a, "--to", b] + ([] if opt else ["--no-opt"]),
                               capture_output=True, text=True, timeout=3600)
            line = [x for x in p.stdout.splitlines() if x.startswith("@@")]
            out[n] = json.loads(line[-1][2:]) if line else {"error": _err(p.stderr or p.stdout)}
        except subprocess.TimeoutExpired:
            out[n] = {"error": "逾時"}
        print(f"  {n}：{'失敗 ' + out[n]['error'][:100] if 'error' in out[n] else '完成'}", flush=True)
    return out


# ------------------------------------------------------------------ ③④ 每個策略的報告
def f2(x, u="%"):
    return "不知道" if x is None else f"{x:+.2f}{u}"


def _names() -> dict:
    try:
        import fetch_intel as FI
        return {c: n for n, c in FI.stock_names().items()}
    except Exception:  # noqa: BLE001
        return {}


def _zero_text(k: str, r: dict, fr: list[dict], L: dict, nm: dict) -> tuple[str, str]:
    """資料都有更新、但當週重播 0 筆：寫出規則在哪一步把候選擋掉 → (完整說明, Telegram 短版)"""
    upto = min((x["last"] for x in fr if x.get("last")), default=None)
    head = f"當週重播 0 筆（平常一週約 {r['perWeek']:.1f} 筆）：資料都有更新到 {upto or '不知道'}，不是資料問題，是規則這週沒有訊號"
    short = f"當週 0 筆（平常約 {r['perWeek']:.1f} 筆）：資料有更新到 {(upto or '不知道')[5:]}，是規則這週沒訊號"
    g = r.get("diag") or {}
    why = why_s = ""
    if g.get("kind") == "dt":
        if not g["n"]:
            why = why_s = "這週沒有股票符合選股條件"
        else:
            parts = "、".join(f"{x} {n} 個" for x, n in g["why"].items() if x != "成交")
            eg = "、".join(f"{nm.get(c, '')}{c} {v:+.1f}%" for c, v in g.get("eg") or [])
            why = f"這週有 {g['n']} 個候選，{parts}" + (f"（例：{eg}）" if eg else "") + "，規則本來就不做"
            top = max(((x, n) for x, n in g["why"].items() if x != "成交"), key=lambda t: t[1], default=None)
            why_s = f"{g['n']} 個候選，{top[1]} 個{top[0]}" if top else f"{g['n']} 個候選"
    elif g.get("kind") == "exhaust":
        why = (f"這週候選 {g['n']} 個、有 1 分 K 的 {g['bars']} 個，都沒有在 09:{g['last']:02d} 前出現力竭型態（或開高 ≥ 3% 不做）"
               if g["n"] else "這週沒有散戶擁擠／高週轉的候選")
        why_s = f"{g['n']} 個候選都沒出現力竭型態" if g["n"] else "沒有候選"
    elif g.get("kind") == "txTrial":
        why = f"這週 {g['days']} 天：09:15 位置在中間做 2:1 的 {g['s21']} 天、順勢的 {g['m30']} 天"
        why_s = f"{g['m30']} 天走順勢" if g["m30"] else f"{g['s21']} 天做 2:1 都沒觸發"
        if g.get("thr"):
            why += (f"；順勢要 15 分鐘走 0.4 ATR（約 {min(g['thr'])}～{max(g['thr'])} 點），這週 15 分鐘最大波動 {min(g['max15'])}～{max(g['max15'])} 點，"
                    f"{g['weak']} 天波動不夠、其他天沒有同時突破 30 分鐘高低點 → 沒有訊號")
            why_s += f"，順勢要 15 分鐘走約 {min(g['thr'])} 點以上，{g['weak']} 天波動不夠"
    elif g.get("kind") == "txRegime":
        why = why_s = f"這週 {g['days']} 天裡有 {g['m30']} 天判斷不做"
    elif g.get("kind") == "error":
        why = f"診斷失敗：{g['error']}"
    live = ""
    if (L or {}).get("week") is not None:
        live = f"；實盤也是 {L['week']['n']} 筆" if not L["week"]["n"] else f"；實盤 {L['week']['n']} 筆（重播 0 筆，要對一下推播名單）"
    return head + ("：" + why if why else "") + live, short + ("（" + why_s + "）" if why_s else "") + live


def _prev_status(b: str) -> dict:
    """上一週（7～9 天前）的週復盤：{策略: 狀態}；用來判斷「已連續 2 週偏離」。中間漏跑一週就不算連續"""
    fs = [f for f in OUT.glob("20*.json") if f.stem < b and 5 <= (date.fromisoformat(b) - date.fromisoformat(f.stem)).days <= 9]
    if not fs:
        return {}
    try:
        j = json.loads(max(fs).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {r.get("key"): r.get("status") or "" for r in j.get("reports") or []}


# 大盤濾網已經測過的策略：寫測過的結果，不要寫「未測」
MKT_FILTER_TESTED = {
    "gWeak": ("大盤濾網研究測過、不加（docs/research/live_gweak.md 第 8、13、15 點）：加權在 20 日線上每筆 +0.40%、線下 +0.51%，兩邊都賺；"
              "前一天加權漲 ≥ 1% 每筆只剩 +0.16%（跌 ≥ 1% 是 +1.03%）；季線上 +0.46%、季線下 +0.29%"),
}


# ------------------------------------------------------------------ 12-27 後上線、重播清單（research_live_sop）沒有的策略：只看實盤／紙上紀錄
def _S(f):
    return _load(ROOT / "data" / "strategy" / f, {}) or {}


def _x_dtentry(k):
    def f():
        d = _S("dtentry_paper.json").get("days") or {}
        return ([{"date": day, "code": r.get("code"), "name": r.get("name"), "ret": r["ret"], "stopped": r.get("why") == "停損"}
                 for day, v in sorted(d.items()) for r in ((v.get(k) or {}).get("new") or []) if r.get("ret") is not None], [], min(d) if d else None)
    return f


def _x_dt50(k):
    def f():
        d = _S("dt50_paper.json")
        return ([{"date": t["d"], "code": t.get("code"), "name": t.get("name"), "ret": t["ret"], "stopped": t.get("why") == "停損"}
                 for t in d.get("trades") or [] if t.get("k") == k and t.get("ret") is not None], [], d.get("start"))
    return f


def _x_blackbody():
    d = ((_S("dt_trial.json").get("strats") or {}).get("blackbody") or {})
    return ([{"date": t["date"], "code": t.get("code"), "name": t.get("name"), "ret": t["ret"], "stopped": bool(t.get("hitStop"))}
             for t in d.get("trades") or [] if t.get("picked") and t.get("ret") is not None], [], (d.get("summary") or {}).get("since"))


def _x_covernext():
    d = _S("covernext_live.json")
    return ([{"date": t["date"], "code": t.get("code"), "name": t.get("name"), "ret": t["ret"], "note": t.get("exitWhy") or ""}
             for t in d.get("trades") or [] if t.get("ret") is not None], [], d.get("start"))


def _x_disprule():
    d = _S("disprule_paper.json")
    done = [{"date": t.get("exitDate"), "code": t.get("code"), "name": t.get("name"), "ret": t["net"], "note": f"{t.get('entryDate', '')[5:]} 進場"}
            for t in d.get("trades") or [] if t.get("status") == "出場" and t.get("net") is not None]
    hold = [{"code": t.get("code"), "name": t.get("name"), "in": t.get("entryDate"), "note": t.get("status")} for t in d.get("trades") or [] if t.get("status") != "出場"]
    return done, hold, min((x["date"] for x in d.get("days") or []), default=None)


def _x_ovndip():
    d = _S("ovndip_paper.json")
    tr = d.get("trades") or []
    done = [{"date": t.get("out"), "code": t.get("code"), "name": t.get("name"), "ret": t["ret"], "note": f"{t.get('in', '')[5:]} 買"}
            for t in tr if t.get("gate") and t.get("ret") is not None]
    hold = [{"code": t.get("code"), "name": t.get("name"), "in": t.get("in"), "note": "持有中"} for t in tr if t.get("gate") and t.get("ret") is None]
    shadow = [t for t in tr if not t.get("gate") and t.get("ret") is not None]
    return done, hold, d.get("start"), (f"溢價開關關著、只記對照的 {len(shadow)} 筆：每筆 {f2(st.mean(t['ret'] for t in shadow))}（不算實際推播）" if shadow else None)


def _x_early_rev():
    s = ((_S("swing2_paper.json").get("strategies") or {}).get("sx_early_rev") or {})
    pf = ((s.get("portfolio") or {}).get("open") or {})   # 推播用隔天開盤買版
    done = [{"date": str(t.get("out") or t.get("exit") or "")[:10], "code": t.get("code"), "name": t.get("name"), "ret": t.get("ret")}
            for t in pf.get("trades") or [] if isinstance(t, dict) and t.get("ret") is not None]
    hold = [{"code": t.get("code"), "name": t.get("name"), "in": t.get("in") or t.get("entry")} for t in pf.get("open") or [] if isinstance(t, dict)]
    return done, hold, None, "第一份名單 2027-01-12（營收截止日後第 1 天），之前 0 筆正常"


def _x_climb():
    d = _S("climb_live.json")
    done = [{"date": str(t.get("exitDate") or t.get("out") or "")[:10], "code": t.get("code"), "name": t.get("name"), "ret": t.get("ret")}
            for t in d.get("trades") or [] if isinstance(t, dict) and t.get("ret") is not None]
    hold = [{"code": p.get("code"), "name": p.get("name"), "in": p.get("entryDate"), "ret": p.get("ret"), "note": f"第 {p.get('day')} 天"} for p in d.get("pos") or []]
    return done, hold, None


EXTRA_LIVE = {   # 鍵: (名稱, 讀紀錄的函式, 紀錄檔)
    "H1": ("隔夜強日內弱（當沖空）", _x_dtentry("H1"), "dtentry_paper.json 新版（09:01 空、進場分數最差三成不做）"),
    "blackbody": ("股性黑K（當沖空）", _x_blackbody, "dt_trial.json（09:05 快照現價進場）"),
    "HOT": ("人氣王收紅（當沖空）", _x_dt50("HOT"), "dt50_paper.json"),
    "V1X": ("當沖比暴增（當沖空）", _x_dt50("V1X"), "dt50_paper.json"),
    "covernext": ("融券最後回補日隔天放空", _x_covernext, "covernext_live.json"),
    "disprule": ("處置股下跌（隔日沖）", _x_disprule, "disprule_paper.json"),
    "ovndip": ("鎖漲停打開低接（隔日沖）", _x_ovndip, "ovndip_paper.json（溢價開關打開才算）"),
    "earlyRev": ("營收搶跑（波段）", _x_early_rev, "swing2_paper.json sx_early_rev（隔天開盤買版）"),
    "climb": ("量價齊揚（波段）", _x_climb, "climb_live.json"),
}


def extra_live_reports(a: str, b: str) -> list[dict]:
    reps = []
    for k, (nm_, fn, src) in EXTRA_LIVE.items():
        try:
            got = fn()
        except Exception as e:  # noqa: BLE001
            reps.append({"key": k, "name": nm_, "kind": "liveOnly", "status": "紀錄讀取失敗", "live": {}, "replay": None,
                         "improve": [f"讀 {src} 失敗：{_err(str(e))[:120]}"], "optimize": []})
            continue
        done, hold, since, extra = (list(got) + [None, None])[:4] if len(got) < 4 else got
        since = min([x for x in [since] + [t.get("date") for t in done] if x], default=None)
        wk = [t for t in done if a <= (t.get("date") or "") <= b]
        L = {"unit": "%", "week": _stat([t["ret"] for t in wk]), "d60": _stat([t["ret"] for t in done]), "trades": wk, "hold": hold, "src": src}
        imp = []
        w, al = L["week"], L["d60"]
        imp.append(f"當週出場 {w['n']} 筆" + (f"、每筆 {f2(w['avg'])}、勝率 {w['win']:.0%}、合計 {f2(w['sum'])}" if w["n"] else "")
                   + f"；紀錄開始以來（{since or '不知道'} 起）{al['n']} 筆" + (f"、每筆 {f2(al['avg'])}" if al["n"] else ""))
        worst = sorted([t for t in wk if t["ret"] < 0], key=lambda t: t["ret"])[:3]
        if worst:
            imp.append("當週最差：" + "、".join(f"{t['date'][5:]} {t.get('name') or ''}{t.get('code') or ''} {f2(t['ret'])}" + ("（停損）" if t.get("stopped") else "") for t in worst))
        if hold:
            imp.append(f"持有中 {len(hold)} 筆（未實現，不算當週交易）：" + "、".join(
                f"{t.get('name') or ''}{t.get('code') or ''}" + (f" {f2(t['ret'])}" if t.get("ret") is not None else "") + (f"（{str(t.get('in') or '')[5:]} 進場）" if t.get("in") else "")
                for t in hold))
        if extra:
            imp.append(extra)
        if al["n"] < 30:
            imp.append(f"紀錄只有 {al['n']} 筆，還不能判斷有沒有偏離回測（滿 30 筆再比）")
        imp.append(f"實盤欄來源：{src}")
        reps.append({"key": k, "name": nm_, "kind": "liveOnly", "status": "只看紀錄", "live": L, "replay": None, "improve": imp, "improveShort": imp[1:] or imp,
                     "optimize": ["研究的重播清單（research_live_sop）還沒有這個策略，沒有同規則重播和參數檢討"]})
    return reps


def build_reports(a: str, b: str, lv: dict, rp: dict) -> list[dict]:
    nm = _names()
    prev = _prev_status(b)
    reps = []
    for k, r in rp.items():
        L = lv.get(LIVE_KEY.get(k, ""), {})
        imp, opt, short = [], [], {}
        if "error" in r:
            reps.append({"key": k, "name": k, "status": "重播失敗", "improve": [f"重播失敗：{r['error'][:120]}"], "optimize": [], "live": L, "replay": None})
            continue
        for t in r["weekTrades"]:
            t["name"] = "台指期" if k.startswith("tx") else nm.get(t.get("code") or "", "")
        fr = freshness(k, b, r.get("last"))
        stale = [x for x in fr if not x["ok"]]
        again = bool(r.get("drift")) and "偏離" in (prev.get(k) or "")   # 上週也偏離＝已連續 2 週
        if stale:
            short[len(imp)] = ("⚠ 重播資料沒更新到這週（" + "、".join(f"{x['label'].split(' ')[0]}只到 {(x['last'] or '不知道')[5:]}" for x in stale)
                               + "）→ 這週重播不算數")
            imp.append("⚠ 重播資料沒更新到這週：" + "、".join(f"{x['label']} 只到 {x['last'] or '不知道'}（要到 {x['need']}）" for x in stale)
                       + " → 這週重播不算數；補法：" + "；".join(dict.fromkeys(FIX[x["key"]] for x in stale)))
        elif not r["week"]["n"] and (r.get("perWeek") or 0) >= 2:
            long_, short[len(imp)] = _zero_text(k, r, fr, L, nm)
            imp.append(long_)
        if r.get("drift"):
            db = r.get("driftBy")
            imp.append((f"⚠ 偏離：近 60 天每筆 {f2(r['d60']['avg'])}，比研究的 {db['at']} 放空回測每筆 {f2(db['full'])}（dt_besttime，2020-03 起）"
                        f"低超過 2 個標準誤（{r['se2']:.2f}%）→ " if db and db.get("unit") == "besttime" else
                        f"⚠ 偏離：近 60 天出場的交易按進場月份平均 {f2(db['avg60'])}（{db['n60']} 個月），比全期每月平均 {f2(db['full'])} "
                        f"低超過 2 個標準誤（{r['se2']:.2f}%，同月進場的交易一起漲跌，所以以月為一個樣本）→ " if db else
                        f"⚠ 偏離：近 60 天每筆 {f2(r['d60']['avg'])}，比全期 {f2(r['full']['avg'])} 低超過 2 個標準誤（{r['se2']:.2f}%）→ ")
                       + ("上週也偏離＝已連續 2 週 → 照規則暫停推播、重做研究（要你確認才停）" if again else "建議部位減半；連續 2 週偏離就暫停、重做研究"))
        if r.get("noM1Week"):
            imp.append(f"這週重播有 {r['noM1Week']} 筆沒有 1 分 K，用開盤價代替 {r.get('entryAt')} 進場（{'無 1 分 K、用開盤價'}）")
        if r.get("sharpe60") is not None and r["sharpe60"] < 0:
            imp.append(f"近 60 天夏普 {r['sharpe60']:.2f} 是負的（全期 {r['sharpeFull']:.2f}）→ 這段期間策略失效，先小量或觀望")
        if r.get("stopWeek") is not None and r.get("stopFull") is not None and r["week"]["n"] >= 5 and r["stopWeek"] - r["stopFull"] >= 0.15:
            imp.append(f"當週停損比例 {r['stopWeek']:.0%}，比全期 {r['stopFull']:.0%} 高很多 → 多半是強勢盤（空單被軋），"
                       + MKT_FILTER_TESTED.get(k, "可以考慮加大盤濾網（未測）"))
        if L.get("week", {}).get("n") and r["week"]["n"] and L.get("unit") == "%":
            gap = L["week"]["avg"] - r["week"]["avg"]
            if abs(gap) >= 0.5:
                imp.append(f"實盤每筆 {f2(L['week']['avg'])} vs 同規則重播 {f2(r['week']['avg'])}（差 {gap:+.2f} 個百分點）→ "
                           + ("實盤比較差：檢查推播標的、成交價、滑價是否跟規則一致" if gap < 0 else "實盤比重播好（推播名單比較精簡），維持"))
        lw = [t for t in (L.get("trades") or []) if t.get("ret") is not None]
        src = lw if lw else r["weekTrades"]
        worst = sorted([t for t in src if t.get("ret") is not None], key=lambda t: t["ret"])[:3]
        if worst and worst[0]["ret"] < 0:
            u = L.get("unit", "%") if lw else "%"
            imp.append("當週最差：" + "、".join(f"{t['date'][5:]} {t.get('name') or ''}{t.get('code') or ''} {f2(t['ret'], u)}" + ("（停損）" if t.get("stopped") else "") for t in worst if t["ret"] < 0))
        if not imp:
            imp.append("沒有異常：近 60 天表現在全期的正常範圍內，維持現有規則")
        if k == "exdiv":
            imp.append("實盤：除息日開盤放空只推名單、沒有記每筆進出場 → 實盤損益不知道（要記的話，營運另外加紀錄檔）")
        if r.get("openPos"):
            op = r["openPos"]
            imp.append(f"持有中 {len(op)} 筆（還沒出場、未實現，不算當週交易）：目前平均 {f2(st.mean(t['ret'] for t in op))}；"
                       + "、".join(f"{t['code']} {f2(t['ret'])}（{t['in'][5:]} 進場、第 {t['hold']} 天）" for t in sorted(op, key=lambda t: t["in"])))
        if L.get("src"):
            imp.append(f"實盤欄來源：{L['src']}")
        for s in r.get("suggest") or []:
            opt.append(f"{s['param']}：{s['from']} → {s['to']}（全期夏普 {s['sharpeFull'][0]:.2f}→{s['sharpeFull'][1]:.2f}、近 250 天 {s['sharpe250'][0]:.2f}→{s['sharpe250'][1]:.2f}）→ 建議換，等你確認")
        if r.get("grid") and not r.get("suggest"):
            best = max(r["grid"], key=lambda g: g["sharpe250"] or -9)
            opt.append(f"鄰近參數沒有在全期和近一年都明顯比較好，維持 {json.dumps(r['params'], ensure_ascii=False)}"
                       + (f"（近一年最好的是 {best['param']}={best['value']}，近 250 天夏普 {best['sharpe250']:.2f}，但全期沒有更好）" if best.get("sharpe250") is not None else ""))
        if not r.get("grid"):
            opt.append("這個策略沒有可調的參數表（未測）")
        if k in ("g85", "dtFade", "luLock", "gWeak"):
            opt.append("當沖參數另由 daytrade_lab.py tune 每週六用近 120 天自動調（使用者指定固定的不調）")
        status = ("⚠ 連續 2 週偏離" if again else "⚠ 偏離") if r.get("drift") else ("近 60 天虧" if (r.get("sharpe60") or 0) < 0 else "正常")
        if stale:
            status = "⚠ 資料沒更新" + ("" if status == "正常" else "、" + status)
        reps.append({"key": k, "name": r["name"], "kind": r.get("kind"), "status": status, "params": r["params"], "stop": r.get("stop"), "data": fr,
                     "live": L, "replay": {x: r.get(x) for x in ("week", "d60", "full", "weekPnl", "sharpe60", "sharpe250", "sharpeFull", "dd60", "dd250", "ddFull",
                                                                  "stopWeek", "stopFull", "weekTrades", "last", "lastTrade", "perWeek", "grid", "entryAt", "noM1Week", "openPos")},
                     "improve": imp, "improveShort": [short.get(i, x) for i, x in enumerate(imp)], "optimize": opt})
    for k, (nm_, _) in EXTRA.items():
        L = lv.get(k) or {}
        imp = ["淨值紀錄不到一週，還不能檢討"] if L.get("weekRet") is None else [f"當週淨值 {L['weekRet']:+.2f}%"]
        reps.append({"key": k, "name": nm_, "kind": "rotation", "status": "試行", "live": L, "replay": None, "improve": imp,
                     "optimize": ["參數檢討看 docs/research/momo_rotation.md（SOP 重算），每週只看執行"]})
    return reps


def md(a: str, b: str, reps: list[dict]) -> str:
    L = [f"# 每週復盤檢討 {a}～{b}", "", "> scripts/weekly_review.py 產生；網頁：復盤檢討（/weekly-review）", ""]
    for r in reps:
        rp, lv = r.get("replay") or {}, r.get("live") or {}
        L += [f"## {r['name']}（{r['status']}）", ""]
        if lv.get("week"):
            w = lv["week"]
            L.append(f"- 實盤：{w['n']} 筆、每筆 {f2(w['avg'], lv['unit'])}、勝率 {'不知道' if w['win'] is None else format(w['win'], '.0%')}、合計 {f2(w['sum'], lv['unit'])}")
        if rp:
            L.append(f"- 重播：當週 {rp['week']['n']} 筆、每筆 {f2(rp['week']['avg'])}；夏普 近60／近250／全期 "
                     + "／".join("不知道" if x is None else f"{x:.2f}" for x in (rp["sharpe60"], rp["sharpe250"], rp["sharpeFull"]))
                     + "；DD 近60／近250／全期 " + "／".join("不知道" if x is None else f"{x:.1f}%" for x in (rp["dd60"], rp["dd250"], rp["ddFull"])))
        tr = [t for t in (lv.get("trades") or []) if t.get("ret") is not None] or (rp.get("weekTrades") or [])
        if tr:
            L.append("- 標的：" + "、".join(f"{t['date'][5:]} {t.get('name') or ''}{t.get('code') or ''} {f2(t['ret'], lv.get('unit', '%') if lv.get('trades') else '%')}" for t in tr[:20]))
        L.append("- 怎麼改善：" + "；".join(r["improve"]))
        L.append("- 優化點：" + "；".join(r["optimize"]))
        L.append("")
    return "\n".join(L)


def card(a: str, b: str, reps: list[dict], dry: bool):
    from line_flex import Msg
    reps = [r for r in reps if r.get("key") not in DROPPED]   # 已取消的策略不推（網站復盤頁照顯示）
    m = Msg(("【測試】" if dry else "") + f"🗓 每週復盤檢討 {a[5:].replace('-', '/')}～{b[5:].replace('-', '/')}", f"{len(reps)} 個策略", accent="#4f8cff")
    for r in reps:
        rp, lv = r.get("replay") or {}, r.get("live") or {}
        m.section(f"{r['name']}", r["status"])
        if lv.get("week") and lv["week"]["n"]:
            w = lv["week"]
            m.kv("實盤", f"{w['n']} 筆、每筆 {f2(w['avg'], lv['unit'])}、勝率 {w['win']:.0%}、合計 {f2(w['sum'], lv['unit'])}", up=w["sum"] > 0)
        elif lv.get("weekRet") is not None:
            m.kv("實盤", f"淨值 {lv['weekRet']:+.2f}%", up=lv["weekRet"] > 0)
        if rp:
            wk = f"當週 {rp['week']['n']} 筆 {f2(rp['week']['avg'])}" if rp["week"]["n"] else "當週沒有交易"
            ddn = "（保證金計）" if str(r.get("key", "")).startswith("tx") else ""
            m.kv("重播", f"{wk}｜夏普 近60 {'—' if rp['sharpe60'] is None else format(rp['sharpe60'], '.2f')}／全期 {'—' if rp['sharpeFull'] is None else format(rp['sharpeFull'], '.2f')}｜DD 近60 {'—' if rp['dd60'] is None else format(rp['dd60'], '.1f') + '%'}{ddn}",
                 up=(rp["week"]["avg"] or 0) > 0 if rp["week"]["n"] else None)
        for x in (r.get("improveShort") or r["improve"])[:2]:
            m.line("🔧 " + x[:160])
        for x in r["optimize"][:1]:
            m.line("🎯 " + x[:160], color="#475569")
    m.note("🔧 怎麼改善、🎯 優化點；參數建議不會自動換，要你確認。完整內容（每檔標的、DD、夏普）：網頁「復盤檢討」")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--no-opt", action="store_true")
    ap.add_argument("--week", help="那一週的週一（YYYY-MM-DD）")
    ap.add_argument("--one")
    ap.add_argument("--from", dest="a")
    ap.add_argument("--to", dest="b")
    x = ap.parse_args()
    if x.one:
        print("@@" + json.dumps(one(x.one, x.a, x.b, not x.no_opt), ensure_ascii=False, default=float))
        return 0
    from zoneinfo import ZoneInfo
    if x.week:
        a = x.week
        b = (date.fromisoformat(a) + timedelta(days=4)).isoformat()
    else:
        a, b = week_of(datetime.now(ZoneInfo("Asia/Taipei")).date())
    import research_live_sop as L
    names = [n for n in L.JOBS if n not in DROPPED and (not x.only or n in x.only.split(","))]   # 已取消的策略不重播、不列
    print(f"每週復盤 {a}～{b}：{len(names)} 個策略", flush=True)
    lv = live(a, b)
    rp = replay(names, a, b, not x.no_opt)
    reps = build_reports(a, b, lv, rp)
    if not x.only:
        reps += extra_live_reports(a, b)
    m = card(a, b, reps, x.dry_run)
    print(m.text())
    if x.dry_run:
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    DOC.mkdir(parents=True, exist_ok=True)
    doc = {"from": a, "to": b, "createdAt": datetime.now(ZoneInfo("Asia/Taipei")).isoformat(timespec="minutes"), "reports": reps}
    (OUT / f"{b}.json").write_text(json.dumps(doc, ensure_ascii=False, default=float), encoding="utf-8")
    (DOC / f"{b}.md").write_text(md(a, b, reps), encoding="utf-8")
    import notify
    notify.send_telegram(m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
