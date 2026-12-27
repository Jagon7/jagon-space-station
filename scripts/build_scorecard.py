"""
策略總表 → public/data/scorecard.json（網站 /scorecard）＋ public/data/strategies.xlsx（下載、持續追蹤優化）
  來源：data/research/scorecard.json（research_scorecard.py，統一口徑數值）
        data/research/strategy_notes.json（build_strategy_doc.py，結論、停損、回測框架、10 個優化點）
        data/research/dt_sop.json（research_dt_sop.py，當沖策略優化點實測）
        data/strategy/daytrade_journal.json、daytrade_params.json（實盤紀錄、參數與調整紀錄）
        data/strategy/limitup_lock.json（漲停隔日黑K 明日候選）
        data/research/ideas/<日期>.json、docs/research/ideas/README.md（每日策略想法，研究每天凌晨跑）
每次建站（build_views.py）都重建，所以網站與 Excel 永遠是最新資料
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from build_strategy import TPE, _load

ORDER = ["luLock", "exhaust", "exdiv", "g85", "gWeak", "euphoria", "txTrial", "txRegime", "txS21", "theme", "txNight", "newHigh", "climb", "volsurge", "dtFade", "blackbody", "weakpop", "covernext", "txMomo", "txRebound", "bottom"]
DT = {"g85", "dtFade", "gWeak", "luLock", "exhaust", "euphoria", "blackbody", "weakpop", "covernext"}
# 營運 2026-12-19 改的當沖放空時間（PR 449，依研究 docs/research/dt_besttime.md）；strategy_notes 的「怎麼應用」是研究寫的，可能還沒跟上
ENTRY = {
    "g85": "選股改離 20 日線 < 15%（原 < 20%）；開平～開高 3% 才做，09:01～09:05 市價放空（不掛開盤單；放空前已碰停損就不做），收盤回補。研究：09:01 進場全期夏普 1.69，開盤 09:00 為 1.02",
    "luLock": "開高 2～5% 才做，09:01～09:05 市價放空（不掛開盤單；放空前已碰停損就不做），13:25 前回補",
    "gWeak": "開平～開高 3% 才做，09:20 市價放空（放空前已碰停損就不做），收盤回補。下面的回測數字已是 09:20 進場",
    "dtFade": "不變：開平～開高 3% 才在開盤空、收盤回補",
    "newHigh": "13:15 看現價：≥ 前高、> 最近 4 天收盤平均、≤ 開盤價 ×1.003、還沒漲停，才在 13:25～13:30 收盤集合競價買（限價掛漲停價；不再隔天開盤買）；訊號日 +12 個交易日 09:00 開盤賣。研究：2020-03 起 1 分 K 672 筆，夏普 1.32、年化 +28.3%、DD −25.0%、每筆 +3.21%（docs/research/entry_timing_live.md）。下面的回測數字是舊的隔天開盤買",
    "theme": "21:00 推播後，隔天 13:25～13:30 收盤集合競價買前 60 天漲最多的 3 檔（隔天收盤漲停的那檔不買）；抱滿 120 個交易日，第 121 天 09:00 開盤賣。不設停損、部位減半不變。2026-12-25 起族群改成一檔只歸一個主要業務，下面的回測數字已是新分類、新買賣時點",
    "exhaust": "2026-12-20 起只做散戶擁擠（藍燈：週轉前 50、當沖比 ≥ 60%），高週轉（白燈）拿掉；時間不變，盤中 09:05～09:25 偵測到訊號即時空。只做散戶擁擠的 1 分 K 回測：1,144 筆、每筆 +0.75%、勝率 62.7%、夏普 2.37、DD −13.0%（docs/research/exhaust_ab.md）。下面的回測數字仍是舊的散戶擁擠＋高週轉合併",
}
ENTRY["blackbody"] = "小量試行，只記錄、不下單。前一晚推播 Z 由大到小的名單；09:00 扣掉開盤已到停損價（昨收 +7.5%）的再取 10 檔，09:05 放空、收盤回補。研究 09:05 版（2020-06 起）：夏普 2.54、每筆 +0.35%、DD −22.4%；每筆多付 0.2% 滑價夏普掉到 1.09"
ENTRY["weakpop"] = "不建議（只記錄、不下單）。隔天開盤在 −3%～+7% 才 09:05 放空、收盤回補，停損昨收 +7.5%，最多 10 檔。研究 09:05 版：夏普 0.98、每筆 +0.12%；每筆多付 0.2% 滑價就變虧損"
ENTRY["covernext"] = "上線，只推播、記錄，不下單。融券最後回補日的下一個交易日 09:00 開盤空個股期、13:30 收盤後補；停損是股票碰到昨收 +7.5%；成交大的優先，最多 10 檔。下面的回測用股票價格算，個股期能不能賺到一樣多還不知道，正在記期貨買賣價，滿 30 筆比較"
ENTRY_SINCE = "2026-12-19"
ENTRY_SINCE_K = {"exhaust": "2026-12-20", "newHigh": "2026-12-23", "theme": "2026-12-23", "blackbody": "2026-12-25", "weakpop": "2026-12-25", "covernext": "2026-12-27"}
for _k in ("g85", "luLock"):   # gWeak 2026-12-25 已用 09:20 重跑
    ENTRY[_k] += "。下面的回測數字仍是開盤進場，研究重跑前不知道新時間的完整數值"


# strategy_notes.json 還沒收錄的策略，先用 registry 的名稱、判定、上線狀態（結論、停損等等標「不知道」）
REG_ID = {"euphoria": "dt_euphoria", "volsurge": "sw_volsurge_focus", "climb": "sw_climb_hybrid", "blackbody": "dt_blackbody", "weakpop": "dt_weakpop", "covernext": "dt_covernext"}


def alerts(data_dir: Path) -> dict:
    """registry.json 的 alert（研究標註的使用者決定，例如「偏離中、先不停、部位減半」），換成總表／復盤用的 key（g85、theme、txNight…）。"""
    reg = (_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}
    out = {}
    for k in ORDER + ["momoRotation"]:
        for rid in (f"live_{k.lower()}", "live_" + re.sub(r"(?<!^)([A-Z])", r"_\1", k).lower()):
            if (reg.get(rid) or {}).get("alert"):
                out[k] = {"alert": reg[rid]["alert"], "live": reg[rid].get("live")}
                break
    return out


def _r(x, n=2):
    return None if x is None else round(x, n)


def ideas(data_dir: Path) -> list[dict]:
    """每日策略想法（研究每天凌晨 3 當沖＋3 波段）。數值直接取 bt.report 的結果，不重算；2026-12-16 使用者要求放上總表與復盤頁。"""
    root = data_dir / "research" / "ideas"
    readme = data_dir.parent / "docs" / "research" / "ideas" / "README.md"
    one = {}  # (日期, dt1) → 索引表的「一句話結果」
    if readme.exists():
        for line in readme.read_text(encoding="utf-8").splitlines():
            c = [x.strip() for x in line.strip().strip("|").split("|")]
            if len(c) == 5 and re.match(r"\d{4}-\d{2}-\d{2}$", c[0]) and (m := re.match(r"(\w+)\s", c[2])):
                one[(c[0], m.group(1))] = re.sub(r"（\[報告\]\([^)]*\)）|\[報告\]\([^)]*\)", "", c[4]).strip()
    out = []
    for f in sorted(root.glob("*.json"), reverse=True) if root.exists() else []:
        if not re.match(r"\d{8}$", f.stem):
            continue
        date = f"{f.stem[:4]}-{f.stem[4:6]}-{f.stem[6:]}"
        for k, x in sorted((_load(f, {}) or {}).items()):
            if not isinstance(x, dict) or "spec" not in x or "gate" not in x:
                continue  # 例如 chk（資料檢核），不是想法
            sp, full = x["spec"], (x.get("steps") or {}).get("full") or {}
            t, checks = full.get("trades") or {}, (x.get("gate") or {}).get("checks") or []
            dt = sp.get("kind") == "daytrade"
            out.append({"date": date, "key": k, "id": sp.get("id"), "name": sp.get("name") or k, "kind": "當沖" if dt else "波段",
                        "verdict": (x.get("gate") or {}).get("verdict") or "—", "pass": sum(1 for c in checks if c.get("ok")), "checks": len(checks),
                        "fails": [c.get("name") for c in checks if not c.get("ok")],
                        "sharpe": _r(full.get("sharpe")), "oos": _r(((x.get("steps") or {}).get("oos") or {}).get("sharpe")),
                        "avg": _r(t.get("avg")), "win": _r(t.get("win"), 0), "mdd": _r(full.get("mdd"), 1), "ann": _r(full["perYearPct"] if full.get("perYearPct") is not None else full.get("cagr"), 1),
                        "perYear": _r(full.get("perYear"), 0), "n": t.get("n"),
                        "hold": "當天" if dt else (f"{t['holdAvg']:.0f} 天" if t.get("holdAvg") is not None else "不知道"),
                        "from": full.get("from"), "to": full.get("to"), "one": one.get((date, k)),
                        "doc": f"docs/research/ideas/{f.stem}.md"})
    return out


def build(data_dir: Path, public_dir: Path):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sc = _load(data_dir / "research" / "scorecard.json", {}) or {}
    notes = _load(data_dir / "research" / "strategy_notes.json", {}) or {}
    if not sc or not notes:
        print("策略總表：沒有 scorecard／notes，略過")
        return
    sop = _load(data_dir / "research" / "dt_sop.json", {}) or {}
    j = _load(data_dir / "strategy" / "daytrade_journal.json", {}) or {}
    par = _load(data_dir / "strategy" / "daytrade_params.json", {}) or {}
    lu = _load(data_dir / "strategy" / "limitup_lock.json", {}) or {}
    import daytrade_lab as lab
    al = alerts(data_dir)
    regi = (_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}
    rows = []
    for k in ORDER:
        v, n = sc.get(k), notes.get(k)
        if v and not n and (x := regi.get(REG_ID.get(k, ""))):
            n = {"name": x.get("name") or v.get("name") or k, "kind": "dt" if k in DT else "sw", "verdict": x.get("verdict") or "—",
                 "conclusion": f"{x.get('live') or '未上線'}。研究的策略說明（strategy_notes.json）還沒收錄這個策略，結論、停損、優化點：不知道（見 {x.get('doc') or '研究報告'}）"}
        if not v or not n:
            continue
        t = v.get("trades") or {}
        tx = k.startswith("tx")
        conc = v.get("perDay") or v.get("conc") or {}
        live = None
        if k in lab.NAMES and j:
            live = {w: lab.live_stats(j, k, w) for w in (20, 60)}
        trades = []
        if k in lab.NAMES:
            for d, day in sorted(j.items()):
                for x in ((day.get("result") or {}).get(k) or []):
                    if x.get("trig"):
                        trades.append({"date": d, "code": x["code"], "name": x.get("name"), "gap": x.get("gap"), "net": x.get("net"),
                                       "status": x.get("status"), "sim": bool(day.get("sim"))})
        rows.append({
            "key": k, "alert": (al.get(k) or {}).get("alert"), "status": (al.get(k) or {}).get("live"), "name": n["name"], "kind": n["kind"], "verdict": n["verdict"], "conclusion": n["conclusion"],
            "stop": n.get("stop"), "frame": n.get("frame"), "opts": n.get("opts"), "use": n.get("use"), "entry": {"since": ENTRY_SINCE_K.get(k, ENTRY_SINCE), "text": ENTRY[k]} if k in ENTRY else None,
            "from": v["from"], "to": v["to"], "years": v["years"], "sharpe": _r(v.get("sharpe")), "avg": _r(t.get("avg")), "med": _r(t.get("med")),
            "win": _r(t.get("win"), 0), "payoff": _r(t.get("payoff")), "lossStreak": t.get("lossStreak"), "mdd": _r(v.get("mdd"), 1), "mddAt": v.get("mddAt"),
            "mddDays": v.get("mddDays"), "perYearPct": _r(v.get("perYearPct"), 1), "perYear": _r(v.get("perYear"), 0), "n": t.get("n"),
            "hold": "當天" if (k in DT or tx) else f"{t.get('holdAvg', 0):.0f} 天", "capUnits": conc.get("p90"), "concAvg": _r(conc.get("avg"), 1),
            "concMax": conc.get("max"), "activePct": _r(conc.get("daysWithTrade") or conc.get("inMarket"), 0), "stopRate": _r(v.get("stopRate"), 0),
            "yearly": {y: _r(x, 0) for y, x in (v.get("yearly") or {}).items()}, "parts": v.get("parts"), "best": v.get("best"), "worst": v.get("worst"),
            "unit": "保證金" if tx else "本金", "params": (par.get("current") or {}).get(k),
            "history": [h for h in reversed(par.get("history") or []) if h.get("strategy") == k][:10],
            "sop": {kk: vv for kk, vv in (sop.get(k) or {}).items() if kk in ("base", "stopDetail", "tests", "journal")} or None,
            "live": live, "trades": trades[-60:],
        })
    cand = []
    if lu.get("ready"):
        cand = [{"code": c["code"], "name": c["name"], "close": c.get("close"), "openLo": c.get("openLo"), "openHi": c.get("openHi"),
                 "main": c.get("main"), "top1": c.get("top1"), "score": c.get("score"), "stop": c.get("stop")} for c in lu.get("cand", [])]
    # 其他研究（registry 裡沒列在上面總表的：未上線、試行、暫停、取消），2026-12-15 使用者要求總表也顯示
    reg = (_load(data_dir / "research" / "registry.json", {}) or {}).get("items") or {}
    rank = {"可用": 0, "小量試行": 1, "不建議": 2}
    research = sorted(({"id": k, "name": x.get("name") or k, "verdict": x.get("verdict") or "—", "status": x.get("live") or "未上線",
                        "sharpe": _r(x.get("sharpe")), "oos": _r(x.get("oosSharpe")), "ann": _r(x.get("ann"), 1), "mdd": _r(x.get("mdd"), 1),
                        "n": x.get("n"), "date": x.get("date"), "doc": x.get("doc")}
                       for k, x in reg.items() if not k.startswith("live_")),
                      key=lambda r: (rank.get(r["verdict"], 3), -(r["sharpe"] if r["sharpe"] is not None else -99)))
    doc = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "rows": rows, "research": research, "ideas": ideas(data_dir),
           "luLock": {"next": lu.get("next"), "asof": lu.get("asof"), "params": lu.get("params"), "cand": cand},
           "removed": [{"name": "高週轉＋漲停放空（tvLimit）", "date": "2026-12-06", "why": "全期夏普 0.27、最大回撤 −68%，使用者決定刪除"},
                       {"name": "雙動能・波動控制（試行）", "date": "2026-12-12", "why": "使用者決定取消，專注動能輪動"}]}
    (public_dir / "scorecard.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ok = xlsx(doc, public_dir / "strategies.xlsx")
    print(f"策略總表：{len(rows)} 個策略、其他研究 {len(research)} 個、每日想法 {len(doc['ideas'])} 個" + ("、Excel 已產生" if ok else "、沒有 openpyxl，Excel 略過"))


def xlsx(doc: dict, path: Path) -> bool:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return False
    wb = Workbook()
    H = Font(bold=True, color="FFFFFF")
    HF = PatternFill("solid", fgColor="1F4E79")
    WRAP = Alignment(wrap_text=True, vertical="top")

    def sheet(ws, head, data, widths=None):
        ws.append(head)
        for c in ws[1]:
            c.font, c.fill = H, HF
        for r in data:
            ws.append(r)
        ws.freeze_panes = "A2"
        for i, w in enumerate(widths or [], 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        for row in ws.iter_rows(min_row=2):
            for c in row:
                c.alignment = WRAP

    ws = wb.active
    ws.title = "總覽"
    sheet(ws, ["策略", "結論", "夏普", "每筆平均%", "勝率%", "最大回撤%", "最長回撤(交易日)", "每年報酬%（佔本金/保證金）", "每年筆數", "持倉",
               "本金單位(p90)", "停損比例%", "期間", "說明"],
          [[r["name"], r["verdict"], r["sharpe"], r["avg"], r["win"], r["mdd"], r["mddDays"], r["perYearPct"], r["perYear"], r["hold"],
            r["capUnits"], r["stopRate"], f"{r['from']}～{r['to']}", r["conclusion"]] for r in doc["rows"]],
          [26, 12, 7, 10, 7, 10, 10, 12, 9, 8, 9, 9, 23, 80])
    for i, r in enumerate(doc["rows"], 2):
        if r.get("alert"):
            ws.cell(row=i, column=14, value=f"⚠ {r['alert']}。{r['conclusion']}")
    ws.cell(row=len(doc["rows"]) + 3, column=1, value=f"更新：{doc['updatedAt']}；口徑見 AGENTS.md／docs/strategies.md；已刪除：" +
            "、".join(x["name"] for x in doc["removed"]))

    ws = wb.create_sheet("其他研究")
    sheet(ws, ["研究", "判定", "狀態", "夏普", "樣本外夏普", "年化%", "最大回撤%", "筆數", "日期", "報告"],
          [[r["name"], r["verdict"], r["status"], r["sharpe"], r["oos"], r["ann"], r["mdd"], r["n"], r["date"], r["doc"]] for r in doc.get("research") or []],
          [36, 9, 40, 7, 9, 8, 9, 7, 11, 36])

    ws = wb.create_sheet("每日想法")
    sheet(ws, ["日期", "想法", "類型", "判定", "八步過幾項", "沒過", "夏普", "樣本外夏普", "每筆平均%", "勝率%", "最大回撤%", "年化%", "每年筆數", "持倉", "一句話", "報告"],
          [[r["date"], f"{r['key']} {r['name']}", r["kind"], r["verdict"], f"{r['pass']}/{r['checks']}", "、".join(r["fails"]), r["sharpe"], r["oos"], r["avg"],
            r["win"], r["mdd"], r["ann"], r["perYear"], r["hold"], r["one"], r["doc"]] for r in doc.get("ideas") or []],
          [11, 40, 6, 8, 9, 30, 7, 9, 9, 7, 9, 8, 8, 7, 60, 30])

    ws = wb.create_sheet("逐年報酬")
    years = sorted({y for r in doc["rows"] for y in r["yearly"]})
    sheet(ws, ["策略"] + years, [[r["name"]] + [r["yearly"].get(y) for y in years] for r in doc["rows"]], [26] + [8] * len(years))

    ws = wb.create_sheet("優化追蹤")
    data = []
    for r in doc["rows"]:
        if r.get("sop"):
            for g, vs in r["sop"]["tests"].items():
                for lab_, res in vs.items():
                    data.append([r["name"], g, lab_, res, "已測", "現行" if "現行" in lab_ else ""])
        for i, o in enumerate(r.get("opts") or [], 1):
            data.append([r["name"], f"優化點 {i}", o, "", "未測" if "未測" in o else "已測", ""])
    sheet(ws, ["策略", "項目", "變化", "結果", "狀態", "備註（決定／日期，手動填）"], data, [26, 26, 40, 70, 7, 30])

    ws = wb.create_sheet("參數調整紀錄")
    sheet(ws, ["日期", "策略", "從", "改成", "原因"],
          [[h.get("date"), r["name"], json.dumps(h.get("from"), ensure_ascii=False), json.dumps(h.get("to"), ensure_ascii=False), h.get("reason")]
           for r in doc["rows"] for h in r["history"]], [11, 24, 40, 40, 80])

    ws = wb.create_sheet("實盤紀錄")
    sheet(ws, ["日期", "策略", "代號", "名稱", "開盤跳空%", "淨損益%", "結果", "模擬重建"],
          [[t["date"], r["name"], t["code"], t["name"], t["gap"], t["net"], t["status"], "是" if t["sim"] else ""]
           for r in doc["rows"] for t in r["trades"]], [11, 24, 7, 12, 10, 9, 22, 9])

    ws = wb.create_sheet("回測vs實盤")
    data = []
    for r in doc["rows"]:
        jc = (r.get("sop") or {}).get("journal") or {}
        lv = r.get("live") or {}
        l20 = lv.get(20) or lv.get("20") or {}
        data.append([r["name"], jc.get("from"), jc.get("to"), jc.get("journal"), jc.get("backtest"), jc.get("both"), jc.get("avgJournal"), jc.get("avgBacktest"),
                     jc.get("diff03"), json.dumps(l20, ensure_ascii=False) if l20 else jc.get("note")])
    sheet(ws, ["策略", "紀錄起", "紀錄迄", "紀錄筆數", "同期回測筆數", "兩邊都有", "紀錄平均%", "回測平均%", "同筆差 >0.3%", "近 20 筆實績／說明"], data,
          [24, 11, 11, 9, 11, 9, 10, 10, 10, 60])
    wb.save(path)
    return True


if __name__ == "__main__":
    ROOT = Path(__file__).resolve().parent.parent
    build(ROOT / "data", ROOT / "public" / "data")
