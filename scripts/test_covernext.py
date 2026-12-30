#!/usr/bin/env python3
"""融券最後回補日隔天放空自我測試：python3 scripts/test_covernext.py（假報價、不登入、不推播）
test_replay 用歷史停券預告重跑名單和用股票價的損益，和研究逐筆明細比對。"""
import csv
import gzip
import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import covernext_intraday as I
import covernext_live as L

DAY = "2026-12-30"


def ts(h, m, s=0):
    return int(datetime(2026, 12, 30, h, m, s, tzinfo=timezone.utc).timestamp() * 1e9)


def snap(code, t, o=100.0, h=100.0, c=100.0, bid=0, ask=0):
    return NS(code=code, ts=ts(*t), open=o, high=h, close=c, buy_price=bid, sell_price=ask, buy_volume=5, sell_volume=5, total_volume=50)


def row(code):
    return {"code": code, "name": code, "close": 100.0, "stop": 107.5, "lu": 110.0, "ld": 90.0, "why": "除息", "market": "上市", "rank": 1, "valYi": 12.0,
            "shortRatio": 6.0, "until": "2027-01-04"}


def watch(codes, mini=()):
    w = I.Watch([row(c) for c in codes], DAY, log=lambda *_: None)
    w.stk = {}
    w.fut = {c: {"std": NS(code=f"F{c}")} | ({"mini": NS(code=f"M{c}")} if c in mini else {}) for c in codes}
    w.save = lambda: None
    w.sent = []
    w.send = lambda m: w.sent.append(m.text())
    return w


def at(h, m, s=0):
    return datetime(2026, 12, 30, h, m, s, tzinfo=L.TPE)


def go(w, t, *snaps):
    w.step(at(*t), {s.code: s for s in snaps})


def test_intraday():
    w = watch(["1", "2", "3", "4"], mini=("4",))
    go(w, (9, 0, 1), snap("1", (8, 59)))                       # 開盤前的試撮：不能當開盤
    assert w.rec["1"] == {} and not w.sent
    S = lambda t, h2=100.0, c=99.0: [snap("1", t, h=101, c=c), snap("F1", t, bid=99.5, ask=99.8), snap("2", t, h=h2), snap("F2", t, bid=100, ask=100.5),   # noqa: E731
                                     snap("3", t, o=110.0, h=110), snap("F3", t, bid=109), snap("4", t, c=c), snap("F4", t), snap("M4", t, bid=99, ask=99.4)]
    go(w, (9, 0, 6), *S((9, 0, 5)))
    r = w.rec
    assert (r["1"]["futIn"], r["3"]["skip"], r["4"]["kind"], r["4"]["futIn"]) == (99.5, "開盤漲停", "mini", 99)
    assert len(w.sent) == 1 and "今天 3 檔" in w.sent[0] and "限價 99.5" in w.sent[0]
    go(w, (10, 0), *S((10, 0), h2=107.5))
    assert r["2"]["futStop"] == 100.5 and "停損" in w.sent[1]
    go(w, (10, 1), *S((10, 1), h2=108))
    assert len(w.sent) == 2                                    # 停損只推一次
    go(w, (13, 30, 2), *S((13, 24, 59), h2=108))
    assert "closeAt" not in r["1"]                             # 收盤還沒撮合
    go(w, (13, 30, 9), *S((13, 30, 0), h2=108, c=98.0))
    assert r["1"]["futOut"] == 99.8 and r["4"]["futOut"] == 99.4
    q = ["x", 0, 100, 101, 97, 98, 0, 0, 0]
    t = L.settle(row("1"), r["1"], q, DAY)
    assert t["ret"] == 1.77 and t["futGross"] == round(-(99.8 / 99.5 - 1) * 100, 3) and t["gapPct"] == -2.3
    t = L.settle(row("2"), r["2"], ["x", 0, 100, 108, 97, 98], DAY)
    assert t["exitWhy"] == "停損" and t["ret"] == -7.73 and t["futOut"] == 100.5
    assert L.settle(row("3"), r["3"], ["x", 0, 110, 110, 97, 98], DAY)["ret"] is None
    assert L.settle(row("1"), {}, ["x", 0, 100, 110, 99, 110], DAY)["exitWhy"] == "停損"
    t = L.settle(row("1"), {"futWhy": "盤中程式沒有紀錄"}, q, DAY)
    assert t["ret"] == 1.77 and t["futRet"] is None and t["futWhy"]


def test_late_and_missing():
    w = watch(["1"])
    go(w, (10, 0), snap("1", (10, 0)), snap("F1", (10, 0), bid=99, ask=100))
    assert "futIn" not in w.rec["1"] and "太晚" in w.rec["1"]["futWhy"] and w.sent[0].startswith("⏰ 補發")
    w = watch(["1"])
    go(w, (9, 0, 5), snap("1", (9, 0, 4)), snap("F1", (9, 0, 4)))
    assert w.rec["1"]["futWhy"] == "開盤當下個股期沒有買價" and "不知道" in w.sent[0]


