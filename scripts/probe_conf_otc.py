"""一次性探測：觀測站法說會月表 上市／上櫃 2026-12、2027-01 各回幾列（只讀）"""
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_fundamentals as F  # noqa: E402

for y, m in ((2026, 12), (2027, 1), (2027, 2)):
    for mk in ("sii", "otc"):
        for yr in (str(y - 1911),):
            try:
                p = F.ajax("ajax_t100sb02_1", {"TYPEK": mk, "year": yr, "month": f"{m:02d}"})
            except RuntimeError as e:
                print(y, m, mk, "失敗", e)
                continue
            rows = [F.cells(tr) for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", p, re.S)]
            ok = [c for c in rows if len(c) >= 6 and re.fullmatch(r"\d{4}[A-Z]?", c[0])]
            txt = re.sub(r"<[^>]+>", " ", p)
            print(y, m, mk, "長度", len(p), "列", len(rows), "法說", len(ok), "樣本", ok[:2], "文字", re.sub(r"\s+", " ", txt)[:200])
