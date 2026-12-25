#!/usr/bin/env python3
"""autotrade_sim 的測試：用假券商，不連線、不下單。python scripts/test_autotrade_sim.py"""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autotrade_sim as A  # noqa: E402


class Fake:
    def __init__(self):
        self.L, self.q, self.fill, self.mode, self.down, self.sent = [], {}, True, None, False, 0
        self.dt = True

    def info(self, c):
        r = self.q[c]["ref"]
        return self.dt, r, r * 1.1, r * .9

    def set(self, c, last, ref=100., high=None, bid=None):
        self.q[c] = {"ref": ref, "last": last, "open": ref, "high": high or last, "bid": last if bid is None else bid, "ask": last}

    def quotes(self, cs):
        return {c: self.q[c] for c in cs}

    def send(self, action, code, price, qty, tag):
        self.sent += 1
        if self.mode == "lost":
            raise A.Unknown("t")
        f = qty if self.fill is True else min(qty, int(self.fill))
        self.L.append({"id": str(len(self.L)), "tag": tag, "status": "Filled" if f == qty else "Submitted", "msg": "", "price": price, "qty": qty, "filled": f, "value": f * self.q[code]["last"] * 1000})
        if self.mode == "arrived":
            raise A.Unknown("t")

    def cancel(self, oid):
        self.L[int(oid)]["status"] = "Cancelled"

    def orders(self):
        if self.down:
            raise ConnectionError
        return [dict(x) for x in self.L]


