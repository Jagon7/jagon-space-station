"""
制式報告（AGENTS.md「策略研究與回測回報規則」的順序）：
  1 結論 → 2 關鍵數值表 → 3 交易想法與經濟意涵 → 4 交易策略框架、資料時長與資料檢核
  → 5 驗證結果（樣本內外、子期間、成本、參數、隨機、滾動、門檻）→ 6 十個優化點（沒測的標「未測」）→ 7 應用與歷史案例
輸出：docs/research/<id>.md、data/research/reports/<id>.json，並登記到 data/research/registry.json
"""
from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path

from .costs import describe
from .validate import GATE, annual

ROOT = Path(__file__).resolve().parent.parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
DOCS = ROOT / "docs" / "research"


def _p(x, nd=1, unit="%", sign=True) -> str:
    if x is None:
        return "不知道"
    return f"{x:+.{nd}f}{unit}" if sign else f"{x:.{nd}f}{unit}"


def _row(name, s) -> str:
    if not s:
        return f"| {name} | 不知道 | | | | |"
    return f"| {name} | {_p(s['ann'])} | {_p(s['sharpe'], 2, '')} | {_p(s['mdd'])} | {s['n'] if s['n'] is not None else '—'} | {_p(s['avg'], 2)} |"


def build(out: dict, conclusion: str, optimizations: list[tuple[str, str]], application: str,
          cases: list[str] | None = None, data_check: str = "", survivorship: str = "", live_check: str = "") -> str:
    """optimizations：[(項目, 結果或「未測」)]，不滿 10 個會補「未測」提醒；cases：歷史案例（實際日期、標的）"""
    sp, S, g = out["spec"], out["steps"], out["gate"]
    f = S["full"] or {}
    t = f.get("trades") or {}
    L = [f"# {sp['name']}（{sp['id']}）", "", f"> 制式流程 docs/BACKTEST_SOP.md・產生日 {date.today().isoformat()}・程式 `{sp['script']}`", ""]
    L += ["## 1. 結論", "", f"**判定：{g['verdict']}**（門檻 {g['pass']} 過、{g['fail']} 沒過、{g['untested']} 未測）", "", conclusion, ""]
    yr = "、".join(f"{y} {_p(v, 0)}" for y, v in (f.get("yearly") or {}).items())
    hold = "當天" if sp["kind"] in ("daytrade", "futures") and not t.get("holdAvg") else (
        f"平均 {t['holdAvg']:.1f}、中位 {t['holdMed']:.0f}、最長 {t['holdMax']} 個交易日" if t.get("holdAvg") is not None else "不知道")
    L += ["## 2. 關鍵數值（strat_metrics 同一套口徑）", "", "| 項目 | 數值 |", "|---|---|",
          f"| 夏普（年化 √245） | {_p(f.get('sharpe'), 2, '', False)} |",
          f"| 平均損益率（每筆，扣成本）／勝率 | {_p(t.get('avg'), 2)}（中位 {_p(t.get('med'), 2)}）／{_p(t.get('win'), 0, '%', False)} |",
          f"| 最大回撤／最長回撤 | {_p(f.get('mdd'))}（{f.get('mddAt', '不知道')}）／{f.get('mddDays', '不知道')} 個交易日 |",
          f"| 預計使用資金 | {sp['capital_note'] or '不知道'}" + (f"；平均資金使用率 {f['expo']:.0f}%" if f.get("expo") is not None else "") + " |",
          f"| 預計持倉天數 | {hold} |",
          f"| 停損機制 | {sp['stop']} |",
          f"| 年化報酬 | {_p(annual(f))} |",
          f"| 每年筆數 | {_p(f.get('perYear'), 0, '', False)}（共 {t.get('n', '不知道')} 筆） |",
          f"| 逐年報酬 | {yr or '不知道'} |", ""]
    yrs = f.get("years")
    if yrs is None and f.get("from") and f.get("to"):
        yrs = (date.fromisoformat(f["to"]) - date.fromisoformat(f["from"])).days / 365.25
    L += ["## 3. 交易想法與經濟意涵", "",
          f"- **交易想法**：{sp.get('idea') or '不知道（沒寫）'}",
          f"- **經濟意涵**：{sp.get('economics') or '不知道（沒寫）'}",
          f"- **一句話假設**：{sp['hypothesis']}", ""]
    L += ["## 4. 交易策略框架、資料時長與資料檢核", "",
          f"- 資料時長：{f.get('from', sp['start'])}～{f.get('to', '不知道')}" + (f"（約 {yrs:.1f} 年）" if yrs else ""),
          f"- 標的：{sp['universe']}",
          f"- 進場：{sp['entry']}；出場：{sp['exit']}；部位：{sp['sizing']}",
          f"- 期間：{f.get('from', sp['start'])}～{f.get('to', '不知道')}；樣本內 ≤ {sp['is_end']}、之後樣本外"
          + ("（事前定好）" if sp.get("oos_clean", True) else "（⚠ 規則是看過全期才定的，樣本外不乾淨；以實盤試行紀錄為準）"),
          f"- 成本：{describe(sp['cost']) if sp['cost'] else '不知道'}；成交：{sp['execution']}",
          f"- 資料：{'；'.join(sp['data'])}",
          f"- 資料檢核：{data_check or '未做'}",
          f"- 偏差：{survivorship or '不知道'}",
          f"- 實盤／重播比對：{live_check or '沒有'}",
          f"- 參數：{json.dumps(sp['params'], ensure_ascii=False)}", ""]
    L += ["## 5. 驗證結果", "", "| 區段 | 年化 | 夏普 | 最大回撤 | 筆數 | 每筆平均 |", "|---|---|---|---|---|---|",
          _row(f"樣本內（≤ {sp['is_end']}）", S["is"]), _row("樣本外", S["oos"])]
    for k, v in (S.get("parts") or {}).items():
        L.append(_row(f"子期間 {k}", v))
    L.append(_row("成本加倍", S.get("cost2")))
    rnd = [r for r in S.get("random") or [] if r]
    if rnd:
        L.append(f"| 隨機對照（{len(rnd)} 次） | {'、'.join(_p(r['ann'], 0) for r in rnd)} | | | | |")
    if S.get("walk"):
        L.append(_row("滾動前進（樣本外拼接）", S["walk"]["oos"]))
    L.append("")
    for k, rows in (S.get("grid") or {}).items():
        L.append(f"- 參數 `{k}`：" + "、".join(f"{'**' if r['chosen'] else ''}{r['value']}→年化 {_p(r.get('ann'), 1)}／夏普 {_p(r.get('sharpe'), 2, '')}{'**' if r['chosen'] else ''}" for r in rows))
    if S.get("walk"):
        L.append("- 滾動前進每年選到的參數：" + "；".join(f"{y} {json.dumps(p, ensure_ascii=False)}" for y, p in S["walk"]["picks"]))
    L += ["", "**上線門檻**（bt/validate.py GATE）：", "", "| 檢查 | 結果 | 說明 |", "|---|---|---|"]
    for c in g["checks"]:
        L.append(f"| {c['name']} | {'✅' if c['ok'] else '❌' if c['ok'] is False else '未測'} | {c['detail']} |")
    for k, why in (out.get("untested") or {}).items():
        L.append(f"| {k} | 未測 | {why} |")
    L += ["", "## 6. 優化點（至少 10 個；沒測的標「未測」）", ""]
    opts = list(optimizations)
    while len(opts) < 10:
        opts.append(("（待補）", "未測"))
    L += [f"{i}. {a}：{b}" for i, (a, b) in enumerate(opts, 1)]
    L += ["", "## 7. 怎麼應用、歷史案例", "", application, ""]
    L += [f"- {c}" for c in (cases or ["不知道（沒有整理）"])]
    L += ["", f"上線狀態：{sp['live'] or '未上線'}", ""]
    return "\n".join(L)


