#!/usr/bin/env python3
"""autotrade_sim 的測試：用假券商，不連線、不下單。python scripts/test_autotrade_sim.py"""
import os
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autotrade_sim as A  # noqa: E402


class Fake:
    def __init__(self):
        self.L, self.q, self.fill, self.mode, self.down, self.sent = [], {}, True, None, False, 0
        self.dt, self.tk, self.empty, self.sub, self.n, self.mk = True, {}, False, set(), 0, {}

    def info(self, c):
        r = self.q[c]["ref"]
        return self.dt, r, r * 1.1, r * .9

    def set(self, c, last, ref=100., high=None, bid=None):
        self.q[c] = {"ref": ref, "last": last, "open": ref, "high": high or last, "bid": last if bid is None else bid, "ask": last}

    def name(self, c):
        return "名"

    hold: dict = {}

    def holdings(self):
        return self.hold

    def quotes(self, cs):
        return {} if self.empty else {c: self.q[c] for c in cs}

    def ticks(self, cs, feed=None):
        self.sub |= set(cs)

    def mark(self, key):
        self.mk[key] = 0

    def high(self, key):
        return self.mk.get(key, self.tk.get(key[1:], (0, 0))[1])

    def subs(self):
        return set(self.sub)

    def drop(self, c):
        self.sub.discard(c)

    def tick(self, c):
        return self.tk.get(c)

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
        self.n += 1
        if self.down:
            raise ConnectionError
        return [dict(x) for x in self.L]


