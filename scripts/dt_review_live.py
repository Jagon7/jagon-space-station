#!/usr/bin/env python3
"""
每日復盤（現行六個當沖空，2026-12-30 起）：盤中推播實際定案的名單 → 照規則用 1 分 K 重播 → data/strategy/dt_review.json（公開，網站每日復盤頁讀）

為什麼另開這個檔（2026-12-30 使用者問「每日復盤的標的為什麼和進場明細的不同」）：
  舊的 daytrade_journal.json（daytrade_lab.py）還在記 12/27 已取消的高當沖比反轉、85g 是沒看進場分數的舊名單，
  也沒有股性黑K、隔夜強日內弱、早盤力竭。這裡只讀盤中程式（推播、模擬單共用的 dt_open_live／entry_new_live／limitup_live／exhaust_live）
  當天記下的定案，不自己重選，所以名單和推播一致。

六個策略（key 和模擬單 autotrade_sim 一樣）與名單來源（都是當天覆蓋的檔，23:10 時還是今天的）：
  luLock    漲停隔日黑K   09:01   做的：dtentry_fills.json；不做的原因：daytrade_journal.json 前一晚名單 × 今天開盤
  H1        隔夜強日內弱  09:01   dtentry_fills.json（含進場分數擋掉的原因）
  exhaust   早盤力竭反轉  訊號後下一分鐘  exhaust_fills.json（2026-12-31 起盤中記）；沒有紀錄的日子用 1 分 K 組 5 分 K、套 exhaust_live 同一套判斷
  g85New    85g 開高走低  09:05   dtentry_fills.json（含進場分數）
  blackbody 股性黑K       09:05   blackk2_fills.json
  gWeak     空族群弱勢    09:20   dtopen_fills.json（2026-12-31 起盤中記）；沒有的話 dt_morning.json 名單 × 今天開盤，同 dt_open_live._judge
重播（同 research_dt50_live.replay）：進場那一分鐘 1 分 K 的開盤放空；之後碰到昨收 +7.5% 停損，否則收盤回補；
  ret＝扣成本 0.23%＋滑價 0.10% 的淨報酬 %。早盤力竭的「訊號前碰過停損價」照策略規則照做（模擬單 12/30 程式比策略嚴，已改）。
  沒有 1 分 K → status「缺資料」、ret 空著，不用開盤價代替；之後補到會重算（最近 5 個交易日）。
用法（dt50-paper.yml 23:10）：need 清單檔（併進去）｜run 1分K資料夾｜run 1分K資料夾 --day YYYY-MM-DD（重跑某一天，只在名單檔還是那天時有效）
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import research_dt50_live as R  # noqa: E402
from build_strategy import tick  # noqa: E402

ST = R.DATA / "strategy"
OUT = ST / "dt_review.json"
TPE = timezone(timedelta(hours=8))
SINCE = "2026-12-30"
# key: (名稱, 進場第幾分鐘；None＝看訊號)
STRATS = {"luLock": ("漲停隔日黑K", 1), "H1": ("隔夜強日內弱", 1), "exhaust": ("早盤力竭反轉", None),
          "g85New": ("85g 開高走低", 5), "blackbody": ("股性黑K", 5), "gWeak": ("空族群弱勢", 20)}
_j = R.V._json


def _hm(m: int) -> str:
    return f"{9 + m // 60:02d}:{m % 60:02d}"


def lists(d: str, M: dict, t: int) -> dict:
    """→ {k: [{code, name, close, stop, go(bool), why, entry(分鐘)或 None, exh(bool)}]}；拿不到那天的名單 → 不列這個策略"""
    ci = {c: j for j, c in enumerate(M["codes"])}
    O = lambda c: float(M["O"][t, ci[c]]) if c in ci and np.isfinite(M["O"][t, ci[c]]) else None  # noqa: E731
    out: dict = {}
    de, bk = _j(ST / "dtentry_fills.json", {}), _j(ST / "blackk2_fills.json", {})

    def from_fills(doc, k, mn):
        if doc.get("date") != d or k not in (doc.get("strats") or {}):
            return None
        return [{"code": c, "name": r.get("name", ""), "close": r.get("close"), "stop": r.get("stop"), "go": bool(r.get("picked")),
                 "why": "" if r.get("picked") else (r.get("skip") or "沒做（原因沒記到）"), "entry": mn} for c, r in doc["strats"][k].items()]

    for k in ("H1", "g85New"):
        if (v := from_fills(de, k, STRATS[k][1])) is not None:
            out[k] = v
    if (v := from_fills(bk, "blackbody", 5)) is not None:
        out["blackbody"] = v
    # 漲停隔日黑K：做的在 dtentry_fills；名單和開盤區間在 daytrade_journal（前一晚 record 記的）
    jd = (_j(ST / "daytrade_journal.json", {}) or {}).get(d) or {}
    if "luLock" in (jd.get("picks") or {}):
        p = (jd.get("params") or {}).get("luLock") or {}
        lo, hi = p.get("gapMin", 2.0), min(p.get("gapMax", 7.5), 7.5)
        done = set((de.get("strats") or {}).get("luLock") or {}) if de.get("date") == d else set()
        rows = []
        for x in jd["picks"]["luLock"]:
            c, ref = x["code"], x["ref"]
            stop = round(ref * 1.075, 2)
            o = O(c)
            if c in done:
                why = ""
            elif o is None:
                why = "沒有開盤價"
            else:
                g = (o / ref - 1) * 100
                why = (f"開盤 {g:+.1f}%，開太低（要 +{lo:g}%～+{hi:g}%）" if g < lo else f"開盤 {g:+.1f}%，已過停損價" if o >= stop
                       else f"開盤 {g:+.1f}%，開太高（超過 +{hi:g}%）" if g >= hi else "符合開盤區間，但盤中沒有推（不知道原因）")
            rows.append({"code": c, "name": x["name"], "close": ref, "stop": stop, "go": c in done, "why": why, "entry": 1})
        out["luLock"] = rows
    # 空族群弱勢
    dof = _j(ST / "dtopen_fills.json", {})
    if (v := from_fills(dof, "gWeak", 20)) is not None:
        out["gWeak"] = v
    else:
        mo = _j(ST / "dt_morning.json", {})
        if mo.get("date") == d and mo.get("gWeak") is not None:
            rows = []
            for x in mo["gWeak"]:
                o, lo, hi = O(x["code"]), x.get("gapMin", -99), x.get("gapMax", 99)
                why = ""
                if o is None:
                    why = "沒有開盤價"
                else:
                    g = round((o / x["close"] - 1) * 100, 2)
                    why = ("開盤已過停損價" if o >= x["stop"] - 1e-6 else f"開盤 {g:+.1f}%，開太低（< {lo:+g}%）" if g < lo
                           else f"開盤 {g:+.1f}%，開太高（≥ {hi:+g}%）" if g >= hi else "")
                rows.append({"code": x["code"], "name": x["name"], "close": x["close"], "stop": x["stop"], "go": not why, "why": why, "entry": 20,
                             "src": "dt_morning 名單＋開盤（盤中沒記）"})
            out["gWeak"] = rows
    # 早盤力竭：盤中紀錄；沒有就用 1 分 K 重判（候選從模擬單當天的名單拿，只用於 12/30 這種盤中還沒記的日子）
    ef = _j(ST / "exhaust_fills.json", {})
    if ef.get("date") == d:
        rows = []
        for c, x in (ef.get("cands") or {}).items():
            h = (ef.get("hits") or {}).get(c)
            rows.append({"code": c, "name": x["name"], "close": x["close"], "stop": x["stop"], "go": bool(h),
                         "why": "" if h else "09:45 前沒有力竭訊號", "entry": (h["bar"] + 1) * 5 if h else None})
        rows += [{"code": c, "name": x["name"], "close": x["close"], "stop": None, "go": False, "why": f"因子分數 {x.get('score')} 低於門檻，今天不盯",
                  "entry": None} for c, x in (ef.get("low") or {}).items()]
        out["exhaust"] = rows
    else:
        sim = (_j(ST / "autotrade_sim.json", {}).get("days") or [])
        day = next((x for x in sim if isinstance(x, dict) and x.get("date") == d), None)
        if day:
            seen, rows = set(), []
            for x in (day.get("rows") or []) + (day.get("pool") or []):
                if x.get("strat") != "exhaust" or x["code"] in seen:
                    continue
                seen.add(x["code"])
                c = x["code"]
                close = x.get("close") or (float(M["REF"][t, ci[c]]) if c in ci else None)
                rows.append({"code": c, "name": x["name"], "close": close, "stop": x.get("stop") or (round(close * 1.075, 2) if close else None),
                             "go": None, "why": "", "entry": None, "exh": True, "src": "盤中沒記，名單取自模擬單、訊號用 1 分 K 重判"})
            out["exhaust"] = rows
    return out


def exh_minute(r: dict, v) -> tuple[int | None, str]:
    """1 分 K → 5 分 K，套 exhaust_live.Exhaust._eval（和盤中同一套）→ (進場分鐘, 原因)"""
    import exhaust_live as X
    if not v or not v[1] or v[1][0][0] != 0 or not r.get("close"):
        return None, "缺資料"
    pc = r["close"]
    e = X.Exhaust({r["code"]: {"name": r["name"], "close": pc, "stopCap": r.get("stop")}}, log=lambda *a: None)
    for b in v[1]:
        if b[0] >= X.BARS * 5:
            break
        for col in (1, 2, 3, 4):
            e.feed(r["code"], datetime(2000, 1, 1, 9 + int(b[0]) // 60, int(b[0]) % 60), (v[0] or pc) * (1 + b[col] / 1e4))   # 1 分 K 是對前一天收盤的萬分比
    s = e._eval(r["code"], X.BARS - 1)
    return ((s["bar"] + 1) * 5, "") if s else (None, "09:45 前沒有力竭訊號")


def replay(M: dict, t: int, j: int, v, entry: int, pre_skip: bool = True, stop: float | None = None) -> dict:
    """同 R.replay，多 pre_skip（早盤力竭照策略規則：訊號前碰過停損價也照做）、stop（推播的停損價，已取到檔位）"""
    if not v or not v[1] or v[1][0][0] != 0:
        return {"miss": True}
    a = np.array(v[1], float)
    a[:, 1:5] = M["O"][t, j] / (1 + a[0, 1] / 1e4) * (1 + a[:, 1:5] / 1e4)
    sp = stop or M["REF"][t, j] * (1 + R.STOP)
    i = int(np.searchsorted(a[:, 0], entry))
    if i >= len(a) or a[i, 0] > entry + 2:
        return {"skip": f"{_hm(entry)}～{_hm(entry + 2)} 沒有成交"}
    e = a[i, 1]
    hit = sp - tick(sp - 1e-6) / 2   # 1 分 K 從萬分比還原有小數誤差：最高價剛好等於停損價會算成差一點點（2027-01-02：12/31 冠西電 483.5）
    if e >= hit or (pre_skip and i and a[:i, 2].max() >= hit):
        return {"skip": f"{_hm(entry)} 前已碰停損價，不做"}
    q = np.flatnonzero(a[i:, 2] >= hit)
    x, why, tm = M["C"][t, j], "收盤回補", "13:30"
    if len(q):
        z = i + int(q[0])
        x, why, tm = max(sp, a[z, 1]) if z > i else sp, "停損", _hm(int(a[z, 0]))
    elif M["C"][t, j] >= M["lu"][t, j]:
        why = "收盤鎖漲停，實際可能補不回"
    g = -(x / e - 1)
    return {"in": _hm(int(a[i, 0])), "px": round(float(e), 2), "out": tm, "outPx": round(float(x), 2), "stop": round(float(sp), 2),
            "stopped": why == "停損", "why": why, "ret": round((g - R.COST - R.SLIP) * 100, 2)}


def need(p: Path, day: str | None = None):
    M = R.load()
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    have = {(x[0], x[1]) for x in old}
    d = day or datetime.now(TPE).date().isoformat()   # day：補抓那天（名單檔還是那天的才準，見 dt-review-backfill.yml）
    if d not in M["days"]:
        print(f"每日復盤：收盤行情沒有 {d}")
        return
    t, ci = M["days"].index(d), {c: j for j, c in enumerate(M["codes"])}
    cs = {r["code"] for v in lists(d, M, t).values() for r in v if (r["go"] or r.get("exh")) and r["code"] in ci} - {c for (x, c) in have if x == d}
    old += [[d, c, round(float(M["C"][t - 1, ci[c]]), 4)] for c in sorted(cs) if np.isfinite(M["C"][t - 1, ci[c]])]
    p.write_text(json.dumps(old), encoding="utf-8")
    print(f"每日復盤：{d} 多抓 {len(cs)} 個股票日")


def stat(xs: list) -> dict:
    return {"n": len(xs), "avg": round(float(np.mean(xs)), 2) if xs else None, "win": round(float(np.mean([x > 0 for x in xs])) * 100, 1) if xs else None,
            "sum": round(float(np.sum(xs)), 2) if xs else None}


def run(bd: Path, day: str | None = None):
    doc = _j(OUT, {}) or {}
    days = doc.setdefault("days", {})
    M, B = R.load(), R.V.bars_dir(bd) if bd.exists() else {}
    d = day or datetime.now(TPE).date().isoformat()
    if d not in M["days"]:
        print(f"每日復盤：收盤行情沒有 {d}")
        return
    t, ci = M["days"].index(d), {c: j for j, c in enumerate(M["codes"])}
    L, rec, miss = lists(d, M, t), {}, []
    for k, rows in L.items():
        res = []
        for r in rows:
            c, v = r["code"], B.get(f"{d}|{r['code']}")
            base = {"code": c, "name": r["name"], **({"src": r["src"]} if r.get("src") else {})}
            if r.get("exh"):   # 早盤力竭沒盤中紀錄：先用 1 分 K 判訊號
                m, why = exh_minute(r, v)
                if why == "缺資料":
                    miss.append(c)
                    res.append({**base, "status": "缺資料", "why": "沒有 1 分 K，判斷不了有沒有訊號（補到再算）"})
                    continue
                r = {**r, "go": m is not None, "entry": m, "why": why}
            if not r["go"]:
                res.append({**base, "status": "沒做", "why": r["why"]})
                continue
            j = ci.get(c)
            x = replay(M, t, j, v, r["entry"], pre_skip=k != "exhaust", stop=r.get("stop")) if j is not None else {"miss": True}
            if x.get("miss"):
                miss.append(c)
                res.append({**base, "status": "缺資料", "in": _hm(r["entry"]), "why": "沒有 1 分 K，補到再算（不用開盤價代替）"})
            elif "skip" in x:
                res.append({**base, "status": "沒做", "why": x["skip"]})
            else:
                res.append({**base, "status": "進場", **x})
        rec[k] = {"rows": res, **stat([r["ret"] for r in res if r["status"] == "進場"])}
    miss = sorted(set(miss))
    if d not in days or len(miss) <= len(days[d].get("missing") or []) or day:
        days[d] = {"at": datetime.now(TPE).isoformat(timespec="minutes"), "strats": rec, "missing": miss}
    doc["days"] = dict(sorted(days.items())[-250:])
    doc["since"], doc["names"], doc["order"] = SINCE, {k: v[0] for k, v in STRATS.items()}, list(STRATS)
    doc["summary"] = {k: stat([r["ret"] for x in doc["days"].values() for r in (x["strats"].get(k) or {}).get("rows", []) if r["status"] == "進場"]) for k in STRATS}
    doc["note"] = ("照規則重播：盤中推播定案的名單，進場那一分鐘 1 分 K 開盤放空，停損昨收 +7.5%，沒停損收盤回補；"
                   "ret＝扣成本 0.23%＋滑價 0.10% 的淨報酬 %。缺 1 分 K 的不算進統計。模擬單實際損益在自動下單頁。")
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"每日復盤 {d}：" + "；".join(f"{STRATS[k][0]} 做 {v['n']} 檔 平均 {v['avg']}" for k, v in rec.items()) + (f"｜缺 1 分 K：{'、'.join(miss)}" if miss else ""))


def _m(hm: str) -> int:
    h, m = hm.split(":")
    return (int(h) - 9) * 60 + int(m)


def redo_need(p: Path, d: str):
    """已記過的那天：只列「進場」的股票（名單檔已被後面的交易日覆寫時用，不重挑名單）"""
    M = R.load()
    doc = _j(OUT, {}) or {}
    rows = [r for x in ((doc.get("days") or {}).get(d) or {}).get("strats", {}).values() for r in x.get("rows", []) if r["status"] == "進場"]
    t, ci = M["days"].index(d), {c: j for j, c in enumerate(M["codes"])}
    old = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
    have = {(x[0], x[1]) for x in old}
    cs = {r["code"] for r in rows if r["code"] in ci and (d, r["code"]) not in have}
    old += [[d, c, round(float(M["C"][t - 1, ci[c]]), 4)] for c in sorted(cs) if np.isfinite(M["C"][t - 1, ci[c]])]
    p.write_text(json.dumps(old), encoding="utf-8")
    print(f"每日復盤重算 {d}：{len(cs)} 個股票日")


def redo(bd: Path, d: str):
    """已記過的那天重算「進場」列的出場（同一個進場時間、同一個停損價），名單和沒做的不動"""
    doc = _j(OUT, {}) or {}
    day = (doc.get("days") or {}).get(d)
    if not day:
        print(f"每日復盤沒有 {d}")
        return
    M, B = R.load(), R.V.bars_dir(bd) if bd.exists() else {}
    t, ci = M["days"].index(d), {c: j for j, c in enumerate(M["codes"])}
    n = 0
    for k, x in day["strats"].items():
        for r in x["rows"]:
            if r["status"] != "進場" or r["code"] not in ci:
                continue
            y = replay(M, t, ci[r["code"]], B.get(f"{d}|{r['code']}"), _m(r["in"]), pre_skip=k != "exhaust", stop=r.get("stop"))
            if "ret" not in y:
                print(f"  {k} {r['code']} 重算不了：{y}")
                continue
            if (y["stopped"], y["ret"]) != (r.get("stopped"), r.get("ret")):
                print(f"  {k} {r['code']} {r['name']}：{r.get('why')} {r.get('ret')} → {y['why']} {y['ret']}")
                n += 1
            r.update(y)
        x.update(stat([r["ret"] for r in x["rows"] if r["status"] == "進場"]))
    day["redoAt"] = datetime.now(TPE).isoformat(timespec="minutes")
    doc["summary"] = {k: stat([r["ret"] for x in doc["days"].values() for r in (x["strats"].get(k) or {}).get("rows", []) if r["status"] == "進場"]) for k in STRATS}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"每日復盤重算 {d}：改了 {n} 筆")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "need":
        need(Path(a[1]), a[a.index("--day") + 1] if "--day" in a else None)
    elif a[0] == "redo-need":
        redo_need(Path(a[1]), a[2])
    elif a[0] == "redo":
        redo(Path(a[1]), a[2])
    else:
        run(Path(a[1]), a[a.index("--day") + 1] if "--day" in a else None)
