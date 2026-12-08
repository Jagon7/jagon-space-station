#!/usr/bin/env python3
"""
ETF 換股預估（00919、0050、0051、0056、00929、00918、00713）：用 fetch_rebalance.py 等抓的公開資料，
照原本 TEJ 試算表的算法每天重算，輸出：

  data/rebalance/pred/<ETF>.json   預估納入／剔除、權重、交易衝擊、篩選明細（網站用）
  data/rebalance/pred/<ETF>.xlsx   計算過程（母體篩選、排序、權重分配、預估影響張數），對照原試算表用
  data/rebalance/pred/index.json   各檔更新時間與摘要

參數在 config/rebalance.json（審核日期、預擬規模、人工覆寫）。
計算日規則（cycle()）：已過計算日 → 行情、成交量、當沖、ETF 持股、股利公告都只用到計算日（不再拿之後的新資料重算），
  一直到生效日後一個月；之後才用最新資料預估下一次調整。
  計算日＝規則書的「審核資料截止日」（RULES）：00919 5 月第 10 個交易日／11 月最後一個交易日；00918 6／12 月第 10 個交易日；
  00929 6／12 月第 7 個交易日；00713 5／11 月最後一個交易日；0050／0051／0056：config calc_date（生效＝次月第三個週五收盤後）。
  生效日優先用臺灣指數公司日程表（data/etf/index_schedule.json），沒有就照規則（基準日後第 6 個交易日）。
用法：python scripts/build_rebalance_pred.py [--asof YYYY-MM-DD] [00919 ftse 00929]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.rebalance import etf919, etf929, ftse  # noqa: E402
from scripts.rebalance.common import trade_impact  # noqa: E402
from scripts.rebalance.public import Public  # noqa: E402
from scripts.rebalance.report import rebal_book, weight_sheet  # noqa: E402

BOOK: dict = {}   # ETFRebal 整理表：{頁名: 參數}

DATA_DIR = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA_DIR / "rebalance" / "pred"
TPE = timezone(timedelta(hours=8))


def clean(v):
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return round(v, 10)
    if isinstance(v, dict):
        return {str(k): clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    return v


def write_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(clean(obj), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def sheet(wb, title, rows: list[dict], cols: list[tuple[str, str]]):
    ws = wb.create_sheet(title[:31])
    ws.append([h for _, h in cols])
    for r in rows:
        ws.append([clean(r.get(k)) if not isinstance(r.get(k), (dict, list)) else json.dumps(r.get(k), ensure_ascii=False)
                   for k, _ in cols])
    ws.freeze_panes = "A2"
    for i, (_, h) in enumerate(cols, 1):
        ws.column_dimensions[ws.cell(1, i).column_letter].width = max(9, min(22, len(h) * 2 + 2))
    return ws


def impact_rows(res_impact, names):
    return [{**r, "name": names.get(r["code"], "")} for r in res_impact]


IMPACT_COLS = [("code", "代號"), ("name", "名稱"), ("old", "原有權重"), ("new", "預估權重"), ("dw", "權重調整"),
               ("amount", "預估影響金額(元)"), ("price", "收盤價"), ("lots", "預估張數"), ("turnover", "換手量(張)"),
               ("multiple", "預估影響倍數")]


def trading_days_of_month(y: int, m: int) -> list[str]:
    from datetime import date as _d, timedelta as _td
    hol = set(json.loads((DATA_DIR / "calendar.json").read_text(encoding="utf-8")).get("holidays", [])) \
        if (DATA_DIR / "calendar.json").exists() else set()
    d, out = _d(y, m, 1), []
    while d.month == m:
        if d.weekday() < 5 and d.isoformat() not in hol:
            out.append(d.isoformat())
        d += _td(days=1)
    return out


def may_effective_date(y: int) -> str:
    """00919 編製規則：5 月第 17 個交易日為審核基準日，間隔 5 個交易日後生效（例：2026 → 6/3）。"""
    days = trading_days_of_month(y, 5) + trading_days_of_month(y, 6)
    return days[16 + 6]


def tdays_all(y: int) -> list[str]:
    return [d for m in range(1, 13) for d in trading_days_of_month(y, m)]


def sched_eff(etf: str, after: str) -> str | None:
    """臺灣指數公司日程表：這檔 ETF 在 after 之後的第一個生效日"""
    try:
        rows = json.loads((DATA_DIR / "etf" / "index_schedule.json").read_text(encoding="utf-8"))["rows"]
    except (OSError, ValueError, KeyError):
        return None
    effs = sorted(r["effective"] for r in rows if etf in (r.get("etfs") or []) and r.get("effective", "") > after)
    return effs[0] if effs else None


def third_friday(y: int, m: int) -> str:
    from datetime import date as _d
    d = _d(y, m, 15)
    while d.weekday() != 4:
        d += timedelta(days=1)
    return d.isoformat()


def nth_tday(y: int, m: int, n: int) -> str:
    """y 年 m 月第 n 個交易日；n=-1＝最後一個"""
    ds = trading_days_of_month(y, m)
    return ds[n - 1] if n > 0 else ds[n]


def after_tdays(d: str, n: int) -> str:
    """d 之後第 n 個交易日"""
    y = int(d[:4])
    return [x for x in tdays_all(y) + tdays_all(y + 1) if x > d][n - 1]


# 審核資料截止日／審核基準日（臺灣指數公司編製規則書，伍、一）；生效＝基準日後間隔 5 個交易日（第 6 個交易日）
#   00919 V1.2.0：5 月第 17、12 月第 7 個交易日為基準日；資料截至 5 月第 10 個交易日、11 月最後一個交易日
#   00918 V1.0.0：6、12 月第 17 個交易日為基準日；資料截至 6、12 月第 10 個交易日
#   00929 V2.2.1：6、12 月第 7 個交易日為資料截止日，其後第 7 個交易日為基準日
#   00713 V2.5.2：6、12 月第 7 個交易日為基準日；資料截至前一個月最後 1 個交易日
RULES = {
    "00919": lambda y: [(nth_tday(y, 5, 10), nth_tday(y, 5, 17)), (nth_tday(y, 11, -1), nth_tday(y, 12, 7))],
    "00918": lambda y: [(nth_tday(y, m, 10), nth_tday(y, m, 17)) for m in (6, 12)],
    "00929": lambda y: [(nth_tday(y, m, 7), after_tdays(nth_tday(y, m, 7), 7)) for m in (6, 12)],
    "00713": lambda y: [(nth_tday(y, m - 1, -1), nth_tday(y, m, 7)) for m in (6, 12)],
}


def cycles(job: str, cfg: dict, today: str) -> list[tuple[str, str]]:
    """這檔可能的 (審核資料截止日, 生效日)，由舊到新；生效日優先用臺灣指數公司日程表，沒有就照規則推"""
    Y = int(today[:4])
    out = []
    if job in RULES:
        for y in (Y - 1, Y, Y + 1):
            try:
                for calc, base in RULES[job](y):
                    out.append((calc, sched_eff(job, calc) or after_tdays(base, 6)))
            except IndexError:   # 行事曆還沒有那年的資料
                continue
    elif job == "ftse" and cfg.get("calc_date"):
        c = cfg["calc_date"]
        y, m = int(c[:4]), int(c[5:7]) + 1
        if m > 12:
            y, m = y + 1, 1
        out.append((c, third_friday(y, m)))
    return sorted(out)


def cycle(job: str, cfg: dict, today: str) -> dict:
    """mode：frozen＝已過計算日、資料固定到計算日；live＝用最新資料預估下一次；unknown＝計算日不知道"""
    from scripts.rebalance.common import add_months
    from datetime import date as _d
    cs = cycles(job, cfg, today)
    if not cs:
        return {"mode": "unknown", "note": "計算日不知道（沒有公開規則可依），每天用最新資料預估"}
    for i, (calc, eff) in enumerate(cs):
        if eff is None:   # 生效日還沒公布：過了計算日就固定，到下一個計算日前都不動
            if calc <= today and (i + 1 == len(cs) or today < cs[i + 1][0]):
                return {"mode": "frozen", "calc": calc, "eff": None, "until": None,
                        "note": f"已過計算日 {calc}：資料只用到 {calc}（之後的行情不再重算）；生效日還沒公布，生效後一個月改用最新資料預估下一次"}
            continue
        until = add_months(_d.fromisoformat(eff), 1).isoformat()
        if calc <= today <= until:
            return {"mode": "frozen", "calc": calc, "eff": eff, "until": until,
                    "note": f"已過計算日 {calc}：資料只用到 {calc}（之後的行情不再重算），生效日 {eff}；{until} 後改用最新資料預估下一次"}
    nxt = [c for c in cs if c[0] > today]
    if nxt:
        return {"mode": "live", "calc": nxt[0][0], "eff": nxt[0][1],  # eff 可能是 None（日程還沒公布）
                "note": f"用最新資料預估，計算日 {nxt[0][0]}（到了之後資料就固定到那天）"}
    return {"mode": "live", "note": "上次調整已結束一個月，用最新資料預估下一次（下次計算日還沒設定，請更新 config/rebalance.json）"}


def readiness(pub: Public, need: dict) -> list[str]:
    """回傳缺少的資料（空 list ＝ 資料齊全）。need: px_from（行情要從哪天起）、div_years、fin_quarters、pe_days、foreign。"""
    miss = []
    own = sorted(p.stem for p in (pub.raw / "px").glob("20*.json"))
    if need.get("px_from") and (not own or own[0] > need["px_from"]):
        miss.append(f"每日行情（需要 {need['px_from']} 起，目前 {own[0] if own else '無'} 起）")
    for y in need.get("div_years", []):
        if not (pub.raw / "div" / f"{y}.json").exists():
            miss.append(f"{y} 年除權息公告")
    for q in need.get("fin_quarters", []):
        doc = pub.raw / "fin" / f"{q}.json"
        n = len(json.loads(doc.read_text(encoding="utf-8"))) if doc.exists() else 0
        if n < 1500 and not (pub.d / "fund" / "income" / f"{q}.json").exists():
            miss.append(f"{q} 財報")
    if need.get("pe_days"):
        n = len(list((pub.raw / "pe").glob("20*.json")))
        if n < need["pe_days"]:
            miss.append(f"歷史本益比（{n}/{need['pe_days']} 天）")
    if need.get("foreign") and not list((pub.raw / "foreign").glob("20*.json")):
        miss.append("外資持股")
    ins = sorted((pub.raw / "insider").glob("20*.json"))
    n_ins = len(json.loads(ins[-1].read_text(encoding="utf-8"))) if ins else 0
    if n_ins < 1500:   # 上市＋上櫃約 1,950 家；只剩一個市場時不給預估
        miss.append(f"董監持股（只有 {n_ins} 檔）")
    return miss


def summary(code, adds, dels, names, weights, impact, notes=(), extra=None):
    """資料還沒補齊時（extra["missing"] 有東西）不公布納入／剔除，避免誤導。"""
    if (extra or {}).get("missing"):
        return {"etf": code, "add": [], "del": [], "ready": False, "notes": ["資料補齊中，暫不預估"] + list(notes),
                **(extra or {})}
    imp = {r["code"]: r for r in impact}
    row = lambda k: {"code": k, "name": names.get(k, ""), "w": weights.get(k), "lots": imp.get(k, {}).get("lots"),  # noqa: E731
                     "mult": imp.get(k, {}).get("multiple")}
    return {"etf": code, "add": [row(k) for k in adds], "del": [{**row(k), "w": 0} for k in dels], "ready": True,
            "notes": list(notes), **(extra or {})}


def run_919(pub: Public, cfg: dict, asof: str | None):
    import openpyxl
    b = pub.bundle(asof, etfs=("00919",))
    Y = cfg["year"] if isinstance(cfg.get("year"), int) else int(b["asof"][:4])
    cfg = {**cfg, "year": Y}
    # 1~6 月預估 5 月定審（股利率、除息排除），7~12 月預估 12 月定審（預估股利率、至多換 8 檔）
    review = cfg.get("review")
    if review in (None, "auto"):
        review = "5月" if int(b["asof"][5:7]) <= 6 else "12月"
    miss = readiness(pub, {"px_from": b["windows"]["6m"][0], "div_years": [Y - 1, Y],
                           "fin_quarters": [f"{Y}Q2", f"{Y}Q1", f"{Y - 1}Q4"]})
    if review == "5月":
        from scripts.rebalance.public import may_extras
        b = may_extras(pub, b, Y)
        may = {k: v for k, v in (cfg.get("may") or {}).items() if v not in (None, "auto")}
        if "eff_date" not in may:
            may["eff_date"] = may_effective_date(Y)
        res = etf919.compute_may(b, {**cfg, **may})
        miss += [m for m in readiness(pub, {"fin_quarters": [f"{Y - 1}Q4", f"{Y - 1}Q3"],
                                             "div_years": [Y - 3, Y - 2]}) if m not in miss]
    else:
        tpl_p = ROOT / "config" / "rebalance" / "919_template.json"
        tpl = json.loads(tpl_p.read_text(encoding="utf-8")) if tpl_p.exists() else {}
        res = etf919.compute(b, {**cfg, "template": tpl})
        if tpl.get("asof") == b["asof"]:
            res["notes"].insert(0, f"近四季現金股利、EPS 成長率、ROE、自由流通量用使用者範本（{tpl.get('source')}，資料日 {tpl['asof']}）")
    names = b["names"]
    uni = list(res["universe"].values())
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    sheet(wb, "919條件篩選(全版)", sorted(uni, key=lambda r: r["code"]), [
        ("code", "代號"), ("name", "名稱"), ("ff_ok", "自由流通係數條件"), ("price", "股價"), ("mcap", "市值(百萬)"),
        ("mcap_rank", "市值排名(自由流通過關者)"), ("top300", "市值前300大"), ("exist", "既有成分股"),
        ("tv6m", "近6月日均成交(千)"), ("tv1m", "近1月日均成交(千)"), ("tv_min", "min"), ("liq_ok", "成交金額過關"),
        ("roe", "近四季ROE"), ("roe_ok", "ROE>0"), ("ff", "自由流通量"), ("ff10", "自由流通≥10%"), ("pass", "篩選通過"),
        ("q3_open", "Q3股利開了沒"), ("div4q", "近四季現金股利"), ("yield", "股利率"), ("eps_q3", "Q3 EPS"),
        ("eps_g", "累積前三季EPS成長率"), ("est_yield", "預估股利率")])
    sheet(wb, "預估股利率排序", res["ranked"], [("rank", "排名"), ("code", "代號"), ("name", "名稱"),
                                          ("est_yield", "預估股利率"), ("exist", "既有成分股"), ("mcap_rank", "市值排名"),
                                          ("q3_open", "Q3開了沒")])
    sheet(wb, "權重", res["weights"]["rows"], [("code", "代號"), ("name", "名稱"), ("yield", "股利率"),
                                             ("yield_share", "股利率比重"), ("tv_median", "近6月日成交中位數"),
                                             ("band", "股利率區間"), ("raw", "流動量調整權重"), ("issue_mcap", "發行市值(千)"),
                                             ("ff_mcap", "自由流通市值(千)"), ("cap", "投資上限"), ("capped", "重分配後"),
                                             ("final", "預估權重")])
    sheet(wb, "預估影響", impact_rows(res["impact"], names), IMPACT_COLS)
    e = b["etf"]["00919"]
    weight_sheet(wb, "919", b["asof"], res["weights"]["final"], {k: v / 100 for k, v in e["weights"].items()}, names,
                 {k: v["price"] for k, v in res["universe"].items()}, b["turnover1"], (e["aum"] or 0) * 1000,
                 res["add"], res["del"])
    BOOK["919"] = {"sheet": "919", "label": "919", "layout": "blocks", "asof": b["asof"], "missing": miss,
                   "final_w": res["weights"]["final"], "old_w": {k: v / 100 for k, v in e["weights"].items()},
                   "names": names, "price": {k: v["price"] for k, v in res["universe"].items()},
                   "turnover": b["turnover1"], "aum_yuan": (e["aum"] or 0) * 1000, "adds": res["add"],
                   "dels": res["del"], "confidence": (cfg.get("confidence") or {})}
    OUT.mkdir(parents=True, exist_ok=True)
    wb.save(OUT / "00919.xlsx")
    s = summary("00919", res["add"], res["del"], names, res["weights"]["final"], res["impact"], res["notes"],
                {"mcap_threshold": res["mcap_threshold"], "windows": b["windows"], "missing": miss,
                 "review": review})
    write_json(OUT / "00919.json", {**s, "asof": b["asof"], "ranked": res["ranked"][:80],
                                    "weights": res["weights"]["rows"], "impact": impact_rows(res["impact"], names),
                                    "config": res["config"]})
    return s


def run_918(pub: Public, cfg: dict, asof: str | None):
    import openpyxl
    from scripts.rebalance import etf918
    from scripts.rebalance.public import may_extras
    b = pub.bundle(asof, etfs=("00918",))
    Y = int(b["asof"][:4])
    b = may_extras(pub, b, Y)
    b = etf918.extras(pub, b, cfg)
    e = b["etf"]["00918"]
    if not e.get("aum"):   # 持股檔沒有規模時，用受益權單位數 × 淨值（data/etf/aum.json）
        try:
            days = json.loads((DATA_DIR / "etf" / "aum.json").read_text(encoding="utf-8"))["days"]
            v = days[max(days)].get("00918")
            e["aum"] = v[1] * v[3] / 1000 if v else None
        except (OSError, ValueError, KeyError):
            pass
    miss = readiness(pub, {"px_from": b["windows"]["6m"][0], "div_years": [Y - 3, Y - 2, Y - 1],
                           "fin_quarters": [f"{Y}Q2", f"{Y}Q1", f"{Y - 1}Q4"]})
    if not b.get("fill"):
        miss.append("填息紀錄（scripts/fetch_fill.py）")
    res = etf918.compute(b, cfg)
    names = b["names"]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    sheet(wb, "918條件篩選", sorted(res["universe"].values(), key=lambda r: r["mcap_rank"]), [
        ("code", "代號"), ("name", "名稱"), ("price", "股價"), ("mcap", "市值(百萬)"), ("mcap_rank", "市值排名"),
        ("ff", "自由流通量"), ("tv12", "近12月成交金額(千)"), ("tv12_rank", "成交金額排名"), ("ffturn_n", "自由流通週轉≥3%月數"),
        ("liq_ok", "流動性過關"), ("oi4", "近四季營業利益(千)"), ("fin_q", "最新財報季"), ("eps4", "近四季EPS"),
        ("payout3", "近3年平均發放率"), ("yield", "股利率"), ("yield_rank", "股利率排名"), ("fill", "填息比例"),
        ("fill_n", "除息次數"), ("exist", "既有成分股"), ("pass", "篩選通過"), ("sel_rank", "入選順位")])
    sheet(wb, "權重", res["weights"]["rows"], [("code", "代號"), ("name", "名稱"), ("yield", "股利率"), ("yield_w", "股利率權重"),
                                             ("ff_w", "自由流通市值占比"), ("base", "基準權重"), ("cap", "上限"), ("final", "預估權重")])
    impact = trade_impact(res["weights"]["final"], {k: v / 100 for k, v in e["weights"].items()}, (e["aum"] or 0) * 1000,
                          {k: v["price"] for k, v in res["universe"].items()} | b["close"], b["turnover1"])
    sheet(wb, "預估影響", impact_rows(impact, names), IMPACT_COLS)
    BOOK["918"] = {"sheet": "918", "label": "918", "layout": "blocks", "asof": b["asof"], "missing": miss,
                   "final_w": res["weights"]["final"], "old_w": {k: v / 100 for k, v in e["weights"].items()},
                   "names": names, "price": b["close"], "turnover": b["turnover1"], "aum_yuan": (e["aum"] or 0) * 1000,
                   "adds": res["add"], "dels": res["del"], "confidence": (cfg.get("confidence") or {})}
    OUT.mkdir(parents=True, exist_ok=True)
    wb.save(OUT / "00918.xlsx")
    notes = res["notes"] + ["股利率口徑還在跟原試算表對帳（市值、成交金額門檻與填息比例已對齊）",
                            "權重的「自由流通市值調整比例」規則沒寫明，暫用「占比 − 1/N」"]
    s = summary("00918", res["add"], res["del"], names, res["weights"]["final"], impact, notes,
                {"thresholds": res["thresholds"], "missing": miss})
    ranked = sorted((r for r in res["universe"].values() if r.get("sel_rank")), key=lambda r: r["sel_rank"])
    write_json(OUT / "00918.json", {**s, "asof": b["asof"],
                                    "ranked": [{k: r.get(k) for k in ("sel_rank", "code", "name", "fill", "yield", "yield_rank", "exist")}
                                               for r in ranked],
                                    "weights": res["weights"]["rows"], "impact": impact_rows(impact, names),
                                    "config": res["config"]})
    return s


def run_713(pub: Public, cfg: dict, asof: str | None):
    import openpyxl
    from scripts.rebalance import etf713
    from scripts.rebalance.public import may_extras
    b = pub.bundle(asof, etfs=("00713",))
    Y = int(b["asof"][:4])
    b = may_extras(pub, b, Y)
    b = etf713.extras(pub, b, cfg)
    e = b["etf"]["00713"]
    miss = readiness(pub, {"px_from": b["windows"]["6m"][0], "div_years": [Y - 3, Y - 2, Y - 1],
                           "fin_quarters": [f"{Y}Q2", f"{Y}Q1", f"{Y - 1}Q4"]})
    res = etf713.compute(b, cfg)
    names = b["names"]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    sheet(wb, "713條件篩選", sorted(res["universe"].values(), key=lambda r: r["mcap_rank"]), [
        ("code", "代號"), ("name", "名稱"), ("price", "股價"), ("mcap", "市值(百萬)"), ("mcap_rank", "市值排名"),
        ("exist", "既有成分股"), ("tv6_med", "近6月成交中位數(千)"), ("liq_ok", "流動性過關"), ("yield", "股利率"), ("y_ok", "股利率過關"),
        ("stab", "營運穩定度"), ("stab_ok", "穩定度過關"), ("roe", "ROE"), ("roe_ok", "ROE過關"), ("mom", "價格動能"), ("mom_ok", "動能過關"),
        ("payout3", "近3年發放率"), ("pay_ok", "發放品質過關"), ("ep", "益本比"), ("ocf_mcap", "營運現金流/市值"), ("vol", "波動度"),
        ("pass", "五項通過"), ("score", "綜合分數"), ("rank", "排名")])
    sheet(wb, "權重", res["weights"]["rows"], [("code", "代號"), ("name", "名稱"), ("old", "原權重"), ("liq", "長短期成交值(千)"),
                                             ("liq_share", "占比"), ("lb", "下限"), ("ub", "上限"), ("mv", "最小變異數權重"),
                                             ("cap", "規模上限"), ("final", "預估權重")])
    old_w = {k: v / 100 for k, v in e["weights"].items()}
    impact = trade_impact(res["weights"]["final"], old_w, (e["aum"] or 0) * 1000, b["close"], b["turnover1"])
    sheet(wb, "預估影響", impact_rows(impact, names), IMPACT_COLS)
    BOOK["713"] = {"sheet": "713", "label": "713", "layout": "blocks", "asof": b["asof"], "missing": miss,
                   "final_w": res["weights"]["final"], "old_w": old_w, "names": names, "price": b["close"],
                   "turnover": b["turnover1"], "aum_yuan": (e["aum"] or 0) * 1000, "adds": res["add"], "dels": res["del"],
                   "confidence": (cfg.get("confidence") or {})}
    OUT.mkdir(parents=True, exist_ok=True)
    wb.save(OUT / "00713.xlsx")
    s = summary("00713", res["add"], res["del"], names, res["weights"]["final"], impact, res["notes"], {"missing": miss})
    write_json(OUT / "00713.json", {**s, "asof": b["asof"],
                                    "ranked": [{k: r.get(k) for k in ("rank", "code", "name", "score", "yield", "roe", "ep", "ocf_mcap", "vol", "exist")}
                                               for r in res["ranked"][:100]],
                                    "weights": res["weights"]["rows"], "impact": impact_rows(impact, names), "config": res["config"]})
    return s


def run_ftse(pub: Public, cfg: dict, asof: str | None):
    import openpyxl
    cfg = {**cfg, "ibes_csv": str(ROOT / cfg["ibes_csv"]) if cfg.get("ibes_csv") else None,
           "iw_csv": str(ROOT / cfg["iw_csv"]) if cfg.get("iw_csv") else None}
    b = pub.bundle(asof, etfs=("0050", "0051", "0056"))
    b = pub.ftse_extras(b, cfg)
    cfg = {**cfg, "official": cfg.get("official", True)}
    Y = int(b["asof"][:4])
    ly, lm = int(cfg["liq_end"][:4]), int(cfg["liq_end"][5:7])
    start = f"{ly - 1 if lm < 12 else ly}-{(lm % 12) + 1:02d}-01"
    miss = readiness(pub, {"px_from": min(start, b["windows"]["6m"][0]), "div_years": [Y - 1, Y],
                           "fin_quarters": [f"{Y}Q2"], "foreign": True})
    res = ftse.compute(b, cfg)
    names = b["names"]
    out = []
    for code in ("0050", "0051", "0056"):
        r = res[code]
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        sheet(wb, "母體(data)", sorted(res["universe"].values(), key=lambda x: x["code"]), [
            ("code", "代號"), ("name", "名稱"), ("class", "分類(1=50,2=51)"), ("mcap", "市值(百萬)"), ("ff", "公眾流通量"),
            ("fol", "外資上限"), ("headroom", "外資尚可投資比"), ("iw", "IW"), ("ff_ok", "公眾流通量審核"),
            ("fol_ok", "外資持股上限審核"), ("annual_liq", "年度流動性"), ("new_liq", "新資格"), ("listed", "上市日"),
            ("list_ok", "新上市審核"), ("alt", "變更交易"), ("eligible", "母體")])
        sheet(wb, "市值排名", res["ranked"], [("rank", "排名"), ("code", "代號"), ("name", "名稱"), ("mcap", "市值(百萬)"),
                                          ("in50", "0050既有"), ("in51", "0051既有")])
        if code == "0056":
            sheet(wb, "0056_6月", sorted(r["rows"].values(), key=lambda x: x["code"]), [
                ("code", "代號"), ("name", "名稱"), ("exist", "既有成分股"), ("nonky", "非KY"), ("yield", "預估股利率"),
                ("yield_src", "預估股利來源"), ("brokers", "分析師家數"), ("tv6m", "近6月日均成交(千)"),
                ("liq_ok", "流動性審核"), ("mkt6m", "六個月前市場別"), ("ltr", "六個月總報酬"), ("ltr_ok", "LTR審核"),
                ("eta", "權益/資產"), ("cseta", "普通股本/資產"), ("asset_ok", "資產審核"), ("fy_div", "上一會計年度股利"),
                ("div_ok", "股利資格"), ("broker_ok", "分析師門檻"), ("pass", "通過")])
            sheet(wb, "股利率排序", r["ranked"], [("rank", "排名"), ("code", "代號"), ("name", "名稱"), ("yield", "股利率"),
                                             ("yield_src", "來源"), ("exist", "既有成分股")])
            sheet(wb, "權重", r["weight_rows"], [("code", "代號"), ("yield", "股利率"), ("raw", "股利率比重"),
                                               ("cap", "投資上限"), ("final", "預估權重")])
        else:
            sheet(wb, "權重", [{"code": k, "name": names.get(k, ""), "final": v} for k, v in r["weights"].items()],
                  [("code", "代號"), ("name", "名稱"), ("final", "預估權重")])
        sheet(wb, "預估影響", impact_rows(r["impact"], names), IMPACT_COLS)
        e = b["etf"][code]
        weight_sheet(wb, code, b["asof"], r["weights"], {k: v / 100 for k, v in e["weights"].items()}, names,
                     b["close"], b["turnover5"], (e["aum"] or 0) * 1000, r["add"], r["del"])
        short = code[2:]
        BOOK[short] = {"sheet": short, "label": short, "layout": "blocks" if code == "0056" else "table",
                       "asof": b["asof"], "missing": miss, "final_w": r["weights"],
                       "old_w": {k: v / 100 for k, v in e["weights"].items()}, "names": names, "price": b["close"],
                       "turnover": b["turnover5"], "aum_yuan": (e["aum"] or 0) * 1000, "adds": r["add"],
                       "dels": r["del"], "confidence": (cfg.get("confidence") or {}).get(code, {})}
        OUT.mkdir(parents=True, exist_ok=True)
        wb.save(OUT / f"{code}.xlsx")
        notes = []
        if code == "0056" and not b.get("ibes"):
            notes.append("沒有 IBES 授權資料：預估股利率用公開資料（近四季現金股利 × (1+累積EPS成長率)）替代")
        if not b.get("iw_override"):
            notes.append("沒有 FTSE 授權資料：現有成分股的公眾流通量用 0050／0051 實際持股反推（不含本次審核的流通量更新），"
                         "新納入的用 1 − 董監持股（公開資料）" if b.get("iw_from_etf") else "沒有 FTSE 授權資料：公眾流通量用 1 − 董監持股（公開資料）")
        notes += [f"條件剔除 {k}" for k in r.get("cond_del", [])]
        notes += [f"遞補納入 {k}" for k in r.get("fill", [])] + [f"超額剔除 {k}" for k in r.get("over", [])]
        s = summary(code, r["add"], r["del"], names, r["weights"], r["impact"], notes, {"missing": miss})
        write_json(OUT / f"{code}.json", {**s, "asof": b["asof"],
                                          "ranked": (r["ranked"] if code == "0056" else res["ranked"])[:200],
                                          "weights": [{"code": k, "name": names.get(k, ""), "w": v} for k, v in r["weights"].items()],
                                          "impact": impact_rows(r["impact"], names), "config": res["config"]})
        out.append(s)
    return out


def run_929(pub: Public, cfg: dict, asof: str | None):
    import openpyxl
    b = pub.bundle(asof, etfs=("00929",))
    b = etf929.extras(pub, b, cfg)
    Y = cfg.get("year", int(b["asof"][:4]))
    miss = readiness(pub, {"px_from": cfg.get("prev2_cutoff"), "div_years": list(range(Y - 6, Y + 1)),
                           "fin_quarters": [f"{y}Q{q}" for y in (Y, Y - 1, Y - 2) for q in (1, 2)] + [f"{Y - 1}Q3", f"{Y - 2}Q3"],
                           "pe_days": 1150})
    res = etf929.compute(b, cfg)
    names = b["names"]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    sheet(wb, "條件篩選(全版)", sorted(res["universe"].values(), key=lambda x: x["code"]), [
        ("code", "代號"), ("name", "名稱"), ("ff_ok", "自由流通係數過關"), ("price", "股價"), ("mcap", "市值(百萬)"),
        ("not_full", "非全額交割"), ("ff", "自由流通係數"), ("ff10", "≥10%"), ("tv12", "近12月成交金額(千)"),
        ("tv1", "近1月成交金額(千)"), ("top20_12m", "12月排名前20%"), ("ffturn_ok", "自由流通週轉率"), ("cond1", "條件一"),
        ("cond2", "條件二(1月前80%)"), ("top200", "市值前200"), ("liq_ok", "流動性審核"), ("vol", "波動度"),
        ("vol_ok", "波動度90%低"), ("avg_yield", "平均股息殖利率"), ("yield_ok", "殖利率90%高"), ("cv", "5年股利變異係數"),
        ("cv_ok", "變異係數90%低"), ("pe5", "5年平均本益比"), ("pe3", "近3月平均本益比"), ("pe_diff", "差額"),
        ("pe_ok", "差額90%高"), ("roe_ok", "ROE皆為正"), ("passes", "過關數"), ("yield", "股利率"), ("freq", "配息頻率")])
    sheet(wb, "股利率排序", res["ranked"], [("rank", "排名"), ("code", "代號"), ("name", "名稱"), ("yield", "股利率"),
                                       ("exist", "既有成分股"), ("freq", "配息頻率")])
    sheet(wb, "權重預估", res["weights"]["rows"], [("code", "代號"), ("name", "名稱"), ("yield", "股利率"),
                                               ("raw", "股利率比重"), ("cap", "上限"), ("final", "預估權重")])
    sheet(wb, "預估影響", impact_rows(res["impact"], names), IMPACT_COLS)
    e = b["etf"]["00929"]
    weight_sheet(wb, "929", b["asof"], res["weights"]["final"], {k: v / 100 for k, v in e["weights"].items()}, names,
                 {k: v["price"] for k, v in res["universe"].items()}, b["turnover1"], (e["aum"] or 0) * 1000,
                 res["add"], res["del"])
    BOOK["929"] = {"sheet": "929", "label": "929", "layout": "blocks", "asof": b["asof"], "missing": miss,
                   "final_w": res["weights"]["final"], "old_w": {k: v / 100 for k, v in e["weights"].items()},
                   "names": names, "price": {k: v["price"] for k, v in res["universe"].items()},
                   "turnover": b["turnover1"], "aum_yuan": (e["aum"] or 0) * 1000, "adds": res["add"],
                   "dels": res["del"], "confidence": (cfg.get("confidence") or {})}
    OUT.mkdir(parents=True, exist_ok=True)
    wb.save(OUT / "00929.xlsx")
    s = summary("00929", res["add"], res["del"], names, res["weights"]["final"], res["impact"], res["notes"],
                {"thresholds": res["thresholds"], "missing": miss})
    write_json(OUT / "00929.json", {**s, "asof": b["asof"], "ranked": res["ranked"][:100],
                                    "weights": res["weights"]["rows"], "impact": impact_rows(res["impact"], names),
                                    "config": res["config"]})
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--asof")
    ap.add_argument("jobs", nargs="*")
    a = ap.parse_args()
    cfg = json.loads((ROOT / "config" / "rebalance.json").read_text(encoding="utf-8"))
    pub = Public(DATA_DIR)
    idx = json.loads((OUT / "index.json").read_text(encoding="utf-8")) if (OUT / "index.json").exists() else {}
    jobs = {"00919": lambda d: [run_919(pub, cfg["00919"], d)], "ftse": lambda d: run_ftse(pub, cfg["ftse"], d),
            "00929": lambda d: [run_929(pub, cfg["00929"], d)], "00918": lambda d: [run_918(pub, cfg.get("00918", {}), d)],
            "00713": lambda d: [run_713(pub, cfg.get("00713", {}), d)]}
    jcfg = {"00919": cfg["00919"], "ftse": cfg["ftse"], "00929": cfg["00929"], "00918": cfg.get("00918", {}), "00713": cfg.get("00713", {})}
    today = pub.px_days()[-1]
    failed = 0
    for name in a.jobs or list(jobs):
        cy = cycle(name, jcfg[name], today)
        asof = a.asof
        if cy["mode"] == "frozen" and not a.asof:
            asof = max(d for d in pub.px_days() if d <= cy["calc"])
            pub.cutoff = asof
        print(f"{name}：{cy['note']}")
        try:
            for s in jobs[name](asof):
                fp = OUT / f"{s['etf']}.json"
                try:   # 計算日狀態寫進各檔結果（網站、推播顯示）
                    doc = json.loads(fp.read_text(encoding="utf-8"))
                    doc["cycle"] = cy
                    doc["notes"] = [cy["note"]] + [n for n in doc.get("notes", []) if n != cy["note"]]
                    write_json(fp, doc)
                except (OSError, ValueError):
                    pass
                s["notes"] = [cy["note"]] + list(s.get("notes") or [])
                idx[s["etf"]] = {"updatedAt": datetime.now(TPE).strftime("%Y-%m-%dT%H:%M+08:00"), "ready": s["ready"], "cycle": cy,
                                 "missing": s.get("missing", []),
                                 "add": [x["code"] for x in s["add"]], "del": [x["code"] for x in s["del"]]}
                if not s["ready"]:
                    print(f"{s['etf']}：資料補齊中，缺 {s.get('missing')}")
                else:
                    print(f"{s['etf']}：納入 {[x['code'] + ' ' + x['name'] for x in s['add']]}，"
                          f"剔除 {[x['code'] + ' ' + x['name'] for x in s['del']]}")
        except Exception:  # 一檔失敗不影響其他
            failed += 1
            print(f"✗ {name}：\n{traceback.format_exc()}")
        pub.cutoff = None
    if BOOK:
        # 整理表：ETFRebal_YYMMDD.xlsx（頁序 919、50、51、56、929），另存一份固定檔名給網站下載
        asof_all = max(v["asof"] for v in BOOK.values())
        items = [BOOK[k] for k in ("919", "50", "51", "56", "929", "918", "713") if k in BOOK]
        name = f"ETFRebal_{asof_all[2:4]}{asof_all[5:7]}{asof_all[8:10]}.xlsx"
        for old in OUT.glob("ETFRebal_*.xlsx"):
            old.unlink()
        rebal_book(OUT / name, asof_all, items)
        idx["book"] = name
        print(f"整理表：{name}")
    write_json(OUT / "index.json", idx)
    return 1 if failed and failed == len(a.jobs or jobs) else 0


if __name__ == "__main__":
    sys.exit(main())
