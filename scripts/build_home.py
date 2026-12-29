"""
首頁摘要 → public/data/home.json（小檔，首頁 build 時直接讀）
  把散在各頁的「今天最重要的東西」整理在一起：
  pulse   大盤脈搏：加權指數、市場氣氛、風險溫度、VIX、外資現貨／期貨、漲跌停
  alerts  需要注意的警示（紅＝危險、橘＝警戒），每則附連結
  actions 明日行動：波段策略進場與出場、高當沖比觀察、國際類股龍頭與台股預估
  week    下週重點大事：明天到下週日，依日期列出央行／重要經濟數據、大型美股財報、法說會（市值 ≥ 1000 億、成交金額前 150 名或自選股）、
          台指期結算、休市、月營收截止、ETF 指數審核、除權息黑K候選
要在其他 build_*.py 之後跑（讀它們的輸出）
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from build_strategy import TPE, _load

STOCK = re.compile(r"[1-9]\d{3}")
WD = "一二三四五六日"
CONF_MIN_CAP = 1e11   # 法說會：市值 ≥ 1000 億，或近 20 日成交金額前 CONF_TOP_VALUE 名（熱門中小型，例：聯茂），或自選股
CONF_TOP_VALUE = 150
ETF_MIN_AUM = 3e10    # ETF 指數審核：追蹤的 ETF 規模 ≥ 300 億
US_TECH = {"NVDA", "AMD", "AVGO", "MU", "AAPL", "TSLA", "SMCI", "DELL", "ASML", "MSFT", "GOOGL", "GOOG", "META", "AMZN", "INTC", "QCOM",
           "ARM", "MRVL", "TSM", "KLAC", "LRCX", "AMAT", "TER", "STX", "WDC", "SNDK", "GLW", "ANET", "APH", "CSCO", "ORCL", "CRM",
           "ADBE", "TXN", "ADI", "NXPI", "ON", "MCHP", "HPE", "HPQ", "VRT", "CRWV", "COHR", "LITE", "CIEN", "PLTR", "NET", "SONY", "IBM"}
MACRO_HI = ("Interest Rate Decision", "Non Farm Payrolls", "Inflation Rate", "Core PCE", "GDP Growth Rate QoQ Adv", "ISM Manufacturing", "Unemployment Rate")
MACRO_ZH = [  # 長的先比對
    ("Fed Interest Rate Decision", "Fed 利率決策（FOMC）"), ("Fed Press Conference", "Fed 主席記者會"), ("FOMC Minutes", "FOMC 會議紀要"),
    ("BoJ Interest Rate Decision", "日銀利率決策"), ("ECB Interest Rate Decision", "ECB 利率決策"), ("ECB Press Conference", "ECB 記者會"),
    ("Deposit Facility Rate", "ECB 存款利率"), ("PBoC", "人行利率"), ("Loan Prime Rate", "中國 LPR"),
    ("Non Farm Payrolls", "非農就業"), ("Unemployment Rate", "失業率"), ("Core Inflation Rate", "核心 CPI"), ("Inflation Rate", "CPI"),
    ("Core PCE Price Index", "核心 PCE"), ("PCE Price Index", "PCE"), ("PPI", "PPI"), ("GDP Growth Rate", "GDP"),
    ("ISM Manufacturing PMI", "ISM 製造業 PMI"), ("ISM Services PMI", "ISM 服務業 PMI"), ("NBS Manufacturing PMI", "官方製造業 PMI"),
    ("Manufacturing PMI", "製造業 PMI"), ("Services PMI", "服務業 PMI"), ("Retail Sales", "零售銷售"), ("Durable Goods Orders", "耐久財訂單"),
    ("JOLTs Job Openings", "JOLTS 職缺"), ("Michigan Consumer Sentiment", "密大消費者信心"), ("Consumer Confidence", "消費者信心"),
    ("Export Orders", "外銷訂單"), ("Personal Income", "個人所得"), ("Personal Spending", "個人支出"), ("Balance of Trade", "貿易收支"), ("Exports", "出口"),
    ("Industrial Production", "工業生產"), ("Initial Jobless Claims", "初領失業金"), ("Midterm Elections", "期中選舉"), ("Elections", "選舉"),
]
FLAG = {"US": "美", "CN": "中", "JP": "日", "EU": "歐", "TW": "台"}


CB_ZH = {"US": "Fed 利率決策（FOMC）", "JP": "日銀利率決策", "EU": "ECB 利率決策", "GB": "英國央行利率決策", "CN": "人行利率", "TW": "台灣央行利率決策"}


def macro_zh(e: dict) -> str:
    t = e["title"]
    if t.strip() == "Interest Rate" and e["country"] in CB_ZH:   # 資料源 2026-12 起央行利率只寫「Interest Rate」（例：FOMC 12/10 03:00）
        return f"{FLAG.get(e['country'], e['country'])} {CB_ZH[e['country']]}" + (f"（{e['period']}）" if e.get("period") else "")
    for k, v in MACRO_ZH:
        if k in t:
            extra = " 初值" if "Flash" in t or "Prel" in t or "Adv" in t else ""
            yoy = " 年增" if "YoY" in t else " 月增" if "MoM" in t and v not in ("耐久財訂單", "零售銷售") else ""
            return f"{FLAG.get(e['country'], e['country'])} {v}{yoy if v in ('CPI', '核心 CPI', 'PCE', '核心 PCE', 'PPI') else ''}{extra}" + (f"（{e['period']}）" if e.get("period") else "")
    return f"{FLAG.get(e['country'], e['country'])} {t}" + (f"（{e['period']}）" if e.get("period") else "")


FORUM_RE = re.compile(r"受邀|邀請|之邀|論壇|研討會|座談|會晤|拜訪|路演|投資人會議|企業日|參加.{0,40}舉辦之|[Cc]onference|[Ff]orum|[Ss]ummit|[Tt]rip|[Tt]our\b|"
                      r"[Cc]orporate [Dd]ay|NDR|[Rr]oadshow|主辦|證券.{0,6}(舉辦|法說會)")


def is_forum(summary: str) -> bool:
    """法說會摘要是「受邀參加券商／投資論壇」（只說明已公開資訊）→ True；公司自辦公布財報 → False"""
    return bool(FORUM_RE.search(summary or ""))


def conf_universe(data_dir: Path, daily: list | None = None) -> set:
    """法說會除了市值 ≥ CONF_MIN_CAP，還列：近 20 個交易日平均成交金額前 CONF_TOP_VALUE 名（熱門股）＋自選股（config/watchlist.txt）"""
    daily = daily if daily is not None else sorted((data_dir / "daily").glob("20*.json"))
    val: dict[str, float] = {}
    for f in daily[-20:]:
        for c, r in ((_load(f, {}) or {}).get("q") or {}).items():
            if STOCK.fullmatch(c) and len(r) > 8:
                val[c] = val.get(c, 0) + (r[8] or 0)
    pick = set(sorted(val, key=lambda c: -val[c])[:CONF_TOP_VALUE])
    wl = Path(__file__).resolve().parent.parent / "config" / "watchlist.txt"
    if wl.exists():
        pick |= {c for c in re.split(r"[\s,，]+", re.sub(r"#.*", "", wl.read_text(encoding="utf-8"))) if STOCK.fullmatch(c)}
    return pick


def week_events(data_dir: Path, ex: dict, today: date, end: date | None = None) -> dict:
    import us_market
    start = today  # 今天的事件也要列（例如今晚的美國 CPI），不能從明天才開始
    end = end or today + timedelta(days=7 - today.weekday() + 6)  # 下週日
    s, e = start.isoformat(), end.isoformat()
    days: dict[str, list] = {}

    def add(d, cat, text, hi=False, href=None):
        if s <= d <= e:
            days.setdefault(d, []).append({"cat": cat, "text": text, "hi": hi, "href": href})

    holidays = set((_load(data_dir / "calendar.json", {}) or {}).get("holidays", []))
    trading = lambda x: x.weekday() < 5 and x.isoformat() not in holidays  # noqa: E731

    def next_trading(x):
        while not trading(x):
            x += timedelta(days=1)
        return x

    def prev_trading(x):
        x -= timedelta(days=1)
        while not trading(x):
            x -= timedelta(days=1)
        return x
    d = start - timedelta(days=10)   # 往前看：結算／營收截止遇休市順延到這段期間
    while d <= end:
        iso = d.isoformat()
        if d >= start and d.weekday() < 5 and iso in holidays:
            add(iso, "休市", "台股休市", True)
        if d.weekday() == 2 and 15 <= d.day <= 21:
            add(next_trading(d).isoformat(), "結算", "台指期／台指選擇權月結算", True, "/futures")
        if d.day == 10:
            add(next_trading(d).isoformat(), "營收", "上市櫃月營收公布截止", False, "/revenue")
        # FTSE 臺灣 50（0050、006208）／中型 100（0051）每季、高股息（0056）6／12 月：第 3 個週五收盤後生效
        if d.month in (3, 6, 9, 12) and d.weekday() == 4 and 15 <= d.day <= 21:
            etfs = "0050、006208、0051" + ("、0056" if d.month in (6, 12) else "")
            add(next_trading(d).isoformat(), "ETF", f"FTSE 臺灣指數調整：收盤換股（{etfs}）", True, "/etf-flow")
        # 台灣央行理監事會：3／6／9／12 月第 3 個週四（2026 年央行公告 3/19、6/18、9/17、12/17 都符合），會後記者會（約 16:30 盤後）
        if d >= start and d.month in (3, 6, 9, 12) and d.weekday() == 3 and 15 <= d.day <= 21:
            add(iso, "總經", "台灣央行理監事會（利率決策，會後記者會，盤後公布）", True, "/global")
        # 美股休市／提早收盤（美國日期＝台灣當天晚上；提早收盤是台灣隔天凌晨）
        stt = us_market.status(d) if d >= start else None
        if stt and stt[0] == "closed":
            add(iso, "休市", f"美股休市（{stt[1]}）：夜盤美股段訊號暫停", True, "/us-events")
        elif stt and stt[0] == "early":
            add((d + timedelta(days=1)).isoformat(), "休市", f"美股提早收盤（{stt[1]}）：台灣 {us_market.tw_close_hour(d):02d}:00 收", False, "/us-events")
        d += timedelta(days=1)
    # 手動事件（央行理監事會等）：config/events_manual.json [{"d", "cat", "text", "hi"}]
    for r in _load(Path(__file__).resolve().parent.parent / "config" / "events_manual.json", []) or []:
        if r.get("d") and r.get("text"):
            add(r["d"], r.get("cat", "其他"), r["text"], r.get("hi", True), r.get("href"))

    # 概念股展會（config/expo_calendar.json）：開幕日列一次；★＝台股題材較大的
    import build_expo
    expo = []   # 正在展出的、以及這兩週之後 30 天內開幕的 → 列表下方「展會預告」
    for x in build_expo.load_events(data_dir)["events"]:
        if x.get("start"):
            if x["start"] < s <= x["end"] or e < x["start"] <= (end + timedelta(days=30)).isoformat():
                expo.append({"name": x["name"], "start": x["start"], "end": x["end"], "hi": x["hi"], "now": x["start"] < s})
            names = "、".join(k["name"] for k in x["stocks"][:3])
            until = f"（到 {int(x['end'][5:7])}/{int(x['end'][8:10])}）" if x["end"] != x["start"] else ""
            add(x["start"], "展會", f"{x['name']}開幕{until}" + (f"：{names}" if names else ""), x["hi"], "/expo")

    wk = _load(data_dir / "intel" / "week.json", {}) or {}
    seen = set()
    for m in sorted(wk.get("macro", []), key=lambda m: m["t"]):
        hi = any(k in m["title"] for k in MACRO_HI) or m["title"].strip() == "Interest Rate"
        txt = macro_zh(m)
        if m["country"] == "TW" and "Interest Rate" in m["title"]:
            continue   # 台灣央行用下面的慣例日期列（含記者會）
        tw = m["country"] == "TW" and any(k in m["title"] for k in ("Export", "Balance of Trade", "GDP", "Inflation Rate", "Industrial Production"))
        if txt in seen or (m["country"] != "US" and not hi and not tw):  # 美國以外只留央行與重要數據（台灣另外保留出口、外銷訂單、GDP、CPI）
            continue
            continue
        seen.add(txt)
        add(m["t"][:10], "總經", f"{m['t'][11:16]} {txt}", hi)
    names = set()
    for x in sorted(wk.get("earnings", []), key=lambda x: -x["cap"]):
        nm = re.sub(r",? (Inc\.?|Corporation|Corp\.?|Holdings|plc|N\.V\.|Company|Technologies|Technology|Incorporated|Ltd\.?)\b.*", "", x["name"] or x["sym"]).strip().removesuffix(" and").removesuffix(".com")
        if nm in names or not (x["sym"] in US_TECH or x["cap"] >= 5e11):
            continue
        names.add(nm)
        # 美股盤後公布＝台股隔天反應
        add(x["date"], "財報", f"{x['sym']} {nm}" + (f"（{x['time']}）" if x["time"] else ""), x["sym"] in US_TECH and x["cap"] >= 3e11, "/global")

    for x in wk.get("ipos", []):
        nm = re.sub(r",? (Inc\.?|PBC|Corporation|Corp\.?|Holdings|plc|N\.V\.|AG|Ltd\.?)\b.*", "", x.get("name") or x.get("sym") or "").strip()
        amt = x.get("amount") or 0
        px = f"，每股 ${x['price']}" if x.get("price") else ""
        add(x["date"], "IPO", f"{x.get('sym') or ''} {nm} 美股 IPO（募資約 {amt / 1e8:,.0f} 億美元{px}）", amt >= 1e10, "/global")

    sh = (_load(data_dir / "strategy" / "shares.json", {}) or {}).get("shares", {})
    daily = sorted((data_dir / "daily").glob("20*.json"))
    q = (_load(daily[-1], {}) or {}).get("q", {}) if daily else {}
    cap = lambda c: (sh.get(c) or 0) * ((q.get(c) or [0] * 9)[5] or 0)  # noqa: E731
    conf_pick = conf_universe(data_dir, daily)
    ev = _load(data_dir / "fund" / "events.json", {}) or {}
    # 法說會分兩種：公司自辦（公布財報／展望，可能有新資訊）→ 市值 ≥ 1 兆標 ★；
    # 受邀參加券商論壇（只說明已公開資訊，例：台積電參加 UBS Conference）→ 不加 ★，同一家同一週合併成一行
    conf_seen, forums = set(), {}
    for r in sorted(ev.get("conf", []), key=lambda r: -cap(r[1])):
        if not (cap(r[1]) >= CONF_MIN_CAP or r[1] in conf_pick) or (r[0], r[1]) in conf_seen:
            continue
        conf_seen.add((r[0], r[1]))
        if is_forum(r[6] if len(r) > 6 else ""):
            wkey = date.fromisoformat(r[0]).isocalendar()[:2]
            forums.setdefault((r[1], wkey), []).append(r)
        else:
            add(r[0], "法說", f"{r[2].rstrip('*')} {r[1]}" + (f" {r[4]}" if r[4] else "") + " 法說會", cap(r[1]) >= 1e12, "/conferences")
    for (code, _), rs in forums.items():
        rs.sort(key=lambda r: (r[0], r[4] or ""))
        when = "、".join(f"{int(r[0][5:7])}/{int(r[0][8:10])}" for r in rs)
        txt = f"{rs[0][2].rstrip('*')} {code} 券商論壇" + (f" ×{len(rs)}（{when}）" if len(rs) > 1 else (f" {rs[0][4]}" if rs[0][4] else ""))
        add(rs[0][0], "法說", txt, False, "/conferences")
    for u in ex.get("upcoming", []):
        if u.get("ok"):
            add(u["date"], "除息", f"{u['name']} {u['code']} 除息（黑K候選，殖利率 {u['y']:.1f}%）", False, "/exdiv")

    aum = _load(data_dir / "etf" / "aum.json", {}) or {}
    ad = (aum.get("days") or {})
    last = ad[max(ad)] if ad else {}
    size = {c: (v[1] or 0) * (v[3] or 0) for c, v in last.items()}
    for r in (_load(data_dir / "etf" / "index_schedule.json", {}) or {}).get("rows", []):
        big = [c for c in r.get("etfs", []) if size.get(c, 0) >= ETF_MIN_AUM]
        if not big and r.get("provider") != "MSCI":
            continue
        nm = r["index"].replace("臺灣指數公司", "").replace("特選臺灣上市上櫃", "").replace("指數", "").strip()
        tag = "、".join(big[:4])
        add(r["announce"], "ETF", f"{nm} 審核公告" + (f"（{tag}）" if tag else ""), r.get("provider") == "MSCI", "/etf-flow")
        if r.get("provider") == "MSCI":   # MSCI 的生效日是換股隔天，實際換股在前一個交易日收盤
            add(prev_trading(date.fromisoformat(r["effective"])).isoformat(), "ETF", "MSCI 季度調整：收盤換股（尾盤量大）", True, "/etf-flow")
        elif r.get("effective") != r.get("announce"):
            add(r["effective"], "ETF", f"{nm} 調整生效" + (f"（{tag}）" if tag else ""), r.get("provider") == "MSCI", "/etf-flow")

    order = {"休市": 0, "結算": 1, "其他": 1, "總經": 2, "展會": 3, "IPO": 3, "財報": 3, "法說": 4, "ETF": 5, "除息": 6, "營收": 7}
    out = []
    for d in sorted(days):
        items = sorted(days[d], key=lambda x: (not x["hi"], order.get(x["cat"], 9)))
        dd = date.fromisoformat(d)
        out.append({"d": d, "wd": WD[dd.weekday()], "next": dd >= today + timedelta(days=7 - today.weekday()), "today": dd == today, "items": items})
    return {"from": s, "to": e, "days": out, "expo": expo, "src": wk.get("updatedAt")}


def build(data_dir: Path, public_dir: Path):
    P = lambda rel: _load(public_dir / rel, {}) or {}  # noqa: E731
    atm = (P("market/atmosphere.json").get("days") or [{}])[-1]
    ins = P("chips/insti.json")
    fut = P("chips/futures.json").get("rows") or []
    risk = P("risk.json")
    strat = P("strategy.json")
    tv = P("turnover.json")
    intl = P("intel/intl.json")
    short = P("market/short.json")
    rep = P("intel/reports.json")

    # ── 大盤脈搏 ──
    vix = next((i for i in risk.get("indicators", []) if i["id"] == "vix"), None)
    m = (ins.get("market") or [None])[-1]
    f0, f1 = (fut[-1] if fut else None), (fut[-2] if len(fut) > 1 else None)
    pulse = {
        "date": atm.get("d"), "ix": atm.get("ix"), "ixPct": atm.get("ixPct"), "adv": atm.get("adv"), "dec": atm.get("dec"),
        "lu": atm.get("lu"), "ld": atm.get("ld"), "mood": atm.get("score"), "moodLabel": atm.get("label"),
        "temp": risk.get("temp"), "tempLabel": risk.get("tempLabel"), "temp5": risk.get("temp5"), "riskDate": risk.get("asof"),
        "vix": vix and vix["value"], "vixChg": vix and vix["chg1"],
        "foreign": m and m[1], "trust": m and m[2], "dealer": m and m[3], "instiOfficial": bool(m and len(m) >= 8 and m[7] == 1),
        "futF": f0 and f0[2], "futFChg": (f0[2] - f1[2]) if f0 and f1 and f0[2] is not None and f1[2] is not None else None,
    }

    # ── 警示 ──
    alerts = []
    for a in risk.get("alerts", []):
        alerts.append({"level": "red" if "危險" in a or "CDS" in a else "amber", "text": a, "href": "/risk"})
    if risk.get("tempLabel") in ("偏高", "高"):
        alerts.insert(0, {"level": "red" if risk["tempLabel"] == "高" else "amber", "text": f"市場風險溫度 {risk['temp']:.0f}（{risk['tempLabel']}）", "href": "/risk"})
    cols = short.get("cols") or []
    rows = [dict(zip(cols, r)) for r in short.get("rows", []) if STOCK.fullmatch(r[0])]
    low = sorted([r for r in rows if r.get("maint") is not None and r["maint"] < 130 and (r.get("mBal") or 0) >= 500], key=lambda r: r["maint"])
    if low:
        alerts.append({"level": "red", "text": f"融資維持率 < 130%：{len(low)} 檔（{'、'.join(r['name'] for r in low[:3])}…）", "href": "/short"})
    hi = sorted([r for r in rows if (r.get("ratio") or 0) > 50 and (r.get("mBal") or 0) >= 500], key=lambda r: -r["ratio"])
    if hi:
        alerts.append({"level": "amber", "text": f"券資比 > 50%：{len(hi)} 檔（{'、'.join(r['name'] for r in hi[:3])}）", "href": "/short"})
    disp = (_load(data_dir / "disposition.json", {}) or {}).get("data") or []
    if disp:
        alerts.append({"level": "amber", "text": f"處置中 {len(disp)} 檔", "href": "/disposition"})
    # 內部人近 7 天大額申報轉讓（≥1 億）
    ii = P("insider/index.json")
    since = (date.today() - timedelta(days=7)).isoformat()
    big: dict[str, float] = {}
    names = {}
    for t in ii.get("transfers", []):
        if t[0] >= since and any(k in (t[6] or "") for k in ("一般交易", "鉅額", "盤後", "洽特定人")):
            big[t[1]] = big.get(t[1], 0) + (t[11] or 0) * (t[14] or 0)
            names[t[1]] = t[2]
    big = {c: v for c, v in big.items() if v >= 1e8}
    if big:
        top = sorted(big, key=lambda c: -big[c])[:3]
        alerts.append({"level": "amber", "text": f"內部人大額申報轉讓（近 7 天 ≥1 億）：{len(big)} 家（{'、'.join(names[c] for c in top)}）", "href": "/insider"})
    ex = P("exdiv.json")
    week = week_events(data_dir, ex, datetime.now(TPE).date())
    cand = [u for u in ex.get("upcoming", []) if u.get("ok") and not u.get("low")]
    if cand:
        tm = [u["name"] for u in cand if u.get("tomorrow")]
        alerts.append({"level": "info", "text": f"除權息黑K：未來兩週候選 {len(cand)} 檔" + (f"，明天除息 {'、'.join(tm)}" if tm else ""), "href": "/exdiv"})
    rd = rep.get("date")
    nrep = [r for r in rep.get("rows", []) if r[0] == rd and r[9] == "broker"]
    if nrep:
        alerts.append({"level": "info", "text": f"{int(rd[5:7])}/{int(rd[8:10])} 新券商報告 {len(nrep)} 份", "href": "/reports"})

    # ── 明日行動 ──
    s1, s2 = strat.get("s1") or {}, strat.get("s2") or {}
    nxt = strat.get("next")
    exits = [h for s in (s1, s2) for h in s.get("holding", []) if h.get("exitDate") == nxt]
    strategy = {"asof": strat.get("asof"), "next": nxt,
                "s1": [{"code": p["code"], "name": p["name"], "v": p["ret5"]} for p in s1.get("picks", [])[:8]], "s1n": len(s1.get("picks", [])),
                "s2": [{"code": p["code"], "name": p["name"], "v": p.get("chipZ")} for p in s2.get("picks", [])[:5]], "s2n": len(s2.get("picks", [])),
                "exits": len(exits), "exitAvg": round(sum(h["ret"] for h in exits if h.get("ret") is not None) / len(exits), 2) if exits else None}
    turnover = {"asof": tv.get("asof"), "next": tv.get("next"),
                "dtList": [{"code": r["code"], "name": r["name"], "dt": r.get("dt"), "ret": r.get("ret"), "fade": (r.get("ret") or 0) >= 0}
                           for r in tv.get("dtAlert", [])],
                "top": [{"code": r["code"], "name": r["name"], "t": r["turnover"]} for r in (tv.get("today") or [])[:5]]}
    groups = []
    for g in intl.get("groups", []):
        if g["name"] in ("美股大盤", "美元兌台幣"):
            continue
        q = next((x for x in g.get("quotes", []) if x["sym"] == g.get("lead")), None) or (g.get("quotes") or [None])[0]
        if q and q.get("chg") is not None:
            react = [{"name": x["name"], "exp": x["exp"]} for x in (q.get("react") or []) if abs(x.get("exp") or 0) >= 0.3][:3]
            groups.append({"name": g["name"], "sym": q["sym"], "chg": q["chg"], "react": react})
    groups.sort(key=lambda x: -abs(x["chg"]))
    us = {q["sym"]: q for g in intl.get("groups", []) for q in g.get("quotes", []) if q["sym"] in ("^SOX", "^IXIC", "^GSPC", "TSM")}
    global_ = {"date": intl.get("usDate"), "idx": [{"name": n, "chg": us[s]["chg"]} for s, n in (("^GSPC", "S&P"), ("^IXIC", "那指"), ("^SOX", "費半"), ("TSM", "TSM ADR")) if s in us],
               "groups": groups[:5]}

    # ── 融資斷頭、主動 ETF 停損 ──
    mg = P("margin.json")
    margin = None
    if mg.get("market"):
        ser = [r for r in mg["market"].get("series", []) if r[1] is not None]
        prev = ser[-2] if len(ser) > 1 else None
        hot = sorted([r for r in mg.get("rows", []) if r.get("hot") and not r.get("etf")], key=lambda r: r["maint"])
        margin = {"date": mg.get("date"), "tw": mg["market"].get("tw"), "otc": mg["market"].get("otc"),
                  "twChg": round(mg["market"]["tw"] - prev[1], 1) if prev and prev[1] and mg["market"].get("tw") else None,
                  "otcChg": round(mg["market"]["otc"] - prev[2], 1) if prev and prev[2] and mg["market"].get("otc") else None,
                  **(mg.get("count") or {}),
                  "low": [{"code": r["code"], "name": r["name"], "maint": r["maint"], "dist": r["dist"], "tag": r.get("tag"),
                          "below": r.get("below"), "force": r.get("force")} for r in hot[:6]]}
    ad = P("active_dd.json")
    active = None
    if ad.get("count"):
        active = {"date": ad.get("date"), "asof": ad.get("asof"), **ad["count"], "etfs": len(ad.get("etfs", [])),
                  "top": [{"code": a["code"], "name": a["name"], "dd": a["dd"], "warn": a["warn"], "stop": a["stop"], "n": a["n"],
                           "worst": a["etfs"][0][1] if a.get("etfs") else None, "riskLots": a["riskLots"], "due": a.get("due")}
                          for a in ad.get("stocks", []) if a["warn"]][:6],
                  "sells": [{"code": x["code"], "name": x["name"], "etf": x["etf"], "dd": x["dd"], "c1": x["c1"], "out": x["out"]}
                            for x in ad.get("sells", []) if x.get("asof") == ad.get("asof")][:6]}

    out = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "pulse": pulse, "alerts": alerts,
           "strategy": strategy, "turnover": turnover, "global": global_, "week": week, "margin": margin, "active": active}
    (public_dir / "home.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"首頁摘要：{len(alerts)} 則警示、波段 {strategy['s1n']}+{strategy['s2n']} 檔、高當沖比觀察 {len(turnover['dtList'])} 檔、下週大事 {sum(len(d['items']) for d in week['days'])} 項")
