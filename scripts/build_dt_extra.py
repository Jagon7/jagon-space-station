"""
網站專用（只給網站顯示）：漲停隔日黑K、恐慌開盤／連跌開低搶反彈、動能輪動三頁的前端資料
  來源（都是營運／研究產生的檔，這裡只讀、不改）：
    data/strategy/limitup_lock.json       漲停隔日黑K 明日候選（limitup_lock.py）
    data/strategy/margincall_pre.json     連跌開低 前一晚名單（margincall_pre.py）
    data/flow/<日期>.json 的 preopen      08:58:40 試撮判斷、09:00 開盤、09:15 檢查（preopen_live.py）
    data/strategy/momo_rotation_live.json 動能輪動紙上組合（momo_rotation_live.py）
    data/research/registry.json、scorecard.json  回測數值
    data/research/strat_ev.json           分數 → 預期每筆報酬
    data/strategy/nh_lowdt_live.json      大型低當沖比新高（小量試行）名單與持倉（營運產生；還沒有就顯示空狀態）
    data/strategy/dt_preview.json         當沖明日預覽（營運 notify.py 每晚寫，順序跟 Telegram 推播一樣，含分數、是否低於門檻、預期報酬）
    data/strategy/preopen_journal.json    開盤前試撮紀錄（營運 preopen_live.py），這裡取狂歡開盤放空（strat＝euphoria）
    data/flow/wap_list.json               疑似投信連續賣（11:30）名單與收盤後驗證（營運產生；研究 docs/research/wap.md）
  輸出：public/data/limitup_lock.json、panic_rebound.json、momo_rotation.json、nh_lowdt.json、climb.json、dt_preview.json、euphoria.json、wap_list.json
"""
from __future__ import annotations

import json
import re
from pathlib import Path


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return default


