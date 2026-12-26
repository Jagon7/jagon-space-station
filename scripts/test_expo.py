"""展會提醒規則與日期核對的測試：python3 scripts/test_expo.py"""
import json
import re
from datetime import date
from pathlib import Path

import build_expo
import check_expo
import notify

ROOT = Path(__file__).resolve().parent.parent
E = [{"id": "ces", "start": "2027-01-06", "eve": "2027-01-05", "hi": True}, {"id": "x", "start": "2027-01-06", "eve": "2027-01-05", "hi": False},
     {"id": "p", "start": None, "hi": False}]
due = lambda d, sent=(), ev=E: [k for k, _, _ in notify.expo_due(ev, date.fromisoformat(d), list(sent))]  # noqa: E731
assert due("2026-12-22") == []
assert due("2026-12-23") == ["ces|2027-01-06|ahead"]
assert due("2026-12-28", ["ces|2027-01-06|ahead"]) == []
assert due("2027-01-05", ["ces|2027-01-06|ahead"]) == ["ces|2027-01-06|eve", "x|2027-01-06|eve"]
assert due("2027-01-06") == []
assert due("2026-12-01", ev=[{**E[1], "check": {"state": "changed"}}]) == ["x|2027-01-06|changed"]
# 連假：MWC 3/1（一）前最後一個交易日是 2/26（五）
assert build_expo.eve("2027-03-01", set()) == date(2027, 2, 26)
assert build_expo.eve("2027-03-02", {"2027-03-01"}) == date(2027, 2, 26)
S = check_expo.next_state
assert [S(None, True), S(None, False), S("ok", False), S("ok", None), S("changed", None), S("changed", True)] == ["ok", "unknown", "changed", "ok", "changed", "ok"]
cfg = json.loads((ROOT / "config" / "expo_calendar.json").read_text(encoding="utf-8"))["events"]
assert len({e["id"] for e in cfg}) == len(cfg)
for e in cfg:
    re.compile(e.get("check", ""))
    assert e["src"].startswith("https://")
    assert (e["status"] == "pending") == (not e["start"]) if "start" in e else e["status"] == "pending"
    if e.get("start"):
        assert date.fromisoformat(e["start"]) <= date.fromisoformat(e["end"])
groups = json.loads((ROOT / "config" / "main_business.json").read_text(encoding="utf-8"))["groups"]
assert not {g for e in cfg for g in e.get("groups", [])} - set(groups)
missing = {e["id"]: e["missing"] for e in build_expo.load_events(ROOT / "data")["events"] if e["missing"]}
assert not missing, missing
print("OK")
