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


def _num(v) -> str:
    v = int(v)
    if v >= 100_000_000 and v % 10_000_000 == 0:
        return f"{v / 100_000_000:g} 億"
    if v >= 10_000 and v % 1_000 == 0:
        return f"{v / 10_000:g} 萬"
    return str(v)


def fill_params(text: str, params: dict) -> str:
    """規則文字裡的參數名換成實際數值（2026-12-27 使用者看不懂「第 off 個交易日」「最多 top 檔」）。
    只換整數參數（天數、檔數、門檻金額）的獨立 token；小數參數單位不一定（0.03 可能是 3%），不換；
    後面已經寫「＝數值」的不換。"""
    import re
    if not text or not params:
        return text
    for k, v in sorted(params.items(), key=lambda kv: -len(kv[0])):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not float(v).is_integer():
            continue
        text = re.sub(rf"（{re.escape(k)}(＝[^）]*)?）", "", text)  # 「≥ 30 分鐘（k）」這種已寫出數值的註記直接拿掉
        text = re.sub(rf"(?<![A-Za-z0-9_`.]){re.escape(k)}(?![A-Za-z0-9_`(＝=]| 比)", _num(v), text)
    return text


RULE_FIELDS = ("capital_note", "universe", "entry", "exit", "sizing", "stop", "execution")


def factor_lines(factors) -> list[str]:
    """Spec.factors → 條列（看什麼 → 為什麼看 → 實測）；沒填要在報告上看得出來"""
    if not factors:
        return ["- ⚠ 沒寫（必填，見 docs/BACKTEST_SOP.md 第 0.6 節）"]
    return [f"- **{what}** → {why}。實測：{tested or '沒拆測'}" for what, why, tested in factors]