def _dump(path: Path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _r(x, n=2):
    return None if x is None else round(x, n)


def ev_of(ev_doc: dict, strat: str, score):
    """strat_ev.json：分數 → 預期每筆（%，扣成本）；查不到回 None（頁面寫「不知道」）"""
    if score is None:
        return None
    row = (((ev_doc or {}).get("strategies") or {}).get(strat) or {}).get("ev", {}).get(str(int(score)))
    return None if not row else _r(row.get("ev"), 2)


def _reg(reg: dict, key: str) -> dict | None:
    it = ((reg or {}).get("items") or {}).get(key)
    if not it:
        return None
    return {"name": it.get("name"), "verdict": it.get("verdict"), "date": it.get("date"), "sharpe": _r(it.get("sharpe")),
            "oosSharpe": _r(it.get("oosSharpe")), "ann": _r(it.get("ann"), 1), "mdd": _r(it.get("mdd"), 1), "n": it.get("n"),
            "live": it.get("live")}


def build_limitup(data_dir: Path, out: Path):
    lu = _load(data_dir / "strategy" / "limitup_lock.json", {}) or {}
    sc = (_load(data_dir / "research" / "scorecard.json", {}) or {}).get("luLock") or {}
    tr = sc.get("trades") or {}
    stats = None if not sc else {
        "from": sc.get("from"), "to": sc.get("to"), "sharpe": _r(sc.get("sharpe")), "mdd": _r(sc.get("mdd"), 1), "mddDays": sc.get("mddDays"),
        "perYearPct": _r(sc.get("perYearPct"), 1), "n": tr.get("n"), "avg": _r(tr.get("avg")), "win": _r(tr.get("win"), 1),
        "stopRate": _r(sc.get("stopRate"), 1), "perDay": _r((sc.get("perDay") or {}).get("avg"), 1),
        "yearly": {k: _r(v, 1) for k, v in (sc.get("yearly") or {}).items()}}
    keep = ("code", "name", "close", "valueYi", "limitNext", "stop", "openLo", "openHi", "main", "top1", "foreign", "weak", "top3",
            "nMajor", "turn", "score", "scoreWhy", "squeeze")
    doc = {k: lu.get(k) for k in ("asof", "next", "updatedAt", "ready", "params", "nLocked", "missing", "backtest")}
    doc["cand"] = [{k: c.get(k) for k in keep} for c in lu.get("cand") or []]
    doc["locked"] = [{k: c.get(k) for k in ("code", "name", "close", "valueYi", "main", "top1", "foreign")} for c in lu.get("locked") or []]
    doc["stats"] = stats
    _dump(out / "limitup_lock.json", doc)
    print(f"漲停隔日黑K：{doc.get('asof')} 候選 {len(doc['cand'])} 檔、鎖漲停 {len(doc['locked'])} 檔 → public/data/limitup_lock.json")


def build_panic(data_dir: Path, out: Path, days: int = 30):
    evd = _load(data_dir / "research" / "strat_ev.json", {}) or {}
    reg = _load(data_dir / "research" / "registry.json", {}) or {}
    mc = _load(data_dir / "strategy" / "margincall_pre.json", {}) or {}
    files = sorted((data_dir / "flow").glob("20*.json"))
    hist = []
    for f in reversed(files):
        d = _load(f, {}) or {}
        p = d.get("preopen")
        if not p:
            continue
        names = {s.get("code"): s.get("name") for s in d.get("stocks") or [] if isinstance(s, dict)}
        op, chk = p.get("open") or {}, p.get("chk0915") or {}
        last = chk.get("last") or {}

        def row(x, strat):
            c = x.get("code")
            o = op.get(c)
            s = (x.get("score") or {})
            sc = s.get("score")
            return {"code": c, "name": x.get("name") or names.get(c) or c, "sim": x.get("sim"), "gap": x.get("gap"), "limit": x.get("limit"),
                    "open": o, "filled": None if o is None or x.get("limit") is None else o <= x["limit"],
                    "p0915": last.get(c), "tier": x.get("tier"), "status": x.get("status"),
                    "score": sc, "scoreParts": s.get("parts") or [], "scoreStatus": s.get("status"), "ev": ev_of(evd, strat, sc)}

        def ranked(rows):
            # 跟推播同一套：因子分數高 → 低，同分再看預期報酬
            return sorted(rows, key=lambda r: (-(r["score"] if r["score"] is not None else -99), -(r["ev"] if r["ev"] is not None else -99)))

        hist.append({"date": d.get("date") or f.stem, "shareSim": p.get("shareSim"), "nSim": p.get("nSim"), "shareOpen": p.get("shareOpen"),
                     "tw0915": chk.get("twApprox"), "panic": ranked([row(x, "panic") for x in p.get("panic") or []]),
                     "mc": ranked([row(x, "mcpre") for x in p.get("mc") or []])})
        if len(hist) >= days:
            break
    doc = {"updatedAt": mc.get("updatedAt"),
           "pre": {"asof": mc.get("asof"), "next": mc.get("next"), "ready": mc.get("ready"), "params": mc.get("params"),
                   "cand": mc.get("cand") or [], "skipped": mc.get("skipped") or [], "backtest": mc.get("backtest")},
           "days": hist,
           "bt": {"panic": _reg(reg, "dt_panic"), "mcpre": _reg(reg, "dt_margincall_pre")},
           "evNote": evd.get("note")}
    _dump(out / "panic_rebound.json", doc)
    print(f"恐慌開盤／連跌開低：明天名單 {len(doc['pre']['cand'])} 檔、試撮紀錄 {len(hist)} 天 → public/data/panic_rebound.json")


def build_momo(data_dir: Path, out: Path):
    m = _load(data_dir / "strategy" / "momo_rotation_live.json", {}) or {}
    reg = _load(data_dir / "research" / "registry.json", {}) or {}
    vol = m.get("vol") or {}
    doc = {k: m.get(k) for k in ("start", "cash", "pos", "pending", "trades", "nav", "lastRun", "checkWeek")}
    doc["volW"] = vol.get("w")
    doc["volAdj"] = vol.get("adj") or []
    doc["bt"] = _reg(reg, "momo_rotation")
    _dump(out / "momo_rotation.json", doc)
    print(f"動能輪動：持股 {len(doc.get('pos') or {})} 檔、交易 {len(doc.get('trades') or [])} 筆、最後執行 {doc.get('lastRun')} → public/data/momo_rotation.json")


def build_nhlowdt(data_dir: Path, out: Path):
    """大型低當沖比新高（sw_nh_lowdt，小量試行，2026-12-17 使用者同意）。資料格式等營運定，這裡盡量寬鬆讀：
    當天名單 cand／picks／today，持倉 pos／holdings（list 或 {代號: {...}}）。停損＝進場 × 0.88（−12%）、到期＝第 20 個交易日，檔案沒給就自己算停損、到期寫不知道。"""
    m = _load(data_dir / "strategy" / "nh_lowdt_live.json", None)
    reg = _load(data_dir / "research" / "registry.json", {}) or {}

    def rows(x):
        if isinstance(x, dict):
            return [{"code": k, **(v if isinstance(v, dict) else {})} for k, v in x.items()]
        return [r for r in (x or []) if isinstance(r, dict)]

    def pick(r, *ks):
        for k in ks:
            if r.get(k) is not None:
                return r[k]
        return None

    pos = []
    for r in rows(pick(m or {}, "pos", "holdings", "positions")):
        entry = pick(r, "entry", "entryPrice", "price", "buy")
        stop = pick(r, "stop", "stopPrice")
        if stop is None and isinstance(entry, (int, float)):
            stop = round(entry * 0.88, 2)
        last = pick(r, "last", "close", "px")
        pos.append({"code": r.get("code"), "name": r.get("name"), "entryDate": pick(r, "entryDate", "in", "date", "buyDate"), "entry": entry,
                    "stop": stop, "expire": pick(r, "expire", "exitDate", "due", "out"), "last": last,
                    "ret": pick(r, "ret", "pnl") if pick(r, "ret", "pnl") is not None else
                    (round((last / entry - 1) * 100, 2) if isinstance(last, (int, float)) and isinstance(entry, (int, float)) and entry else None),
                    "day": pick(r, "day", "held", "holdDays")})
    cand = [{"code": r.get("code"), "name": r.get("name"), "close": pick(r, "close", "price"), "valueYi": pick(r, "valueYi", "value"),
             "dtRatio": pick(r, "dtRatio", "dt", "daytradeRatio"), "note": pick(r, "note", "why")}
            for r in rows(pick(m or {}, "cand", "picks", "today", "signals"))]
    doc = {"ready": m is not None, "asof": pick(m or {}, "asof", "date", "lastRun"), "next": (m or {}).get("next"),
           "updatedAt": (m or {}).get("updatedAt"), "cand": cand, "pos": pos, "trades": rows((m or {}).get("trades"))[-60:],
           "bt": _reg(reg, "sw_nh_lowdt")}
    _dump(out / "nh_lowdt.json", doc)
    print(f"大型低當沖比新高：{'有資料' if m is not None else '營運還沒產生 nh_lowdt_live.json'}，名單 {len(cand)} 檔、持倉 {len(pos)} 檔 → public/data/nh_lowdt.json")


def build_climb(data_dir: Path, out: Path):
    """量價齊揚（sw_climb 混合進場，2026-12-23 使用者要上線）。名單、盤中觸發、持倉由營運寫 data/strategy/climb_live.json，
    格式還在對，這裡寬鬆讀；回測讀 registry（sw_climb_hybrid 優先）與 data/research/reports/sw_climb_hybrid_trades.csv。"""
    import csv
    m = _load(data_dir / "strategy" / "climb_live.json", None)
    reg = _load(data_dir / "research" / "registry.json", {}) or {}

    def rows(x):
        if isinstance(x, dict):
            return [{"code": k, **(v if isinstance(v, dict) else {})} for k, v in x.items()]
        return [r for r in (x or []) if isinstance(r, dict)]

    def pick(r, *ks):
        for k in ks:
            if r.get(k) is not None:
                return r[k]
        return None

    mm = m or {}
    def _f(x):
        return x if isinstance(x, (int, float)) else None

    watch = []
    for r in rows(pick(mm, "watch", "watchlist")):
        ref, vt = _f(pick(r, "ref", "close")), _f(r.get("volThr"))
        watch.append({"code": r.get("code"), "name": r.get("name"), "close": pick(r, "close", "price"), "ref": ref, "pxThr": pick(r, "pxThr", "hi250"),
                      "dist": r.get("dist"), "volThrLots": None if vt is None else int(vt // 1000), "limitUp": r.get("limitUp"),
                      "chasePx": pick(r, "chasePx") or (None if ref is None else round(ref * 1.085, 2)),
                      "volX": pick(r, "volX", "volRatio"), "steps": pick(r, "steps", "days"), "valueYi": pick(r, "valueYi", "value"), "note": pick(r, "note", "why")})
    intra = [{"code": r.get("code"), "name": r.get("name"), "time": pick(r, "time", "at"), "px": pick(r, "px", "price"), "action": r.get("action"),
              "kind": pick(r, "kind", "type"), "late": r.get("late"), "note": pick(r, "note", "why")} for r in rows(pick(mm, "intraday", "events"))]
    intra.sort(key=lambda r: str(r.get("time") or ""))
    cand = [{"code": r.get("code"), "name": r.get("name"), "px": pick(r, "px", "close", "price"), "amountYi": None if _f(r.get("amount")) is None else round(r["amount"] / 1e8, 2),
             "buy": r.get("buy"), "note": pick(r, "why", "note")} for r in rows(pick(mm, "cand", "confirm"))]
    pos = []
    for r in rows(pick(mm, "pos", "holdings", "positions")):
        entry, last = pick(r, "entry", "entryPrice", "price"), pick(r, "last", "close", "px")
        ret = pick(r, "ret", "pnl")
        if ret is None and isinstance(last, (int, float)) and isinstance(entry, (int, float)) and entry:
            ret = round((last / entry - 1) * 100, 2)
        pos.append({"code": r.get("code"), "name": r.get("name"), "entryDate": pick(r, "entryDate", "date", "in"), "entry": entry,
                    "kind": pick(r, "kind", "type"), "last": last, "ret": ret, "ma20": pick(r, "ma20", "stop"),
                    "exitTomorrow": pick(r, "exitTomorrow", "sell"), "exitOn": r.get("exitOn"), "exitWhy": r.get("exitWhy"), "day": pick(r, "day", "held", "holdDays")})
    trades = [{"code": r.get("code"), "name": r.get("name"), "entryDate": pick(r, "entryDate", "in"), "entry": pick(r, "entry", "entryPrice"),
               "exitDate": pick(r, "exitDate", "out"), "exit": pick(r, "exit", "exitPrice"), "ret": pick(r, "ret", "pnl"), "kind": pick(r, "kind", "type"),
               "why": pick(r, "why", "reason")} for r in rows(mm.get("trades"))][-60:]

    # 回測逐筆（混合 +8.5%）：每筆平均、勝率、持有天數、逐年、最近 30 筆
    bt_tr = []
    f = data_dir / "research" / "reports" / "sw_climb_hybrid_trades.csv"
    if f.exists():
        with f.open(encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                try:
                    bt_tr.append({"code": r["代號"], "name": r["名稱"], "in": r["進場日"], "out": r["出場日"], "days": int(r["持有交易日"]),
                                  "ret": float(r["報酬%（扣成本）"]), "why": r.get("出場原因")})
                except (KeyError, ValueError):
                    continue
    bt_tr.sort(key=lambda t: t["in"])
    st = None
    if bt_tr:
        rets = sorted(t["ret"] for t in bt_tr)
        days = sorted(t["days"] for t in bt_tr)
        yrs = {}
        for t in bt_tr:
            yrs.setdefault(t["in"][:4], []).append(t["ret"])
        st = {"n": len(bt_tr), "from": bt_tr[0]["in"], "to": bt_tr[-1]["in"], "avg": _r(sum(rets) / len(rets)), "med": _r(rets[len(rets) // 2]),
              "win": _r(sum(x > 0 for x in rets) / len(rets) * 100, 1), "daysAvg": _r(sum(days) / len(days), 1), "daysMed": days[len(days) // 2],
              "daysMax": days[-1], "byYear": [[y, len(v), _r(sum(v) / len(v))] for y, v in sorted(yrs.items())]}
    items = (reg.get("items") or {})
    doc = {"ready": m is not None, "asof": pick(mm, "asof", "date", "lastRun"), "next": mm.get("next"), "updatedAt": mm.get("updatedAt"),
           "params": mm.get("params"), "watchN": mm.get("watchN", len(watch)), "free": mm.get("free"), "nav": (mm.get("nav") or [])[-250:], "watch": watch, "intraday": intra, "cand": cand, "pos": pos, "trades": trades,
           "bt": ({**(_reg(reg, "sw_climb_hybrid") or {}), **{k: _r(items["sw_climb_hybrid"].get(k), 2) for k in ("sharpeMedian", "annMedian", "mddMedian", "mddWorst", "annTo2025", "sharpeTo2025")},
                  "from": items["sw_climb_hybrid"].get("from")} if "sw_climb_hybrid" in items else None), "btTrades": st, "btRecent": bt_tr[-30:][::-1]}
    _dump(out / "climb.json", doc)
    print(f"量價齊揚：{'有資料' if m is not None else '營運還沒產生 climb_live.json'}，觀察 {len(watch)}、收盤名單 {len(cand)}、持倉 {len(pos)}；回測逐筆 {len(bt_tr)} 筆 → public/data/climb.json")


TRIAL_NAMES = {"blackbody": "股性黑K（試行）", "weakpop": "弱勢股急漲（不建議・只記錄）", "covernext": "融券最後回補日隔天放空"}


def build_preview(data_dir: Path, out: Path):
    """當沖明日預覽：照推播順序。策略中文名和整體預期報酬取 strat_ev.json"""
    pv = _load(data_dir / "strategy" / "dt_preview.json", None)
    evd = (_load(data_dir / "research" / "strat_ev.json", {}) or {}).get("strategies") or {}
    strats = []
    if pv:
        order = pv.get("order") or []
        keys = sorted((pv.get("strats") or {}), key=lambda k: order.index(k) if k in order else len(order))
        for k in keys:
            e = evd.get(k) or {}
            strats.append({"key": k, "name": e.get("name") or TRIAL_NAMES.get(k) or k, "th": e.get("th"), "evAll": _r((e.get("all") or {}).get("avg"), 2), "winAll": (e.get("all") or {}).get("win"),
                           "rows": pv["strats"][k] or []})
    doc = {"ready": pv is not None, "asof": (pv or {}).get("asof"), "next": (pv or {}).get("next"), "updatedAt": (pv or {}).get("updatedAt"),
           "stage": (pv or {}).get("stage"), "note": (pv or {}).get("note"), "strats": strats}
    _dump(out / "dt_preview.json", doc)
    print(f"當沖明日預覽：{'有資料 ' + str(doc['next']) if pv else '營運還沒產生 dt_preview.json'}，{len(strats)} 個策略 → public/data/dt_preview.json")


def build_euphoria(data_dir: Path, out: Path, days: int = 30):
    j = _load(data_dir / "strategy" / "preopen_journal.json", None)
    reg = _load(data_dir / "research" / "registry.json", {}) or {}
    hist = []
    for d in reversed((j or {}).get("days") or []):
        if "euphoriaTriggered" not in d:
            continue
        hist.append({"date": d.get("date"), "triggered": d.get("euphoriaTriggered"), "why": d.get("euphoriaWhy"), "late": d.get("euphoriaLate"),
                     "share": d.get("shareUpSim"), "mktScore": d.get("mktScore"),
                     "rows": sorted([r for r in d.get("rows") or [] if r.get("strat") == "euphoria"],
                                    key=lambda r: (-(r["score"] if r.get("score") is not None else -99), -(r["ev"] if r.get("ev") is not None else -99)))})
        if len(hist) >= days:
            break
    doc = {"ready": j is not None, "days": hist, "bt": _reg(reg, "dt_euphoria")}
    _dump(out / "euphoria.json", doc)
    print(f"狂歡開盤放空：{'紀錄 ' + str(len(hist)) + ' 天' if j else '營運還沒產生 preopen_journal.json'} → public/data/euphoria.json")


def build_wap(data_dir: Path, out: Path, days: int = 20):
    """疑似投信連續賣（11:30 盤中判斷，參考資訊、不是交易訊號；營運 #430）：
    {updatedAt, note, th, days:[{date, at, pool, valid, th, list:[{code, name, tstat, imb, bars, buy, sell, px, chg, trust, trustPct, trustNext, trustNextPct, nextDate}]}]}
    buy／sell 億、trust 張、Pct 佔當天成交量 %；每天 22:00 補投信當天與隔天實際買賣超。命中＝投信當天實際淨賣（trust < 0）"""
    w = _load(data_dir / "flow" / "wap_list.json", None) or None
    hist = []
    for d in sorted((w or {}).get("days") or [], key=lambda x: str(x.get("date")), reverse=True)[:days]:
        rows = []
        for r in d.get("list") or []:
            t, tn = r.get("trust"), r.get("trustNext")
            rows.append({k: r.get(k) for k in ("code", "name", "tstat", "imb", "bars", "buy", "sell", "px", "chg", "trust", "trustPct", "trustNext", "trustNextPct", "nextDate")}
                        | {"hit": None if t is None else t < 0, "hitNext": None if tn is None else tn < 0})
        hist.append({"date": d.get("date"), "at": d.get("at"), "pool": d.get("pool"), "valid": d.get("valid"), "th": d.get("th"), "rows": rows})
    done = [r for d in hist for r in d["rows"] if r["hit"] is not None]
    doneN = [r for d in hist for r in d["rows"] if r["hitNext"] is not None]
    doc = {"ready": w is not None, "updatedAt": (w or {}).get("updatedAt"), "note": (w or {}).get("note"), "th": (w or {}).get("th"), "days": hist,
           "nVerified": len(done), "hitRate": round(sum(1 for r in done if r["hit"]) / len(done) * 100, 1) if done else None,
           "nVerifiedNext": len(doneN), "hitRateNext": round(sum(1 for r in doneN if r["hitNext"]) / len(doneN) * 100, 1) if doneN else None}
    _dump(out / "wap_list.json", doc)
    print(f"疑似投信連續賣：{'紀錄 ' + str(len(hist)) + ' 天' if w is not None else '營運還沒產生 data/flow/wap_list.json'} → public/data/wap_list.json")


def _md_sections(text: str) -> dict:
    """研究報告 md → {標題: [行...]}（## 與 ### 都切）"""
    sec, cur = {}, None
    for line in text.splitlines():
        if line.startswith("## ") or line.startswith("### "):
            cur = line.lstrip("#").strip()
            sec[cur] = []
        elif cur:
            sec[cur].append(line)
    return sec


def _plain(s: str) -> str:
    return re.sub(r"\*\*|`", "", s).strip()


def build_dt_trial(data_dir: Path, out: Path, recent: int = 30):
    """股性黑K（dt_blackbody）、弱勢股急漲（dt_weakpop）試行頁：研究報告的 09:05 版數字（照抄表格，不重算）、registry、
    營運紙上紀錄 data/strategy/dt_trial.json（還沒產生就空）、回測最近幾筆。候選讀 dt_preview.json（網站端）。"""
    import csv, shutil
    reg = (_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}
    live = _load(data_dir / "strategy" / "dt_trial.json", None) or {}
    root = data_dir.parent
    img_out = out / "research_img"
    bk = _load(data_dir / "strategy" / "blackk2_live.json", None) or {}
    doc = {"asof": live.get("asof"), "updatedAt": live.get("updatedAt"), "ready": bool(live), "strats": {},
           "list": {"ready": bool(bk), "asof": bk.get("asof"), "next": bk.get("next"), "updatedAt": bk.get("updatedAt"), "dtReady": bk.get("dtReady"),
                    "top": bk.get("top"), "note": bk.get("note")}}
    for key, rid in (("blackbody", "dt_blackbody"), ("weakpop", "dt_weakpop")):
        r = reg.get(rid) or {}
        md = root / "docs" / "research" / f"{rid}.md"
        sec = _md_sections(md.read_text(encoding="utf-8")) if md.exists() else {}
        def pick(prefix):
            return next((v for k, v in sec.items() if k.startswith(prefix)), [])
        concl = [_plain(x) for x in pick("1. 結論") if x.strip()]
        t0905, period = [], None
        for x in pick("09:05 放空版"):
            c = [y.strip() for y in x.strip().strip("|").split("|")]
            if len(c) == 2 and not set(c[0]) <= set("-: "):
                if c[0].startswith("項目"):
                    period = c[0].replace("項目", "").strip("（）() ")
                else:
                    t0905.append([c[0], c[1]])
        idea = [_plain(x.lstrip("- ")) for x in pick("3. 交易想法") if x.strip().startswith("-")]
        # 報告寫於上線前（「現在不上線。使用者同意才做紙上試行。」），2026-12-25 使用者已決定試行 → 拿掉這兩句免得誤會
        apply_ = [re.sub(r"現在不上線。\s*|使用者同意才做紙上試行。\s*", "", _plain(x)).strip() for x in pick("7. 怎麼應用")
                  if x.strip() and not x.strip().startswith("-") and not x.startswith("上線狀態")]
        apply_ = [x for x in apply_ if x]
        cases = [_plain(x.lstrip("- ")) for x in pick("7. 怎麼應用") if x.strip().startswith("-")]
        imgs = []
        for x in pick("09:05 放空版") + pick("視覺化與持股明細"):
            m = re.search(r"!\[([^\]]*)\]\((img/[^)]+)\)", x)
            if m and (root / "docs" / "research" / m.group(2)).exists():
                img_out.mkdir(parents=True, exist_ok=True)
                name = Path(m.group(2)).name
                shutil.copyfile(root / "docs" / "research" / m.group(2), img_out / name)
                imgs.append({"alt": m.group(1), "src": f"research_img/{name}"})
        bt_recent = []
        f = data_dir / "research" / "reports" / f"{rid}_0905_trades.csv"
        if f.exists():
            rows = list(csv.reader(f.open(encoding="utf-8-sig")))
            for row in rows[1:][-recent:][::-1]:
                if len(row) >= 7:
                    bt_recent.append({"date": row[0], "code": row[1], "name": row[2], "ret": _r(float(row[5]) if row[5] else None), "exit": row[6]})
        st = (live.get("strats") or {}).get(key) or {}
        doc["strats"][key] = {"id": rid, "name": r.get("name"), "verdict": r.get("verdict"), "live": r.get("live"), "date": r.get("date"),
                              "full": {"sharpe": _r(r.get("sharpe")), "ann": _r(r.get("ann"), 1), "mdd": _r(r.get("mdd"), 1), "n": r.get("n"), "oosSharpe": _r(r.get("oosSharpe"))},
                              "concl": concl, "period": period, "t0905": t0905, "idea": idea, "apply": apply_, "cases": cases, "imgs": imgs,
                              "btRecent": bt_recent, "trades": st.get("trades") or [], "summary": st.get("summary"),
                              "cand": ((bk.get("cand") or {}).get(key) or {}).get("list") or [], "candN": ((bk.get("cand") or {}).get(key) or {}).get("n")}
    _dump(out / "dt_trial.json", doc)
    print(f"股性黑K／弱勢股急漲：紙上紀錄{'有' if live else '還沒有（營運未產生 dt_trial.json）'} → public/data/dt_trial.json")


def build_covernext(data_dir: Path, out: Path, recent: int = 30):
    """融券最後回補日隔天放空（/covernext）：營運 data/strategy/covernext_live.json（名單、預告、紀錄）＋研究報告的數值表（照抄、不重算）"""
    import csv, shutil
    live = _load(data_dir / "strategy" / "covernext_live.json", None)
    reg = ((_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}).get("dt_covernext") or {}
    root = data_dir.parent
    md = root / "docs" / "research" / "dt_covernext.md"
    sec = _md_sections(md.read_text(encoding="utf-8")) if md.exists() else {}
    def pick(prefix):
        return next((v for k, v in sec.items() if k.startswith(prefix)), [])
    table = []
    for x in pick("2. 關鍵數值"):
        c = [_plain(y) for y in x.strip().strip("|").split("|")]
        if len(c) == 2 and c[0] != "項目" and not set(c[0]) <= set("-: "):
            table.append(c)
    img = root / "docs" / "research" / "img" / "dt_covernext.png"
    if img.exists():
        (out / "research_img").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(img, out / "research_img" / img.name)
    bt = []
    f = data_dir / "research" / "reports" / "dt_covernext_trades.csv"
    if f.exists():
        with f.open(encoding="utf-8-sig") as fh:
            for r in list(csv.DictReader(fh))[-recent:][::-1]:
                bt.append({"date": r["進場日"], "code": r["代號"], "name": r["名稱"], "ret": _r(float(r["報酬%（扣成本）"])), "exit": r["出場原因"]})
    keys = ("asof", "next", "updatedAt", "start", "cand", "excluded", "upcoming", "stale", "trades", "summary")
    doc = {"ready": live is not None, **{k: (live or {}).get(k) for k in keys}, "live": reg.get("live"), "table": table,
           "img": f"research_img/{img.name}" if img.exists() else None, "btRecent": bt,
           "cases": [_plain(x.lstrip("- ")) for x in pick("7. 怎麼應用") if x.startswith(("- 最好", "- 最差"))]}
    _dump(out / "covernext.json", doc)
    print(f"融券最後回補日隔天放空：{'名單 ' + str(doc['next']) + ' ' + str(len(doc['cand'] or [])) + ' 檔' if live else '還沒有 covernext_live.json'} → public/data/covernext.json")


def build_trade_picks(data_dir: Path, out: Path):
    """首頁「交易推薦」：照抄 data/strategy/trade_picks.json（2026-12-25 使用者要求；計算在另一個 thread），沒有就寫 ready=false"""
    doc = _load(data_dir / "strategy" / "trade_picks.json", None)
    _dump(out / "trade_picks.json", {"ready": doc is not None, **(doc or {})})
    print(f"交易推薦：{'有資料 ' + str(doc.get('for')) if doc else '還沒有 trade_picks.json'} → public/data/trade_picks.json")


def build(data_dir: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    build_limitup(data_dir, out)
    build_panic(data_dir, out)
    build_momo(data_dir, out)
    build_nhlowdt(data_dir, out)
    build_climb(data_dir, out)
    build_preview(data_dir, out)
    build_euphoria(data_dir, out)
    build_wap(data_dir, out)
    build_dt_trial(data_dir, out)
    build_covernext(data_dir, out)
    build_trade_picks(data_dir, out)
