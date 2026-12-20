"""
每日重要資訊快報 → public/data/intel/brief.json（網站 /brief），推播（notify.py --brief-alert）共用 digest()

來源：
  data/intel/brief.json    fetch_brief.py：大廠合作案、資本支出、政府政策、財測／展望（新聞標題分類）
  data/intel/reports.json  fetch_intel.py：券商目標價（調升／調降／首次）
重要性分數（排序用，不是交易訊號）：
  報導家數（最多算 6）+ 1.5×提到的大廠數 + 有金額 1 + 有上修／下修方向 0.5 + 有對應台股 0.5
特別重要（urgent()）→ notify.py --brief-urgent 即時推（brief-urgent.yml 每 30 分鐘）
"""
from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPE = timezone(timedelta(hours=8))
CATS = [("coop", "大廠合作案"), ("capex", "資本支出"), ("policy", "政府政策"), ("guide", "財測／展望"), ("target", "券商目標價")]
WEB_DAYS = 14


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def score(x: dict) -> float:
    return round(min(len(x.get("srcs") or [1]), 6) + 1.5 * len(x.get("big") or []) + (1 if x.get("amt") else 0)
                 + (0.5 if x.get("dir") else 0) + (0.5 if x.get("codes") else 0), 1)


STRONG = re.compile(r"關稅|出口管制|實體清單|禁令|制裁|降息|升息|利率決策|晶片法|行政命令|資本支出|財測|停產|斷供|罷工|地震|戰爭|開戰|停火")


def urgent(x: dict) -> bool:
    """特別重要、可能影響股市 → 即時推（2026-12-20 使用者要求）：
    重要性 ≥ 6（例：3 家以上報導＋兩家大廠＋有金額），或 3 家以上媒體報導、標題有強烈字眼（關稅、出口管制、降息、資本支出、財測…）且提到大廠或台股"""
    sc = score(x)
    n = len(x.get("srcs") or [])
    return sc >= 6 or (n >= 3 and bool(STRONG.search(x.get("title", ""))) and bool(x.get("big") or x.get("codes")))


def _news(x: dict, names: dict) -> dict:
    return {"id": x["id"], "date": x["date"], "time": x.get("time", ""), "t": x["t"], "title": x["title"], "srcs": x.get("srcs") or [],
            "url": x.get("url"), "big": x.get("big") or [], "codes": [[c, names.get(c, "")] for c in x.get("codes") or []],
            "dir": x.get("dir", 0), "score": score(x), "urgent": urgent(x)}


def _targets(data_dir: Path, since: str) -> list[dict]:
    """券商目標價：since 之後（含）。prev 沒寫的算「首次／未註明」"""
    out, seen = [], set()
    for r in (_load(data_dir / "intel" / "reports.json", {}) or {}).get("items") or []:
        if r.get("date", "") < since or r.get("target") is None:
            continue
        k = (r["date"], r["code"], r.get("broker"), r["target"], r.get("prev"))   # 同一份報告不同媒體轉述
        if k in seen:
            continue
        seen.add(k)
        prev, tgt = r.get("prev"), r["target"]
        chg = None if not prev else round((tgt - prev) / prev * 100, 1)
        out.append({"id": r["id"], "date": r["date"], "code": r["code"], "name": r.get("name", ""), "broker": r.get("broker", ""),
                    "rating": r.get("rating"), "target": tgt, "prev": prev, "chg": chg, "kind": r.get("kind", "broker"),
                    "title": r.get("title", ""), "url": r.get("url")})
    # 有調升調降的排前面（幅度大的先），再來首次／未註明
    return sorted(out, key=lambda r: (r["date"], r["chg"] is not None and r["chg"] != 0, abs(r["chg"] or 0)), reverse=True)


def _names(data_dir: Path) -> dict:
    files = sorted((data_dir / "daily").glob("20*.json"))
    q = (_load(files[-1], {}) or {}).get("q", {}) if files else {}
    return {c: v[0] for c, v in q.items()}


def digest(data_dir: Path, hours: int = 24, now: float | None = None) -> dict:
    """最近 hours 小時的快報：{cat: [項目…]}，新聞照分數排，目標價只取有調升／調降的（首次另計數）"""
    now = now or time.time()
    names = _names(data_dir)
    src = _load(data_dir / "intel" / "brief.json", {}) or {}
    out = {c: [] for c, _ in CATS}
    for x in src.get("items") or []:
        if now - hours * 3600 <= x["t"] <= now + 600 and x.get("cat") in out:
            out[x["cat"]].append(_news(x, names))
    for c in out:
        out[c].sort(key=lambda x: (-x["score"], -x["t"]))
    # 目標價只有日期：取最近 4 天（週末、連假後也接得上），推播再扣掉已經推過的
    d0 = (datetime.fromtimestamp(now, TPE).date() - timedelta(days=4)).isoformat()
    out["target"] = _targets(data_dir, d0)
    return {"updatedAt": src.get("updatedAt"), "cats": out}


def build(data_dir: Path, out_dir: Path) -> None:
    names = _names(data_dir)
    src = _load(data_dir / "intel" / "brief.json", {}) or {}
    since = (date.today() - timedelta(days=WEB_DAYS - 1)).isoformat()
    days: dict[str, dict] = {}
    for x in src.get("items") or []:
        if x["date"] >= since:
            days.setdefault(x["date"], {c: [] for c, _ in CATS})[x["cat"]].append(_news(x, names))
    for r in _targets(data_dir, since):
        days.setdefault(r["date"], {c: [] for c, _ in CATS})["target"].append(r)
    for d in days.values():
        for c, _ in CATS[:-1]:
            d[c].sort(key=lambda x: (-x["score"], -x["t"]))
    doc = {"updatedAt": src.get("updatedAt"), "cats": [{"id": c, "name": n} for c, n in CATS],
           "days": [{"date": k, **days[k]} for k in sorted(days, reverse=True)]}
    p = out_dir / "intel" / "brief.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"brief: {len(doc['days'])} 天、" + "、".join(f"{n} {sum(len(d[c]) for d in doc['days'])}" for c, n in CATS))


if __name__ == "__main__":
    import os
    build(Path(os.environ.get("JSS_DATA_DIR", ROOT / "data")), ROOT / "public" / "data")