def save(out: dict, md: str) -> Path:
    sp = out["spec"]
    DOCS.mkdir(parents=True, exist_ok=True)
    p = DOCS / f"{sp['id']}.md"
    p.write_text(md, encoding="utf-8")
    rd = DATA / "research" / "reports"
    rd.mkdir(parents=True, exist_ok=True)
    slim = {**out, "steps": {k: v for k, v in out["steps"].items() if k != "base_extra"}}
    full = slim["steps"].get("full") or {}
    (rd / f"{sp['id']}.json").write_text(json.dumps(slim, ensure_ascii=False, default=float, separators=(",", ":")), encoding="utf-8")
    reg_p = DATA / "research" / "registry.json"
    try:
        reg = json.loads(reg_p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        reg = {"items": {}}
    t = full.get("trades") or {}
    keep = {k: v for k, v in (reg["items"].get(sp["id"]) or {}).items() if k == "alert"}  # 使用者決定的狀態註記（例：偏離中、部位減半），重跑不洗掉
    reg["items"][sp["id"]] = {**keep, "name": sp["name"], "kind": sp["kind"], "verdict": out["gate"]["verdict"], "date": date.today().isoformat(),
                              "sharpe": full.get("sharpe"), "ann": annual(full), "mdd": full.get("mdd"), "n": t.get("n"),
                              "oosSharpe": (out["steps"].get("oos") or {}).get("sharpe"), "script": sp["script"], "doc": f"docs/research/{sp['id']}.md",
                              "live": sp["live"] or "未上線", "gate": GATE}
    reg_p.write_text(json.dumps(reg, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    return p
