#!/usr/bin/env python3
"""建置網站前產生前端用的靜態 JSON（public/data/），只用標準函式庫。"""
import json
import os
import re
import shutil
import sys
from pathlib import Path
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_etf_views  # noqa: E402
import build_market  # noqa: E402
import build_fund  # noqa: E402
import build_chips  # noqa: E402
import build_signals  # noqa: E402
import build_intel  # noqa: E402
import build_brief  # noqa: E402
import build_fund_radar  # noqa: E402
import build_weekly_review  # noqa: E402
import build_strategy  # noqa: E402
import build_turnover  # noqa: E402
import build_risk  # noqa: E402
import build_exdiv  # noqa: E402
import build_85g  # noqa: E402
import build_group_weak  # noqa: E402
import build_exhaust  # noqa: E402
import build_us_heat  # noqa: E402
import build_theme_ignite  # noqa: E402
import build_tx_daytrade  # noqa: E402
import build_margin  # noqa: E402
import build_margin_flow  # noqa: E402
import build_active_dd  # noqa: E402
import build_settlement  # noqa: E402
import build_us_events  # noqa: E402
import build_bottom  # noqa: E402
import build_dual_momentum  # noqa: E402
import build_daytrade_review  # noqa: E402
import build_dt_extra  # noqa: E402
import build_ohlc  # noqa: E402
import build_broker_hist  # noqa: E402
import build_scorecard  # noqa: E402
import build_expo  # noqa: E402
import build_home  # noqa: E402


_ADD_JIAN = r"\1 檔"   # f-string 內不能有反斜線（Python 3.11），放外面

