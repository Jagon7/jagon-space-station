#!/usr/bin/env python3
"""恐慌開盤停損（昨收 −9%）自我測試：python3 scripts/test_preopen_stop.py（假報價、不登入、不推播）"""
import time
from datetime import datetime

import preopen_live as P

T = lambda h, m, s=0: datetime(2027, 1, 4, h, m, s, tzinfo=P.TPE)  # noqa: E731


def make():
    codes = [f"{i}" for i in range(2000, 2150)]
    sent = []
    w = P.PreopenLive({c: 100.0 for c in codes}, {c: 90.0 for c in codes}, {}, codes, {"cand": [{"code": "2100", "close": 100.0}]},
                      send=lambda m: sent.append(m.text()), log=lambda *_: None)
    w.mprev = 0.0
    return w, codes, sent


def main():
    w, codes, sent = make()
    sim = {"2000": 92.0, "2001": 93.0, "2002": 94.0, "2003": 95.0, "2004": 95.5, "2005": 90.9, "2006": 90.0, "2100": 95.0}
    for c in codes:
        w.feed(c, T(8, 58), sim.get(c, 97.0), True)
    w._sim_push()
    assert {x["code"] for x in w.panic} <= {"2000", "2001", "2002", "2003", "2100", "2004"} and len(w.panic) == 5
    assert "2005" not in w.stops and "2006" not in w.stops and w.rec["panicDeep"] == 2      # 跌超過 9%、跌停不買
    assert set(w.stops.values()) == {91.0} and "昨收 −9%" in sent[0] and "觸價賣單" in sent[0]
    # 開盤：2000 成交；2001 開在停損價以下；2002 沒成交（高於限價）；2003 成交
    op = {"2000": 93.0, "2001": 90.5, "2002": 97.0, "2003": 95.0, "2100": 95.0}
    for c in codes:
        w.feed(c, T(9, 0, 1), op.get(c, 97.0), False)
        w.feed_val(c, 1e6)
    time.sleep(.1)
    assert list(w.stop_hit) == ["2001"] and "開盤就已經跌超過 9%" in sent[1]
    w._open_push()
    assert "停損價 91 以下" in sent[2] and "停損 91" in sent[2]
    w.feed("2000", T(9, 3), 91.1, False)
    assert len(w.stop_hit) == 1
    w.feed("2000", T(9, 4), 91.0, False)
    w.feed("2000", T(9, 5), 90.0, False)        # 只推一次
    w.feed("2002", T(9, 5), 90.5, False)        # 沒成交的不推
    time.sleep(.1)
    assert set(w.stop_hit) == {"2000", "2001"} and len(sent) == 4 and w.stop_hit["2000"]["px"] == 91.0
    for c in codes:
        if c not in ("2000", "2001", "2002"):
            w.feed(c, T(9, 15), op.get(c, 97.0) * .99, False)
    w._chk_push()
    assert w.sold915 and "已碰到停損" in sent[4]
    w.feed("2003", T(9, 20), 90.5, False)       # 09:15 已叫全賣 → 不再推停損
    time.sleep(.1)
    assert "2003" not in w.stop_hit and len(sent) == 5
    r = {(x["strat"], x["code"]): x for x in w.journal_day("2027-01-04")["rows"]}
    a = r[("panic", "2000")]
    assert (a["exit"], a["exitRule"], a["stopAt"], a["retPct"]) == (91.0, "停損昨收 −9%", "09:04:00", -2.15)
    assert r[("panic", "2001")]["filled"] and not r[("panic", "2002")]["filled"]
    assert r[("panic", "2003")]["exitRule"] == "09:15 大盤續弱賣" and r[("mcpre", "2100")]["stop"] is None
    print("OK\n" + "\n----\n".join(sent))


if __name__ == "__main__":
    main()
