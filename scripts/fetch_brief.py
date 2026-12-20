#!/usr/bin/env python3
"""
每日重要資訊快報（2026-12-20 使用者要求）→ data/intel/brief.json

抓最近一天的重要新聞，依標題關鍵字分類：
  coop    國際大廠合作案（標題要提到 BIG 名單裡的公司＋合作／結盟／簽約／訂單／投資／併購）
  capex   資本支出上修下修、擴產蓋廠
  policy  各國政府重要政策（關稅、出口管制、補貼、法案、央行利率…）
  guide   財測／營運展望上修下修
  （目標價調升調降直接用 fetch_intel.py 解析好的 data/intel/reports.json，不在這裡抓）

資料來源（都是公開免費新聞，只抓標題、來源、時間、連結，不抓付費內文）：
  Google 新聞 RSS（zh-TW，when:1d）：經濟日報、工商時報、鉅亨、MoneyDJ、科技新報、中央社…
  鉅亨網新聞列表 API（台股、國際股、頭條、總經）
同一件事多家媒體報導 → 標題相似（same_event）的合併成一則，記下幾家報導（越多家越重要）。
保留 30 天。用法：python scripts/fetch_brief.py
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_intel import names_in, stock_names  # noqa: E402

DATA_DIR = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OUT = DATA_DIR / "intel" / "brief.json"
TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
S = requests.Session()
S.headers.update({"User-Agent": UA})
KEEP_DAYS = 30
WINDOW_H = 36   # 每次抓最近 36 小時（排程會延後，多抓一點；重複的用 id 去掉）

# 國際大科技廠與台灣權值大廠（標題提到才算「大廠合作案」）。左邊是顯示名，右邊是標題裡可能的寫法
BIG = {
    "NVIDIA": r"輝達|NVIDIA|Nvidia|英偉達", "微軟": r"微軟|Microsoft", "Google": r"Google|谷歌|Alphabet|Gemini",
    "Amazon": r"亞馬遜|Amazon|AWS", "Meta": r"(?<![A-Za-z])Meta(?![A-Za-z])|臉書", "Apple": r"蘋果|Apple|iPhone", "OpenAI": r"OpenAI|ChatGPT",
    "Anthropic": r"Anthropic", "xAI": r"(?<![A-Za-z])xAI(?![A-Za-z])", "Tesla": r"特斯拉|Tesla|馬斯克", "Oracle": r"甲骨文|Oracle",
    "AMD": r"超微(?!電腦)|(?<![A-Za-z])AMD(?![A-Za-z])", "Broadcom": r"博通|Broadcom", "Intel": r"英特爾|Intel", "Qualcomm": r"高通|Qualcomm",
    "Micron": r"美光|Micron", "Samsung": r"三星|Samsung", "SK 海力士": r"海力士|SK hynix", "Arm": r"安謀|(?<![A-Za-z])Arm(?![A-Za-z])",
    "軟銀": r"軟銀|SoftBank", "Dell": r"戴爾|Dell", "Supermicro": r"美超微|超微電腦|Supermicro", "CoreWeave": r"CoreWeave",
    "台積電": r"台積電|TSMC", "鴻海": r"鴻海|富士康", "聯發科": r"聯發科", "ASML": r"艾司摩爾|ASML", "Cisco": r"思科|Cisco",
    "IBM": r"(?<![A-Za-z])IBM(?![A-Za-z])", "Sony": r"索尼|Sony", "Toyota": r"豐田|Toyota", "華為": r"華為", "小米": r"小米", "字節跳動": r"字節跳動|TikTok",
    "阿里巴巴": r"阿里巴巴|阿里雲", "騰訊": r"騰訊", "Palantir": r"Palantir", "Salesforce": r"Salesforce",
}
BIG_RE = {k: re.compile(v) for k, v in BIG.items()}

CATS = {
    "coop": re.compile(r"合作|結盟|聯盟|攜手|聯手|簽約|簽署|簽下|合約|協議|大單|訂單|夥伴|入股|注資|投資\s*\d|收購|併購|合資|策略投資|拿下|打入|供應鏈"),
    "capex": re.compile(r"資本支出|資本開支|[Cc]apex|CAPEX|擴產|蓋廠|設廠|建廠|新廠|擴廠|投資.{0,6}(?:億|兆)|資料中心.{0,8}(?:億|兆)"),
    "policy": re.compile(r"關稅|出口管制|管制|禁令|制裁|實體清單|補貼|補助|法案|行政命令|晶片法|232|301|反傾銷|政府|國會|"
                         r"商務部|白宮|川普|央行|聯準會|Fed|降息|升息|利率決策|貨幣政策|經濟部|國發會|金管會|歐盟|政策"),
    "guide": re.compile(r"財測|財報預測|營運展望|展望.{0,4}(?:上修|下修|調升|調降|樂觀|保守)|(?:上修|下修|調升|調降).{0,6}(?:營收|獲利|EPS)預"),
}
CAT_NAME = {"coop": "大廠合作案", "capex": "資本支出", "policy": "政府政策", "guide": "財測／展望"}
UP = re.compile(r"上修|上調|調升|調高|提高|加碼|擴大|增加|翻倍|創新高|大增|追加|樂觀|擴產|加速")
DOWN = re.compile(r"下修|下調|調降|調低|削減|縮減|減少|砍|暫停|延後|喊卡|取消|保守|放緩|撤")
AMT = re.compile(r"\d[\d,.]*\s*(?:億|兆|萬)|\$?\d[\d,.]*\s*(?:billion|bn|B\b)")
# 綜合報導、影音、行事曆、行情盤勢這類不是單一事件
JUNK = re.compile(r"要聞|懶人包|一週|一周|本週|本周|下週|盤前|盤後|早報|晚報|新聞摘要|直播|影音|影片|Podcast|podcast|行事曆|"
                  r"收盤|開盤|盤中|台股.{0,4}(?:漲|跌|收)|美股.{0,4}(?:漲|跌|收)|期貨|ETF.{0,6}(?:配息|除息)|口袋名單|存股|"
                  r"禪師|吸金|詐騙|詐欺|健走|嘉年華|電影|影集|遊戲|電玩|房屋|房貸|換屋|市場.{0,6}(?:成長|規模|展望).{0,6}20\d\d|至20\d\d年|"
                  r"新聞與統計|每日財經早餐|新聞事件整理|書劍集|"
                  r"\?|？|嗎")

# Google 新聞查詢（zh-TW、最近一天）；每組會依標題再分類，所以查詢只是撈候選
_BIG_Q = [("輝達", "微軟", "Google", "亞馬遜"), ("Meta", "蘋果", "OpenAI", "特斯拉"), ("台積電", "博通", "超微", "甲骨文"),
          ("三星", "英特爾", "美光", "高通"), ("軟銀", "鴻海", "Anthropic", "CoreWeave")]
GN_QUERIES = (
    [f"({' OR '.join(g)}) (合作 OR 結盟 OR 攜手 OR 簽約 OR 訂單 OR 收購 OR 投資)" for g in _BIG_Q]
    + ["資本支出 (上修 OR 下修 OR 調高 OR 調降 OR 提高 OR 增加 OR 削減)", "資本支出 (億美元 OR 兆)", "capex 雲端 資本支出",
       "(擴產 OR 蓋廠 OR 建廠) (億 OR 兆) 半導體"]
    + ["(關稅 OR 出口管制 OR 實體清單) 晶片", "川普 (行政命令 OR 關稅 OR 政策)", "(商務部 OR 白宮) 半導體 政策",
       "中國 (政策 OR 禁令 OR 補貼) 半導體", "(歐盟 OR 日本 OR 南韓) 政府 (補貼 OR 法案 OR 政策) 產業",
       "(行政院 OR 經濟部 OR 金管會 OR 國發會) 政策 產業", "(聯準會 OR 央行) 利率 決議"]
    + ["財測 (上修 OR 下修 OR 調升 OR 調降)", "營運展望 (上修 OR 下修 OR 樂觀 OR 保守)"]
)
CNYES_CATS = ("headline", "tw_stock", "wd_stock", "us_stock", "tw_macro", "wd_macro")


def log(msg):
    print(f"[{datetime.now(TPE):%H:%M:%S}] {msg}", flush=True)


def load(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def clean(t: str) -> str:
    """去掉「討論牆 |」前綴、《》【】標籤、「 | 媒體名」尾巴"""
    t = re.sub(r"^討論牆\s*[|｜]\s*", "", t)
    return re.sub(r"《[^》]*》|【[^】]*】|\s[|｜].*$|\s-\s[^-]*$", "", t).strip()


def grams(t: str) -> set[str]:
    s = re.sub(r"[\s\W_]+", "", clean(t)).lower()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def nums(t: str) -> set[str]:
    return {n for n in re.findall(r"\d+(?:\.\d+)?", clean(t).replace(",", "")) if len(n) >= 2 and not re.fullmatch(r"20\d\d", n)}


def same_event(a: str, b: str) -> bool:
    """兩個標題講同一件事：字詞（兩字一組）重疊 ≥ 40%，或重疊 ≥ 20% 且有同一個數字（例：「47 個實體」）"""
    A, B = grams(a), grams(b)
    if not A or not B:
        return False
    ov = len(A & B) / min(len(A), len(B))
    return ov >= 0.4 or (ov >= 0.2 and bool(nums(a) & nums(b)))


def absorb(dst: dict, src: dict) -> None:
    for k in ("srcs", "urls", "titles"):
        for v in src.get(k) or ([src["title"]] if k == "titles" else []):
            if v not in dst.setdefault(k, [dst["title"]] if k == "titles" else []):
                dst[k].append(v)
    dst["urls"] = dst["urls"][-5:]
    dst["titles"] = dst["titles"][:8]
    dst["big"] = sorted(set(dst.get("big") or []) | set(src.get("big") or []))
    dst["codes"] = sorted(set(dst.get("codes") or []) | set(src.get("codes") or []))
    dst["amt"] = dst.get("amt") or src.get("amt")
    dst["dir"] = dst.get("dir") or src.get("dir", 0)


def consolidate(items: list[dict]) -> int:
    """同分類、48 小時內、同一件事的合併成一則（保留最早那則的標題與時間）"""
    out: list[dict] = []
    n = 0
    for x in sorted(items, key=lambda x: x["t"]):
        twin = next((y for y in out if y["cat"] == x["cat"] and x["t"] - y["t"] < 48 * 3600
                     and any(same_event(t, u) for t in y.get("titles", [y["title"]]) for u in x.get("titles", [x["title"]]))), None)
        if twin:
            absorb(twin, x)
            n += 1
        else:
            out.append(x)
    items[:] = out
    return n


def classify(title: str) -> tuple[str | None, list[str]]:
    """標題 → (分類, 提到的大廠)。一則只歸一類：兩家大廠合作 > 政策 > 資本支出 > 財測 > 合作（合作要有大廠）"""
    if JUNK.search(title):
        return None, []
    big = [k for k, r in BIG_RE.items() if r.search(title)]
    # 兩家以上大廠＋合作字眼（例：微軟與 OpenAI 簽約投資 135 億）→ 合作案優先
    if len(big) >= 2 and CATS["coop"].search(title) and not re.search(r"資本支出|資本開支|[Cc]apex|關稅|出口管制|禁令|制裁", title):
        return "coop", big
    for cat in ("policy", "capex", "guide"):
        if CATS[cat].search(title):
            # 「政府」「政策」太泛：沒有其他政策字眼時，要有大廠或產業字才算
            if cat == "policy" and not re.search(r"關稅|管制|禁令|制裁|實體清單|補貼|補助|法案|行政命令|晶片法|232|301|反傾銷|央行|聯準會|Fed|降息|升息|利率", title) \
                    and not (big or re.search(r"半導體|晶片|AI|產業|電動車|能源|電力|稅", title)):
                continue
            return cat, big
    if big and CATS["coop"].search(title):
        return "coop", big
    return None, big


def direction(title: str) -> int:
    u, d = bool(UP.search(title)), bool(DOWN.search(title))
    return 1 if u and not d else -1 if d and not u else 0


def google(q: str) -> list[dict]:
    try:
        r = S.get("https://news.google.com/rss/search", params={"q": q + " when:1d", "hl": "zh-TW", "gl": "TW", "ceid": "TW:zh-Hant"}, timeout=30)
        r.raise_for_status()
    except requests.RequestException as e:
        log(f"  ✗ Google 新聞「{q}」：{e}")
        return []
    out = []
    for it in re.findall(r"<item>(.*?)</item>", r.text, re.S):
        title = html.unescape((re.search(r"<title>(.*?)</title>", it, re.S) or [None, ""])[1]).strip()
        link = html.unescape((re.search(r"<link>(.*?)</link>", it, re.S) or [None, ""])[1]).strip()
        pub = (re.search(r"<pubDate>(.*?)</pubDate>", it) or [None, ""])[1]
        src = html.unescape((re.search(r"<source[^>]*>(.*?)</source>", it, re.S) or [None, ""])[1]).strip()
        head, sep, tail = title.rpartition(" - ")
        if sep and (not src or tail.strip() == src):
            title, src = head.strip(), src or tail.strip()
        try:
            t = parsedate_to_datetime(pub).timestamp()
        except (TypeError, ValueError):
            continue
        out.append({"t": t, "title": title, "src": src or "Google 新聞", "url": link})
    return out


def cnyes(cat: str, pages: int = 4) -> list[dict]:
    out = []
    for p in range(1, pages + 1):
        try:
            r = S.get(f"https://api.cnyes.com/media/api/v1/newslist/category/{cat}", params={"limit": 30, "page": p}, timeout=30)
            items = ((r.json() or {}).get("items") or {}).get("data") or [] if r.status_code == 200 else []
        except (requests.RequestException, ValueError):
            items = []
        if not items:
            if p == 1:
                log(f"  ✗ 鉅亨 {cat} 沒有資料")
            break
        for it in items:
            out.append({"t": float(it.get("publishAt") or 0), "title": (it.get("title") or "").strip(), "src": "鉅亨網",
                        "url": f"https://news.cnyes.com/news/id/{it.get('newsId')}"})
        if items and float(items[-1].get("publishAt") or 0) < time.time() - WINDOW_H * 3600:
            break
        time.sleep(0.5)
    return out


def main() -> int:
    now = time.time()
    raw: list[dict] = []
    for q in GN_QUERIES:
        got = google(q)
        log(f"Google「{q}」{len(got)} 則")
        raw += got
        time.sleep(1)
    for c in CNYES_CATS:
        got = cnyes(c)
        log(f"鉅亨 {c} {len(got)} 則")
        raw += got
    names = stock_names()
    by_len = sorted(((n, c) for n, c in names.items() if len(n) >= 2), key=lambda kv: -len(kv[0]))

    doc = load(OUT, {"items": []})
    items: list[dict] = doc.get("items") or []
    seen_urls = {u for x in items for u in x.get("urls", [x.get("url")])}
    added = merged = 0
    for r in sorted(raw, key=lambda x: x["t"]):
        if not r["title"] or r["t"] < now - WINDOW_H * 3600 or r["t"] > now + 600 or r["url"] in seen_urls:
            continue
        cat, big = classify(r["title"])
        if not cat:
            continue
        seen_urls.add(r["url"])
        d = datetime.fromtimestamp(r["t"], TPE)
        items.append({
            "id": hashlib.md5(r["url"].encode()).hexdigest()[:12], "t": int(r["t"]), "date": d.date().isoformat(),
            "time": d.strftime("%H:%M"), "cat": cat, "title": clean(r["title"]) or r["title"], "titles": [r["title"]],
            "srcs": [r["src"]], "url": r["url"], "urls": [r["url"]],
            "big": big, "codes": sorted(names_in(r["title"], by_len)), "dir": direction(r["title"]), "amt": bool(AMT.search(r["title"])),
        })
        added += 1
    # 舊資料照最新規則重新分類（規則改了也會套用），不再符合的拿掉
    keep = []
    for x in items:
        x["title"] = clean(x["title"]) or x["title"]
        cat, big = classify(x["title"])
        if cat:
            x["cat"], x["big"] = cat, sorted(set(big) | (set(x.get("big") or []) if cat == x["cat"] else set()))
            keep.append(x)
    items = keep
    merged += consolidate(items)
    cutoff = now - KEEP_DAYS * 86400
    items = sorted((x for x in items if x["t"] >= cutoff), key=lambda x: x["t"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "items": items},
                              ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    by = {c: sum(1 for x in items if x["cat"] == c and x["t"] >= now - 86400) for c in CAT_NAME}
    log(f"新增 {added} 則、合併 {merged} 則；最近 24 小時：" + "、".join(f"{CAT_NAME[c]} {n}" for c, n in by.items()))
    if not raw:
        log("兩個來源都沒抓到任何新聞")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