def test_backfill():
    tk = lambda t, bid, ask, px=100.0: {"t": t, "px": px, "bid": bid, "ask": ask}  # noqa: E731
    data = {"S": [tk("09:00:03", 99, 100), tk("13:29:10", 100, 101), tk("13:29:46", 107, 108, 107.5)], "F": [tk("08:50:00", 98, 99), tk("09:00:07", 99.5, 100), tk("09:00:20", 90, 91), tk("13:29:50", 97, 97.5), tk("13:40:00", 80, 81)]}
    get = lambda k, a, b: [r for r in data[k.code] if a <= r["t"] <= b]  # noqa: E731
    r = I.recover(row("1"), {}, {"std": NS(code="F")}, NS(code="S"), get, lambda k: [("09:01:00", 101.0)])
    assert (r["futIn"], r["futOut"], r["open"]) == (99.5, 97.5, 100.0) and "stopAt" not in r
    r = I.recover(row("1"), {"open": 100.0, "kind": "std", "futIn": 99.0}, {"std": NS(code="F")}, NS(code="S"), get, lambda k: [("13:30:00", 108.0)])
    assert r["futIn"] == 99.0 and r["stopAt"] == "13:29:51" and r["futStop"] == 97.5   # 盤中記到的不改
    assert I.recover({**row("1"), "lu": 100.0}, {}, {"std": NS(code="F")}, NS(code="S"), get, None)["skip"] == "開盤漲停"


def test_no_heavy_import():
    """盤中環境只有 shioaji、requests：不可以間接用到 numpy、pandas（2026-12-30 因此整天沒啟動）"""
    import subprocess
    import sys
    code = "import sys; sys.modules['numpy'] = sys.modules['pandas'] = None; import covernext_intraday"
    subprocess.run([sys.executable, "-c", code], check=True, cwd=I.__file__.rsplit("/", 1)[0])


def test_contracts():
    c = lambda code, d: NS(code=code, delivery_date=d)  # noqa: E731
    api = NS(Contracts=NS(Futures=NS(DVF=[c("DVFR1", "2027-01-20"), c("DVFB7", "2027-02-17"), c("DVFA7", "2027-01-20")], PUF=[c("PUFA7", "2027-01-20")])))
    f = I.contracts(api, {"2454"}, "2026-12-30")
    assert f["2454"]["std"].code == "DVFA7" and f["2454"]["mini"].code == "PUFA7"
    assert I.contracts(api, {"2454"}, "2027-01-20")["2454"]["std"].code == "DVFB7"   # 今天到期換下個月


def test_merge():
    old = [["1101", "a", "2026-12-20", "", "除息"], ["1102", "b", "2026-12-30", "", "除息"]]
    new = [["1103", "c", "2026-12-31", "", "除息"], ["00878", "e", "2026-12-31", "", "分配收益"]]
    assert [r[0] for r in L.merge(old, new, "2026-12-27")] == ["1101", "1103"]   # 以前的留、取消的拿掉、ETF 不要
    assert L.roc("1160104") == L.roc("116/01/04") == "2027-01-04"


def test_summary():
    ts_ = [{"ret": 1.0, "futRet": .5, "gapPct": -.63, "basisIn": 0., "basisOut": 0., "valYi": 20, "shortRatio": 6}] * 30
    s = L.summary(ts_)
    assert s["nFut"] == 30 and "不能做" in s["review"] and s["big"]["n"] == 30
    assert L.summary([])["n"] == 0


def test_replay():
    days = sorted(f.stem for f in (L.DATA / "daily").glob("20*.json"))
    first = days[20]   # 之前湊不滿 20 日均成交
    sf = set(json.loads((L.DATA / "strategy" / "stockfutures.json").read_text())["codes"])
    term = {"tw": {"rows": []}, "tp": {"rows": []}}
    for mk, c, a, z, w in json.load(gzip.open(L.DATA / "research" / "swing51" / "term.json.gz")):
        term[mk]["rows"].append([c, c, a, z, w])
    bt = {}
    with open(L.DATA / "research" / "reports" / "dt_covernext_trades.csv", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            bt[(r["進場日"], r["代號"])] = float(r["報酬%（扣成本）"])
    cache = {}
    load = lambda d: cache.setdefault(d, L._q(d))  # noqa: E731
    mine = {}
    for i, T in enumerate(days[:-1]):
        d = days[i + 1]
        if i < 19:
            continue
        cand, _ = L.pick(T, term, days[:i + 1], sf, load)
        for x in cand:
            t = L.settle(x, {}, load(d).get(x["code"]), d)
            if t["ret"] is not None:
                mine[(d, x["code"])] = t["ret"]
    b = {k: v for k, v in bt.items() if first <= k[0] <= days[-1]}
    if not b:
        return print("data/daily 已經沒有研究期間的日子，略過重播")
    end = max(k[0] for k in b)
    mine = {k: v for k, v in mine.items() if k[0] <= end}
    both = mine.keys() & b.keys()
    close = sum(abs(mine[k] - b[k]) <= 0.2 for k in both)
    print(f"重播 {first} 起：本程式 {len(mine)} 筆、研究 {len(b)} 筆、相同 {len(both)} 筆，其中報酬差 ≤ 0.2% 的 {close} 筆")
    print("  只有本程式：", sorted(mine.keys() - b.keys())[:12], "\n  只有研究：", sorted(b.keys() - mine.keys())[:12])
    print(f"  平均：本程式 {sum(mine.values()) / len(mine):+.2f}%、研究 {sum(b.values()) / len(b):+.2f}%")
    assert len(both) >= 0.98 * len(b) and len(mine) <= 1.02 * len(b) and close >= 0.95 * len(both)


if __name__ == "__main__":
    for k, f in list(globals().items()):
        if k.startswith("test_"):
            f()
            print("ok", k)