def build_ranking():
    src, out = DATA_DIR / "ranking", ROOT / "public" / "data" / "ranking"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    dates = []
    for p in sorted(src.glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        # 附上交易所公布的官方成交金額、漲跌家數（data/daily 的 off），頁面優先顯示官方數字
        try:
            off = json.loads((DATA_DIR / "daily" / p.name).read_text(encoding="utf-8")).get("off") or {}
        except (OSError, ValueError):
            off = {}
        if off.get("twse") and off.get("tpex"):
            doc["off"] = {k: {x: off[k].get(x) for x in ("value", "adv", "dec", "unch", "lu", "ld")} for k in ("twse", "tpex")}
        (out / p.name).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        dates.append(p.stem)
    (out / "index.json").write_text(json.dumps({"dates": dates}), encoding="utf-8")
    print(f"成交排行：{len(dates)} 天 → public/data/ranking")


def build_broker():
    """分點買賣超：每個分點一個檔（前端選分點才載入），index.json 列分點與日期。"""
    src, out = DATA_DIR / "broker", ROOT / "public" / "data" / "broker"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    days = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(src.glob("*.json"))]
    labels = []
    for d in days:
        for b in d["branches"]:
            if b not in labels:
                labels.append(b)
    dates = [d["date"] for d in days]
    for i, label in enumerate(labels):
        rows: dict[str, list] = {}
        names: dict[str, str] = {}
        for di, d in enumerate(days):
            for code, name, ba, sa, bs, ss in d["branches"].get(label, []):
                names[code] = name
                rows.setdefault(code, []).append([di, ba, sa, bs, ss])
        (out / f"{i}.json").write_text(json.dumps({"label": label, "dates": dates, "names": names, "rows": rows},
                                                  ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    covered = {label: [d["date"] for d in days if label in d["branches"]] for label in labels}
    (out / "index.json").write_text(json.dumps({"dates": dates, "branches": labels,
                                                "firstDate": {k: (v[0] if v else None) for k, v in covered.items()}},
                                               ensure_ascii=False), encoding="utf-8")
    print(f"分點：{len(labels)} 個分點、{len(dates)} 天 → public/data/broker")


INSIDER_CASE_MIN = 10_000_000   # 單月淨額至少 1000 萬才算進「歷史案例」
ROLE_ORDER = ["董事長", "副董事長", "總經理", "董事", "監察人", "大股東", "副總經理", "協理", "經理"]


def _nice_role(role: str) -> str:
    return "、".join(r.replace("之法人代表人", "代表人").replace("他人名義", "（他人名義）").replace("配偶", "（配偶）")
                    for r in role.split("、"))


def _role_rank(role: str) -> float:
    best = 99.0
    for r in role.split("、"):
        for i, k in enumerate(ROLE_ORDER):
            if r.startswith(k):
                best = min(best, i + (0.5 if ("配偶" in r or "他人" in r) else 0))
                break
    return best


def _who(rows: list, col: int) -> tuple[str, int]:
    """買（col=2）或賣（col=4）的人：職位最高者的職稱＋人數。"""
    ppl = [r for r in rows if r[col] > 0]
    if not ppl:
        return "", 0
    top = sorted(ppl, key=lambda r: (_role_rank(r[0]), -r[col]))[0]
    role = sorted(top[0].split("、"), key=_role_rank)[0]
    n = len({r[1] or r[0] for r in ppl})
    label = f"{role} 等 {n} 人" if n > 1 else (f"{role} {top[1]}" if top[1] and len(top[1]) <= 4 else role or top[1])
    return label, n


def _short_name(doc: dict, known: dict) -> str:
    code = doc.get("_code", "")
    if doc.get("a"):
        return doc["a"]
    if code in known:
        return known[code]
    n = doc.get("n") or code
    for suf in ("股份有限公司", "股份有限", "股份有", "股份"):
        if n.endswith(suf):
            return n[: -len(suf)]
    return n


def _dedupe_insider(rows: list) -> list:
    """同一人同時申報多個身分（例如法人董事又是大股東）會出現兩列一樣的數字，加總時只算一次。
    判斷：買賣與月底持股完全相同，且姓名一個是另一個的開頭（申報表的大股東欄位常被截斷）"""
    out = []
    for r in rows:
        nm = re.sub(r"\s+", "", str(r[1]))
        dup = next((o for o, on in out if r[2:7] == o[2:7] and (nm.startswith(on) or on.startswith(nm))), None)
        if dup is not None:
            if str(r[0]) not in str(dup[0]):
                dup[0] = f"{dup[0]}／{r[0]}"  # 合併身分，例如「董事／大股東」
            continue
        out.append((list(r), nm))
    return [r for r, _ in out]


def build_insider():
    """內部人持股異動 → public/data/insider/
    index.json：近期公告（事前申報轉讓、最新月異動）與歷史案例；<代號>.json：單一公司月別明細＋股價。
    金額 = 股數 × 當月平均收盤價（申報只有股數，沒有成交價）。"""
    src, out = DATA_DIR / "insider", ROOT / "public" / "data" / "insider"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True, exist_ok=True)
    irb_months = sorted(p.stem for p in (src / "irb").glob("*.json"))
    latest = irb_months[-1] if irb_months else None

    # 簡稱：事前申報有簡稱；ETF 持股的股票名稱也是簡稱
    known: dict[str, str] = {}
    try:
        core = json.loads((ROOT / "public" / "data" / "etf" / "core.json").read_text(encoding="utf-8"))
        known.update({k: v for k, v in (core.get("names") or {}).items() if isinstance(v, str)})
    except (OSError, ValueError):
        pass
    transfers = []
    for p in sorted((src / "transfer").glob("*.json")):
        for r in json.loads(p.read_text(encoding="utf-8")):
            known[r[0]] = r[1]
            transfers.append([p.stem] + r)

    def load_px(code):
        f = src / "px" / f"{code}.json"
        return json.loads(f.read_text(encoding="utf-8"))["d"] if f.exists() else []

    cases, recent, names, last_close = [], [], {}, {}
    for p in sorted((src / "co").glob("*.json")):
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["_code"] = code = p.stem
        name = _short_name(doc, known)
        px = load_px(code)
        by_month: dict[str, list[float]] = {}
        for d, c in px:
            by_month.setdefault(d[:7], []).append(c)
        avg = {m: round(sum(v) / len(v), 2) for m, v in by_month.items()}
        months, stats = {}, []
        for ym, rows in sorted(doc.get("m", {}).items()):
            rows = [[_nice_role(r[0])] + r[1:] for r in rows]
            a = avg.get(ym)
            uniq = _dedupe_insider(rows)  # 網頁明細也用去重後的（同一人多身分只列一次）
            months[ym] = {"avg": a, "rows": uniq}
            b, s = sum(r[2] for r in uniq), sum(r[4] for r in uniq)
            if b or s:
                stats.append((ym, b, s, a, uniq))
        if not stats:
            continue
        names[code] = name
        if px:
            last_close[code] = px[-1][1]
        (out / p.name).write_text(json.dumps({"n": name, "mk": doc.get("mk"), "px": px, "m": months},
                                             ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        # 最新月異動
        for ym, b, s, a, rows in stats:
            if ym == latest:
                side = 1 if b >= s else -1
                who, n = _who(rows, 2 if side > 0 else 4)
                recent.append([code, name, b, s, round((b - s) * a) if a else None, a, who, n])

        # 歷史案例：同方向、金額夠大的連續月份（中間最多隔一個月）併成一個案例
        def mi(ym):
            return int(ym[:4]) * 12 + int(ym[5:]) - 1
        cur = None
        for ym, b, s, a, rows in stats:
            if not a:
                continue
            net = (b - s) * a
            if abs(net) < INSIDER_CASE_MIN:
                continue
            side = 1 if net > 0 else -1
            if cur and cur["side"] == side and mi(ym) - mi(cur["end"]) <= 2:
                cur["end"] = ym
                cur["net"] += net
                cur["sh"] += b - s
                cur["rows"] += rows
            else:
                if cur:
                    cases.append(cur)
                cur = {"code": code, "name": name, "side": side, "start": ym, "end": ym, "net": net, "sh": b - s, "rows": list(rows)}
        if cur:
            cases.append(cur)

    case_rows = []
    for c in cases:
        px = load_px(c["code"])
        avg_px = c["net"] / c["sh"] if c["sh"] else None
        who, n = _who(c["rows"], 2 if c["side"] > 0 else 4)
        # 案例結束後的股價表現：結束月底 → 3 個月後、→ 最新
        end_close = next((cl for d, cl in reversed(px) if d[:7] <= c["end"]), None)
        y, m = int(c["end"][:4]), int(c["end"][5:]) + 3
        after3_key = f"{y + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}"
        after3 = next((cl for d, cl in reversed(px) if d[:7] <= after3_key), None) if px and px[-1][0][:7] > after3_key else None
        now = px[-1][1] if px else None
        pct = (lambda a, b: round((b / a - 1) * 100, 1) if a and b else None)
        case_rows.append([c["code"], c["name"], c["side"], c["start"], c["end"], round(c["net"]),
                          round(avg_px, 2) if avg_px else None, who, n, pct(end_close, after3), pct(end_close, now)])
    case_rows.sort(key=lambda r: -abs(r[5]))

    for t in transfers:
        t.append(last_close.get(t[1]) or (load_px(t[1])[-1][1] if load_px(t[1]) else None))
    transfers.sort(key=lambda t: t[0], reverse=True)

    (out / "index.json").write_text(json.dumps({
        "latest": latest, "months": irb_months, "names": names,
        "recent": sorted(recent, key=lambda r: -abs(r[4] or 0)),
        "cases": case_rows,
        # [日期, 代號, 公司, 市場, 身分, 姓名, 方式, 一般交易股數, 每日上限, 受讓人, 目前持股, 預定轉讓, 轉讓後, 有效期間, 最新收盤]
        "transfers": transfers,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"內部人持股異動：{len(names)} 家、案例 {len(case_rows)}、事前申報 {len(transfers)} 筆、最新 {latest} → public/data/insider")
    build_buyback_views(out, load_px)


BUYBACK_AFTER = (1, 5, 20, 60)   # 宣告後第 N 個交易日


def build_buyback_views(out: Path, load_px):
    """庫藏股宣告（data/fund/buyback.json，每天累積、不刪）→ insider/buyback.json＋insider/bb/<代號>.json（股價走勢）。
    宣告後漲跌：以董事會當天（沒開盤就往前找）收盤為基準，董事會多在盤後決議，所以第 1 天＝隔天的反應。"""
    rows = json.loads((DATA_DIR / "fund" / "buyback.json").read_text(encoding="utf-8")) if (DATA_DIR / "fund" / "buyback.json").exists() else []
    iso = lambda roc: (lambda m: f"{int(m[1]) + 1911}-{m[2]}-{m[3]}" if m else "")(re.match(r"(\d+)/(\d+)/(\d+)", roc or ""))  # noqa: E731
    (out / "bb").mkdir(parents=True, exist_ok=True)
    res, first = [], {}
    for r in rows:
        d = iso(r[3])
        if d:
            first[r[0]] = min(first.get(r[0], d), d)
    pxs = {c: load_px(c) for c in first}
    # Yahoo 股價每 3 天才更新：用每日行情（data/daily，q[代號][5]＝收盤）補到最新
    for f in sorted((DATA_DIR / "daily").glob("20*.json"))[-10:]:
        try:
            q = json.loads(f.read_text(encoding="utf-8")).get("q", {})
        except (OSError, ValueError):
            continue
        for c, px in pxs.items():
            v = q.get(c)
            if v and len(v) > 5 and v[5] and (not px or px[-1][0] < f.stem):
                px.append([f.stem, v[5]])
    for r in rows:
        code, d = r[0], iso(r[3])
        px = pxs.get(code) or []
        i = max((k for k, x in enumerate(px) if x[0] <= d), default=None)
        base = px[i][1] if i is not None else None
        after = [round((px[i + n][1] / base - 1) * 100, 1) if i is not None and base and i + n < len(px) else None for n in BUYBACK_AFTER]
        last = px[-1][1] if px else None
        now = round((last / base - 1) * 100, 1) if base and last else None
        res.append([code, r[1], r[2], d, r[4], r[5], r[6], r[7], iso(r[8]), iso(r[9]), r[10], r[11], r[12], r[13], base] + after + [now, last])
    for c, px in pxs.items():
        if px:
            lo = (date.fromisoformat(first[c]) - timedelta(days=90)).isoformat()
            (out / "bb" / f"{c}.json").write_text(json.dumps([x for x in px if x[0] >= lo], separators=(",", ":")), encoding="utf-8")
    res.sort(key=lambda x: x[3], reverse=True)
    (out / "buyback.json").write_text(json.dumps({
        # [代號, 名稱, 市場, 董事會日, 目的, 預定股數, 價格下限, 上限, 期間起, 迄, 完畢, 已買回股數, 平均價, 佔股本%, 宣告日收盤, 後1日%, 後5日%, 後20日%, 後60日%, 至今%, 最新收盤]
        "after": list(BUYBACK_AFTER), "rows": res,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"庫藏股宣告：{len(res)} 筆、{len(first)} 家（有股價 {sum(1 for v in pxs.values() if v)} 家） → public/data/insider/buyback.json")


def build_flow_validation():
    """即時資金流盤後驗證（scripts/validate_flow.py）→ public/data/flow-validation.json（只留最近 30 天）"""
    src = DATA_DIR / "flow" / "validation.json"
    if not src.exists():
        return
    doc = json.loads(src.read_text(encoding="utf-8"))
    doc["days"] = dict(sorted(doc.get("days", {}).items())[-30:])
    (ROOT / "public" / "data").mkdir(parents=True, exist_ok=True)
    (ROOT / "public" / "data" / "flow-validation.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def _md_table(lines, start_pred):
    """md 檔裡第一個符合 start_pred(表頭) 的表格 → (表頭, 列[])"""
    rows, head = [], None
    for ln in lines:
        if head is None:
            if ln.startswith("|") and start_pred(ln):
                head = [c.strip() for c in ln.strip().strip("|").split("|")]
            continue
        if not ln.startswith("|"):
            break
        c = [x.strip() for x in ln.strip().strip("|").split("|")]
        if set("".join(c)) <= set("-: "):
            continue
        rows.append(c)
    return head, rows


def build_research_projects():
    """專題研究（大規模發想）→ public/data/research_projects.json，給「每日研究」頁用和每日研究同一種表格顯示。
    數字、判定照抄研究報告（docs/research/dt50.md、swing50.md、sw_ovndip.md），不重算；2026-12-25 使用者要求「把發想的策略都按照每日研究的格式放上去」"""
    import re as _re
    rd = ROOT / "docs" / "research"
    link = _re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
    plain = lambda t: _re.sub(r"\*\*|`", "", link.sub(lambda m: m.group(1), t)).strip()  # noqa: E731
    def concl(lines):
        for ln in lines:
            if ln.startswith("**") and len(ln) > 20:
                return plain(ln)
        return ""
    out = []
    f = rd / "dt50.md"
    if f.exists():
        L = f.read_text(encoding="utf-8").splitlines()
        _, rows = _md_table(L, lambda h: "策略" in h and "建議" in h)
        items = []
        for c in rows:
            if len(c) < 7:
                continue
            m = link.search(c[0])
            sh = _re.sub(r"（([^／]+)／([^）]+)）", r"（2023 前 \1／2024 起 \2）", c[2])
            items.append({"kind": "當沖（放空）", "idea": plain(c[0]), "verdict": plain(c[1]),
                          "summary": f"09:05 放空、收盤回補（2020-06 起）：夏普 {sh}・每筆／勝率 {c[3]}・回撤 {c[4]}・每年 {c[5]}・平均每天 {c[6]}",
                          "doc": f"docs/research/{m.group(2)}" if m else "docs/research/dt50.md"})
            # 「當沖比突然暴增」的改良版（等力竭再空），使用者 2026-12-25 選紙上追蹤（PR 660）；數字照抄 dt50_live.md，原版維持不建議
            fl = rd / "dt50_live.md"
            if plain(c[0]).startswith("當沖比突然暴增") and fl.exists():
                _, lr = _md_table(fl.read_text(encoding="utf-8").splitlines(), lambda h: h.startswith("| 回測"))
                v = next((r for r in lr if r[0].startswith("V1X")), None)
                if v and len(v) >= 5:
                    items[-1]["verdict"] += "（09:05 直接空的原版，不追蹤）"
                    items.append({"kind": "當沖（放空）", "idea": "當沖比暴增＋等力竭再空（上一列的改良版）", "verdict": "改良版，要靠新資料驗證",
                                  "summary": f"同一批候選，09:45 前出現力竭（第一根 5 分 K 收盤跌破前一根最低）才空、收盤回補（2020-06 起）：夏普 {v[1].replace('（', '（2024 起 ')}・每筆／勝率 {v[2]}・回撤 {v[3]}・平均每天 {v[4]} 檔。注意：「等力竭」是看過 2020 年後資料才加的，這些數字不是樣本外證據，只有 12-28 之後的紀錄才算",
                                  "doc": "docs/research/dt50_live.md"})
        out.append({"date": "2026-12-25", "title": plain(L[0].lstrip("# ")), "doc": "docs/research/dt50.md", "concl": concl(L), "items": items})
    f = rd / "swing50.md"
    if f.exists():
        L = f.read_text(encoding="utf-8").splitlines()
        head, rows = _md_table(L, lambda h: h.startswith("| 項目"))
        R = {r[0]: r for r in rows}
        items = []
        for j, name in enumerate(head[1:] if head else [], start=1):
            g = lambda k: (R.get(k) or [""] * (j + 1))[j] if len(R.get(k) or []) > j else "—"  # noqa: E731
            m = link.search(g("完整報告（SOP、10 個以上優化點、十輪攻防、圖、明細）"))
            items.append({"kind": "波段", "idea": name, "verdict": g("判定"),
                          "summary": f"夏普 {g('夏普（全期）')}（樣本內／外 {g('夏普：樣本內／樣本外')}）・每筆 {g('平均損益率（每筆，扣成本）')}・勝率 {g('勝率')}・回撤 {g('DD（全期）')}・年化 {g('年化報酬')}・平均抱 {g('預計持倉天數（平均）')}・停損：{g('停損機制')}",
                          "doc": f"docs/research/{m.group(2)}" if m else "docs/research/swing50.md"})
            # 同一套營收選股、截止日後第 1 個交易日買（sw_month_start_early），使用者 2026-12-25 選兩種進場都紙上追蹤（PR 662）；數字照抄 swing2_live.md
            fl = rd / "swing2_live.md"
            if name.startswith("營收連三月驚喜") and fl.exists():
                bt = next((plain(x.lstrip("- ")) for x in fl.read_text(encoding="utf-8").splitlines() if x.startswith("- 回測（")), "")
                if bt:
                    items.append({"kind": "波段", "idea": "營收連三月驚喜、截止日後第 1 個交易日買（上一列的另一種進場）", "verdict": "另一種進場，要靠新資料驗證",
                                  "summary": f"{bt} 注意：2020 年後的資料已經看過，和月初版的差距還不確定（每日報酬相減 t 1.1）；名單只在每月營收截止日後第 1 個交易日出現，第一份預計 2027-01-12",
                                  "doc": "docs/research/swing2_live.md"})
        out.append({"date": "2026-12-25", "title": plain(L[0].lstrip("# ")), "doc": "docs/research/swing50.md", "concl": concl(L), "items": items})
    f = rd / "sw_ovndip.md"
    if f.exists():
        L = f.read_text(encoding="utf-8").splitlines()
        _, rows = _md_table(L, lambda h: h.startswith("| 項目"))
        R = {r[0]: r[1] for r in rows if len(r) >= 2}
        human = next((plain(x).split("：", 1)[1].split("。")[0] for x in L if x.startswith("**人工判定")), "")
        mech = next((plain(x) for x in L if x.startswith("**判定")), "")
        items = [{"kind": "隔日沖", "idea": plain(L[0].lstrip("# ")), "verdict": f"{human}（機械門檻{mech.replace('判定：', '')}）" if human else mech,
                  "summary": f"夏普 {R.get('夏普（年化 √245）', '—')}・每筆／勝率 {R.get('平均損益率（每筆，扣成本）／勝率', '—')}・回撤 {R.get('最大回撤／最長回撤', '—')}・年化 {R.get('年化報酬', '—')}・逐年 {R.get('逐年報酬', '—')}",
                  "doc": "docs/research/sw_ovndip.md"}]
        out.append({"date": "2026-12-25", "title": "隔日沖＋恐慌當沖：" + plain(L[0].lstrip("# ")), "doc": "docs/research/sw_ovndip.md",
                    "concl": "".join(plain(x.lstrip("- ")) for x in L if x.startswith("- 能賺") or x.startswith("- 當沖那一半")), "items": items})
    # 第二輪（2026-12-26 使用者「新想的當沖和波段策略也都放上每日研究」）：放在最上面，數字、判定照抄 dt50b.md、swing51.md
    second = []
    f = rd / "dt50b.md"
    if f.exists():
        L = f.read_text(encoding="utf-8").splitlines()
        _, rows = _md_table(L, lambda h: h.startswith("| 策略") and "結果" in h)
        items = []
        for c in rows:
            if len(c) < 6:
                continue
            ok = c[5].startswith(("過關", "暫定"))
            items.append({"kind": "當沖（放空）", "idea": plain(c[0]), "verdict": plain(c[5]) + ("（缺的 1 分 K 補齊後重算）" if c[5].startswith("暫定") else ""),
                          "summary": f"09:05 放空、收盤回補：樣本內每筆／夏普 {c[1]}・樣本外（開盤價）{c[2]}・樣本外超額 {c[3]}・09:05 真實價格每筆／夏普 {c[4] if c[4] not in ('—', '-') else '沒算（樣本外就沒過）'}",
                          "doc": "docs/research/dt50b_a24.md" if ok else "docs/research/dt50b.md"})
            # 人氣王＋週轉率 ≥ 10%（HOT），使用者 2026-12-26 選紙上追蹤（研究 PR 685）；數字照抄 dt50_live.md，原版不記
            fl = rd / "dt50_live.md"
            if plain(c[0]).startswith("全市場人氣王收紅") and fl.exists():
                _, lr = _md_table(fl.read_text(encoding="utf-8").splitlines(), lambda h: h.startswith("| 回測"))
                v = next((r for r in lr if r[0].startswith("HOT")), None)
                if v and len(v) >= 5:
                    items[-1]["verdict"] += "（不看週轉率的原版，不追蹤）"
                    items.append({"kind": "當沖（放空）", "idea": "全市場人氣王收紅＋週轉率 ≥ 10%（上一列加條件）", "verdict": "加條件版，要靠新資料驗證",
                                  "summary": f"同一批候選再加週轉率（成交股數 ÷ 發行股數）≥ 10%，09:05 放空、收盤回補（2020-06 起）：夏普 {v[1].replace('（', '（2024 起 ')}・每筆／勝率 {v[2]}・回撤 {v[3]}・平均每天 {_re.sub(r'^([0-9.]+)', _ADD_JIAN, v[4])}。注意：「週轉率 ≥ 10%」是看過 2020 年後資料才加的，這些數字不是樣本外證據；機會少，滿 30 筆才看成績",
                                  "doc": "docs/research/dt50_live.md"})
        if items:
            second.append({"date": "2026-12-26", "title": plain(L[0].lstrip("# ")), "doc": "docs/research/dt50b.md", "concl": concl(L), "items": items})
    f = rd / "swing51.md"
    if f.exists():
        L = f.read_text(encoding="utf-8").splitlines()
        head, rows = _md_table(L, lambda h: h.startswith("| 項目"))
        R = {r[0]: r for r in rows}
        items = []
        for j, name in enumerate(head[1:] if head else [], start=1):
            g = lambda k: R[k][j] if k in R and len(R[k]) > j else "—"  # noqa: E731
            m = link.search(g("完整報告（SOP、10 個以上優化點、十輪攻防、10 題專屬攻防、圖、明細）"))
            items.append({"kind": "波段", "idea": name, "verdict": g("判定") + ("（要買 15～20 檔，10 檔版沒贏隨機選股）" if name.startswith("低應計") else ""),
                          "summary": f"夏普 {g('夏普（全期）')}（2019 年前／2020 年起 {g('夏普：2019 年前／2020 年起')}；同訊號隨機挑中位 {g('夏普：同訊號隨機挑 20 次中位')}）・每筆 {g('平均損益率（每筆，扣成本）')}・勝率 {g('勝率')}・回撤 {g('DD（全期）')}・年化 {g('年化報酬')}・平均抱 {g('預計持倉天數（平均）')}・校正後 p {g('校正後 p 值（標準 ≤ 0.10）')}",
                          "doc": f"docs/research/{m.group(2)}" if m else "docs/research/swing51.md"})
        if items:
            second.append({"date": "2026-12-26", "title": plain(L[0].lstrip("# ")), "doc": "docs/research/swing51.md", "concl": concl(L), "items": items})
    out = second + out
    # 使用者 2026-12-25 選紙上追蹤（12-28 起只記錄，不推播、不下單；研究 PR 648、653、655、660、662、681、685），其他都沒有追蹤
    tracked = ("隔夜強、日內弱", "當沖比暴增＋等力竭", "全市場人氣王收紅＋週轉率", "剛被列注意股", "營收連三月驚喜", "慢漲＋營收好＋不貴", "鎖漲停打開低接", "公布前先漲＋好營收＋不貴", "低應計＋營收加速")
    from site_names import LIVE, RESEARCH_ALIAS   # 2026-12-27 使用者決定上線 8 個；研究頁顯示名稱和網站其他地方一致
    for p in out:
        for x in p["items"]:
            x["track"] = any(x["idea"].startswith(t) for t in tracked)
            lk = next((v for a, v in RESEARCH_ALIAS.items() if x["idea"].startswith(a)), None)
            if lk:
                x["idea"] = f"{LIVE[lk][0]}（研究原名：{x['idea']}）"
                x["live"] = LIVE[lk][1]
        k = sum(x["track"] for x in p["items"])
        p["status"] = ("紙上追蹤" if k == len(p["items"]) else f"{k} 個紙上追蹤、其他沒有追蹤") + "（2026-12-28 起只記錄，不推播、不下單）" if k else "沒有追蹤"
    (ROOT / "public" / "data" / "research_projects.json").write_text(json.dumps({"projects": out}, ensure_ascii=False), encoding="utf-8")
    print(f"專題研究：{len(out)} 份、{sum(len(x['items']) for x in out)} 個策略 → public/data/research_projects.json")


def build_ideas_index():
    """每日研究（研究每天凌晨的想法與現象掃描）：先跑研究的 research_ideas_index.py 重建 data/research/ideas/index.json，
    再原樣複製到 public/data/ideas_index.json（判定字串照研究寫的顯示，不重算；2026-12-19 使用者要求上網頁）。跑失敗就用既有的 index.json"""
    import subprocess
    try:
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "research_ideas_index.py")], capture_output=True, text=True, timeout=120)
        print((r.stdout or r.stderr).strip().splitlines()[-1] if (r.stdout or r.stderr).strip() else "每日研究索引：沒有輸出")
    except Exception as e:  # noqa: BLE001
        print(f"每日研究索引重建失敗（用既有檔）：{e}")
    src = DATA_DIR / "research" / "ideas" / "index.json"
    out = ROOT / "public" / "data" / "ideas_index.json"
    if src.exists():
        shutil.copyfile(src, out)
    else:
        out.write_text(json.dumps({"updatedAt": None, "days": [], "phenomena": []}), encoding="utf-8")
        print("每日研究索引：沒有 data/research/ideas/index.json，網頁顯示空狀態")


def build_preopen_journal():
    """恐慌開盤／連跌開低實際結果（營運寫的 data/strategy/preopen_journal.json）→ public/data/preopen_journal.json，照原樣複製；
    還沒有這個檔就寫空的，頁面顯示「還沒有資料」"""
    src = DATA_DIR / "strategy" / "preopen_journal.json"
    out = ROOT / "public" / "data"
    out.mkdir(parents=True, exist_ok=True)
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        doc = {"days": [], "missing": True}
    (out / "preopen_journal.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"開盤前實際結果：{len(doc.get('days') or [])} 天" + ("（還沒有 data/strategy/preopen_journal.json）" if doc.get("missing") else "") + " → public/data/preopen_journal.json")


if __name__ == "__main__":
    build_flow_validation()
    build_etf_views.build()
    build_ranking()
    build_broker()
    build_insider()
    build_market.build(DATA_DIR, ROOT / "public" / "data")
    build_fund.build(DATA_DIR, ROOT / "public" / "data")
    build_chips.build(DATA_DIR, ROOT / "public" / "data")
    build_intel.build(DATA_DIR, ROOT / "public" / "data")
    build_brief.build(DATA_DIR, ROOT / "public" / "data")
    build_fund_radar.build(DATA_DIR, ROOT / "public" / "data")
    build_strategy.build(DATA_DIR, ROOT / "public" / "data")
    build_turnover.build(DATA_DIR, ROOT / "public" / "data")
    build_risk.build(DATA_DIR, ROOT / "public" / "data")
    build_signals.build(ROOT / "public" / "data")
    build_exdiv.build(DATA_DIR, ROOT / "public" / "data")
    build_85g.build(DATA_DIR, ROOT / "public" / "data")
    build_group_weak.build(DATA_DIR, ROOT / "public" / "data")
    build_exhaust.build(DATA_DIR, ROOT / "public" / "data")
    build_us_heat.build(DATA_DIR, ROOT / "public" / "data")
    build_theme_ignite.build(DATA_DIR, ROOT / "public" / "data")
    build_tx_daytrade.build(DATA_DIR, ROOT / "public" / "data")
    build_margin.build(DATA_DIR, ROOT / "public" / "data")
    build_margin_flow.build(DATA_DIR, ROOT / "public" / "data")
    build_active_dd.build(DATA_DIR, ROOT / "public" / "data")
    build_settlement.build(DATA_DIR, ROOT / "public" / "data")
    build_us_events.build(DATA_DIR, ROOT / "public" / "data")
    build_daytrade_review.build(DATA_DIR, ROOT / "public" / "data")
    build_weekly_review.build(DATA_DIR, ROOT / "public" / "data")
    build_scorecard.build(DATA_DIR, ROOT / "public" / "data")
    build_bottom.build(DATA_DIR, ROOT / "public" / "data")
    build_dt_extra.build(DATA_DIR, ROOT / "public" / "data")
    build_ohlc.build(DATA_DIR, ROOT / "public" / "data")
    build_broker_hist.build(DATA_DIR, ROOT / "public" / "data")
    build_preopen_journal()
    build_ideas_index()
    build_research_projects()
    build_dual_momentum.build(DATA_DIR, ROOT / "public" / "data")
    build_expo.build(DATA_DIR, ROOT / "public" / "data")
    build_home.build(DATA_DIR, ROOT / "public" / "data")
