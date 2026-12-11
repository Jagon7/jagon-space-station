#!/usr/bin/env python3
"""
每週復盤檢討（每週六）：上線中的每個策略一份報告 → 網頁「復盤檢討」（/weekly-review）＋Telegram＋docs/research/weekly/<日期>.md

每個策略：
  ① 打了什麼標的：當週實盤（推播後的實際結果：當沖 journal、台指期 journal、動能輪動換股）＋同一套規則重播的當週交易
  ② 績效：當週筆數、每筆平均、勝率、合計；近 60 天、近 250 天、全期的夏普與最大回撤 DD（research_live_sop 同一套規則重播）
  ③ 怎麼改善（規則式診斷，依據都寫出來）：
       近 60 天每筆比全期低 2 個標準誤以上 → ⚠ 偏離；近 60 天夏普 < 0；當週停損比例比全期高 15 個百分點以上；
       實盤每筆比重播差 0.5 個百分點以上（成交價／選股不一致）；資料沒更新到當週；當週最差的 3 筆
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
LIVE_KEY = {"g85": "g85", "dtFade": "dtFade", "luLock": "luLock", "gWeak": "gWeak", "txRegime": "txRegime", "txTrial": "txTrial", "txRebound": "txRebound"}
EXTRA = {"momoRotation": ("動能輪動（試行）", "momo_rotation_live.json")}   # 雙動能 2026-12-12 取消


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
    for k in ("g85", "dtFade", "luLock", "gWeak"):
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


# ------------------------------------------------------------------ ② 重播（每個策略開一個子程序：早盤力竭要 8GB）
def one(name: str, a: str, b: str, opt: bool) -> dict:
    import research_live_sop as L
    from bt import validate as V
    spec, run, _ = L.JOBS[name]
    base = run(spec.params)
    days = sorted(base.rets())
    full = V.metrics(base) or {}
    rec_from = days[-250] if len(days) > 250 else days[0]
    d60_from = days[-60] if len(days) > 60 else days[0]
    m60, m250 = V.metrics(base, d60_from) or {}, V.metrics(base, rec_from) or {}
    mw = V.metrics(base, a, b) or {}
    tr = base.trades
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
           "weekTrades": [{"date": t["out"], "in": t["in"], "code": t.get("code"), "ret": t["ret"] * 100, "stopped": t.get("stopped"), "hold": t.get("hold")} for t in wk][:60]}
    f = res["full"]
    if res["d60"]["n"] >= 10 and f["n"] > 30:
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


def build_reports(a: str, b: str, lv: dict, rp: dict) -> list[dict]:
    nm = _names()
    reps = []
    for k, r in rp.items():
        L = lv.get(LIVE_KEY.get(k, ""), {})
        imp, opt = [], []
        if "error" in r:
            reps.append({"key": k, "name": k, "status": "重播失敗", "improve": [f"重播失敗：{r['error'][:120]}"], "optimize": [], "live": L, "replay": None})
            continue
        for t in r["weekTrades"]:
            t["name"] = "台指期" if k.startswith("tx") else nm.get(t.get("code") or "", "")
        if r.get("last", "9") < b:
            imp.append(f"重播資料只到 {r['last']}，當週還沒進來（資料源要更新）")
        elif not r["week"]["n"] and (r.get("perWeek") or 0) >= 2 and (r.get("lastTrade") or "9") < a:
            imp.append(f"⚠ 當週重播 0 筆，但這個策略平常一週約 {r['perWeek']:.1f} 筆，最後一筆在 {r['lastTrade']} → 重播用的資料可能沒更新到這週，這週重播不算數（資料源要補）")
        if r.get("drift"):
            imp.append(f"⚠ 偏離：近 60 天每筆 {f2(r['d60']['avg'])}，比全期 {f2(r['full']['avg'])} 低超過 2 個標準誤（{r['se2']:.2f}%）→ 建議部位減半；連續 2 週偏離就暫停、重做研究")
        if r.get("sharpe60") is not None and r["sharpe60"] < 0:
            imp.append(f"近 60 天夏普 {r['sharpe60']:.2f} 是負的（全期 {r['sharpeFull']:.2f}）→ 這段期間策略失效，先小量或觀望")
        if r.get("stopWeek") is not None and r.get("stopFull") is not None and r["week"]["n"] >= 5 and r["stopWeek"] - r["stopFull"] >= 0.15:
            imp.append(f"當週停損比例 {r['stopWeek']:.0%}，比全期 {r['stopFull']:.0%} 高很多 → 多半是強勢盤（空單被軋），可以考慮加大盤濾網（未測）")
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
        status = "⚠ 偏離" if r.get("drift") else ("近 60 天虧" if (r.get("sharpe60") or 0) < 0 else "正常")
        reps.append({"key": k, "name": r["name"], "kind": r.get("kind"), "status": status, "params": r["params"], "stop": r.get("stop"),
                     "live": L, "replay": {x: r.get(x) for x in ("week", "d60", "full", "weekPnl", "sharpe60", "sharpe250", "sharpeFull", "dd60", "dd250", "ddFull",
                                                                  "stopWeek", "stopFull", "weekTrades", "last", "lastTrade", "perWeek", "grid")},
                     "improve": imp, "optimize": opt})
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
        for x in r["improve"][:2]:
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
    names = [n for n in L.JOBS if not x.only or n in x.only.split(",")]
    print(f"每週復盤 {a}～{b}：{len(names)} 個策略", flush=True)
    lv = live(a, b)
    rp = replay(names, a, b, not x.no_opt)
    reps = build_reports(a, b, lv, rp)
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
