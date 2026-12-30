#!/usr/bin/env python3
"""autotrade_daily 的測試：假資料，不連線。python scripts/test_autotrade_daily.py"""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import autotrade_daily as Y

DAY = "2026-12-29"
NAMES = {"B": ("blackbody", "股性黑K"), "W": ("gWeak", "空族群弱勢"), "C": ("exhaust", "散戶擁擠力竭")}


def ts(h, m, s=0):
    return datetime(2026, 12, 29, h, m, s, tzinfo=Y.TPE).timestamp()


def k(n=270):
    t = [datetime(2026, 12, 29, 9 + (m + 1) // 60, (m + 1) % 60, tzinfo=timezone.utc).timestamp() * 1e9 for m in range(n)]
    c = [100 + m / 100 for m in range(n)]
    return NS(ts=t, High=[x + 1 for x in c], Low=[x - 1 for x in c], Close=c, Volume=[10] * n, Amount=[x * 10000 for x in c])


class T(unittest.TestCase):
    def setUp(self):
        orders = [{"tag": "B2466E", "deals": [(390., 1, ts(9, 5, 14)), (391., 1, ts(9, 5, 20))]}, {"tag": "B2466X", "deals": [(400., 2, ts(13, 20, 5))]},
                  {"tag": "C2466E", "deals": [(100., 3, ts(9, 20))]}, {"tag": "B9999E", "deals": []}, {"tag": "", "deals": [(1., 1, ts(9, 1))]}]
        rep = {"rows": [{"strat": "blackbody", "code": "2466", "name": "冠西電", "stop": 417.5, "why": "13:20 回補", "slipTicks": -6}, {"strat": "exhaust", "code": "2466", "name": "冠西電", "stop": 417.5},
                        {"strat": "blackbody", "code": "9999", "name": "測", "skip": "沒成交"}]}
        self.d = Y.build(DAY, orders, rep, NAMES, .0023, lambda c: Y.bars(k(), DAY), lambda c: (True, 388.5, 427., 350.))

    def test_rows(self):
        a, b = self.d["rows"]
        self.assertEqual((a["qty"], a["entry"], a["exit"], a["in"], a["out"], a["amount"]), (2, 390.5, 400., ["09:05:14", "09:05:20"], ["13:20:05"] * 2, 781000))
        self.assertEqual(a["pnl"], round((390.5 - 400 - 390.5 * .0023) * 2000))
        self.assertEqual((b["out"], b["pnl"], b["ret"]), (None, None, None))
        self.assertEqual((self.d["sum"]["n"], self.d["sum"]["open"], self.d["sum"]["win"], len(self.d["skips"])), (2, 1, 0, 1))

    def test_bars(self):
        B = self.d["charts"]["2466"]["bars"]
        self.assertEqual((B[0][0], B[-1][0], len(B)), (0, 269, 270))      # 結束時間 → 開始時間
        self.assertEqual((self.d["charts"]["2466"]["vol"], self.d["charts"]["2466"]["vwap"][0]), (2700, 100.))

    def test_merge_and_text(self):
        self.assertEqual(Y.merged(self.d["rows"][0]["fills"])[0][1:], ("S", 390.5, 2))
        t = Y.text(self.d)
        for x in ("12/29", "冠西電2466 空 2 張", "進 09:05:14 均 390.5", "出 13:20:05 均 400", "還沒補回", "測9999（沒成交）"):
            self.assertIn(x, t)

    def test_reality(self):
        B = [[5, 101., 99., 100., 1], [260, 98., 97., 97., 1]]
        r = {"code": "1", "qty": 1, "covered": 1, "fills": [[32700, "S", 102., 1], [48000, "B", 97.5, 1]]}
        self.assertEqual(Y.reality([r], {"1": {"bars": B}}, 0.), (2, 1, 3500))      # 102 沒出現過，改用 101

    def test_pool_reasons(self):
        for why, k in (("符合條件，但排名在後面，前面已選滿 10 檔", "名額已滿"), ("策略額度剩下的不夠一張", "額度不夠"), ("不能先賣後買（處置中）", "不能先賣後買"), ("判斷時拿不到開盤價（還沒成交）", "拿不到價格"),
                       ("開盤 -1.0%，開太低（< +0%）", "不符進場條件"), ("進場前已碰停損價", "碰過停損價"), ("掛 3 次都沒成交，不追", "掛單沒成交"), ("程式比策略嚴：訊號前碰過停損價就不做", "程式問題")):
            self.assertEqual(Y.kind(why), k)
        d = {**self.d, "pool": [{"strat": "股性黑K", "code": "1", "name": "甲", "why": "已選滿"}] * 2}
        self.assertIn("・股性黑K：名額已滿 2", Y.text(d))

    def test_fixed_axis(self):
        import matplotlib.axes as ax
        got, old = [], ax.Axes.set_ylim
        ax.Axes.set_ylim = lambda s, *a, **k: (got.append(a), old(s, *a, **k))[1]
        try:
            self.d["charts"]["2466"]["prev"] = 100.
            Y.draw({**self.d, "rows": [{**self.d["rows"][0], "entry": 101., "exit": 102., "fills": [[32700, "S", 101., 1]]}]}, "2466")
            Y.draw(self.d, "2466")      # 進出場價 390、昨收 100：超出範圍 → 放大
        finally:
            ax.Axes.set_ylim = old
        got = [a for a in got if len(a) == 2]
        self.assertEqual([round(x, 6) for x in got[0]], [90., 110.])
        self.assertGreater(max(got[1]), 390)

    def test_five(self):
        K = k()
        K.Open = K.Close
        F = Y.five(K, DAY)
        self.assertEqual((len(F), F[0][0], F[0][3], F[1][0]), (54, 100., 100.04, 100.05))

    def test_draw(self):
        self.assertTrue(Y.draw(self.d, "2466").startswith(b"\x89PNG"))


if __name__ == "__main__":
    unittest.main()