class T(unittest.TestCase):
    def setUp(self):
        self.b, self.sig, self.msg = Fake(), [], []
        self.e = A.Engine(self.b, 2e6, 1.2e7, lambda now: self.sig, self.msg.append)

    def go(self, hms, n=1, dt=3):
        t = datetime(2026, 12, 28, *hms, tzinfo=A.TPE)
        for i in range(n):
            self.e.step(t + timedelta(seconds=i * dt))

    def add(self, *codes, strat="blackbody", px=100.):
        for c in codes:
            self.b.set(c, px, ref=px)
            self.sig.append((strat, c, {"name": "測", "stop": px * 1.075}))

    def test_half_cap_and_close(self):
        self.add("2330", px=300.)                                 # 只有 1 檔：最多半份 100 萬
        self.go((9, 5), 5)
        self.assertEqual([x["qty"] for x in self.b.L], [3])       # 3 張 90 萬，4 張會超過
        self.go((13, 20), 5)
        self.assertEqual(self.e.qty("B2330"), (3, 3, 0, 0))
        self.assertEqual(self.b.L[-1]["price"], 330.)
        r = self.e.report("d")["rows"][0]
        self.assertAlmostEqual(r["ret"], -.23, places=2)

    def test_held_positions_save_quota(self):
        self.add("2330")
        n, orig = [], self.b.quotes
        self.b.quotes = lambda cs: n.append(len(cs)) or orig(cs)
        self.b.tk["2330"] = (100., 100.)
        self.go((9, 5), 5)
        n.clear()
        self.go((10, 0), 100)                       # 5 分鐘、每 3 秒一輪
        self.assertEqual(sum(n), 10)                # 30 秒一次，不是 100 次
        self.b.tk["2330"] = (107.5, 107.5)          # 停損靠逐筆，馬上補
        self.go((10, 6), 1)
        self.assertEqual(self.b.L[-1]["tag"], "B2330X")

    def test_expensive_one_lot(self):
        self.add("6669", px=1625.)                 # 一張超過半份，額度排得下 → 做一張
        self.add("5274", strat="H1", px=2100.)     # 一張就超過策略額度 → 不做
        self.go((9, 1), 2)
        self.go((9, 5), 2)
        self.assertEqual([(x["tag"], x["qty"]) for x in self.b.L], [("B6669E", 1)])
        self.assertIn("不夠一張", self.e.pos["H5274"]["skip"])

    def tot(self, k=""):
        return sum(x["qty"] * x["price"] * 1000 for x in self.b.L if x["tag"].startswith(k))

    def test_equal_split_and_priciest_dropped(self):
        self.add("6669", px=1700.)                 # 其他 4 檔各一張以上就放不下它
        self.add(*[str(1000 + i) for i in range(4)])
        self.go((9, 5), 3)
        self.assertEqual({x["tag"]: x["qty"] for x in self.b.L}, {f"B{1000 + i}E": 5 for i in range(4)})
        self.assertIn("skip", self.e.pos["B6669"])

    def test_weights_and_volume_cap(self):
        self.add("1000", "1001", "1002", "1003")
        for t, w in zip(self.sig, (1.5, 1.25, 1., .75)):
            t[2]["w"] = w
        self.e.turnover = {"1001": 3e7}            # 1%＝30 萬
        self.go((9, 5), 3)
        self.assertEqual([x["qty"] for x in self.b.L], [6, 3, 4, 3])

    def test_strategy_cap_when_price_rises(self):
        self.add(*[str(1000 + i) for i in range(4)])
        for t in self.sig:
            self.b.set(t[1], 105.)
        self.go((9, 5), 3)
        self.assertLessEqual(self.tot("B"), 2e6)

    def test_strategies_do_not_share_quota(self):
        for i, k in enumerate(A.STRATS):
            self.add(*[str(1000 * (i + 1) + j) for j in range(4)], strat=k)
        for t in ((9, 1), (9, 5), (9, 10), (9, 20)):
            self.go(t, 3)
        self.assertEqual({k[0]: self.tot(k[0]) for k in (v for v in A.STRATS.values())}, {"L": 2e6, "H": 2e6, "G": 2e6, "B": 2e6, "C": 2e6, "W": 2e6})
        self.assertEqual(self.tot(), self.e.day_cap)

    def test_day_cap(self):
        self.e.day_cap = 1.5e6
        self.add(*[str(1000 + i) for i in range(4)])
        self.go((9, 5), 3)
        self.assertEqual(self.tot(), 1.5e6)
        self.assertEqual(sum("總額" in p.get("skip", "") for p in self.e.pos.values()), 1)

    def test_exhaust_one_third_each(self):
        for i, m in enumerate((10, 15, 20, 25)):    # 訊號一檔一檔出來
            self.add(str(3000 + i), strat="exhaust")
            self.go((9, m), 2)
        self.assertEqual([x["qty"] for x in self.b.L], [6, 6, 6, 2])

    def test_new_signals_after_restart_use_what_is_left(self):
        self.add("1000", "1001")
        self.go((9, 5), 2)
        self.e = A.Engine(self.b, 2e6, 1.2e7, lambda now: self.sig, self.msg.append)
        self.add("1002")
        self.go((9, 6), 2)
        self.assertEqual(self.tot("B"), 2e6)
        self.assertIn("不夠一張", self.e.pos["B1002"]["skip"])

    def test_exhaust_deadline_and_floor(self):
        self.add("2330", strat="exhaust")
        self.sig[0][2].update(until=(9, 17), floor=99.)
        self.b.set("2330", 98.)
        self.go((9, 15), 3)
        self.assertEqual(self.b.sent, 0)
        self.b.set("2330", 99.5)
        self.go((9, 16), 2)
        self.assertEqual(self.e.qty("C2330")[0], 6)
        self.add("2317", strat="exhaust")
        self.sig[1][2].update(until=(9, 17), floor=99.)
        self.b.set("2317", 98.)
        self.go((9, 17), 2)
        self.go((9, 18), 2)
        self.assertIn("不追", self.e.pos["C2317"]["skip"])

    def test_signals_from_live_modules(self):
        """名單檔 → 六個策略的訊號：用現有盤中程式的判斷，假行情"""
        import json
        import tempfile
        from types import SimpleNamespace as N
        d, day = Path(tempfile.mkdtemp()), "2026-12-28"
        (d / "data" / "strategy").mkdir(parents=True)
        (d / "public" / "data").mkdir(parents=True)
        x = lambda c, **k: {"code": c, "name": "測", "close": 100., "stop": 107.5, **k}  # noqa: E731
        w = lambda p, o: (d / p).write_text(json.dumps(o), encoding="utf-8")  # noqa: E731
        w("data/strategy/blackk2_today.json", {"date": day, "mode": "score", "blackbody": [x("1111", _score=.5), x("1112", _score=.1)], "weakpop": [x("9999")]})
        w("data/strategy/dt_morning.json", {"date": day, "g85New": [x("8888", lo=100, hi=103), x("8889", lo=102, hi=103)], "gWeak": [x("2222", gapMin=0, gapMax=3), x("2223", gapMin=2, gapMax=3)]})
        w("data/strategy/dt50_today.json", {"date": day, "H1": [x("4444", gapMin=0, gapMax=5), x("4445", gapMin=2, gapMax=5)]})
        w("data/strategy/limitup_lock.json", {"next": day, "ready": True, "params": {"gapMin": .5, "gapMax": 5}, "cand": [x("5555"), x("5556", close=90.)]})
        w("public/data/exhaust.json", {"next": day, "cand": [x("3333", stopCap=107.5)]})
        ts = int(datetime(2026, 12, 28, 9, 0, 30, tzinfo=timezone.utc).timestamp() * 1e9)     # 永豐把台灣時間當 UTC
        snap = lambda cs: [N(code=c.code, open=101., close=101., high=101.5, buy_price=101., sell_price=101., ts=ts, total_volume=5) for c in cs]  # noqa: E731
        br = N(api=N(Contracts=N(Stocks={c: N(code=c) for c in "1111 1112 2222 2223 3333 4444 4445 5555 5556 8888 8889".split()}), snapshots=snap))
        br.ticks = lambda cs, feed: setattr(br, "feed", feed)
        root, data = A.ROOT, A.DATA
        A.ROOT, A.DATA = d, d / "data"
        t = lambda h, m, s=5: datetime(2026, 12, 28, h, m, s, tzinfo=A.TPE)  # noqa: E731
        try:
            late, empty = [], []
            br.api.snapshots = lambda cs: []
            g = A.make_signals(day, br, empty.append, now=t(8, 30))
            for z in (t(9, 0, 50), t(9, 1), t(9, 2), t(9, 20)):
                self.assertEqual(g(z), [])
            br.api.snapshots = snap
            f = A.make_signals(day, br, self.msg.append, now=t(8, 30))
            A.make_signals(day, br, late.append, now=t(9, 1))
        finally:
            A.ROOT, A.DATA = root, data
        self.assertTrue(any("09:00 後" in m for m in late))
        self.assertEqual(sum("開盤價" in m for m in empty), 5)
        got = lambda now: sorted((k, c) for k, c, _ in f(now))  # noqa: E731
        self.assertEqual(got(t(9, 0, 30)), [])
        self.assertEqual(got(t(9, 0, 46)), [("luLock", "5555")])
        self.assertEqual(got(t(9, 1, 0)), [("H1", "4444"), ("luLock", "5555")])
        self.assertEqual(got(t(9, 1, 30)), [("H1", "4444"), ("luLock", "5555")])
        early = [("H1", "4444"), ("blackbody", "1111"), ("blackbody", "1112"), ("g85New", "8888"), ("luLock", "5555")]
        self.assertEqual(got(t(9, 5)), early)
        self.assertEqual({c: v["w"] for k, c, v in f(t(9, 5, 9)) if k == "blackbody"}, {"1111": 1.5, "1112": 1.})
        for m, p in ((0, 100.), (2, 102.), (4, 102.), (5, 102.5), (8, 104.), (9, 103.5), (10, 103.), (14, 101.)):
            br.feed("3333", datetime(2026, 12, 28, 9, m, 30), p)
        self.assertEqual(got(t(9, 15, 1)), early)       # 差 2 秒才算收完
        s = {c: v for _, c, v in f(t(9, 15, 3))}["3333"]
        self.assertEqual((s["until"], s["floor"], s["stop"]), ((9, 17), 100., 107.5))
        self.assertEqual(got(t(9, 20)), sorted([*early, ("exhaust", "3333"), ("gWeak", "2222")]))
        why = {(k, c): w for k, c, _, _, w in f.why_not()}
        self.assertEqual(set(why), {("g85New", "8889"), ("gWeak", "2223"), ("H1", "4445"), ("luLock", "5556")})
        self.assertIn("開盤 +1.0%，開太低", why[("gWeak", "2223")])
        self.assertIn("+12.2%", why[("luLock", "5556")])
        self.assertEqual(["進場分數" in m for m in self.msg], [True])     # 沒有分數資料 → 照原名單做、講一次

    def test_limitup_list_arrives_late(self):
        """08:15 啟動時沒有漲停名單、08:30 才存進 main → 08:50 起重讀；一直沒有就 09:00 講一次"""
        import tempfile
        from types import SimpleNamespace as N
        import limitup_live as U
        d, day = Path(tempfile.mkdtemp()), "2026-12-28"
        (d / "data" / "strategy").mkdir(parents=True)
        ts = int(datetime(2026, 12, 28, 9, 0, 30, tzinfo=timezone.utc).timestamp() * 1e9)
        snap = lambda cs: [N(code=c.code, open=103., close=103., high=103., buy_price=103., sell_price=103., ts=ts, total_volume=5) for c in cs]  # noqa: E731
        br = N(api=N(Contracts=N(Stocks={"5555": N(code="5555")}), snapshots=snap))
        new = U.LimitupLive({"next": day, "params": {"gapMin": 2, "gapMax": 5}, "cand": [{"code": "5555", "name": "測", "close": 100., "stop": 107.5}]}, log=lambda *a: None)
        root, data, rem = A.ROOT, A.DATA, A.remote_limitup
        A.ROOT, A.DATA = d, d / "data"
        t = lambda h, m, s=5: datetime(2026, 12, 28, h, m, s, tzinfo=A.TPE)  # noqa: E731
        try:
            for ready, want in ((True, 1), (False, 0)):
                n, msg = [], []

                def remote(today, **kw):
                    n.append(1)
                    return new if ready and len(n) > 2 else None
                A.remote_limitup = remote
                f = A.make_signals(day, br, msg.append, now=t(8, 15))
                for m in range(48, 60):
                    f(t(8, m)), f(t(8, m, 20))
                f(t(9, 0, 5))
                self.assertEqual(len([x for x in f(t(9, 0, 50)) if x[0] == "luLock"]), want)
                self.assertEqual(len(n), 3 if ready else 9)
                self.assertEqual(sum("漲停隔日黑K 名單" in m for m in msg), 1 - want)
        finally:
            A.ROOT, A.DATA, A.remote_limitup = root, data, rem

    def test_snapshot_fallback(self):
        """流量用完：快照整檔不回 → 用逐筆代替、沒訂閱的加訂；大批全市場的不加訂；盤中程式的 fresh 也認得"""
        from types import SimpleNamespace as N
        import entry_new_live as E
        b = A.SimBroker.__new__(A.SimBroker)
        b.sj = N(QuoteType=N(Tick=1), QuoteVersion=N(v1=1))
        b._feeds, b._tk, b._mk, b.src, subs, off = {}, {}, {}, None, [], [False]
        b.src = A.Quotes(b)
        S = {str(c): N(code=str(c)) for c in range(1000, 1400)}

        def snapshots(cons):
            if off[0]:
                return []
            return [N(code=c.code, ts=1, open=10., high=11., low=9., close=10.5, buy_price=10.4, sell_price=10.5, total_volume=1) for c in cons]
        b.api = N(Contracts=N(Stocks=S), snapshots=snapshots, set_on_tick_stk_v1_callback=lambda f: None, subscribe=lambda c, **k: subs.append(c.code), unsubscribe=lambda *a, **k: None)
        self.assertEqual(b.quotes(["1000"])["1000"]["bid"], 10.4)
        self.assertEqual((subs, b.src.used), ([], 0))
        off[0] = True
        self.assertEqual(b.quotes(["1000", "1001"]), {})
        self.assertEqual((subs, b.src.empty), (["1000", "1001"], 1))
        t = lambda sim=False, px=20.: N(code="1000", close=px, open=19., high=21., low=18., total_volume=5, simtrade=sim, intraday_odd=False, datetime=datetime(2026, 12, 31, 9, 1, 2))  # noqa: E731
        b._on_tick(None, t(True))
        self.assertEqual(b.quotes(["1000"]), {})                       # 試撮不算
        b._on_tick(None, t())
        self.assertEqual(b.quotes(["1000", "1001"]), {"1000": {"last": 20., "open": 19., "high": 21., "bid": 20., "ask": 20.}})
        s = b.src.snapshots([S["1000"]])[0]
        self.assertTrue(E.fresh(s, "2026-12-31"))
        self.assertFalse(E.fresh(s, "2027-01-04"))
        b.src.snapshots(list(S.values()))
        self.assertEqual(len(subs), 2)
        b.src.snapshots(list(S.values())[:150])
        self.assertEqual(len(b.subs()), 150)
        b.src.snapshots(list(S.values())[150:300])
        self.assertEqual(len(b.subs()), 190)
        b.drop("1000")
        self.assertEqual(b.src.last, {})

        def boom(_):
            raise ConnectionError
        b.api.snapshots = boom
        b._on_tick(None, t())
        self.assertEqual(b.quotes(["1000"])["1000"]["last"], 20.)

    def test_exhaust_why(self):
        import exhaust_live as X
        for px, w in (([103.5], "開高 3%"), ([100, 101], "只比開盤拉高 1.00%"), ([99, 102], "最高只到 +2.00%"), ([100, 104, 109.5, 108], "+9%"), ([100, 104, 105, 105], "沒有 5 分 K 收盤跌破"), ([], "沒有成交")):
            ex = X.Exhaust({"1": {"name": "測", "close": 100.}}, log=lambda *a: None)
            ex.bars["1"] = {i: [p, p, p, p] for i, p in enumerate(px)}
            self.assertIsNone(ex._eval("1", 8))
            self.assertIn(w, A.exhaust_why(ex, "1"))

    def test_same_stock_two_strategies_separate(self):
        self.add("2330")
        self.add("2330", strat="gWeak")
        self.go((9, 5), 3)
        self.go((9, 20), 3)
        self.go((13, 20), 3)
        self.assertEqual((self.e.qty("B2330"), self.e.qty("W2330")), ((10, 10, 0, 0),) * 2)

    def test_stop(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.set("2330", 107.5)
        self.go((9, 30), 4)
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))
        self.assertEqual(self.e.pos["B2330"]["exit"], "停損")
        self.go((13, 20), 3)
        self.assertEqual(self.b.sent, 2)      # 不會再補一次變成多單

    def test_stop_spike_between_polls(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.set("2330", 101., high=108.)
        self.go((9, 30), 2)
        self.assertEqual(self.e.qty("B2330")[1], 10)

    def test_empty_snapshot_stop_by_tick(self):
        """流量用完：快照回空值、不報錯 → 發警告，停損改用逐筆"""
        self.add("2330")
        self.go((9, 5), 2)
        self.b.empty, self.b.tk["2330"] = True, (101., 102.)
        self.go((9, 30), 40)
        self.assertEqual(self.e.qty("B2330")[1], 0)
        self.assertEqual([m for m in self.msg if "改用逐筆" in m], self.msg)
        self.assertEqual(len(self.msg), 1)
        self.b.tk["2330"] = (101., 107.5)       # 兩輪之間碰過停損又掉回來
        self.go((9, 40), 2)
        self.assertEqual((self.e.qty("B2330"), self.e.pos["B2330"]["exit"]), ((10, 10, 0, 0), "停損"))

    def test_empty_snapshot_no_tick_warns_and_still_covers(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.empty = True
        self.go((9, 30), 40)
        self.assertEqual(["停損沒有在盯：2330" in m for m in self.msg], [True])
        self.go((13, 20), 3)
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))

    def test_empty_snapshot_before_entry(self):
        self.add("2330")
        self.b.empty = True
        self.go((9, 5), 70)
        self.assertEqual(self.b.sent, 0)
        self.assertEqual(["還沒進場的不進場" in m for m in self.msg], [True])
        self.assertIn("買價", self.e.pos["B2330"]["skip"])

    def test_broker_tick_and_empty_snapshot(self):
        """真的 SimBroker 解析：空值快照不算有報價；試撮、零股不算成交"""
        from types import SimpleNamespace as N
        b = A.SimBroker.__new__(A.SimBroker)
        b._feeds, b._tk, b._mk, got = {}, {}, {}, []
        z = lambda **k: N(**{**dict(code="2330", close=0, open=0, high=0, buy_price=0, sell_price=0), **k})  # noqa: E731
        b.sj = N(QuoteType=N(Tick=1), QuoteVersion=N(v1=1))
        b.src = A.Quotes(b)
        b.api = N(Contracts=N(Stocks={"2330": 1}), snapshots=lambda c: [z()], set_on_tick_stk_v1_callback=lambda f: None, subscribe=lambda *a, **k: got.append("sub"))
        self.assertEqual(b.quotes(["2330"]), {})
        b.api.snapshots = lambda c: []
        self.assertEqual(b.quotes(["2330"]), {})
        b.ticks(["2330"], lambda *a: got.append(a[2]))
        b.ticks(["2330"])
        for px, sim, odd in ((99, 1, 0), (98, 0, 1), (105, 0, 0), (103, 0, 0)):
            b._on_tick(None, N(code="2330", close=px, simtrade=sim, intraday_odd=odd, datetime=None))
        self.assertEqual((b.tick("2330"), got), ((103., 105.), ["sub", 105., 103.]))

    def test_ticks_only_while_in_market(self):
        """等進場的不訂閱；進場才訂、補完就退；力竭候選看完訊號才退"""
        f = lambda now: self.sig  # noqa: E731
        f.need = {"3333"}
        self.e.signals, self.b.sub = f, {"3333"}
        self.add("2330")
        self.add("2317", strat="gWeak")
        self.go((9, 4), 3)
        self.assertEqual(self.b.sub, {"3333"})
        self.go((9, 5), 2)
        self.assertEqual(self.b.sub, {"3333", "2330"})
        f.need = set()
        self.go((9, 47), 1)
        self.assertEqual(self.b.sub, {"2330"})
        self.b.tk["2330"] = (107.5, 107.5)       # 逐筆碰停損：當輪就送回補，不等對帳
        n = self.b.sent
        self.go((10, 0), 1)
        self.assertEqual(self.b.sent, n + 1)
        self.go((10, 0, 10), 3)
        self.assertEqual((self.e.qty("B2330"), self.b.sub), ((10, 10, 0, 0), set()))

    def test_idle_sync_every_30s(self):
        self.add("2330")
        self.go((9, 5), 5)
        self.b.n = 0
        self.go((10, 0), 100)                    # 5 分鐘沒有在途委託
        self.assertEqual(self.b.n, 10)
        self.b.fill, self.b.n = 0, 0
        self.b.tk["2330"] = (107.5, 107.5)
        self.go((10, 6), 10)                     # 回補單掛著：每輪都對帳
        self.assertGreaterEqual(self.b.n, 9)

    def test_exhaust_enters_after_earlier_spike(self):
        """力竭的急拉常先碰過停損價：跌回來照做；進場後再碰才停損"""
        self.add("3333", strat="exhaust")
        self.b.set("3333", 104., high=108.)
        self.b.tk["3333"] = (104., 108.)
        self.go((9, 15), 10)
        self.assertEqual((self.e.qty("C3333")[1], self.e.qty("C3333")[0] > 0), (0, True))
        self.b.mk["C3333"] = 107.5
        self.go((9, 40), 3)
        self.assertEqual(self.e.pos["C3333"]["exit"], "停損")
        self.assertEqual(self.e.qty("C3333")[0], self.e.qty("C3333")[1])
        self.add("3334", strat="exhaust")
        self.b.set("3334", 108.)
        self.go((9, 41), 2)
        self.assertIn("碰停損", self.e.pos["C3334"]["skip"])

    def test_no_entry_after_touching_stop(self):
        self.add("2330")
        self.b.set("2330", 101., high=108.)
        self.go((9, 5), 2)
        self.assertEqual(self.b.sent, 0)

    def test_locked_limit_up(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.set("2330", 110.)
        self.b.fill = 0
        self.go((9, 30), 40)
        self.assertEqual(self.b.sent, 2)      # 只掛一張回補單排隊
        self.assertEqual(sum("鎖漲停" in m for m in self.msg), 1)
        self.assertTrue(self.e.report("d")["rows"][0]["uncovered"])

    def test_reprice_three_times_then_stop(self):
        self.add("2330")
        self.b.fill = 0
        self.go((9, 5), 60)
        self.assertEqual(self.b.sent, 3)
        self.assertEqual(self.e.qty("B2330"), (0, 0, 0, 0))
        self.assertEqual(self.e.used(), 0)

    def test_partial_fill_never_exceeds_cap(self):
        self.add("2330")
        self.b.fill = 4
        self.go((9, 5), 60)
        s = self.e.qty("B2330")[0]
        self.assertLessEqual(self.e.used("B2330"), 1e6 + 1)
        self.b.fill = True
        self.go((13, 20), 5)
        self.assertEqual(self.e.qty("B2330")[1], s)

    def test_unknown_but_arrived(self):
        self.add("2330")
        self.b.mode = "arrived"
        self.go((9, 5), 30)
        self.assertEqual((self.b.sent, self.e.qty("B2330")[0]), (1, 10))

    def test_unknown_and_lost_entry_not_resent(self):
        self.add("2330")
        self.b.mode = "lost"
        self.go((9, 5), 30)
        self.assertEqual(self.b.sent, 1)

    def test_unknown_and_lost_cover_retried(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.mode = "lost"
        self.b.set("2330", 108.)
        self.go((9, 30), 5)
        self.b.mode = None
        self.go((9, 31), 5)
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))

    def test_rejected_cover_retried_slowly(self):
        self.add("2330")
        self.go((9, 5), 2)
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
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))

    def test_restart_keeps_position_and_does_not_reenter(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.e = A.Engine(self.b, 2e6, 1.2e7, lambda now: self.sig, self.msg.append)
        self.go((9, 6), 5)
        self.assertEqual(self.b.sent, 1)
        self.b.set("2330", 107.5)
        self.go((9, 30), 3)
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))

    def test_no_sync_no_order(self):
        self.add("2330")
        self.b.down = True
        self.go((9, 5), 30)
        self.assertEqual(self.b.sent, 0)
        self.assertTrue(self.msg)

    def test_late_notshortable_halt(self):
        self.add("2330")
        self.go((9, 8), 2)
        self.assertIn("最晚", self.e.pos["B2330"]["skip"])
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

    def test_watch_running(self):
        r = lambda at, s="in_progress": {"created_at": at, "status": s}  # noqa: E731
        self.assertTrue(A.running([r("2026-12-29T00:15:06Z")], "2026-12-29"))
        for x in (r("2026-12-29T00:15:06Z", "queued"), r("2026-12-29T00:15:06Z", "completed"), r("2026-12-28T00:15:06Z")):
            self.assertFalse(A.running([x], "2026-12-29"))

    # ---------------- 收盤前一定出清
    def guard(self, start, alive, during=None):
        """假時鐘跑備援到收盤；during(now)＝同時間主程式做的事"""
        t, said = [datetime(2026, 12, 28, *start, tzinfo=A.TPE)], []

        def sleep(sec):
            t[0] += timedelta(seconds=sec)
            if during:
                during(t[0])
        A.guard("2026-12-28", clock=lambda: t[0], sleep=sleep, broker=lambda: self.b, is_alive=lambda d: alive(t[0]) if callable(alive) else alive, say=said.append)
        return said

    def test_guard_takes_over_when_main_died(self):
        self.add("2330", "2317")
        self.go((9, 5), 2)
        self.b.set("2330", 108.)
        said = self.guard((9, 40), False)
        self.assertEqual([x["tag"] for x in self.b.L if x["tag"].endswith("X")], ["B2330X", "B2317X"])     # 2330 停損先補，2317 等 13:20
        self.assertIn("接手", said[0])
        self.assertIn("部位 0", said[-1])

    def test_guard_and_main_never_double_cover(self):
        self.add("2330", "2317")
        self.go((9, 5), 2)
        said = self.guard((13, 15), True, self.e.step)
        self.assertEqual(len([x for x in self.b.L if x["tag"].endswith("X")]), 2)
        self.assertEqual(self.e.left(), ([], []))
        self.assertEqual(said, [])

    def test_guard_covers_when_main_hangs(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.guard((13, 15), True)       # 工作還在，但沒有在處理
        self.assertEqual([x["filled"] for x in self.b.L if x["tag"].endswith("X")], [10])
        self.go((13, 25), 5)             # 主程式醒來不會再補一次
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))

    def test_guard_leaves_queued_cover_alone(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.fill = 0
        said = self.guard((13, 15), True, self.e.step)
        self.assertEqual(len([x for x in self.b.L if x["tag"].endswith("X")]), 1)
        self.assertIn("還沒平倉", said[0])
        self.assertIn("沒補回", said[-1])
        self.assertTrue([m for m in self.msg if m.startswith("13:25")])

    def test_guard_relogin(self):
        self.add("2330")
        self.go((9, 5), 2)
        n = []

        def broker():
            n.append(1)
            if len(n) < 4:
                raise ConnectionError
            return self.b
        t = [datetime(2026, 12, 28, 13, 0, tzinfo=A.TPE)]
        A.guard("2026-12-28", clock=lambda: t[0], sleep=lambda s: t.__setitem__(0, t[0] + timedelta(seconds=s)), broker=broker, is_alive=lambda d: False, say=lambda s: None)
        self.assertEqual(len(n), 4)
        self.assertEqual([x["filled"] for x in self.b.L if x["tag"].endswith("X")], [10])

    def test_one_bad_stock_or_signal_error_does_not_block_others(self):
        self.add("2330", "2317")
        self.go((9, 5), 2)
        self.e.b = b = type("X", (Fake,), {"info": lambda s, c: None if c == "2330" else Fake.info(s, c)})()
        b.__dict__ = self.b.__dict__

        def boom(now):
            raise KeyError
        self.e.signals = boom
        self.b.set("2317", 108.)
        self.go((9, 50), 2)
        self.assertEqual(self.e.qty("B2317")[1], 10)
        self.go((13, 20), 2)
        self.assertTrue([m for m in self.msg if "2330 處理時出錯" in m])

    def test_partial_cover_resent_after_cancel(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.b.fill = 4
        self.go((13, 20), 2)
        self.b.L[-1]["status"] = "Cancelled"      # 剩下的被取消 → 補送剩下的 6 張
        self.b.fill = True
        self.go((13, 21), 3)
        self.assertEqual(self.e.qty("B2330"), (10, 10, 0, 0))

    def test_closing(self):
        self.add("2330")
        self.go((9, 5), 2)
        self.assertIn("沒補回", A.closing(self.b, self.e)[1])
        self.go((13, 20), 2)
        self.assertEqual(A.closing(self.b, self.e), (False, "✅ 收盤核對：部位 0"))
        for hold, bad in (({"2890": False}, False), ({"2330": False}, True), ({"9999": True}, True), (None, False)):
            self.b.hold = hold
            self.assertEqual(A.closing(self.b, self.e)[0], bad)
        self.b.down = True
        self.assertIn("不知道", A.closing(self.b, self.e)[1])

    def test_simulation_locked(self):
        src = Path(A.__file__).read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"Shioaji\(([^)]*)\)", src), ["simulation=True"])
        self.assertNotIn("activate" + "_ca", src)
        os.environ.update(SHIOAJI_SIM_API_KEY="x", SHIOAJI_SIM_SECRET_KEY="y", SHIOAJI_API_KEY="x")
        with self.assertRaises(SystemExit):
            A.SimBroker()
        os.environ.update(AUTOTRADE_NAME_CAP="100", AUTOTRADE_DAY_CAP="2000")      # 舊設定：單檔、三個策略總額
        self.assertEqual(A.caps(), (500, 3000))
        os.environ.update(AUTOTRADE_NAME_CAP="500", AUTOTRADE_DAY_CAP="3000")
        self.assertEqual(A.caps(), (500, 3000))
        os.environ.pop("AUTOTRADE_NAME_CAP", None)
        with self.assertRaises(SystemExit):
            A.caps()


if __name__ == "__main__":
    unittest.main()
