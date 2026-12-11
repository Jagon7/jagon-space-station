#!/usr/bin/env python3
"""
每週假日檢討（每週六）：上線中的策略用「當週實盤」檢討，並跑參數優化建議 → Telegram＋docs/research/weekly/<日期>.md

一、當週實盤（有紀錄的才算；沒有寫「不知道」）
  當沖 g85／dtFade／luLock／gWeak：data/strategy/daytrade_journal.json（有觸發的才算，扣成本）
  台指期 txRegime：data/futures/regime_journal.json result.pnl；txTrial／txRebound：data/futures/scalp_journal.json
  雙動能、動能輪動：*_live.json 的淨值
二、同一套規則重播（research_live_sop 的 run()，跟線上同一套規則）
  當週出場的交易、近 60 個交易日 vs 全期（每筆平均、勝率、夏普）；近 60 天每筆平均低於全期 2 個標準誤以上 → ⚠ 偏離
三、參數優化建議（不自動換參數；當沖另有 daytrade_lab.py tune 每週六自動調）
  參數鄰近表的每個值，算全期夏普與近 250 個交易日夏普；兩個都比目前高 ≥ 10% 而且全期仍過 bt GATE 門檻 → 建議換，等使用者確認
用法：python scripts/weekly_review.py [--dry-run] [--only g85,exdiv] [--no-opt]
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
DT_COST = 0.23


def _load(p: Path, d=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return d


def week_of(today: date) -> tuple[str, str]:
    mon = today - timedelta(days=today.weekday())
    if today.weekday() < 5:          # 平日跑：看上一週
        mon -= timedelta(days=7)
    return mon.isoformat(), (mon + timedelta(days=4)).isoformat()


def _stat(xs: list[float]) -> dict:
    if not xs:
        return {"n": 0, "avg": None, "win": None, "sum": 0.0}
    return {"n": len(xs), "avg": st.mean(xs), "win": sum(x > 0 for x in xs) / len(xs), "sum": sum(xs)}


# ------------------------------------------------------------------ 一、實盤
def live(a: str, b: str) -> dict:
    out = {}
    j = _load(ROOT / "data" / "strategy" / "daytrade_journal.json", {}) or {}
    for k in ("g85", "dtFade", "luLock", "gWeak"):
        wk, d60 = [], []
        days = sorted(d for d in j if j[d].get("result"))
        for d in days:
            for r in (j[d]["result"].get(k) or []):
                if r.get("trig") and r.get("net") is not None:
                    (wk if a <= d <= b else []).append(r["net"])
                    if d in days[-60:]:
                        d60.append(r["net"])
        out[k] = {"unit": "%", "week": _stat(wk), "d60": _stat(d60)}
    rj = _load(ROOT / "data" / "futures" / "regime_journal.json", {}) or {}
    xs = [v["result"]["pnl"] for d, v in rj.items() if a <= d <= b and (v.get("result") or {}).get("pnl") is not None and v["result"]["pnl"] != 0]
    out["txRegime"] = {"unit": "點", "week": _stat(xs), "d60": _stat([v["result"]["pnl"] for d, v in sorted(rj.items())[-60:] if (v.get("result") or {}).get("pnl")])}
    sj = _load(ROOT / "data" / "futures" / "scalp_journal.json", {}) or {}
    for k, key in (("txTrial", "trial"), ("txRebound", "rebound")):
        xs = [v[key]["pts"] for d, v in sj.items() if a <= d <= b and (v.get(key) or {}).get("pts")]
        out[k] = {"unit": "點", "week": _stat(xs), "d60": _stat([v[key]["pts"] for d, v in sorted(sj.items())[-60:] if (v.get(key) or {}).get("pts")])}
    for k, f in (("dualMomentum", "dual_momentum_live.json"), ("momoRotation", "momo_rotation_live.json")):
        doc = _load(ROOT / "data" / "strategy" / f, {}) or {}
        nav = doc.get("nav") or []
        nav = nav if isinstance(nav, list) else sorted(nav.items())
        before = [x for x in nav if x[0] < a]
        inwk = [x for x in nav if a <= x[0] <= b]
        out[k] = {"unit": "淨值", "navStart": before[-1][1] if before else None, "navEnd": inwk[-1][1] if inwk else None,
                  "trades": [t for t in doc.get("trades") or [] if a <= str(t[0] if isinstance(t, list) else t.get("date", ""))[:10] <= b]}
    return out


# ------------------------------------------------------------------ 二＋三、重播與優化（每個策略開一個子程序：早盤力竭要 8GB）
def one(name: str, a: str, b: str, opt: bool) -> dict:
    import research_live_sop as L
    from bt import validate as V
    spec, run, _ = L.JOBS[name]
    base = run(spec.params)
    rets = base.rets()
    days = sorted(rets)
    full = V.metrics(base)
    rec_from = days[-250] if len(days) > 250 else days[0]
    d60_from = days[-60] if len(days) > 60 else days[0]
    tr = base.trades
    wk = [t["ret"] * 100 for t in tr if a <= t["out"] <= b]
    d60 = [t["ret"] * 100 for t in tr if t["out"] >= d60_from]
    allr = [t["ret"] * 100 for t in tr]
    res = {"name": spec.name, "id": spec.id, "params": spec.params, "week": _stat(wk), "d60": _stat(d60), "full": _stat(allr),
           "sharpeFull": full.get("sharpe") if full else None, "sharpe250": (V.metrics(base, rec_from) or {}).get("sharpe"),
           "sharpe60": (V.metrics(base, d60_from) or {}).get("sharpe"), "last": days[-1], "weekTrades": [{k: t.get(k) for k in ("in", "out", "code", "ret")} for t in tr if a <= t["out"] <= b][:30]}
    f = res["full"]
    if res["d60"]["n"] >= 10 and f["n"] > 30:
        se = st.pstdev(allr) / math.sqrt(res["d60"]["n"])
        res["drift"] = res["d60"]["avg"] < f["avg"] - 2 * se
        res["driftNote"] = f"近 60 天每筆 {res['d60']['avg']:+.2f}% vs 全期 {f['avg']:+.2f}%（2 個標準誤 {2 * se:.2f}%）"
    if opt and spec.grid:
        sug, rows = [], []
        s0f, s0r = res["sharpeFull"], res["sharpe250"]
        for k, vals in spec.grid.items():
            for v in vals:
                if v == spec.params.get(k):
                    continue
                p = {**spec.params, k: v}
                r = run(p)
                mf, mr = V.metrics(r), V.metrics(r, rec_from)
                sf, sr = (mf or {}).get("sharpe"), (mr or {}).get("sharpe")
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
            out[n] = json.loads(line[-1][2:]) if line else {"error": (p.stderr or p.stdout)[-300:]}
        except subprocess.TimeoutExpired:
            out[n] = {"error": "逾時"}
        print(f"  {n}：{'失敗 ' + out[n]['error'][:100] if 'error' in out[n] else '完成'}", flush=True)
    return out


# ------------------------------------------------------------------ 輸出
def f2(x, u="%"):
    return "不知道" if x is None else f"{x:+.2f}{u}"


def md(a: str, b: str, lv: dict, rp: dict) -> str:
    L = [f"# 每週策略檢討 {a}～{b}", "", "> scripts/weekly_review.py 產生；流程 docs/BACKTEST_SOP.md 第 9 步", "",
         "## 一、當週實盤（推播後的實際結果）", "", "| 策略 | 當週筆數 | 每筆平均 | 勝率 | 合計 | 近 60 天每筆 | 近 60 天勝率 |", "|---|---|---|---|---|---|---|"]
    for k, v in lv.items():
        if "week" in v:
            w, d = v["week"], v["d60"]
            u = v["unit"]
            L.append(f"| {k} | {w['n']} | {f2(w['avg'], u)} | {'不知道' if w['win'] is None else format(w['win'], '.0%')} | {f2(w['sum'], u)} | {f2(d['avg'], u)} | {'不知道' if d['win'] is None else format(d['win'], '.0%')} |")
        else:
            s, e = v.get("navStart"), v.get("navEnd")
            L.append(f"| {k} | 換股 {len(v['trades'])} 筆 | 當週淨值 {'不知道' if not (s and e) else f'{(e / s - 1) * 100:+.2f}%'} | | | | |")
    L += ["", "## 二、同一套規則重播（含沒推播的、波段類）", "", "| 策略 | 當週出場 | 當週每筆 | 近 60 天每筆／勝率 | 全期每筆／勝率 | 夏普 近60／近250／全期 | 狀態 |", "|---|---|---|---|---|---|---|"]
    for k, v in rp.items():
        if "error" in v:
            L.append(f"| {k} | 失敗 | {v['error'][:60]} | | | | |")
            continue
        w, d, f = v["week"], v["d60"], v["full"]
        st_ = ("⚠ 偏離" if v.get("drift") else "正常") + (f"（資料只到 {v['last']}）" if v.get("last", "9") < b else "")
        L.append(f"| {v['name']} | {w['n']} | {f2(w['avg'])} | {f2(d['avg'])}／{'不知道' if d['win'] is None else format(d['win'], '.0%')} | "
                 f"{f2(f['avg'])}／{'不知道' if f['win'] is None else format(f['win'], '.0%')} | "
                 f"{'／'.join('不知道' if x is None else f'{x:.2f}' for x in (v['sharpe60'], v['sharpe250'], v['sharpeFull']))} | {st_} |")
    L += ["", "## 三、參數優化建議（不會自動換，要使用者確認）", ""]
    any_s = False
    for k, v in rp.items():
        for s in v.get("suggest") or []:
            any_s = True
            L.append(f"- **{v['name']}** `{s['param']}` {s['from']} → {s['to']}：全期夏普 {s['sharpeFull'][0]:.2f}→{s['sharpeFull'][1]:.2f}、近 250 天 {s['sharpe250'][0]:.2f}→{s['sharpe250'][1]:.2f}")
    if not any_s:
        L.append("- 沒有：參數鄰近的值沒有一個在全期和近 250 天都明顯比較好（夏普高 ≥ 10%），維持現在的參數")
    L += ["", "當沖四個策略的參數另由 `daytrade_lab.py tune` 每週六用近 120 天自動調（有使用者指定固定的不調）。"]
    return "\n".join(L) + "\n"


def card(a: str, b: str, lv: dict, rp: dict, dry: bool):
    from line_flex import Msg
    m = Msg(("【測試】" if dry else "") + f"🗓 每週策略檢討 {a[5:].replace('-', '/')}～{b[5:].replace('-', '/')}", "實盤＋重播＋優化建議", accent="#4f8cff")
    m.section("當週實盤")
    for k, v in lv.items():
        if "week" in v and v["week"]["n"]:
            w = v["week"]
            m.kv(f"• {k}", f"{w['n']} 筆、每筆 {f2(w['avg'], v['unit'])}、勝率 {w['win']:.0%}、合計 {f2(w['sum'], v['unit'])}", up=w["sum"] > 0)
        elif "navEnd" in v and v.get("navStart") and v.get("navEnd"):
            r = (v["navEnd"] / v["navStart"] - 1) * 100
            m.kv(f"• {k}", f"淨值 {r:+.2f}%、換股 {len(v['trades'])} 筆", up=r > 0)
    m.section("重播（同一套規則）")
    for k, v in rp.items():
        if "error" in v:
            m.kv(f"• {k}", "重播失敗", color="#64748B")
            continue
        flag = ("⚠ 偏離｜" if v.get("drift") else "") + (f"資料只到 {v['last'][5:]}｜" if v.get("last", "9") < b else "")
        m.kv(f"• {v['name'][:14]}", f"{flag}當週 {v['week']['n']} 筆 {f2(v['week']['avg'])}｜近 60 天夏普 {'不知道' if v['sharpe60'] is None else format(v['sharpe60'], '.2f')}（全期 {'不知道' if v['sharpeFull'] is None else format(v['sharpeFull'], '.2f')}）",
             up=(v["week"]["avg"] or 0) > 0 if v["week"]["n"] else None)
    sug = [(v["name"], s) for v in rp.values() for s in v.get("suggest") or []]
    m.section("參數優化建議")
    if sug:
        for nm, s in sug[:8]:
            m.line(f"・{nm}：{s['param']} {s['from']} → {s['to']}（全期夏普 {s['sharpeFull'][0]:.2f}→{s['sharpeFull'][1]:.2f}、近 250 天 {s['sharpe250'][0]:.2f}→{s['sharpe250'][1]:.2f}）", bold=True)
        m.line("要換的話回覆確認；不會自動換", color="#64748B")
    else:
        m.line("沒有：鄰近參數沒有在全期和近一年都明顯比較好，維持現狀")
    m.note("✅ 偏離＝近 60 天每筆平均比全期低 2 個標準誤以上。完整表格：docs/research/weekly")
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--no-opt", action="store_true")
    ap.add_argument("--one")
    ap.add_argument("--from", dest="a")
    ap.add_argument("--to", dest="b")
    x = ap.parse_args()
    if x.one:
        print("@@" + json.dumps(one(x.one, x.a, x.b, not x.no_opt), ensure_ascii=False, default=float))
        return 0
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Taipei")).date()
    a, b = week_of(today)
    import research_live_sop as L
    names = [n for n in L.JOBS if not x.only or n in x.only.split(",")]
    print(f"每週檢討 {a}～{b}：{len(names)} 個策略", flush=True)
    lv = live(a, b)
    rp = replay(names, a, b, not x.no_opt)
    text = md(a, b, lv, rp)
    m = card(a, b, lv, rp, x.dry_run)
    print(m.text())
    if x.dry_run:
        print(text)
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    DOC.mkdir(parents=True, exist_ok=True)
    (OUT / f"{b}.json").write_text(json.dumps({"from": a, "to": b, "live": lv, "replay": rp}, ensure_ascii=False, default=float), encoding="utf-8")
    (DOC / f"{b}.md").write_text(text, encoding="utf-8")
    import notify
    notify.send_telegram(m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
