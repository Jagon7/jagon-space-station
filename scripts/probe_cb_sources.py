"""一次性探測（2026-12-21）：金管會證期局申報案件頁對 Actions 回 403，看有沒有其他公開來源可當 CB 申報案件備援。
只做 GET、印狀態碼與開頭文字，不繞過任何阻擋。"""
import re
import requests

H = {"User-Agent": "Mozilla/5.0 (jagon-space-station data check)"}
URLS = [
    "https://www.sfb.gov.tw/ch/home.jsp?id=1016&parentpath=0,6,52",
    "https://www.sfb.gov.tw/ch/index.jsp",
    "https://www.fsc.gov.tw/ch/index.jsp",
    "https://www.fsc.gov.tw/newsfiles/file/1151218申報案件彙總表_c53363a4-16e2-4b90-b661-bbe5d42ce601.xls",
]


def show(u, r):
    body = r.content[:3000]
    txt = " ".join(re.sub(r"<[^>]+>", " ", body.decode("utf-8", "ignore")).split())[:240]
    print(f"{r.status_code} {r.headers.get('content-type', '')} {r.headers.get('server', '')} {len(r.content)}B  {u}\n    {txt}")


for u in URLS:
    try:
        show(u, requests.get(u, headers=H, timeout=30))
    except Exception as e:
        print(f"ERR {u} → {e}")

# 證交所／櫃買 OpenAPI：找跟轉換公司債有關的端點
for sw in ("https://openapi.twse.com.tw/v1/swagger.json", "https://www.tpex.org.tw/openapi/swagger.json"):
    try:
        j = requests.get(sw, headers=H, timeout=30).json()
        for p, v in j.get("paths", {}).items():
            s = str(v)
            if any(k in s for k in ("轉換公司債", "可轉債", "公司債", "募集", "申報")):
                print("API", sw.split("/")[2], p, re.findall(r"'summary': '([^']+)'", s)[:1])
    except Exception as e:
        print(f"ERR {sw} → {e}")