def build(out: dict, conclusion: str, optimizations: list[tuple[str, str]], application: str,
          cases: list[str] | None = None, data_check: str = "", survivorship: str = "", live_check: str = "") -> str:
    """optimizations：[(項目, 結果或「未測」)]，不滿 10 個會補「未測」提醒；cases：歷史案例（實際日期、標的）"""
    sp, S, g = out["spec"], out["steps"], out["gate"]
    sp = {**sp, **{k: fill_params(sp[k], sp.get("params") or {}) for k in RULE_FIELDS if isinstance(sp.get(k), str)}}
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
          f"- **一句話假設**：{sp['hypothesis']}", "",
          "### 進場因子與看它的原因", "", *factor_lines(sp.get("factors")), ""]
    L += ["## 4. 交易策略框架、資料時長與資料檢核", "",
          f"- 資料時長：{f.get('from', sp['start'])}～{f.get('to', '不知道')}" + (f"（約 {yrs:.1f} 年）" if yrs else ""),
          f"- 標的：{sp['universe']}",
          f"- 進場：{sp['entry']}",
          f"- 出場：{sp['exit']}",  # 2026-12-26 使用者：出場要獨立一項，不要接在進場後面
          f"- 部位：{sp['sizing']}",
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


def _names() -> dict:
    """代號 → 名稱（最新一期月營收檔）"""
    try:
        f = sorted((DATA / "fund" / "revenue").glob("*.json"))[-1]
        return {c: v[0] for c, v in json.loads(f.read_text(encoding="utf-8")).items()}
    except (IndexError, OSError, ValueError):
        return {}


def _bench_tw() -> dict:
    try:
        return {r[0]: r[4] for r in json.loads((DATA / "research" / "yahoo" / "_TWII.json").read_text(encoding="utf-8"))["d"] if r[4]}
    except (OSError, ValueError, KeyError):
        return {}


def plt_setup():
    """matplotlib（沒有裝就回 None）＋中文字型"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib import font_manager
    except ImportError:
        return None
    have = {f.name for f in font_manager.fontManager.ttflist}
    for nm in ("Noto Sans CJK TC", "Noto Sans CJK JP", "Noto Sans CJK SC", "WenQuanYi Zen Hei", "Microsoft JhengHei", "PingFang TC"):
        if nm in have:
            plt.rcParams["font.family"] = nm
            break
    plt.rcParams["axes.unicode_minus"] = False
    return plt


def logfmt(ax):
    """對數刻度的 y 軸用「1.5 倍」這種寫法，不用 10^0"""
    from matplotlib.ticker import FuncFormatter, LogLocator
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 3.0, 5.0)))
    ax.yaxis.set_minor_formatter(FuncFormatter(lambda y, _: ""))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda y, _: f"{y:g} 倍"))


def charts(out: dict) -> tuple[str, str]:
    """權益曲線（對加權指數）＋回撤＋逐年報酬 → docs/research/img/<id>.png；逐筆持股明細 → data/research/reports/<id>_trades.csv
    回傳要插進報告的 markdown（圖、明細摘要）；畫不出來回空字串"""
    from .validate import LAST_CURVE
    sp = out["spec"]
    cv = LAST_CURVE.get(sp["id"]) or {}
    rets = cv.get("rets") or {}
    md_img, md_tr = "", ""
    trades = cv.get("trades") or []
    names = _names()
    if trades:
        import csv
        rd = DATA / "research" / "reports"
        rd.mkdir(parents=True, exist_ok=True)
        with open(rd / f"{sp['id']}_trades.csv", "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["代號", "名稱", "方向", "進場日", "出場日", "持有交易日", "報酬%（扣成本）", "出場原因"])
            for t in trades:
                c = str(t.get("code", ""))
                w.writerow([c, names.get(c, ""), t.get("side", "多"), t.get("in"), t.get("out"), t.get("hold"),
                            round(t["ret"] * 100, 2), t.get("why", "")])
        md_tr = f"- 逐筆持股明細（{len(trades)} 筆）：`data/research/reports/{sp['id']}_trades.csv`"
        op = cv.get("open") or []
        if op:
            md_tr += "\n- 目前持股：" + "、".join(f"{o['code']} {names.get(o['code'], '')}（{o['in']} 進、{o['ret'] * 100:+.1f}%）" for o in op)
    plt = plt_setup()
    if plt is None or len(rets) < 30:
        return md_img, md_tr
    ds = sorted(rets)
    eq, v = [], 1.0
    for d in ds:
        v *= 1 + rets[d]
        eq.append(v)
    peak, dd = 0.0, []
    for x in eq:
        peak = max(peak, x)
        dd.append((x / peak - 1) * 100)
    import datetime as _dt
    X = [_dt.date.fromisoformat(d) for d in ds]
    tw = _bench_tw()
    fig, ax = plt.subplots(3, 1, figsize=(10, 9), gridspec_kw={"height_ratios": [3, 1.3, 1.5]})
    ax[0].plot(X, eq, color="#1f6feb", lw=1.6, label="策略")
    twv = [tw.get(d) for d in ds]
    if twv[0] and sum(1 for x in twv if x) > len(ds) * 0.9:
        b0, last, tb = twv[0], twv[0], []
        for x in twv:
            last = x or last
            tb.append(last / b0)
        ax[0].plot(X, tb, color="#8b949e", lw=1.2, label="加權指數（不含息）")
    palette = iter(["#e36209", "#8250df", "#1a7f37", "#bf3989"])
    for x, extra in (cv.get("extra_curves") or {}).items():
        xs = sorted(d for d in extra if d >= ds[0])
        if xs:
            b0 = extra[xs[0]]
            ax[0].plot([_dt.date.fromisoformat(d) for d in xs], [extra[d] / b0 for d in xs], lw=1.2, label=x, color=next(palette, None))
    ax[0].set_yscale("log")
    logfmt(ax[0])
    short = sp["name"] if len(sp["name"]) <= 26 else sp["name"][:25] + "…"
    ax[0].set_title(f"{short}：權益曲線（起點＝1 倍，對數刻度）")
    ax[0].legend(loc="upper left", fontsize=9)
    ax[0].grid(alpha=0.3)
    is_end = _dt.date.fromisoformat(sp["is_end"])
    for a in ax[:2]:
        a.axvline(is_end, color="#d29922", ls="--", lw=1)
    ax[0].text(is_end, ax[0].get_ylim()[0], sp.get("split_label", " 樣本外 →"), color="#d29922", va="bottom", fontsize=9)
    ax[1].fill_between(X, dd, 0, color="#cf222e", alpha=0.4)
    ax[1].set_title(f"回撤（最大 {min(dd):.1f}%）")
    ax[1].set_ylabel("%")
    ax[1].grid(alpha=0.3)
    yr: dict = {}
    for d, r in zip(ds, [rets[d] for d in ds]):
        yr[d[:4]] = yr.get(d[:4], 1.0) * (1 + r)
    ys = sorted(yr)
    vals = [(yr[y] - 1) * 100 for y in ys]
    ax[2].bar(ys, vals, color=["#1a7f37" if x >= 0 else "#cf222e" for x in vals])
    for i, x in enumerate(vals):
        ax[2].text(i, x, f"{x:+.0f}%", ha="center", va="bottom" if x >= 0 else "top", fontsize=8)
    ax[2].set_title("逐年報酬")
    ax[2].axhline(0, color="#57606a", lw=0.8)
    ax[2].grid(alpha=0.3, axis="y")
    fig.tight_layout()
    img = DOCS / "img"
    img.mkdir(parents=True, exist_ok=True)
    fig.savefig(img / f"{sp['id']}.png", dpi=110)
    plt.close(fig)
    md_img = f"![權益曲線、回撤、逐年報酬](img/{sp['id']}.png)"
    return md_img, md_tr


def save(out: dict, md: str) -> Path:
    sp = out["spec"]
    DOCS.mkdir(parents=True, exist_ok=True)
    p = DOCS / f"{sp['id']}.md"
    try:
        md_img, md_tr = charts(out)
    except Exception as e:  # noqa: BLE001  圖畫不出來不影響報告
        print(f"圖表失敗：{e!r}")
        md_img, md_tr = "", ""
    add = "\n\n".join(x for x in (md_img, md_tr) if x)
    if add and "## 3. 交易想法" in md:
        md = md.replace("## 3. 交易想法", "### 視覺化與持股明細\n\n" + add + "\n\n## 3. 交易想法", 1)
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
