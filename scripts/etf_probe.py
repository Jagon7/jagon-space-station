"""一次性：檢查國泰 ETF 持股的其他公開來源（只看回應，不繞任何防護）。"""
import re
import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
CODES = ["00878", "00881", "00922", "00701", "00400A"]
URLS = [
    ("國泰 API", "https://cwapi.cathaysite.com.tw/api/ETF/GetETFList?FundType=&PerPageCount=10&status=1"),
    ("國泰官網", "https://www.cathaysite.com.tw/"),
    ("國泰 ETF 專區", "https://www.cathaysite.com.tw/ETF/detail/EDH"),
] + [(f"MoneyDJ {c}", f"https://www.moneydj.com/ETF/X/Basic/Basic0007B.xdjhtm?etfId={c}.TW") for c in CODES] + [
    ("Yahoo 00878", "https://tw.stock.yahoo.com/quote/00878.TW/holding"),
    ("證交所 e添富", "https://www.twse.com.tw/zh/ETFortune/etfInfo/00878"),
]


def main():
    for label, url in URLS:
        try:
            r = requests.get(url, headers=UA, timeout=30)
            t = r.text
            date = re.findall(r"資料日期[^0-9]{0,40}(\d{4}/\d{1,2}/\d{1,2})", t)
            rows = len(re.findall(r"etfid=|stkid=|\.TW['\"]", t, flags=re.I))
            akamai = "Access Denied" in t[:2000]
            print(f"{label}: HTTP {r.status_code} server={r.headers.get('server')} len={len(t)} "
                  f"資料日期={date[:2]} 股票連結數={rows} AccessDenied={akamai}")
            if label.startswith("MoneyDJ") and r.ok:
                names = re.findall(r"<td[^>]*class=\"col05\"[^>]*>(?:<a[^>]*>)?([^<]{2,20})<", t)
                print("   前幾檔:", names[:8])
        except Exception as e:
            print(f"{label}: 失敗 {type(e).__name__} {e}")


if __name__ == "__main__":
    main()
