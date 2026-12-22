"""一次性探測（2026-12-22）第 2 輪：Yahoo 選擇權鏈（標準 cookie＋crumb 流程，同 yfinance）、OCC 每檔未平倉／成交量公開查詢"""
import time
import requests

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}


def t(label, fn):
    t0 = time.time()
    try:
        print(f"== {label}: {fn()}  ({time.time() - t0:.1f}s)")
    except Exception as e:
        print(f"== {label}: ERR {type(e).__name__} {str(e)[:150]}  ({time.time() - t0:.1f}s)")


S = requests.Session()
S.headers.update(UA)


def yahoo():
    S.get("https://fc.yahoo.com", timeout=20, allow_redirects=True)
    crumb = S.get("https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=20).text
    if not crumb or "<" in crumb:
        return f"拿不到 crumb：{crumb[:80]}"
    r = S.get("https://query2.finance.yahoo.com/v7/finance/options/NVDA", params={"crumb": crumb}, timeout=30)
    if r.status_code != 200:
        return f"{r.status_code} {r.text[:100]}"
    res = r.json()["optionChain"]["result"][0]
    exps = res.get("expirationDates", [])
    o = res["options"][0]
    c = o["calls"]
    vol = sum(x.get("volume") or 0 for x in c + o["puts"])
    # 第二個到期日
    r2 = S.get("https://query2.finance.yahoo.com/v7/finance/options/NVDA", params={"crumb": crumb, "date": exps[-1]}, timeout=30)
    n2 = len(r2.json()["optionChain"]["result"][0]["options"][0]["calls"]) if r2.status_code == 200 else r2.status_code
    lt = max(x.get("lastTradeDate") or 0 for x in c)
    return (f"200 到期日 {len(exps)} 個（每個到期日要各抓一次）；最近到期 calls {len(c)} puts {len(o['puts'])} 量 {vol:,}；"
            f"最遠到期 calls {n2}；最新成交時間 {time.strftime('%Y-%m-%d %H:%M', time.gmtime(lt))} UTC；欄位 {sorted(c[0])}")


def occ_oi():
    r = requests.get("https://marketdata.theocc.com/series-search", params={"symbolType": "U", "symbol": "NVDA"}, headers=UA, timeout=30)
    lines = r.text.splitlines()
    return f"{r.status_code} {len(lines)} 行；開頭 {' | '.join(lines[:8])[:400]}"


def occ_vol():
    r = requests.get("https://marketdata.theocc.com/volume-query", params={"reportDate": "20261221", "format": "csv", "volumeQueryType": "O", "symbolType": "U", "symbol": "NVDA", "reportType": "D", "accountType": "ALL", "productKind": "ALL", "porc": "BOTH"}, headers=UA, timeout=30)
    return f"{r.status_code} {r.text[:400]}"


t("Yahoo（crumb）", yahoo)
t("OCC 未平倉 series-search", occ_oi)
t("OCC 成交量 volume-query", occ_vol)
