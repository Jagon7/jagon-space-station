#!/usr/bin/env python3
"""autotrade_limits 的測試：假資料，不連線"""
import unittest

import autotrade_limits as L

D = [f"2027-{m:02d}-{d:02d}" for m in (1, 2, 3) for d in range(1, 26)]


def sim(n, ret, k=6):
    return [{"date": d, "rows": [{"strat": "gWeak", "code": str(1000 + i), "ret": ret} for i in range(k)] + [{"strat": "gWeak", "code": "9", "skip": "x"}]} for d in D[:n]]


def rule(n, ret, k=6):
    return {d: {"strats": {"gWeak": {"rows": [{"code": str(1000 + i), "status": "進場", "ret": ret} for i in range(k)] + [{"code": "9", "status": "缺資料", "ret": None}, {"code": "8", "status": "沒做"}]}}} for d in D[:n]}


class T(unittest.TestCase):
    def hits(self, *a):
        return [h for h, _ in L.check(*a)]

    def test_loss(self):
        s = sim(2, .1)
        self.assertIs(self.hits({D[0]: -40, D[1]: -32}, s, {}, 1000)[0], False)         # 剛好 7.2% 不算超過
        self.assertIs(self.hits({D[0]: -40, D[1]: -33}, s, {}, 1000)[0], True)
        self.assertIs(self.hits({D[0]: -40}, s, {}, 1000)[0], None)                     # 缺一天金額 → 不能說沒碰到
        self.assertIs(self.hits({D[0]: -80}, s, {}, 1000)[0], True)
        self.assertIs(self.hits({"2026-12-28": -900, D[0]: 1, D[1]: 1}, s, {}, 1000)[0], False)

    def test_avg(self):
        self.assertIs(self.hits({}, sim(59, -5), {}, 1000)[1], None)
        self.assertIs(self.hits({}, sim(60, -.07), {}, 1000)[1], True)
        self.assertIs(self.hits({}, sim(60, -.05), {}, 1000)[1], False)
        self.assertIs(self.hits({}, sim(10, -5) + [x | {"date": "2027-04" + x["date"][7:]} for x in sim(25, .1)] + [x | {"date": "2027-05" + x["date"][7:]} for x in sim(25, .1)]
                                + [x | {"date": "2027-06" + x["date"][7:]} for x in sim(10, .1)], {}, 1000)[1], False)   # 只看最近 60 天

    def test_gap(self):
        self.assertIs(self.hits({}, sim(16, -3), rule(16, 0), 1000)[2], None)           # 96 筆不夠
        self.assertIs(self.hits({}, sim(17, -.3), rule(17, 0), 1000)[2], True)
        self.assertIs(self.hits({}, sim(17, -.1), rule(17, 0), 1000)[2], False)
        self.assertIs(self.hits({}, sim(17, 1), rule(17, 0), 1000)[2], False)           # 比較好不算
        self.assertIs(self.hits({}, sim(40, -3), rule(20, 0), 1000)[2], None)           # 照規則的資料太舊

    def test_text(self):
        self.assertIn("第 1、2 條", L.text(L.check({D[0]: -99}, sim(60, -1), {}, 1000)))
        self.assertIn("都沒碰到", L.text(L.check({}, [], {}, 1000)))


if __name__ == "__main__":
    unittest.main()
