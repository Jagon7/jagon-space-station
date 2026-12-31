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
from datetime import datetime, timedelta, timezone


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
    try:   # 明天名單：連最好情況都低於門檻的不列（推播也不列）；名單檔照留
        import strat_score as SS
        ctx = SS.Ctx(mc["next"])
        pre_low = {c["code"] for c in mc.get("cand") or [] if (SS.score("mcpre", c["code"], ctx) or {}).get("status") == "no"}
    except Exception as e:  # noqa: BLE001
        print(f"連跌開低評分失敗，不排除：{e}")
        pre_low = set()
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

        mrows = ranked([row(x, "mcpre") for x in p.get("mc") or []])
        mlow = [r for r in mrows if r["scoreStatus"] == "no"]
        hist.append({"date": d.get("date") or f.stem, "shareSim": p.get("shareSim"), "nSim": p.get("nSim"), "shareOpen": p.get("shareOpen"),
                     "tw0915": chk.get("twApprox"), "panic": ranked([row(x, "panic") for x in p.get("panic") or []]),
                     "mc": [r for r in mrows if r["scoreStatus"] != "no"], "mcLow": len(mlow)})
        if len(hist) >= days:
            break
    doc = {"updatedAt": mc.get("updatedAt"),
           "pre": {"asof": mc.get("asof"), "next": mc.get("next"), "ready": mc.get("ready"), "params": mc.get("params"),
                   "cand": [c for c in mc.get("cand") or [] if c["code"] not in pre_low], "nLow": len(pre_low), "skipped": mc.get("skipped") or [], "backtest": mc.get("backtest")},
           "days": hist,
           "bt": {"panic": _reg(reg, "dt_panic_stop"), "mcpre": _reg(reg, "dt_margincall_pre")},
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


TRIAL_NAMES = {"blackbody": "股性黑K", "weakpop": "弱勢股急漲（已取消）", "covernext": "融券最後回補日隔天放空"}


def _entry_low(key: str, day: str | None, data_dir: Path) -> set:
    """進場分數不到門檻的（前一晚就確定的＋09:00 開盤後判斷的），網頁名單不列"""
    if not day:
        return set()
    try:
        import entry_score
        return entry_score.excluded(key, day, data_dir)
    except Exception as e:  # noqa: BLE001
        print(f"進場分數讀不到，不排除：{e}")
        return set()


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
            rows = pv["strats"][k] or []   # 低於門檻的不給網頁列名單，只留代號（各頁候選表用來濾掉）；dt_preview.json 原檔照留
            low = {r["code"] for r in rows if r.get("belowThreshold")}
            if k == "g85":
                low |= _entry_low("g85", pv.get("next"), data_dir) & {r["code"] for r in rows}
            strats.append({"key": k, "low": sorted(low), "name": e.get("name") or TRIAL_NAMES.get(k) or k, "th": e.get("th"), "evAll": _r((e.get("all") or {}).get("avg"), 2), "winAll": (e.get("all") or {}).get("win"),
                           **({"sharpe": pv["sharpe"].get(k)} if isinstance(pv.get("sharpe"), dict) else {}), "rows": [r for r in rows if r["code"] not in low]})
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
    """股性黑K（dt_blackk3，2026-12-30 起用偏黑分數）、弱勢股急漲（dt_weakpop）試行頁：研究報告的 09:05 版數字（照抄表格，不重算）、registry、
    營運紙上紀錄 data/strategy/dt_trial.json（還沒產生就空）、回測最近幾筆。候選讀 dt_preview.json（網站端）。"""
    import csv, shutil
    reg = (_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}
    live = _load(data_dir / "strategy" / "dt_trial.json", None) or {}
    root = data_dir.parent
    img_out = out / "research_img"
    bk = _load(data_dir / "strategy" / "blackk2_live.json", None) or {}
    doc = {"asof": live.get("asof"), "updatedAt": live.get("updatedAt"), "ready": bool(live), "strats": {},
           "list": {"ready": bool(bk), "asof": bk.get("asof"), "next": bk.get("next"), "updatedAt": bk.get("updatedAt"), "dtReady": bk.get("dtReady"),
                    "top": bk.get("top"), "note": bk.get("note"), "mode": bk.get("mode"), "missing": bk.get("missing") or []}}
    for key, rid in (("blackbody", "dt_blackk3"), ("weakpop", "dt_weakpop")):
        r = reg.get(rid) or {}
        md = root / "docs" / "research" / f"{rid}.md"
        sec = _md_sections(md.read_text(encoding="utf-8")) if md.exists() else {}
        def pick(prefix):
            return next((v for k, v in sec.items() if k.startswith(prefix)), [])
        concl = [re.sub(r"^- ", "", _plain(x)) for x in pick("1. 結論") if x.strip() and not x.startswith("![")]
        t0905, period = [], None
        for x in pick("09:05 放空版"):
            c = [y.strip() for y in x.strip().strip("|").split("|")]
            if len(c) == 2 and not set(c[0]) <= set("-: "):
                if c[0].startswith("項目"):
                    period = c[0].replace("項目", "").strip("（）() ")
                else:
                    t0905.append([c[0], c[1]])
        if rid == "dt_blackk3":   # 這份報告全部就是 09:05 版：數字在第 2 節、期間在第 4 節
            t0905 = [[_plain(y) for y in x.strip().strip("|").split("|")] for x in pick("2. 關鍵數值") if x.startswith("|")][2:]
            period = next((_plain(x.lstrip("- ")).replace("資料時長：", "") for x in pick("4. 交易策略框架") if x.startswith("- 資料時長")), None)
        idea = [_plain(x.lstrip("- ")) for x in pick("3. 交易想法") if x.strip().startswith("-")]
        # 報告寫於上線前（「現在不上線。使用者同意才做紙上試行。」），2026-12-25 使用者已決定試行 → 拿掉這兩句免得誤會
        apply_ = [re.sub(r"現在不上線。\s*|使用者同意才做紙上試行。\s*", "", _plain(x)).strip() for x in pick("7. 怎麼應用")
                  if x.strip() and not x.strip().startswith("-") and not x.startswith("上線狀態")]
        apply_ = [x for x in apply_ if x]
        cases = [_plain(x.lstrip("- ")) for x in pick("7. 怎麼應用") if x.strip().startswith("-")]
        imgs = []
        for x in pick("09:05 放空版") + pick("視覺化與持股明細") + (pick("1. 結論") if rid == "dt_blackk3" else []):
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
        f = data_dir / "research" / "reports" / "dt_blackk3_trades.csv"
        if rid == "dt_blackk3" and f.exists():
            with f.open(encoding="utf-8-sig") as fh:
                bt_recent = [{"date": r["進場日"], "code": r["代號"], "name": r["名稱"], "ret": _r(float(r["報酬%（扣成本）"])), "exit": r["出場原因"]} for r in list(csv.DictReader(fh))[-recent:][::-1]]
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


# ── 測試觀察（紙上追蹤）總頁：2026-12-27 使用者「前幾天說可以測試觀察的也都上網頁了嗎」──────────────
# 各策略的紙上紀錄由研究／營運的程式寫在 data/strategy/*_paper.json，格式各不相同；這裡只整理成同一種表格給 /paper-watch 顯示，不重算。
_PW_LABEL = {"d": "日期", "date": "日期", "k": "版本", "code": "代號", "name": "名稱", "rank": "排名", "score": "分數", "close": "收盤", "stop": "停損",
             "px": "進場價", "entry": "進場價", "in": "進場價", "outPx": "出場價", "exit": "出場價", "out": "出場價", "ret": "報酬%（扣成本）",
             "retNoSlip": "報酬%（不含滑價）", "at": "進場時間", "time": "時間", "outTime": "出場時間", "hold": "持有天數", "start": "處置起", "end": "處置迄",
             "inDisp": "處置中漲跌%", "valYi": "前一天成交（億）", "val20Yi": "20 日均成交（億）", "twii": "同期加權%", "why": "說明", "side": "方向"}
_PW_PREF = ["d", "date", "k", "code", "name", "rank", "score", "start", "end", "at", "time", "px", "entry", "in", "close", "stop", "outTime", "outPx", "exit", "out",
            "hold", "ret", "retNoSlip", "twii", "inDisp", "valYi", "val20Yi", "why"]


def _pw_table(rows, cols=None, labels=None):
    """list[dict] 或 list[list] → {"cols": [中文欄名], "rows": [[值]]}；dict 只留常見欄位（照 _PW_PREF 排）"""
    rows = rows if isinstance(rows, list) else []   # 有的紙上紀錄把筆數（int）放在同名欄位（qm_ep_paper 的 cands），不是表格
    if not rows:
        return {"cols": [], "rows": []}
    if isinstance(rows[0], dict):
        keys = cols or [k for k in _PW_PREF if any(k in r for r in rows)] or list(rows[0])[:10]
        lab = {**_PW_LABEL, **(labels or {})}
        return {"cols": [lab.get(k, k) for k in keys], "rows": [[r.get(k) for k in keys] for r in rows]}
    return {"cols": cols or [], "rows": [list(r) for r in rows]}


def _pw_latest(days):
    """days 是 {日期: {...}} 或 [{date: ...}]：回傳最新一天 (日期, 內容)"""
    if isinstance(days, dict) and days:
        d = max(days)
        return d, days[d]
    if isinstance(days, list) and days:
        x = days[-1]
        return x.get("date"), x
    return None, None


def build_paper_watch(data_dir: Path, out: Path):
    S, st = [], data_dir / "strategy"

    def add(**kw):
        base = {"latest": None, "open": {"cols": [], "rows": []}, "trades": {"cols": [], "rows": []}, "summary": [], "note": "", "asof": None}
        S.append({**base, **kw})

    # 1. 當沖 4 個（research_dt50_live.py → dt50_paper.json；23:10 收盤後用 1 分 K 重播）
    dt = _load(st / "dt50_paper.json", None)
    names = {"H1": "隔夜強、日內弱的股性", "R2": "剛被列注意股", "V1X": "當沖比突然暴增＋等力竭", "HOT": "全市場人氣王收紅＋週轉率 ≥ 10%", **((dt or {}).get("names") or {})}
    for k in ("H1", "R2", "V1X", "HOT"):
        if not dt:
            add(key=f"dt50_{k}", group="當沖", name=names[k], start="2026-12-28", src="data/strategy/dt50_paper.json", note="還沒有紀錄檔")
            continue
        wd, w = _pw_latest(dt.get("watch") or {})
        lst = (w or {}).get(k)
        td = _load(st / "dt50_today.json", None) or {}   # 營運每晚 dt-evening 寫的明天名單（推播同一份），比紙上紀錄的 watch 新就用它
        if isinstance(td.get(k), list) and (td.get("asof") or "") >= (wd or ""):
            no = _entry_low("H1", td.get("date"), data_dir) if k == "H1" else set()
            rows = [r for r in td[k] if r.get("code") not in no]
            nlow = len(td[k]) - len(rows)
            ex = {"HOT": ["turn", "chg"], "V1X": ["dtrJump"]}.get(k, [])
            tl = _pw_table(rows, ["rank", "code", "name", "close", "stop"] + ex + ["block"],
                           {"close": "收盤", "stop": "停損", "turn": "週轉率%", "chg": "漲幅%", "dtrJump": "當沖比增加（百分點）", "block": "不能做的原因"})
            latest_td = {"date": td.get("date"), "label": f"{td.get('date')} 名單（{td.get('asof')} 收盤後算，推播同一份）" + (f"・已排除 {nlow} 檔進場分數不到門檻" if nlow else ""),
                         "why": "" if rows else "候選的進場分數都不到門檻" if nlow else "沒有股票符合", **tl}
        else:
            latest_td = None
        dd, day = _pw_latest(dt.get("days") or {})
        sday = ((day or {}).get("s") or {}).get(k) or {}
        tr = [r for r in dt.get("trades") or [] if r.get("k") == k]
        sm = (((dt.get("summary") or {}).get("strategies") or {}).get(k) or {}).get("all") or {}
        add(key=f"dt50_{k}", group="當沖", name=names[k], start=dt.get("start"), src="data/strategy/dt50_paper.json", backtest=(dt.get("backtest") or {}).get(k),
            note=dt.get("note", ""), asof=(dt.get("summary") or {}).get("asof"),
            latest=latest_td or (None if lst is None else {"date": wd, "label": f"{wd} 收盤後名單（隔天 09:05 放空）", "why": "" if lst else "沒有股票符合",
                                             **_pw_table(lst, ["代號", "名稱", "分數", "收盤", "停損（昨收 +7.5%）"])}),
            lastDay=None if not day else {"date": dd, "n": sday.get("n"), "why": sday.get("why")},
            trades=_pw_table(tr[::-1][:60]),
            summary=[["已記交易日", sm.get("days")], ["筆數", sm.get("n")], ["每筆平均%", sm.get("avg")], ["勝率%", sm.get("win")],
                     ["目標", (dt.get("summary") or {}).get("note")]])

    # 2. 波段 6 個（research_swing2_live.py → swing2_paper.json；21:10 記；評估用 open 版＝隔天開盤買）
    sw = _load(st / "swing2_paper.json", None) or {}
    order = ["sw_month_start", "sw_month_start_early", "sw_slow_climb", "sx_early_rev", "sx_low_accrual", "sx_low_accrual_20"]
    for k in order:
        x = (sw.get("strategies") or {}).get(k)
        if not x:
            continue
        b = x.get("backtest") or {}
        bt = f"回測：夏普 {b.get('sharpe')}（同訊號隨機挑中位 {b.get('luckSharpe') if b.get('luckSharpe') is not None else '不知道'}）、每筆 {b.get('avg')}%、勝率 {b.get('win')}%、最大回撤 {b.get('mdd')}%、平均抱 {b.get('hold')} 個交易日" + (f"；{b['note']}" if b.get("note") else "")
        dd, day = _pw_latest(x.get("days") or {})
        po = (x.get("portfolio") or {}).get("open") or {}
        sm = (x.get("summary") or {}).get("open") or {}
        add(key=k, group="波段", name=x.get("name", k), start=sw.get("start"), src="data/strategy/swing2_paper.json", backtest=bt, note=sw.get("note", ""),
            firstList="2027-01-12（營收截止日 1/10 是週日，順延）",
            asof=(x.get("summary") or {}).get("asof"),
            latest=None if not day else {"date": dd, "label": f"{dd} 名單", "why": day.get("why", ""), **_pw_table(day.get("rows"))},
            open=_pw_table(po.get("open")), trades=_pw_table((po.get("trades") or [])[::-1][:60]),
            summary=[["持有中", sm.get("open")], ["已出場", sm.get("closed")], ["每筆平均%", sm.get("avg")], ["勝率%", sm.get("win")],
                     ["淨值", sm.get("nav")], ["最大回撤%", sm.get("mdd")], ["目標", (x.get("summary") or {}).get("note")]])

    # 3. 隔日沖：鎖漲停打開低接（research_ovndip_live.py → ovndip_paper.json，21:20 記）
    ov = _load(st / "ovndip_paper.json", None)
    dd, day = _pw_latest((ov or {}).get("days") or {})
    add(key="sw_ovndip", group="隔日沖", name="鎖漲停打開低接隔日沖（隔夜溢價開關）", start=(ov or {}).get("start", "2026-12-28"), src="data/strategy/ovndip_paper.json",
        backtest="回測 2020-06 起：夏普 1.42、每筆 +0.71%、勝率 59%、最大回撤 −12.5%（報告 docs/research/sw_ovndip.md）",
        note=(ov or {}).get("note", "還沒有紀錄檔，12-28 起每天 21:20 記"),
        latest=None if not day else {"date": dd, "label": f"{dd}", "why": day.get("why", ""), **_pw_table(day.get("rows") or day.get("list"))},
        trades=_pw_table(((ov or {}).get("trades") or [])[::-1][:60]),
        summary=[[k2, v2] for k2, v2 in ((ov or {}).get("summary") or {}).items() if not isinstance(v2, (dict, list))])

    # 4. 改良版 EP 跳空（research_qulla_live.py → qm_ep_paper.json，23:30 記）
    qm = _load(st / "qm_ep_paper.json", None)
    dd, day = _pw_latest((qm or {}).get("days") or {})
    qtr = (qm or {}).get("trades") or []
    qbt = (qm or {}).get("backtest")
    if isinstance(qbt, dict):   # 研究回測摘要 → 一句話
        qbt = (f"回測夏普 {qbt.get('sharpe')}、每筆 {qbt.get('avg')}%、勝率 {qbt.get('win')}%、DD {qbt.get('mdd')}%、平均持有 {qbt.get('hold')} 天；"
               f"晚 3 分鐘進場每筆 {qbt.get('late3')}%、晚 10 分鐘 {qbt.get('late10')}%、收盤買 {qbt.get('close')}%")
    if day and not day.get("why"):   # 當天有候選：cands／n 是筆數，名單在 trades（in＝當天）
        thin = "、".join(day.get("thin") or [])
        day = {**day, "why": f"候選 {day.get('cands', '不知道')} 檔、進場 {day.get('n', '不知道')} 檔" + (f"；成交太薄沒做：{thin}" if thin else "")}
    qday = [t for t in qtr if t.get("in") == dd]
    QK = ["code", "name", "time", "px", "stop", "gap", "yoy", "ret", "hold"]
    QL = {"gap": "跳空%", "yoy": "營收年增%", "ret": "目前報酬%（扣成本）"}
    add(key="qm_ep", group="波段", name="改良版 EP 跳空（Qullamaggie）", start=(qm or {}).get("start", "2026-12-28"), src="data/strategy/qm_ep_paper.json",
        backtest=qbt if isinstance(qbt, str) else None,
        note=(qm or {}).get("note", "還沒有紀錄檔，12-28 起每天 23:30 記"),
        latest=None if not day else {"date": dd, "label": f"{dd} 盤中進場（收盤後用 1 分 K 重播）", "why": day.get("why", ""), **_pw_table(qday, QK, QL)},
        open=_pw_table([t for t in qtr if not t.get("done")], QK, QL),
        trades=_pw_table([t for t in qtr if t.get("done")][::-1][:60], QK, {**QL, "ret": "報酬%（扣成本）"}),
        summary=[[k2, v2] for k2, v2 in ((qm or {}).get("summary") or {}).items() if not isinstance(v2, (dict, list))])

    # 5. 處置股下跌・出關前 3 天做多（disprule_paper.py，20:50 記，12-23 起）
    dp = _load(st / "disprule_paper.json", None) or {}
    DPK = ["code", "name", "signalDate", "entryDate", "p0", "end", "inDisp", "status"]
    DPL = {"signalDate": "訊號日", "entryDate": "進場日", "p0": "進場價", "end": "最後處置日", "inDisp": "處置中跌幅%", "status": "狀態"}
    tr = dp.get("trades") or []
    dd, day = _pw_latest(dp.get("days") or [])
    sm = dp.get("summary") or {}
    add(key="sw_disprule", group="波段", name="處置中下跌・出關前 3 天做多", start=((dp.get("days") or [{}])[0] or {}).get("date", "2026-12-23"), src="data/strategy/disprule_paper.json",
        backtest="研究 sw_disprule（scripts/research_disprule.py）", note="已上線（2026-12-27 使用者決定），推播由營運負責；不下單", asof=sm.get("asOf"),
        latest=None if not day else {"date": dd, "label": f"{dd} 名單", "why": day.get("why", ""), "cols": ["代號"], "rows": [[c] for c in day.get("codes") or []]},
        open=_pw_table([t for t in tr if t.get("status") == "持有"], DPK, DPL), trades=_pw_table([t for t in tr if t.get("status") != "持有"][::-1], DPK + ["ret"], DPL),
        summary=[["持有中", sm.get("open")], ["已出場", sm.get("closed")], ["每筆平均%（扣成本）", sm.get("avgNet")], ["勝率%", sm.get("win")], ["目標筆數", sm.get("target")]])

    # 6. 類股跌深反彈（grouprb_paper.py，21:10 記，12-24 起；評估看 B 版＝t+1 收盤買）
    gr = _load(st / "grouprb_paper.json", None) or {}
    dd, day = _pw_latest(gr.get("days") or {})
    pb = (gr.get("portfolio") or {}).get("B_close_t1") or {}
    sm = gr.get("summary") or {}
    add(key="sw_grouprb", group="波段", name="類股一起轉強的跌深反彈", start=gr.get("start", "2026-12-24"), src="data/strategy/grouprb_paper.json",
        backtest="研究 sw_grouprb", note=gr.get("note", ""), asof=sm.get("asof"),
        latest=None if not day else {"date": dd, "label": f"{dd} 訊號", "why": day.get("why", ""), **_pw_table(day.get("rows"))},
        open=_pw_table(pb.get("open")), trades=_pw_table((pb.get("trades") or [])[::-1]),
        summary=[["訊號", sm.get("signals")], ["已出場（B 版）", sm.get("closed")], ["目標", sm.get("note")]])

    from site_names import LIVE, RESEARCH
    reg = (_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}
    for x in S:
        if x["key"] in LIVE:
            nm, href, grp, cond = LIVE[x["key"]]
            rid, weak = RESEARCH.get(x["key"], (None, ""))
            r = reg.get(rid or "") or {}
            x.update({"name": nm, "href": href, "group": grp, "cond": cond, "live": True,
                      "research": {"verdict": r.get("verdict"), "doc": r.get("doc"), "weak": weak}})
    links = [{"name": "股性黑K", "href": "/blackbody", "note": "2026-12-27 上線，12-30 起改用偏黑分數；網頁＋推播"}]
    cancelled = [{"name": "弱勢股急漲", "href": "/weakpop", "note": "2026-12-27 使用者取消，不推播；頁面只留研究數字和已有的紀錄"},
                 {"name": "高當沖比反轉（高當沖比＋開高走低）", "href": "/daytrade-review", "note": "2026-12-27 使用者取消，不推播、不列名單；舊紀錄在當沖每日復盤"}]
    _dump(out / "paper_watch.json", {"updatedAt": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="minutes"), "strategies": S, "links": links, "cancelled": cancelled})
    print(f"測試觀察：{len(S)} 個策略 → public/data/paper_watch.json")


SUBSTEPS = [("漲停隔日黑K", build_limitup), ("恐慌開盤", build_panic), ("動能輪動", build_momo), ("大型低當沖比新高", build_nhlowdt),
            ("量價齊揚", build_climb), ("明日當沖名單", build_preview), ("狂歡開盤", build_euphoria), ("投信連續買賣名單", build_wap),
            ("股性黑K／弱勢股急漲", build_dt_trial), ("融券最後回補日隔天放空", build_covernext), ("首頁交易推薦", build_trade_picks),
            ("測試觀察與上線策略專頁", build_paper_watch)]


def build(data_dir: Path, out: Path):
    """每個子步驟分開：一個出錯（例如紀錄檔欄位格式變了）不影響其他頁，錯誤記在 build_guard，build_views 最後統一回報。"""
    import build_guard as G
    out.mkdir(parents=True, exist_ok=True)
    for name, fn in SUBSTEPS:
        G.run(name, fn, data_dir, out)
