#!/usr/bin/env python3
"""autotrade_feed 的測試：假券商、假推播，不連線。python scripts/test_autotrade_feed.py"""
import unittest
from datetime import datetime, timedelta

import autotrade_feed as F
import autotrade_sim as A
from test_autotrade_sim import Fake


class T(unittest.TestCase):
    def setUp(self):
        self.b, self.sig, self.tg, self.st, self.ok = Fake(), [], [], [], True
        self.e = A.Engine(self.b, 2e6, 2e7, lambda now: self.sig)
        self.f = F.Feed({k: A.STRATS[v][1] for k, v in A.BY_LETTER.items()}, A.COST, send=self._send, post=self.st.append, log=lambda *a: None)

    def _send(self, t):
        if self.ok:
            self.tg.append(t)
        return self.ok

    def go(self, hms, n=1, f=None):
        t = datetime(2026, 12, 28, *hms, tzinfo=A.TPE)
        for i in range(n):
            self.e.step(t + timedelta(seconds=i * 3))
            (f or self.f).update(t + timedelta(seconds=i * 3), self.e)
            while (f or self.f).pump() and self.ok:
                pass

    def add(self, *codes, px=100.):
        for c in codes:
            self.b.set(c, px, ref=px)
            self.sig.append(("blackbody", c, {"name": "測", "stop": px * 1.075}))

    def test_merge_and_nothing_missing(self):
        self.e.strat_cap = 1e7
        self.go((9, 0))
        self.add(*[str(1000 + i) for i in range(10)])
        self.go((9, 5), 8)
        self.assertEqual(len(self.tg), 1)
        for i in range(10):
            self.assertIn(f"測{1000 + i}（股性黑K）委託 10 張 @100 → 成交 10/10 張，均價 100", self.tg[0])
        self.assertIn("委託 10 筆、成交 10 筆", self.tg[0])
        self.assertIn("未平倉 10 檔", self.tg[0])

    def test_pnl_matches_report(self):
        self.go((9, 0))
        self.add("2330")
        self.go((9, 5), 6)
        self.b.set("2330", 98., ref=100.)
        self.go((10, 0), 2)
        r = self.st[-1]["rows"][0]
        self.assertEqual((r["qty"], r["left"], r["entry"], r["status"], r["unreal"]), (10, 10, 100, "持有中", round((2 - 100 * A.COST) * 1e4)))
        self.go((13, 20), 8)
        s = self.st[-1]
        self.assertEqual((s["open"], s["unreal"], s["real"]), (0, 0, round((2 - 100 * A.COST) * 1e4)))
        self.assertAlmostEqual(s["real"] / 1e4, self.e.report("d")["rows"][0]["ret"], places=1)
        self.assertIn("補 測2330", self.tg[-1])
        self.assertIn("這檔已實現 +", self.tg[-1])

    def test_stop_is_immediate_and_once(self):
        self.go((9, 0))
        self.add("2330")
        self.go((9, 5), 6)
        n = len(self.tg)
        self.b.set("2330", 107.5, ref=100.)
        self.go((9, 40), 1)
        self.assertEqual(len(self.tg), n + 1)
        self.assertIn("🛑 停損：測2330", self.tg[-1])
        self.go((9, 41), 8)
        self.assertEqual(sum("🛑" in t for t in self.tg), 1)
        self.assertLess(self.st[-1]["real"], 0)

    def test_partial_then_more_then_cancel(self):
        self.go((9, 0))
        self.b.fill = 4
        self.add("2330")
        self.go((9, 5), 6)
        self.assertIn("成交 4/10 張", self.tg[-1])
        self.b.L[0].update(filled=6, value=6e5)
        self.b.fill = True
        self.go((9, 5, 18), 12)
        t = "\n".join(self.tg)
        self.assertIn("成交 6/10 張", t)
        self.assertIn("刪單（4 張沒成交）", t)
        self.assertEqual(sum(x["filled"] for x in self.b.L), 10)
        self.assertEqual(self.st[-1]["rows"][0]["qty"], 10)

    def test_rejects(self):
        self.go((9, 0))
        self.b.fill = 0
        self.add("2330")
        self.go((9, 5), 1)
        self.b.L[0].update(status="Failed", msg="券源不足")
        self.go((9, 5, 3), 1)
        self.assertIn("⛔ 退單", self.tg[-1])
        self.assertIn("券源不足", self.tg[-1])
        self.sig.clear()

        def boom(*a):
            raise ValueError
        self.b.send = boom
        self.add("2317")
        self.go((9, 6), 2)
        self.assertEqual(sum("測2317" in t and "委託被拒（ValueError）" in t for t in self.tg), 1)

    def test_telegram_down_then_up_keeps_all(self):
        self.go((9, 0))
        self.ok = False
        self.add("2330")
        self.go((9, 5), 6)
        self.add("2317")
        self.go((9, 6), 6)
        self.assertEqual(self.tg, [])
        self.ok = True
        while self.f.pump():
            pass
        t = "\n".join(self.tg)
        self.assertIn("2330", t)
        self.assertIn("2317", t)

    def test_restart_does_not_repeat(self):
        self.go((9, 0))
        self.add("2330", "2317")
        self.go((9, 5), 6)
        self.tg.clear()
        self.sig.clear()
        self.e = A.Engine(self.b, 2e6, 2e7, lambda now: [])
        f = F.Feed(self.f.names, A.COST, send=self._send, post=self.st.append)
        self.go((9, 30), 6, f)
        self.assertEqual(len(self.tg), 1)
        self.assertIn("接回今天的委託 2 筆", self.tg[0])
        self.assertEqual(self.st[-1]["open"], 2)

    def test_web_down_does_not_block_telegram(self):
        def bad(s):
            raise ConnectionError
        self.f.post = bad
        self.go((9, 0))
        self.add("2330")
        self.go((9, 5), 6)
        self.assertEqual(len(self.tg), 1)

    def test_tick_beats_stale_quote(self):
        self.go((9, 0))
        self.add("2330")
        self.go((9, 5), 6)
        self.b.empty, self.b.tk["2330"] = True, (95., 100.)      # 流量用完，快照停在舊價
        self.go((11, 0), 2)
        self.assertEqual(self.st[-1]["rows"][0]["last"], 95.)

    def test_no_price(self):
        self.go((9, 0))
        self.add("2330")
        self.go((9, 5), 6)
        self.e.q.clear()
        self.f.update(datetime(2026, 12, 28, 9, 7, tzinfo=A.TPE), self.e)
        self.assertIsNone(self.f.last["unreal"])


if __name__ == "__main__":
    unittest.main()
