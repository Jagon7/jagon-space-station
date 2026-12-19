"""一次性：看 MoneyDJ ETF 全部持股頁的結構（只讀公開頁面）。"""
import re
import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}


def main():
    for c in ["00878", "00400A"]:
        r = requests.get(f"https://www.moneydj.com/ETF/X/Basic/Basic0007B.xdjhtm?etfId={c}.TW", headers=UA, timeout=30)
        r.encoding = "utf-8"
        t = r.text
        print(c, r.status_code, len(t))
        for m in re.finditer(r"日期", t):
            print("  日期附近:", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t[max(0, m.start() - 150): m.end() + 150])))
        i = t.find("2330.TW") if "2330.TW" in t else t.find(".TW)")
        print("  表格片段:", re.sub(r"\s+", " ", t[max(0, i - 1500): i + 1500]))
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", t, flags=re.S)
        cells = [[re.sub(r"<[^>]+>|\s+", " ", x).strip() for x in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)] for row in rows]
        cells = [x for x in cells if any(".TW" in y for y in x)]
        print("  股票列數:", len(cells))
        for x in cells[:3] + cells[-2:]:
            print("   ", x)


if __name__ == "__main__":
    main()
