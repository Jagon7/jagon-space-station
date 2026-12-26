"""
概念股展會行事曆 → public/data/expo.json（網站 /expo）；首頁重點大事（build_home）與推播（notify.py --expo-alert）共用 load_events()

來源：config/expo_calendar.json（人工查證，每場附來源；改日期就改這份）
  股票名稱用最新一日行情對，代號查不到（下市、換股）就列在 missing，不會默默顯示舊代號
  data/intel/expo_check.json：check_expo.py 每週到官網核對日期的結果
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TPE = timezone(timedelta(hours=8))


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def eve(start: str, holidays: set) -> date:
    """開幕前最後一個台股交易日"""
    d = date.fromisoformat(start) - timedelta(days=1)
    while d.weekday() >= 5 or d.isoformat() in holidays:
        d -= timedelta(days=1)
    return d


def load_events(data_dir: Path) -> dict:
    cfg = _load(ROOT / "config" / "expo_calendar.json", {}) or {}
    daily = sorted((data_dir / "daily").glob("20*.json"))
    q = (_load(daily[-1], {}) or {}).get("q", {}) if daily else {}
    hol = set((_load(data_dir / "calendar.json", {}) or {}).get("holidays", []))
    chk = _load(data_dir / "intel" / "expo_check.json", {}) or {}
    out = []
    for e in cfg.get("events", []):
        codes = [(c, True) for c in e.get("img", [])] + [(c, False) for c in e.get("add", [])]
        stocks = [{"code": c, "name": q[c][0].rstrip("*"), "img": img} for c, img in codes if c in q]
        x = {k: v for k, v in e.items() if k not in ("img", "add", "check", "groups")}
        x["groups"] = e.get("groups", [])
        x["stocks"] = stocks
        x["missing"] = [c for c, _ in codes if c not in q] if q else []
        if e.get("start"):
            x["eve"] = eve(e["start"], hol).isoformat()
        c = (chk.get("events") or {}).get(e["id"])
        if c:
            x["check"] = {"state": c.get("state"), "at": c.get("at")}
        out.append(x)
    # 還沒公布日期的排在該月最後
    out.sort(key=lambda x: (x.get("start") or f"{x.get('month', '9999')}-99", x["id"]))
    return {"verifiedAt": cfg.get("verifiedAt"), "checkedAt": chk.get("updatedAt"), "events": out}


def build(data_dir: Path, public_dir: Path):
    doc = load_events(data_dir)
    doc["updatedAt"] = datetime.now(TPE).isoformat(timespec="minutes")
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "expo.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    miss = {e["id"]: e["missing"] for e in doc["events"] if e["missing"]}
    print(f"展會行事曆：{len(doc['events'])} 場 → public/data/expo.json" + (f"；查不到行情的代號 {miss}" if miss else ""))


if __name__ == "__main__":
    build(ROOT / "data", ROOT / "public" / "data")
