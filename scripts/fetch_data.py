#!/usr/bin/env python3
"""
台股資料抓取器 — Jagon Space Station 資料層
每日收盤後執行，輸出 JSON 至 Next.js data/ 目錄

資料來源：
  - TWSE OpenAPI  (上市)
  - TPEx OpenAPI  (上櫃)
  - TWSE 處置名單
  - TWSE 大盤統計
"""
import os, sys, json, re, time, datetime
from pathlib import Path
import requests

# ── 設定 ─────────────────────────────────────────────────────
JSS_DATA_DIR = Path(
    os.environ.get("JSS_DATA_DIR",
                   Path.home() / "Desktop" / "jagon-space-station" / "data")
)
JSS_DATA_DIR.mkdir(parents=True, exist_ok=True)

def _last_trading_day() -> datetime.date:
    """台灣時間的最近一個交易日（15:00 前算前一個交易日；週末、休市日往前找）。
    GitHub 排程常延後好幾小時、甚至在週末補跑，用執行當天日期會把週五資料標成週六／週日。"""
    tpe = datetime.timezone(datetime.timedelta(hours=8))
    now = datetime.datetime.now(tpe)
    d = now.date() if now.hour >= 15 else now.date() - datetime.timedelta(days=1)
    try:
        holidays = set(json.loads((JSS_DATA_DIR / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    except (OSError, ValueError):
        holidays = set()
    while d.weekday() >= 5 or d.isoformat() in holidays:
        d -= datetime.timedelta(days=1)
    return d

TODAY    = _last_trading_day()


def _is_trading_day(d: str) -> bool:
    """舊版用執行日當日期，週末／休市日會留下重複的紀錄，這裡用來清掉"""
    try:
        holidays = set(json.loads((JSS_DATA_DIR / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
        return datetime.date.fromisoformat(d).weekday() < 5 and d not in holidays
    except (OSError, ValueError):
        return True
TODAY_AD = TODAY.strftime("%Y-%m-%d")
TODAY_RC = str(TODAY.year - 1911)                # e.g. "115"
TODAY_YMD = f"{TODAY_RC}{TODAY.month:02d}{TODAY.day:02d}"  # e.g. "1150509"

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0 (compatible; JSS-fetcher/1.0)"})

LIMIT_UP_MIN = 9.0    # 最低漲幅門檻（考慮 tick 捨入）
LIMIT_UP_MAX = 11.0   # 超過此值視為新掛牌/復牌異常，排除

# ── 產業別 → 族群名稱 ─────────────────────────────────────────
# 來源：TWSE 上市公司產業別代碼（t187ap03_L）
INDUSTRY_MAP = {
    "01": "水泥",      "02": "食品",      "03": "塑膠",
    "04": "紡織纖維",  "05": "電機機械",  "06": "電器電纜",
    "08": "玻璃陶瓷",  "09": "造紙",      "10": "鋼鐵",
    "11": "橡膠",      "12": "汽車",      "14": "建材營造",
    "15": "航運",      "16": "觀光餐旅",  "17": "金融保險",
    "18": "貿易百貨",  "20": "其他",      "21": "化工",
    "22": "生技醫療",  "23": "油電燃氣",  "24": "半導體",
    "25": "電腦週邊",  "26": "光電",      "27": "通信網路",
    "28": "電子零組件","29": "電子通路",  "30": "資訊服務",
    "31": "其他電子",  "35": "綠能環保",  "36": "數位雲端",
    "37": "運動休閒",  "38": "居家生活",  "91": "存託憑證",
}

def log(msg: str):
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)

def save(filename: str, data: dict):
    path = JSS_DATA_DIR / filename
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"✓ {filename} 已寫入（{path}）")

HAD_CRITICAL_FAILURE = False

def save_guarded(filename: str, items: list, critical: bool = True) -> list:
    """
    寫入前比對舊檔：如果這次抓到空的、但舊檔案有資料，判定為抓取異常
    （來源改版/連線失敗等），保留舊資料不覆蓋，並標記本次執行失敗，
    讓 GitHub Actions 顯示紅叉、觸發失敗通知信，而不是悄悄寫入空資料。
    """
    global HAD_CRITICAL_FAILURE
    path = JSS_DATA_DIR / filename
    if not items and path.exists():
        try:
            prev = json.loads(path.read_text(encoding="utf-8"))
            if prev.get("data"):
                log(f"{'✗' if critical else '⚠'} {filename} 本次抓取為空但舊檔有 {len(prev['data'])} 筆，判定抓取異常，保留舊資料")
                if critical:
                    HAD_CRITICAL_FAILURE = True
                return prev["data"]
        except Exception:
            pass
    save(filename, {"date": TODAY_AD, "data": items})
    return items

SFB_BLOCKED: str | None = None


def _mark_sfb_blocked() -> None:
    """sfb-cb.json 記錄這次抓取狀態：被擋時寫 blocked（原因＋檢查時間），成功就拿掉，網站健檢據此標原因"""
    path = JSS_DATA_DIR / "sfb-cb.json"
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    if SFB_BLOCKED:
        prev = d.get("blocked") or {}
        d["blocked"] = {"reason": SFB_BLOCKED, "since": prev.get("since") or TODAY_AD,
                        "lastOk": d.get("date"),
                        "checkedAt": datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="minutes")}
    elif "blocked" in d and d.get("date") == TODAY_AD:
        d.pop("blocked")
    else:
        return
    path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")


def fetch(url: str, timeout: int = 20) -> dict | list | None:
    try:
        r = SESSION.get(url, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log(f"✗ fetch 失敗 {url[:60]}... → {e}")
        return None

def fetch_csv(url: str, timeout: int = 20) -> list[dict]:
    """TWSE 部分 rwd/afterTrading 報表無論 URL 帶不帶 response=json 都固定回 CSV，不是 JSON"""
    import csv, io
    try:
        r = SESSION.get(url, timeout=timeout)
        r.raise_for_status()
        return list(csv.DictReader(io.StringIO(r.text)))
    except Exception as e:
        log(f"✗ fetch_csv 失敗 {url[:60]}... → {e}")
        return []

def fetch_post(url: str, data: dict = None, timeout: int = 20) -> dict | None:
    try:
        r = SESSION.post(url, data=data or {}, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        log(f"✗ fetch_post 失敗 {url[:60]}... → {e}")
        return None

# ── 工具函式 ────────────────────────────────────────────────
def parse_price(s: str) -> float:
    try:
        return float(str(s).replace(",", "").strip())
    except:
        return 0.0

def calc_change_pct(close: float, change: float) -> float:
    if close <= 0 or change == 0:
        return 0.0
    prev = close - change
    if prev <= 0:
        return 0.0
    return round(change / prev * 100, 2)

def roc_to_ad(roc_date: str) -> str:
    """'1150508' → '2026-05-08'"""
    s = str(roc_date).strip()
    if len(s) == 7:
        year = int(s[:3]) + 1911
        return f"{year}-{s[3:5]}-{s[5:7]}"
    return TODAY_AD

# ── 三大法人買賣超 ────────────────────────────────────────────
def _parse_insti_num(s) -> int:
    """解析千分位整數，轉換成張（股數 ÷ 1000）"""
    try:
        return int(str(s).replace(",", "").replace("+", "").strip()) // 1000
    except:
        return 0

def fetch_institutional() -> dict[str, dict]:
    """
    回傳 {股號: {foreign, trust, dealer, total}} 單位：張
    先嘗試當日，無資料時退回前一個交易日（最多往前 5 日）
    """
    log("抓取三大法人買賣超...")

    def _recent_date_str(offset: int) -> str:
        d = TODAY - datetime.timedelta(days=offset)
        return d.strftime("%Y%m%d")

    result: dict[str, dict] = {}

    # ── 上市 TWSE T86 ──
    for days_back in range(0, 6):
        date_str = _recent_date_str(days_back)
        data = fetch(f"https://www.twse.com.tw/fund/T86?response=json&date={date_str}&selectType=ALLBUT0999")
        if data and data.get("stat") == "OK" and data.get("data"):
            for row in data["data"]:
                try:
                    code = str(row[0]).strip()
                    if not _is_stock_code(code):
                        continue
                    result[code] = {
                        "foreign": _parse_insti_num(row[4]),
                        "trust":   _parse_insti_num(row[10]),
                        "dealer":  _parse_insti_num(row[11]),
                        "total":   _parse_insti_num(row[18]) if len(row) > 18 else 0,
                    }
                except (IndexError, ValueError):
                    continue
            log(f"  上市三大法人：{date_str}，{len(result)} 檔")
            break

    # ── 上櫃 TPEx insti/dailyTrade ──
    roc_today = f"{TODAY_RC}/{TODAY.month:02d}/{TODAY.day:02d}"
    tpex_count = 0
    for days_back in range(0, 6):
        d = TODAY - datetime.timedelta(days=days_back)
        roc_date = f"{d.year - 1911}/{d.month:02d}/{d.day:02d}"
        data = fetch_post("https://www.tpex.org.tw/www/zh-tw/insti/dailyTrade",
                          {"type": "Daily", "date": roc_date, "sect": "EW"})
        rows = (data or {}).get("tables", [{}])[0].get("data", [])
        if rows:
            for row in rows:
                code = str(row[0]).strip()
                if not _is_stock_code(code):
                    continue
                # 外資合計[10]、自營自行[13]+避險[16]、投信[19]、三大[23]
                result[code] = {
                    "foreign": _parse_insti_num(row[10]),
                    "trust":   _parse_insti_num(row[19]),
                    "dealer":  _parse_insti_num(row[13]) + _parse_insti_num(row[16]),
                    "total":   _parse_insti_num(row[23]),
                }
                tpex_count += 1
            log(f"  上櫃三大法人：{roc_date}，{tpex_count} 檔")
            break

    return result

# ── 建立股號 → 產業別 對照表 ────────────────────────────────
def build_sector_map() -> dict[str, str]:
    log("載入公司產業別資料...")
    result = {}

    # 上市公司
    data = fetch("https://openapi.twse.com.tw/v1/opendata/t187ap03_L")
    if data:
        for row in data:
            code = row.get("公司代號", "").strip()
            ind  = row.get("產業別", "").strip()
            if code:
                result[code] = INDUSTRY_MAP.get(ind, "其他")

    # 上櫃公司（TPEx）
    # 舊網址 tpex_mainboard_listed_companies 已經下架（改回傳 302 轉到別的頁面，
    # 不是 JSON），改用 mopsfin_t187ap03_O，欄位也改名成 SecuritiesIndustryCode
    data = fetch("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap03_O")
    if data:
        for row in data:
            code = row.get("SecuritiesCompanyCode", "").strip()
            ind  = row.get("SecuritiesIndustryCode", "").strip()
            if code:
                result[code] = INDUSTRY_MAP.get(ind, "其他")

    log(f"  產業別對照表：{len(result)} 筆")
    return result

# ── 全市場報價 ──────────────────────────────────────────────
STALE_MARKETS: list[str] = []   # 全市場報價回來的資料日期不是今天的市場（交易所還沒更新）→ 不寫漲停／族群檔


def _roc_ymd(s: str) -> str:
    """'1151202' → '2026-12-02'"""
    s = str(s or "").strip()
    return f"{int(s[:-4]) + 1911}-{s[-4:-2]}-{s[-2:]}" if s.isdigit() and len(s) >= 6 else ""


def fetch_all_stocks(sector_map: dict, insti_map: dict = None) -> list[dict]:
    """全市場（上市+上櫃）當日報價，含族群、漲跌幅 — 漲停清單跟族群個股排行共用同一份，避免重複打 API
    兩個來源都附資料日期：不是今天（收盤後交易所還沒更新，2026/12/2 16:23 拿到 12/1 的資料卻標成 12/2）就整批不用"""
    log("抓取全市場報價...")
    stocks = []

    # ── 上市 (TWSE) ──
    # openapi.twse.com.tw 更新較慢（隔日），改用 www.twse.com.tw 當天即時
    # 這個 report 端點無論有沒有帶 response=json 一律回 CSV（Content-Type: text/csv），
    # 舊版用 fetch()/r.json() 每次都會解析失敗、整個上市股票（含台積電這種量體）
    # 從沒進過族群/漲停清單，一直只有上櫃資料
    twse = fetch_csv("https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY_ALL?response=json")
    d_twse = {_roc_ymd(r.get("日期")) for r in twse if r.get("日期")}
    if twse and d_twse != {TODAY_AD}:
        log(f"⚠ 上市全市場報價的資料日期是 {sorted(d_twse)}，不是今天 {TODAY_AD}（交易所還沒更新）→ 這次不用")
        STALE_MARKETS.append("上市")
        twse = []
    for row in twse:
        code = (row.get("證券代號") or "").strip()
        if not code.isdigit():
            continue
        close = parse_price(row.get("收盤價", 0))
        chg   = parse_price(row.get("漲跌價差", 0))
        vol   = int(parse_price(row.get("成交股數", 0)) / 1000)  # 股 → 張
        tv    = parse_price(row.get("成交金額", 0))
        pct   = calc_change_pct(close, chg)
        insti = (insti_map or {}).get(code, {})
        stocks.append({
            "code":       code,
            "name":       (row.get("證券名稱") or "").strip(),
            "sector":     sector_map.get(code, "其他"),
            "change":     pct,
            "volume":     vol,
            "tradeValue": tv,
            "closePrice": close,
            "priceChange": chg,
            "openPrice":  parse_price(row.get("開盤價", 0)),
            "limitTime":  "--:--",
            "market":     "上市",
            "instiForeign": insti.get("foreign", None),
            "instiTrust":   insti.get("trust",   None),
            "instiDealer":  insti.get("dealer",  None),
            "instiTotal":   insti.get("total",   None),
            "reason":     "",
        })

    # ── 上櫃 (TPEx) ──
    tpex = fetch("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes")
    d_tpex = {_roc_ymd(r.get("Date")) for r in (tpex or []) if r.get("Date")}
    if tpex and d_tpex != {TODAY_AD}:
        log(f"⚠ 上櫃全市場報價的資料日期是 {sorted(d_tpex)}，不是今天 {TODAY_AD}（櫃買還沒更新）→ 這次不用")
        STALE_MARKETS.append("上櫃")
        tpex = []
    if tpex:
        for row in tpex:
            code  = row.get("SecuritiesCompanyCode", "").strip()
            if not code.isdigit():
                continue
            close = parse_price(row.get("Close", 0))
            chg   = parse_price(row.get("Change", 0))
            vol   = int(parse_price(row.get("TradingShares", 0)) / 1000)
            tv    = parse_price(row.get("TransactionAmount", 0))
            pct   = calc_change_pct(close, chg)
            insti = (insti_map or {}).get(code, {})
            stocks.append({
                "code":       code,
                "name":       row.get("CompanyName", "").strip(),
                "sector":     sector_map.get(code, "其他"),
                "change":     pct,
                "volume":     vol,
                "tradeValue": tv,
                "closePrice": close,
            "priceChange": chg,
                "openPrice":  parse_price(row.get("Open", close)),
                "limitTime":  "--:--",
                "market":     "上櫃",
                "instiForeign": insti.get("foreign", None),
                "instiTrust":   insti.get("trust",   None),
                "instiDealer":  insti.get("dealer",  None),
                "instiTotal":   insti.get("total",   None),
                "reason":     "",
            })

    # 依當日成交金額由大到小排序
    stocks.sort(key=lambda s: -s["tradeValue"])
    log(f"  全市場報價：{len(stocks)} 檔（上市+上櫃）")
    return stocks

def _limit_up_price(prev: float) -> float:
    """依升降單位算出漲停價（前日收盤 × 1.1 再向下取到最近的檔位），與交易所的漲停判定一致"""
    raw = prev * 1.1
    t = 0.01 if raw < 10 else 0.05 if raw < 50 else 0.1 if raw < 100 else 0.5 if raw < 500 else 1 if raw < 1000 else 5
    return round(int(raw / t + 1e-6) * t, 2)


def filter_limit_up(all_stocks: list[dict]) -> list[dict]:
    # 收盤價等於漲停價才算漲停（原本用漲幅 9%～11% 判斷，會把漲 9.x% 但沒鎖漲停的也算進來）
    stocks = []
    for s in all_stocks:
        chg, close = s.get("priceChange"), s["closePrice"]
        if chg is None:
            if LIMIT_UP_MIN <= s["change"] <= LIMIT_UP_MAX:
                stocks.append(s)
            continue
        prev = close - chg
        if chg > 0 and prev > 0 and close >= _limit_up_price(prev) - 1e-6 and s["change"] <= LIMIT_UP_MAX:
            stocks.append(s)
    log(f"  漲停股：{len(stocks)} 檔（上市+上櫃）")
    return stocks

def build_sector_stocks(all_stocks: list[dict]) -> dict[str, list[dict]]:
    """族群個股排行 — 依族群分組，組內依漲跌幅由大到小排序"""
    from collections import defaultdict
    grouped: dict[str, list[dict]] = defaultdict(list)
    for s in all_stocks:
        grouped[s["sector"]].append({
            "code":          s["code"],
            "name":          s["name"],
            "market":        s["market"],
            "changePercent": s["change"],
            "closePrice":    s["closePrice"],
            "volume":        s["volume"],
            "tradeValue":    s["tradeValue"],
        })
    for lst in grouped.values():
        lst.sort(key=lambda s: s["changePercent"], reverse=True)
    log(f"  族群個股排行：{len(grouped)} 個族群")
    return dict(grouped)

# ── 族群統計 ────────────────────────────────────────────────
def summarize_sectors(stocks: list[dict]) -> list[dict]:
    from collections import Counter
    cnt = Counter(s["sector"] for s in stocks if s["sector"] != "其他")
    result = []
    for sector, count in cnt.most_common(10):
        momentum = "strong" if count >= 6 else "normal" if count >= 3 else "weak"
        result.append({"name": sector, "count": count, "momentum": momentum})
    return result

# TWSE 官方類股指數名稱跟 INDUSTRY_MAP 顯示名稱少數幾個對不上，手動對齊
SECTOR_INDEX_ALIAS = {"化工": "化學", "電腦週邊": "電腦及週邊設備"}

def _fetch_mi_index_rows() -> list[list]:
    """
    即時版大盤/類股指數。openapi.twse.com.tw/v1/exchangeReport/MI_INDEX 落後
    好幾天沒更新（實測 8/17 週一晚上還在回 8/14 週五的舊資料），改用
    www.twse.com.tw 的即時版（跟 STOCK_DAY_ALL 同一套邏輯，這個踩過的坑）。
    回傳 tables[0]：['指數','收盤指數','漲跌(+/-)','漲跌點數','漲跌百分比(%)','特殊處理註記']
    """
    data = None
    # 2026-12-25：休市日晚上重跑時不帶日期會查「今天」→ 空的，大盤漲跌變 0、族群強弱不見；明確指定最近一個交易日
    for i in range(3):   # 證交所偶爾對 GitHub 的機器連線失敗，多試幾次
        data = fetch(f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?response=json&type=ALL&date={TODAY.strftime('%Y%m%d')}")
        if data and data.get("tables"):
            break
        time.sleep(10 * (i + 1))
    if not data:
        return []
    tables = data.get("tables", [])
    return tables[0].get("data", []) if tables else []

def fetch_sector_performance() -> list[dict]:
    """
    全市場族群強弱排行 — 用 TWSE 官方類股指數當日漲跌幅（不是漲停家數），
    這是市值加權的真實族群表現，比自己算個股平均漲跌幅更準也更快。
    """
    log("抓取類股指數漲跌...")
    rows = _fetch_mi_index_rows()

    by_name: dict[str, float] = {}
    for row in rows:
        name = row[0] if row else ""
        if not name.endswith("類指數") or "報酬" in name:
            continue
        try:
            # 漲跌百分比字串本身就帶負號（"-1.45"），漲跌(+/-)欄位只是輔助標記
            by_name[name[:-3]] = float(str(row[4]).replace(",", ""))
        except (TypeError, ValueError, IndexError):
            continue

    results = []
    for sector_name in dict.fromkeys(INDUSTRY_MAP.values()):
        twse_name = SECTOR_INDEX_ALIAS.get(sector_name, sector_name)
        if twse_name in by_name:
            results.append({"name": sector_name, "changePercent": by_name[twse_name]})

    results.sort(key=lambda s: s["changePercent"], reverse=True)
    log(f"族群強弱：{len(results)} 個族群")
    return results

# ── 大盤統計 ────────────────────────────────────────────────
def _fetch_taiex_change() -> float:
    """加權指數當日漲跌百分比（號稱 0.0 是沒抓到，不是真的平盤）"""
    for row in _fetch_mi_index_rows():
        if row and row[0] == "發行量加權股價指數":
            try:
                return float(str(row[4]).replace(",", ""))
            except (TypeError, ValueError, IndexError):
                return 0.0
    return 0.0

def fetch_market_summary(limit_up_count: int, sector_count: int) -> dict:
    log("抓取大盤統計...")
    limit_up_total = limit_up_count
    taiex_change   = _fetch_taiex_change()
    if not taiex_change:   # 0.0＝沒抓到：同一個交易日已經有值就保留，不要蓋成 0
        try:
            prev = json.loads((JSS_DATA_DIR / "market-summary.json").read_text(encoding="utf-8"))
            if prev.get("date") == TODAY_AD and prev.get("taiexChange"):
                log(f"加權漲跌沒抓到，保留先前的 {prev['taiexChange']}%")
                taiex_change = prev["taiexChange"]
        except (OSError, ValueError):
            pass
    mood           = "中性"

    # 氣氛判斷用純股票漲停家數（與清單一致）
    if limit_up_total >= 60:
        mood = "強勢"
    elif limit_up_total >= 40:
        mood = "偏強"
    elif limit_up_total >= 20:
        mood = "中性"
    elif limit_up_total >= 10:
        mood = "偏弱"
    else:
        mood = "弱勢"

    return {
        "date":             TODAY_AD,
        "limitUpCount":     limit_up_total,
        "sectorCount":      sector_count,
        "dispositionCount": 0,   # 由處置模組填入
        "announcementCount": 0,
        "marketMood":       mood,
        "taiexChange":      taiex_change,
    }

def _is_stock_code(code: str) -> bool:
    """只保留 4 位純數字（一般股票），排除 ETF / 權證 / 可轉債等"""
    return code.isdigit() and len(code) == 4

def _parse_roc_period_end(period: str) -> str:
    """'115/05/07～115/05/20' 或 '115/05/07~115/05/20' → '2026-05-20'"""
    # 支援全形 ～ 與半形 ~
    end_roc = period.replace("～", "~").split("~")[-1].strip()
    try:
        parts = end_roc.split("/")
        return f"{int(parts[0]) + 1911}-{parts[1]}-{parts[2]}"
    except:
        return "9999-12-31"

def _strip_html(text: str) -> str:
    import re
    return re.sub(r"<[^>]+>", " ", text).strip()

# ── 注意股：上市 (TWSE) ──────────────────────────────────────
def _fetch_twse_notice() -> list[dict]:
    # 不帶日期時預設查「今天」；排程常被 GitHub 延後到台灣時間隔天凌晨才跑，會查到空的一天，
    # 所以明確指定交易日（TODAY 就是最近一個交易日）
    d = TODAY.strftime("%Y%m%d")
    data = fetch(f"https://www.twse.com.tw/announcement/notice?response=json&startDate={d}&endDate={d}")
    if not data or data.get("stat") != "OK":
        return []
    stocks = []
    for row in data.get("data", []):
        try:
            code  = str(row[1]).strip()
            if not _is_stock_code(code):
                continue
            stocks.append({
                "code":        code,
                "name":        str(row[2]).strip(),
                "noticeCount": int(row[3]) if row[3] else 1,
                "info":        str(row[4]).strip(),
                "date":        str(row[5]).strip(),
                "closePrice":  parse_price(row[6]) if len(row) > 6 else 0,
                "market":      "上市",
            })
        except:
            continue
    return stocks

# ── 注意股：上櫃 (TPEx) ──────────────────────────────────────
def _fetch_tpex_notice() -> list[dict]:
    # fields: ['編號','證券代號','證券名稱','累計','注意交易資訊','公告日期','收盤價','本益比','link']
    # 不帶日期預設查「今天」，休市日或隔天凌晨重跑會少掉最近交易日的注意股；明確指定最近一個交易日
    d = TODAY.strftime("%Y/%m/%d")
    data = fetch_post("https://www.tpex.org.tw/www/zh-tw/bulletin/attention", {"startDate": d, "endDate": d, "response": "json"})
    if not data:
        return []
    rows = data.get("tables", [{}])[0].get("data", [])
    stocks = []
    for row in rows:
        try:
            code = str(row[1]).strip()
            if not _is_stock_code(code):
                continue
            stocks.append({
                "code":        code,
                "name":        str(row[2]).strip(),
                "noticeCount": int(row[3]) if row[3] else 1,
                "info":        _strip_html(str(row[4])),
                "date":        str(row[5]).strip(),
                "closePrice":  parse_price(row[6]) if len(row) > 6 else 0,
                "market":      "上櫃",
            })
        except:
            continue
    return stocks

def fetch_notice_stocks() -> list[dict]:
    log("抓取注意股名單（上市 + 上櫃）...")
    twse = _fetch_twse_notice()
    tpex = _fetch_tpex_notice()
    stocks = twse + tpex
    log(f"  注意股：{len(stocks)} 檔（上市 {len(twse)} + 上櫃 {len(tpex)}）")
    return stocks

# ── 處置股：上市 (TWSE) ──────────────────────────────────────
def _fetch_twse_disposition() -> list[dict]:
    data = fetch("https://www.twse.com.tw/announcement/punish?response=json")
    if not data or data.get("stat") != "OK":
        return []
    stocks = []
    for row in data.get("data", []):
        try:
            code = str(row[2]).strip()
            if not _is_stock_code(code):
                continue
            period = str(row[6]).strip()
            stocks.append({
                "code":         code,
                "name":         str(row[3]).strip(),
                "count":        int(row[4]) if row[4] else 1,
                "condition":    str(row[5]).strip(),
                "period":       period,
                "endDate":      _parse_roc_period_end(period),
                "announceDate": str(row[1]).strip(),
                "market":       "上市",
            })
        except:
            continue
    return stocks

# ── 處置股：上櫃 (TPEx) ──────────────────────────────────────
def _fetch_tpex_disposition() -> list[dict]:
    import re
    # fields: ['編號','公布日期','證券代號','證券名稱','累計','處置起訖時間','處置原因','處置內容',...]
    data = fetch_post("https://www.tpex.org.tw/www/zh-tw/bulletin/disposal")
    if not data:
        return []
    rows = data.get("tables", [{}])[0].get("data", [])
    stocks = []
    for row in rows:
        try:
            code = str(row[2]).strip()
            if not _is_stock_code(code):
                continue
            # name 欄位可能含連結，如 '川寶(../../...)' → 只取前段
            raw_name = str(row[3])
            name = re.sub(r"\(.*?\)", "", raw_name).strip()
            period = str(row[5]).strip()
            stocks.append({
                "code":         code,
                "name":         name,
                "count":        int(row[4]) if row[4] else 1,
                "condition":    _strip_html(str(row[6])),
                "period":       period,
                "endDate":      _parse_roc_period_end(period),
                "announceDate": str(row[1]).strip(),
                "market":       "上櫃",
            })
        except:
            continue
    return stocks

def fetch_disposition_stocks() -> list[dict]:
    log("抓取處置股名單（上市 + 上櫃）...")
    twse = _fetch_twse_disposition()
    tpex = _fetch_tpex_disposition()
    stocks = twse + tpex

    # 同一股票可能有多筆（舊期間未到期 + 新期間），只保留 endDate 最晚的那筆
    latest: dict[str, dict] = {}
    for s in stocks:
        key = s["code"]
        if key not in latest or s["endDate"] > latest[key]["endDate"]:
            latest[key] = s
    stocks = list(latest.values())

    # TWSE 官方名單一過期就立刻下架，TPEx 過期後還會多留幾天 —
    # 統一成跟 TWSE 一致的行為：期滿當天仍顯示，隔天就從名單移除
    stocks = [s for s in stocks if s["endDate"] >= TODAY_AD]

    # 處置快結束的排前面
    stocks.sort(key=lambda s: s["endDate"])
    log(f"  處置股：{len(stocks)} 檔（上市 {len(twse)} + 上櫃 {len(tpex)}）")
    return stocks

# ── 漲停原因：Google News + Claude ────────────────────────────
def _google_news_headlines(code: str, name: str, with_date: bool = False) -> list:
    import xml.etree.ElementTree as ET, urllib.parse
    from email.utils import parsedate_to_datetime
    q = urllib.parse.quote(f"{name} 漲停")
    url = f"https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
    try:
        r = SESSION.get(url, timeout=8)
        root = ET.fromstring(r.content)
        items = []
        for item in root.findall(".//item")[:8]:
            try:
                ts = parsedate_to_datetime(item.findtext("pubDate", ""))
            except (TypeError, ValueError):
                ts = None
            items.append((item.findtext("title", ""), ts))
        return items if with_date else [t for t, _ in items][:4]
    except Exception:
        return []


# 不靠 AI 的漲停原因：新聞標題關鍵字 → 短句（依優先順序）
REASON_RULES = [
    (("公開收購", "併購", "收購", "合併"), "併購／公開收購"),
    (("庫藏股",), "宣布買回庫藏股"),
    (("每股賺", "EPS", "獲利創", "財報", "季報", "賺贏", "轉虧為盈", "獲利"), "財報亮眼"),
    (("營收創", "營收年增", "營收月增", "營收大增", "月營收", "營收"), "營收成長"),
    (("目標價", "調升評等", "外資喊", "法人看好", "買進評等"), "法人調升看法"),
    (("法說",), "法說會題材"),
    (("漲價", "報價上揚", "調漲"), "產品漲價"),
    (("接單", "訂單", "大單", "拿下", "打入", "供應鏈"), "接單／打入供應鏈"),
    (("CoWoS", "先進封裝"), "先進封裝題材"),
    (("矽光子", "CPO"), "矽光子題材"),
    (("低軌", "衛星"), "低軌衛星題材"),
    (("機器人",), "機器人題材"),
    (("軍工", "無人機", "國防"), "軍工／無人機題材"),
    (("AI", "伺服器", "輝達", "NVIDIA"), "AI 題材"),
    (("記憶體", "DRAM", "NAND", "HBM"), "記憶體題材"),
    (("PCB", "載板", "CCL"), "PCB 題材"),
    (("散熱", "液冷"), "散熱題材"),
    (("重電", "電網", "儲能"), "重電／儲能題材"),
    (("生技", "新藥", "臨床", "FDA", "授權"), "新藥／生技進展"),
    (("減資", "現增", "增資"), "減資／增資題材"),
    (("轉機", "轉盈"), "轉機題材"),
    (("投信", "外資買", "法人買", "買超"), "法人買超"),
]


def _rule_reason(name: str, items: list) -> str:
    """當天（台北時間 2 天內）的新聞標題：先找含股名的；命中關鍵字就用歸納的短句，否則用整理過的標題"""
    now = datetime.datetime.now(datetime.timezone.utc)
    fresh = [t for t, ts in items if not ts or (now - ts).total_seconds() < 2 * 86400]
    fresh.sort(key=lambda t: name not in t)  # 含股名的排前面
    for t in fresh:
        head = re.sub(r"\s+-\s+[^-]+$", "", t)  # 去掉「 - 鉅亨網」來源
        hits = [label for keys, label in REASON_RULES if any(k in head for k in keys)]
        if hits:
            return "、".join(dict.fromkeys(hits[:2]))
        # 通用：「資安題材」「重電概念股」「光學族群」這類
        m = re.search(r"([\u4e00-\u9fffA-Za-z]{2,6}?)(題材|概念股|概念|族群)", head)
        if m and m.group(1) not in ("今日", "漲停", "強勢", "熱門", "這檔"):
            return f"{m.group(1)}題材" if m.group(2) != "族群" else f"{m.group(1)}族群走強"
    for t in fresh:
        if name in t:
            head = re.sub(r"\s+-\s+[^-]+$", "", t)
            head = re.sub(r"^[〈【\[(（][^〉】\])）]{1,12}[〉】\])）]\s*", "", head)
            head = re.sub(r"(攻|亮燈|強攻|直攻|衝上|鎖|爆量攻上)?漲停.*$", "", head)
            core = re.sub(r"[（(]?\d{4,6}[)）]?|股價|今日|" + re.escape(name), "", head).strip("，,｜|！!*＊ ")
            # 拿掉股名、代號後太短（例如「資通(2471)股價」）就不用，寧可留白
            meaningful = re.search(r"受惠|宣布|獲得|獲選|啟動|推出|合作|簽約|切入|量產|通過|奪下|爭取", head)
            return head.strip("，,｜| ")[:24] if meaningful and len(core) >= 8 and "這檔" not in head else ""
    return ""


def fetch_limit_up_reasons_rules(stocks: list[dict]) -> dict[str, str]:
    log(f"漲停原因（新聞標題關鍵字，不用 AI）× {len(stocks)} 檔...")
    out = {}
    for s in stocks:
        r = _rule_reason(s["name"].rstrip("*"), _google_news_headlines(s["code"], s["name"].rstrip("*"), with_date=True))
        if r:
            out[s["code"]] = r
    log(f"  歸納出 {len(out)} 檔的原因")
    return out


def fetch_limit_up_reasons(stocks: list[dict]) -> dict[str, str]:
    """
    每檔漲停股：Google News 抓標題 → Claude Haiku 歸納一句原因
    需要 ANTHROPIC_API_KEY 環境變數，缺少時回傳空字典
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        log("⚠ ANTHROPIC_API_KEY 未設定，漲停原因略過")
        return {}

    try:
        import anthropic
    except ImportError:
        log("⚠ anthropic 套件未安裝，執行 pip install anthropic")
        return {}

    log(f"抓取漲停原因（Google News × {len(stocks)} 檔 → Claude）...")

    # 1. 並行抓各股新聞
    news_map: dict[str, list[str]] = {}
    for s in stocks:
        news_map[s["code"]] = _google_news_headlines(s["code"], s["name"])

    # 2. 組成 prompt
    lines = [
        f"今日（{TODAY_AD}）台股漲停。根據以下各股新聞標題，",
        "為每支股票寫一句漲停主因（繁體中文，12字以內，不要冠股名）：\n",
    ]
    for s in stocks:
        lines.append(f"【{s['code']} {s['name']}】")
        news = news_map.get(s["code"], [])
        if news:
            for h in news[:3]:
                lines.append(f"  · {h}")
        else:
            lines.append("  · （今日無相關新聞）")
    lines.append(
        f"\n以 JSON 格式回覆，鍵為股號字串，值為原因字串：\n"
        '{"3034":"原因","8210":"原因",...}'
    )

    # 3. 呼叫 Claude Haiku
    client = anthropic.Anthropic(api_key=api_key)
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=2048,
            system="你只輸出純 JSON，不加任何 markdown、說明或換行以外的文字。",
            messages=[{"role": "user", "content": "\n".join(lines)}],
        )
        text = resp.content[0].text.strip()
        log(f"  Claude 回應（前 200 字）：{text[:200]}")

        # 依序嘗試解析，容錯 markdown fence 或前後文字
        reasons: dict[str, str] = {}
        candidates = [
            text,
            re.sub(r"```(?:json)?\s*|\s*```", "", text).strip(),
        ]
        m = re.search(r"\{[\s\S]+\}", text)
        if m:
            candidates.append(m.group())

        for candidate in candidates:
            try:
                reasons = json.loads(candidate)
                break
            except Exception:
                continue

        if not reasons:
            log("✗ Claude 回傳內容無法解析為 JSON，漲停原因略過")
        return reasons

    except Exception as e:
        log(f"✗ Claude 呼叫失敗：{e}")

    return {}

# ── CB 詢圈：輔助函式 ─────────────────────────────────────────
def _clean_legal_name(name: str) -> str:
    for suffix in ["股份有限公司", "有限公司", "（創新板）", "(創新板)", "－KY", "-KY"]:
        name = name.replace(suffix, "")
    return name.strip()

def _match_code(legal_name: str, name_map: dict) -> tuple | None:
    """法人全稱 → (股號, 簡稱)。最長子字串優先；唯一前兩字首碼為備援。"""
    clean = _clean_legal_name(legal_name)
    best = max(
        ((c, n) for c, n in name_map.items() if len(n) >= 2 and n in clean),
        key=lambda x: len(x[1]),
        default=None,
    )
    if best:
        return best
    prefix = clean[:2]
    cands = [(c, n) for c, n in name_map.items() if n.startswith(prefix)]
    return cands[0] if len(cands) == 1 else None

def _build_code_meta() -> dict:
    """回傳 {股號: {name, price, market}}，涵蓋上市 + 上櫃所有股票。"""
    meta: dict[str, dict] = {}
    twse = fetch("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
    if twse:
        for r in twse:
            c = r.get("Code", "").strip()
            if _is_stock_code(c):
                meta[c] = {
                    "name":   r.get("Name", "").strip(),
                    "price":  parse_price(r.get("ClosingPrice", 0)),
                    "market": "上市",
                }
    tpex = fetch("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_quotes")
    if tpex:
        for r in tpex:
            c = r.get("SecuritiesCompanyCode", "").strip()
            if _is_stock_code(c):
                meta[c] = {
                    "name":   r.get("CompanyName", "").strip(),
                    "price":  parse_price(r.get("Close", 0)),
                    "market": "上櫃",
                }
    return meta

def _parse_ad_slash(date_str: str) -> str:
    """'2026/01/07' → '2026-01-07'"""
    try:
        parts = date_str.strip().split("/")
        return f"{parts[0]}-{parts[1]}-{parts[2]}"
    except:
        return ""

# ── CB 詢圈：主抓取函式 ────────────────────────────────────────
def fetch_cb_issuances() -> list[dict]:
    log("抓取 CB 詢圈資料（TWSA 詢圈公告）...")
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        log("⚠ 需要安裝 beautifulsoup4：pip install beautifulsoup4")
        return []

    base_url = "https://web.twsa.org.tw/edoc2/default.aspx"
    hdrs = {"Referer": base_url, "Accept": "text/html,application/xhtml+xml"}

    # Step 1: GET 取得 ViewState
    try:
        r1 = SESSION.get(base_url, headers=hdrs, timeout=20)
        r1.raise_for_status()
    except Exception as e:
        log(f"✗ TWSA GET 失敗：{e}")
        return []

    soup1 = BeautifulSoup(r1.content, "html.parser")

    def _hidden(name: str) -> str:
        tag = soup1.find("input", {"name": name, "type": "hidden"})
        return tag.get("value", "") if tag else ""

    post_data = {
        "__VIEWSTATE":           _hidden("__VIEWSTATE"),
        "__VIEWSTATEGENERATOR":  _hidden("__VIEWSTATEGENERATOR"),
        "__EVENTVALIDATION":     _hidden("__EVENTVALIDATION"),
        "__EVENTTARGET":         "ctl00$cphMain$rblReportType",
        "__EVENTARGUMENT":       "",
        "ctl00$cphMain$rblReportType": "BookBuilding",
        "ctl00$cphMain$ddlYear": str(TODAY.year),   # AD year e.g. 2026
    }

    # Step 2: POST 取得詢圈清單
    try:
        r2 = SESSION.post(base_url, data=post_data, headers=hdrs, timeout=20)
        r2.raise_for_status()
    except Exception as e:
        log(f"✗ TWSA POST 失敗：{e}")
        return []

    soup2 = BeautifulSoup(r2.content, "html.parser")

    # GridView 固定 ID
    table = soup2.find("table", id="ctl00_cphMain_gvResult")
    if not table:
        log("✗ TWSA：找不到 ctl00_cphMain_gvResult 表格")
        return []

    rows = table.find_all("tr")
    if len(rows) < 2:
        log("✗ TWSA：表格無資料列")
        return []

    # 欄位索引（依實際 header 動態對應）
    # 實際 headers: 序號 發行公司 主辦承銷商 發行性質 承銷股數(千股/張) 詢圈銷售股數(千股/張) 圈購期間 價格(元) 公告檔
    header_cells = [th.get_text(strip=True) for th in rows[0].find_all(["th", "td"])]
    log(f"  TWSA 欄位：{header_cells}")

    def col(candidates: list, default: int) -> int:
        for name in candidates:
            for i, h in enumerate(header_cells):
                if name in h:
                    return i
        return default

    idx_serial = col(["序號"], 0)
    idx_name   = col(["發行公司", "公司名稱"], 1)
    idx_uw     = col(["承銷商"], 2)
    idx_type   = col(["發行性質", "有價證券種類", "種類"], 3)
    idx_shares = col(["承銷股數"], 4)
    idx_period = col(["圈購期間"], 6)

    meta = _build_code_meta()
    name_map = {c: v["name"] for c, v in meta.items()}
    cutoff = (TODAY - datetime.timedelta(days=90)).isoformat()

    results = []
    for row in rows[1:]:
        cells = row.find_all(["td", "th"])
        if len(cells) < 5:
            continue

        def cell(i: int) -> str:
            return cells[i].get_text(strip=True) if i < len(cells) else ""

        issue_type = cell(idx_type)
        if "轉換公司債" not in issue_type:
            continue

        legal_name  = cell(idx_name)
        underwriter = cell(idx_uw)
        period      = cell(idx_period)   # e.g. "2026/01/07~2026/01/09" (AD format)

        # 圈購起訖日
        bb_start = bb_end = ""
        if period:
            parts = period.replace("～", "~").split("~")
            bb_start = _parse_ad_slash(parts[0]) if len(parts) >= 1 else ""
            bb_end   = _parse_ad_slash(parts[1]) if len(parts) >= 2 else ""

        # 預估掛牌日：定價日（圈購結束後首個工作日）+ 7 天 → 順延至當週或下週五
        # 根據歷史觀察，台灣 CB 掛牌通常在定價後第一個可用週五
        listing_date = ""
        if bb_end:
            try:
                d = datetime.date.fromisoformat(bb_end)
                # 定價日 = 圈購結束後首個工作日
                pricing = d + datetime.timedelta(days=1)
                while pricing.weekday() >= 5:
                    pricing += datetime.timedelta(days=1)
                # 目標日 = 定價日 + 7 天，順延至最近的週五
                target = pricing + datetime.timedelta(days=7)
                days_to_fri = (4 - target.weekday()) % 7   # Friday = weekday 4
                listing_date = (target + datetime.timedelta(days=days_to_fri)).isoformat()
            except:
                pass

        # 超過 90 天前已掛牌者略過
        if listing_date and listing_date < cutoff:
            continue
        if not listing_date and bb_start and bb_start < cutoff:
            continue

        # 承銷股數 (張) → 億元（1張 = NT$100,000；1000張 = 1億）
        amount = None
        try:
            amount = round(float(cell(idx_shares).replace(",", "")) / 1000, 2)
        except:
            pass

        # CB 次別（由序號推算，格式 115001 → 序號年內第1次）
        serial = cell(idx_serial)
        cb_num = serial[3:] if len(serial) >= 4 else ""
        cb_series = f"第{int(cb_num)}次" if cb_num.isdigit() else ""

        # 比對股號
        match = _match_code(legal_name, name_map)
        code       = match[0] if match else ""
        short_name = match[1] if match else _clean_legal_name(legal_name)
        close_px   = meta.get(code, {}).get("price") if code else None
        market     = meta.get(code, {}).get("market", "") if code else ""

        results.append({
            "code":            code,
            "name":            short_name,
            "cbSeries":        cb_series,
            "filingDate":      bb_start,    # TWSA 無申報日，以圈購開始日代替
            "bookBuildDate":   bb_start,
            "listingDate":     listing_date,
            "amount":          amount,
            "conversionPrice": None,         # 定價後才確定，TWSA 不提供
            "closePrice":      close_px,
            "market":          market,
            "underwriter":     underwriter,
        })

    # 最近要掛牌的排最前面
    results.sort(key=lambda x: x["listingDate"] or "9999-12-31")
    log(f"  CB 詢圈：{len(results)} 筆")
    return results

# ── 公告（MOPS 每日重大訊息）───────────────────────────────────
def _format_mops_time(raw: str) -> str:
    s = str(raw).strip().zfill(6)
    if len(s) < 6 or not s.isdigit():
        return "--:--"
    return f"{s[:2]}:{s[2:4]}"

def fetch_announcements() -> list[dict]:
    """MOPS 每日重大訊息（上市 t187ap04_L + 上櫃 mopsfin_t187ap04_O）"""
    log("抓取 MOPS 重大訊息...")
    results = []

    sources = [
        ("https://openapi.twse.com.tw/v1/opendata/t187ap04_L", "公司代號", "公司名稱"),
        ("https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap04_O", "SecuritiesCompanyCode", "CompanyName"),
    ]
    for url, code_key, name_key in sources:
        data = fetch(url) or []
        for row in data:
            code = str(row.get(code_key, "")).strip()
            # TWSE 那份的欄位名稱帶了個尾隨空白："主旨 "
            subject = str(row.get("主旨") or row.get("主旨 ") or "").strip()
            if not code or not subject:
                continue
            results.append({
                "time":      _format_mops_time(row.get("發言時間", "")),
                "date":      roc_to_ad(row.get("發言日期", "")),
                "code":      code,
                "name":      str(row.get(name_key, "")).strip(),
                "type":      "重大訊息",
                "important": False,
                "content":   " ".join(subject.split()),
            })

    results.sort(key=lambda a: (a["date"], a["time"]), reverse=True)
    log(f"  重大訊息：{len(results)} 則")
    return results

# ── FSC 申報案件彙總表（轉換公司債）─────────────────────────────
def fetch_sfb_cb() -> list[dict]:
    log("抓取 FSC 申報案件 CB 資料（sfb.gov.tw）...")
    import re as _re, io as _io
    try:
        import openpyxl
    except ImportError:
        log("✗ openpyxl 未安裝，FSB CB 略過")
        return []

    # 動態找最新 115 年度申報案件彙總表 xlsx
    try:
        r = SESSION.get("https://www.sfb.gov.tw/ch/home.jsp?id=1016&parentpath=0,6,52", timeout=20)
        r.raise_for_status()
        html = r.text
    except Exception as e:
        log(f"✗ SFB 頁面抓取失敗 → {e}")
        global SFB_BLOCKED
        if "403" in str(e):   # 2026-12-18 起 HiNetCDN 對 Actions 回 403 FORBIDDEN；照規定不繞，健檢標原因（使用者 12-21 決定）
            SFB_BLOCKED = "金管會／證期局網站對 GitHub Actions 回 403（CDN 擋），照規定不繞過，保留最後一次成功的資料"
        return []

    roc_year = str(TODAY.year - 1911)
    # 檔名格式一直在變（115 年 10 月起變成 1151008v3.xlsx，連「申報案件彙總表」都不在檔名裡），
    # 改用連結的 title「115年度申報案件」定位；舊的檔名規則留作備援
    # 115 年 10 月 21 日起又改了：檔案變成舊版 .xls（1151021申報v1.xls），連結文字只寫「EXCEL」，
    # 年度標題放在同一列的另一格。所以先找「115年度申報案件」那一列裡的第一個試算表連結。
    matches = []
    i = html.find(roc_year + "年度申報案件")
    while i >= 0 and not matches:
        row = html[i: html.find("</tr>", i) if html.find("</tr>", i) > 0 else i + 3000]
        # 115 年 12 月起檔案改放 /newsfiles/file/（例：1151216申報v1_<uuid>.xls），舊的放 /userfiles/file/
        matches = _re.findall(r'href="(https://www\.fsc\.gov\.tw/(?:userfiles|newsfiles)/file/[^"]+?\.xlsx?)"', row)[:1]
        i = html.find(roc_year + "年度申報案件", i + 1)
    if not matches:
        matches = _re.findall(
            r'<a href="(https://www\.fsc\.gov\.tw/userfiles/file/[^"]+?\.xlsx)"[^>]*title="' + roc_year + r'年度申報案件',
            html,
        )
    if not matches:
        matches = _re.findall(
            r'https://www\.fsc\.gov\.tw/userfiles/file/' + roc_year + r'\d+'
            + r'%E7%94%B3%E5%A0%B1%E6%A1%88%E4%BB%B6%E5%BD%99%E7%B8%BD%E8%A1%A8[^"]*?\.xlsx',
            html,
        )
    if not matches:
        # 網頁又改版時留線索（2026-12-14 起找不到）：列出含「申報案件」的文字附近與所有試算表連結
        log(f"✗ 找不到 {roc_year}年度申報案件 Excel URL（頁面 {len(html)} 字）")
        for m in list(_re.finditer("申報案件", html))[:5]:
            log("  附近：" + " ".join(_re.sub(r"<[^>]+>", " ", html[max(0, m.start() - 150): m.start() + 250]).split())[:300])
        for u in _re.findall(r'href="([^"]+?\.(?:xlsx?|ods|csv|pdf))"', html, flags=_re.I)[:10]:
            log("  連結：" + u)
        return []

    excel_url = matches[-1]
    log(f"  Excel: {excel_url}")

    try:
        # 帶上來源頁、拿到網頁（不是 Excel）就等一下再試
        for attempt in range(3):
            r = SESSION.get(excel_url, timeout=30, headers={"Referer": "https://www.sfb.gov.tw/ch/home.jsp?id=1016&parentpath=0,6,52"})
            r.raise_for_status()
            if not r.content.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
                break
            log(f"  Excel 連結回傳網頁而不是檔案（第 {attempt + 1} 次），稍後重試")
            time.sleep(10 * (attempt + 1))
        if excel_url.lower().endswith(".xls"):  # 舊版 Excel 格式，openpyxl 讀不了
            import xlrd
            sh = xlrd.open_workbook(file_contents=r.content).sheet_by_index(0)
            rows = [sh.row_values(i) for i in range(3, sh.nrows)]
        else:
            rows = list(openpyxl.load_workbook(_io.BytesIO(r.content)).active.iter_rows(min_row=4, values_only=True))
    except Exception as e:
        log(f"✗ Excel 下載/解析失敗 → {e}")
        return []

    results = []
    for row in rows:
        if not row[5] or "轉換公司債" not in str(row[5]):
            continue
        code        = str(row[0]).strip() if row[0] else ""
        market      = str(row[1]).strip() if row[1] else ""
        status      = str(row[2]).strip() if row[2] else "審查中"
        name        = str(row[3]).strip() if row[3] else ""
        underwriter = str(row[4]).strip() if row[4] else None
        cb_type     = str(row[5]).strip() if row[5] else ""
        amount_raw  = row[6]
        currency    = str(row[7]).strip() if row[7] else "台幣"
        filing_date    = roc_to_ad(str(row[9]))  if row[9]  else None
        effective_date = roc_to_ad(str(row[13])) if row[13] else None
        withdraw_date  = roc_to_ad(str(row[15])) if row[15] else None

        # 金額：台幣→億元，外幣→百萬元
        amount_b = None
        if amount_raw:
            try:
                v = float(str(amount_raw).replace(",", ""))
                amount_b = round(v / (1e8 if currency == "台幣" else 1e6), 1)
            except Exception:
                pass

        results.append({
            "code":          code,
            "name":          name,
            "market":        market,
            "status":        status,
            "cbType":        cb_type,
            "amount":        amount_b,
            "currency":      currency,
            "filingDate":    filing_date,
            "effectiveDate": effective_date,
            "withdrawDate":  withdraw_date,
            "underwriter":   underwriter,
        })

    log(f"  FSC CB：{len(results)} 筆")
    return results

# ── 統計戰報：每日快照累積成歷史序列 ─────────────────────────
HISTORY_MAX_DAYS = 30

def update_market_history(market: dict, sectors: list[dict]) -> list[dict]:
    path = JSS_DATA_DIR / "market-history.json"
    try:
        history = json.loads(path.read_text(encoding="utf-8")).get("data", [])
    except Exception:
        history = []

    top_sectors = sorted(sectors, key=lambda s: s.get("count", 0), reverse=True)[:5]
    entry = {
        "date":         TODAY_AD,
        "limitUpCount": market["limitUpCount"],
        "marketMood":   market["marketMood"],
        "taiexChange":  market["taiexChange"],
        "topSectors":   [{"name": s["name"], "count": s["count"]} for s in top_sectors],
    }

    history = [h for h in history if h.get("date") != TODAY_AD and _is_trading_day(h.get("date", ""))]
    history.append(entry)
    history.sort(key=lambda h: h["date"])
    history = history[-HISTORY_MAX_DAYS:]

    save("market-history.json", {"date": TODAY_AD, "data": history})
    return history

# ── 主流程 ──────────────────────────────────────────────────
def main():
    log(f"=== JSS 資料抓取開始 {TODAY_AD} ===")
    log(f"輸出目錄：{JSS_DATA_DIR}")

    sector_map    = build_sector_map()
    insti_map     = fetch_institutional()
    all_stocks    = fetch_all_stocks(sector_map, insti_map)
    limit_stocks  = filter_limit_up(all_stocks)
    sector_stocks = build_sector_stocks(all_stocks)
    sectors       = summarize_sectors(limit_stocks)

    # 同一交易日重跑時沿用已產生的漲停原因，只替新增的漲停股問 Claude
    reasons: dict[str, str] = {}
    try:
        prev = json.loads((JSS_DATA_DIR / "limit-up.json").read_text(encoding="utf-8"))
        if prev.get("date") == TODAY_AD:
            reasons = {s["code"]: s["reason"] for s in prev.get("data", []) if s.get("reason")}
    except (OSError, ValueError):
        pass
    todo = [s for s in limit_stocks if s["code"] not in reasons]
    if todo:
        reasons.update(fetch_limit_up_reasons(todo))
    # Claude 沒額度或失敗時，改用新聞標題關鍵字歸納（不需要 AI）
    todo = [s for s in limit_stocks if s["code"] not in reasons]
    if todo:
        reasons.update(fetch_limit_up_reasons_rules(todo))
    # 還是沒有的：同產業今天有 2 檔以上漲停 → 族群同步漲停
    from collections import Counter
    sec_n = Counter(s.get("sector") for s in limit_stocks if s.get("sector"))
    for s in limit_stocks:
        if s["code"] not in reasons and s.get("sector") not in ("其他", "") and sec_n.get(s.get("sector"), 0) >= 2:
            reasons[s["code"]] = f"{s['sector']}族群同步漲停（{sec_n[s['sector']]} 檔）"
    for s in limit_stocks:
        if s["code"] in reasons:
            s["reason"] = reasons[s["code"]]
    market        = fetch_market_summary(len(limit_stocks), len(sectors))
    notice        = fetch_notice_stocks()
    disposition   = fetch_disposition_stocks()
    cb_issuances  = fetch_cb_issuances()
    sfb_cb        = fetch_sfb_cb()
    announcements = fetch_announcements()
    sector_perf   = fetch_sector_performance()

    market["noticeCount"]       = len(notice)
    market["dispositionCount"]  = len(disposition)
    market["announcementCount"] = len(announcements)
    stale = bool(STALE_MARKETS)
    if stale:
        # 交易所全市場報價還是前一天的：漲停股、漲停族群、族群成分股、漲停家數都會是錯的 → 這幾個檔這次不寫，等下一次排程
        log(f"⚠ {'、'.join(STALE_MARKETS)}報價不是今天的資料：漲停／族群／大盤摘要這次不更新（保留上一次）")
        market_history = []
    else:
        market_history = update_market_history(market, sectors)

    # ── 寫檔 ──
    if not stale:
        save("limit-up.json",      {"date": TODAY_AD, "data": limit_stocks})
        # 漲停原因存歷史（limit-up.json 每天覆寫）：給漲停隔日黑K 模型以後回測「題材／財報／純技術」的差別
        try:
            arc = JSS_DATA_DIR / "research" / "limitup_reason" / f"{TODAY_AD[:4]}.json"
            arc.parent.mkdir(parents=True, exist_ok=True)
            h = json.loads(arc.read_text(encoding="utf-8")) if arc.exists() else {}
            h[TODAY_AD] = {s_["code"]: s_.get("reason") or "" for s_ in limit_stocks}
            arc.write_text(json.dumps(h, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        except (OSError, ValueError) as e:
            log(f"✗ 漲停原因存檔失敗：{e}")
        save("sectors.json",       {"date": TODAY_AD, "data": sectors})
        save("market-summary.json", market)
    save("notice.json",        {"date": TODAY_AD, "data": notice})
    save("disposition.json",   {"date": TODAY_AD, "data": disposition})
    cb_issuances = save_guarded("cb-watch.json", cb_issuances)
    # 金管會網站偶爾對 GitHub 的機器回網頁而不是 Excel；這份是輔助資料，抓不到就沿用舊的、不讓整個排程失敗
    sfb_cb       = save_guarded("sfb-cb.json",   sfb_cb, critical=False)
    _mark_sfb_blocked()
    save("announcements.json", {"date": TODAY_AD, "data": announcements})
    # 類股指數抓不到（證交所連線失敗）時保留上一次的資料，不要用空的蓋掉（網站族群強弱會變成 0 個族群）
    sector_perf  = save_guarded("sector-performance.json", sector_perf, critical=False)
    if not stale:
        save("sector-stocks.json", {"date": TODAY_AD, "data": sector_stocks})
    save("last-updated.json",  {"updatedAt": datetime.datetime.utcnow().isoformat() + "Z", "date": TODAY_AD})

    log(f"=== 完成 ===")
    log(f"  漲停：{len(limit_stocks)} 檔 | 族群：{len(sectors)} 個 | 注意：{len(notice)} 檔 | 處置：{len(disposition)} 檔 | CB詢圈：{len(cb_issuances)} 筆 | 統計戰報歷史：{len(market_history)} 天")

    if HAD_CRITICAL_FAILURE:
        log("=== 有抓取異常，結束時回傳失敗（讓 Actions 顯示紅叉並寄通知信）===")
        sys.exit(1)

if __name__ == "__main__":
    main()
