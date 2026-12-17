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
  輸出：public/data/limitup_lock.json、panic_rebound.json、momo_rotation.json、nh_lowdt.json
"""
from __future__ import annotations

import json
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


def build(data_dir: Path, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    build_limitup(data_dir, out)
    build_panic(data_dir, out)
    build_momo(data_dir, out)
    build_nhlowdt(data_dir, out)