class T(unittest.TestCase):
    def setUp(self):
        self.b, self.sig, self.msg = Fake(), [], []
        self.e = A.Engine(self.b, 1e6, 2e7, lambda now: self.sig, self.msg.append)

    def go(self, hms, n=1, dt=3):
        t = datetime(2026, 12, 28, *hms, tzinfo=A.TPE)
        for i in range(n):
            self.e.step(t + timedelta(seconds=i * dt))

    def add(self, *codes, strat="g85", px=100.):
        for c in codes:
            self.b.set(c, px, ref=px)
            self.sig.append((strat, c, {"name": "測", "stop": px * 1.075}))

    def test_name_cap_and_close(self):
        self.add("2330", px=300.)
        self.go((9, 1), 5)
        self.assertEqual([x["qty"] for x in self.b.L], [3])       # 3 張 90 萬，4 張會超過
        self.go((13, 20), 5)
        self.assertEqual(self.e.qty("G2330"), (3, 3, 0, 0))
        self.assertEqual(self.b.L[-1]["price"], 330.)
        r = self.e.report("d")["rows"][0]
        self.assertAlmostEqual(r["ret"], -.23, places=2)

    def test_expensive_skipped(self):
        self.add("6669", px=1625.)
        self.go((9, 1), 2)
        self.assertEqual(self.b.sent, 0)
        self.assertIn("單檔上限", self.e.pos["G6669"]["skip"])

    def test_day_cap(self):
        self.add(*[str(1000 + i) for i in range(25)])
        self.go((9, 1), 3)
        tot = lambda: sum(x["qty"] * x["price"] * 1000 for x in self.b.L)  # noqa: E731
        self.assertEqual(tot(), 1.6e7)      # 留 4 檔給 09:20 的空族群弱勢
        self.assertEqual(sum("總額" in p.get("skip", "") for p in self.e.pos.values()), 9)
        self.add(*[str(2000 + i) for i in range(6)], strat="gWeak")
        self.go((9, 20), 3)
        self.assertEqual(tot(), 2e7)

    def test_same_stock_two_strategies_separate(self):
        self.add("2330")
        self.add("2330", strat="luLock")
        self.go((9, 1), 3)
        self.go((13, 20), 3)
        self.assertEqual((self.e.qty("G2330"), self.e.qty("L2330")), ((10, 10, 0, 0),) * 2)

    def test_stop(self):
        self.add("2330")
        self.go((9, 1), 2)
        self.b.set("2330", 107.5)
        self.go((9, 30), 4)
        self.assertEqual(self.e.qty("G2330"), (10, 10, 0, 0))
        self.assertEqual(self.e.pos["G2330"]["exit"], "停損")
        self.go((13, 20), 3)
        self.assertEqual(self.b.sent, 2)      # 不會再補一次變成多單

    def test_stop_spike_between_polls(self):
        self.add("2330")
        self.go((9, 1), 2)
        self.b.set("2330", 101., high=108.)
        self.go((9, 30), 2)
        self.assertEqual(self.e.qty("G2330")[1], 10)

    def test_no_entry_after_touching_stop(self):
        self.add("2330")
        self.b.set("2330", 101., high=108.)
        self.go((9, 1), 2)
        self.assertEqual(self.b.sent, 0)

    def test_locked_limit_up(self):
        self.add("2330")
        self.go((9, 1), 2)
        self.b.set("2330", 110.)
        self.b.fill = 0
        self.go((9, 30), 40)
        self.assertEqual(self.b.sent, 2)      # 只掛一張回補單排隊
        self.assertEqual(sum("鎖漲停" in m for m in self.msg), 1)
        self.assertTrue(self.e.report("d")["rows"][0]["uncovered"])

    def test_reprice_three_times_then_stop(self):
        self.add("2330")
        self.b.fill = 0
        self.go((9, 1), 60)
        self.assertEqual(self.b.sent, 3)
        self.assertEqual(self.e.qty("G2330"), (0, 0, 0, 0))
        self.assertEqual(self.e.used(), 0)

    def test_partial_fill_never_exceeds_cap(self):
        self.add("2330")
        self.b.fill = 4
        self.go((9, 1), 60)
        s = self.e.qty("G2330")[0]
        self.assertLessEqual(self.e.used("G2330"), 1e6)
        self.b.fill = True
        self.go((13, 20), 5)
        self.assertEqual(self.e.qty("G2330")[1], s)

    def test_unknown_but_arrived(self):
        self.add("2330")
        self.b.mode = "arrived"
        self.go((9, 1), 30)
        self.assertEqual((self.b.sent, self.e.qty("G2330")[0]), (1, 10))

    def test_unknown_and_lost_entry_not_resent(self):
        self.add("2330")
        self.b.mode = "lost"
        self.go((9, 1), 30)
        self.assertEqual(self.b.sent, 1)

    def test_unknown_and_lost_cover_retried(self):
        self.add("2330")
        self.go((9, 1), 2)
        self.b.mode = "lost"
        self.b.set("2330", 108.)
        self.go((9, 30), 5)
        self.b.mode = None
        self.go((9, 31), 5)
        self.assertEqual(self.e.qty("G2330"), (10, 10, 0, 0))

    def test_rejected_cover_retried_slowly(self):
        self.add("2330")
        self.go((9, 1), 2)
        send = self.b.send
        def rej(*a):
            send(*a)
            self.b.L[-1].update(status="Failed", filled=0, value=0)
        self.b.send = rej
        self.b.set("2330", 108.)
        self.go((9, 30), 10)
        self.assertLessEqual(self.b.sent, 7)
        self.b.send = send
        self.go((9, 32), 3)
        self.assertEqual(self.e.qty("G2330"), (10, 10, 0, 0))

    def test_restart_keeps_position_and_does_not_reenter(self):
        self.add("2330")
        self.go((9, 1), 2)
        self.e = A.Engine(self.b, 1e6, 2e7, lambda now: self.sig, self.msg.append)
        self.go((9, 2), 5)
        self.assertEqual(self.b.sent, 1)
        self.b.set("2330", 107.5)
        self.go((9, 30), 3)
        self.assertEqual(self.e.qty("G2330"), (10, 10, 0, 0))

    def test_no_sync_no_order(self):
        self.add("2330")
        self.b.down = True
        self.go((9, 1), 30)
        self.assertEqual(self.b.sent, 0)
        self.assertTrue(self.msg)

    def test_late_notshortable_halt(self):
        self.add("2330")
        self.go((9, 8), 2)
        self.assertIn("最晚", self.e.pos["G2330"]["skip"])
        self.add("2317", strat="gWeak")
        self.go((9, 19), 1)
        self.assertNotIn("skip", self.e.pos["W2317"])
        self.b.dt = False
        self.go((9, 20), 1)
        self.assertIn("先賣後買", self.e.pos["W2317"]["skip"])
        self.b.dt, self.e.halt = True, True
        self.add("2454", strat="gWeak")
        self.go((9, 20), 1)
        self.assertEqual(self.b.sent, 0)

    def test_simulation_locked(self):
        src = Path(A.__file__).read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"Shioaji\(([^)]*)\)", src), ["simulation=True"])
        self.assertNotIn("activate" + "_ca", src)
        os.environ.update(SHIOAJI_SIM_API_KEY="x", SHIOAJI_SIM_SECRET_KEY="y", SHIOAJI_API_KEY="x")
        with self.assertRaises(SystemExit):
            A.SimBroker()
        os.environ.pop("AUTOTRADE_NAME_CAP", None)
        with self.assertRaises(SystemExit):
            A.caps()


if __name__ == "__main__":
    unittest.main()
