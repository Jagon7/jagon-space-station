#!/usr/bin/env python3
"""
當沖空「進場分數」即時版（研究 docs/research/dtentry.md；2026-12-27 使用者決定上線）：前一天大盤越弱、個股今天開得越高，分數越高
分數＝預估每筆淨報酬 %，15 個 09:00 開盤就知道的條件，權重與百分位表在 data/research/dtentry/score.json 的 s1（只用 2020-06～2023 算的，不自動調）
  隔夜強日內弱：分數 ≥ 砍 30% 的門檻才空；85g：≥ 砍 50% 的門檻才空
  85g 的回測原本用 09:05 版（20 個條件）；其中 4 個盤中平均值即時算不準，改用這個 09:00 版，樣本外夏普 0.90（09:05 版 0.91）
  台指期開盤跳空權重只有 −0.01，即時版當中間值（0）
流程：dt-evening：build → data/strategy/entry_score_today.json（前一天收盤就知道的部分＋每檔最像的 10 檔）
      隔天 flow_live：EntryScore.load() → opens(全市場開盤價) → score(代號)
用法：python scripts/entry_score.py build｜check（拿 repo 日線重算最近的日子，和研究的分數逐筆比對，要先跑過 research_dtentry.py sim）
"""
from __future__ import annotations

import bisect
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TODAY = DATA / "strategy" / "entry_score_today.json"
MODEL = ROOT / "data" / "research" / "dtentry" / "score.json"
CUT = {"H1": "30", "g85": "50"}     # 砍掉分數最低的幾 %（樣本內百分位），固定不調
GMAX = {"H1": 0.055, "g85": 0.035}  # 開高上限（隔夜強日內弱 5%、85g 3%）多留 0.5 個百分點，算前一晚的最高可能分數用
PEERS, WIN = 10, 120                # 類股＝過去 120 天（到上個月底）扣掉大盤後走勢最像的 10 檔
MIN_OPEN = 0.5                      # 全市場至少一半的股票有開盤價才算
TPE = timezone(timedelta(hours=8))


def otc_closes() -> dict:
    """櫃買指數收盤 {日期: 收盤}：櫃買中心月查詢（這個月＋上個月）；抓不到用 repo 既有的"""
    out = {}
    try:
        out.update({r[0]: r[4] for r in json.loads((DATA / "research" / "otc_index.json").read_text(encoding="utf-8"))[-60:]})
    except (OSError, ValueError):
        pass
    try:
        from fetch_otc_index import month
        t = datetime.now(TPE).date()
        p = t.replace(day=1) - timedelta(days=1)
        for y, m in ((p.year, p.month), (t.year, t.month)):
            out.update({r[0]: r[4] for r in month(y, m)})
    except Exception as e:  # noqa: BLE001
        print("櫃買指數抓不到：", repr(e)[:200])
    return out


def pre(M: dict, t: int, tw: list, otc: dict, codes: list[str], month: str) -> dict:
    """t 收盤後就知道的部分。month＝要做的那天的月份（類股用上個月底以前 120 天的走勢）；codes＝要算的股票"""
    import numpy as np
    days, C, O, r1 = M["days"], M["C"], M["O"], M["r1"]
    liq = np.nan_to_num(M["val20"]) >= 5e7
    with np.errstate(invalid="ignore", divide="ignore"):
        body = C / O - 1
    u, f = liq[t], lambda v: None if v is None or not np.isfinite(v) else round(float(v), 5)
    mean = lambda x: float(np.nanmean(x)) if np.isfinite(x).any() else float("nan")  # noqa: E731
    o0, o1 = otc.get(days[t]), otc.get(days[t - 1])
    mk = {"加權1日": f(tw[t] / tw[t - 1] - 1), "加權5日": f(tw[t] / tw[t - 5] - 1), "加權離20日線": f(tw[t] / np.mean(tw[t - 19:t + 1]) - 1), "櫃買1日": f(o0 / o1 - 1) if o0 and o1 else None,
          "上漲家數比": f(mean(np.where(np.isfinite(r1[t, u]), r1[t, u] > 0, np.nan))), "股池實體1日": f(mean(body[t, u]))}
    m0 = next((i for i in range(t, -1, -1) if days[i][:7] < month), -1) + 1       # 這個月第一個交易日的位置
    ci, st = {c: j for j, c in enumerate(M["codes"])}, {}
    X = None
    if m0 > WIN:                                                                     # 第 0 天沒有漲跌
        w = (r1 - np.nanmean(np.where(liq, r1, np.nan), axis=1, keepdims=True))[m0 - WIN:m0]
        ok = (np.isfinite(w).sum(0) >= WIN * .9) & liq[m0 - 1]
        X = np.where(np.isfinite(w), w, 0.0)
        X = (X - X.mean(0)) / np.maximum(X.std(0), 1e-9)
        X[:, ~ok] = 0
    for c in codes:
        j = ci.get(c)
        if j is None:
            continue
        s = {"個股1日": f(r1[t, j])}
        if X is not None:
            q = X.T @ X[:, j] / WIN
            q[j] = -9
            p = np.argsort(-q, kind="stable")[:PEERS]
            js = p[q[p] > .1]
            if len(js) >= 3:
                r5 = np.exp(np.log1p(np.nan_to_num(r1[t - 4:t + 1, js])).sum(0)) - 1
                s |= {"peers": [M["codes"][k] for k in js], "K類股1日": f(mean(r1[t, js])), "K類股5日": f(mean(r5)), "K類股實體": f(mean(body[t, js]))}
        st[c] = s
    return {"asof": days[t], "mk": mk, "liq": [c for c, k in zip(M["codes"], u) if k], "s": st}


class EntryScore:
    def __init__(self, doc: dict, model: dict | None = None):
        self.doc, m = doc, (model or json.loads(MODEL.read_text(encoding="utf-8"))["s1"])
        self.b, self.pct, self.cut, self.lab = m["係數"], m["百分位"], m["切點"], m["條件中文"]
        self.gap: dict[str, float] = {}

    @classmethod
    def load(cls, today: str, path: Path | None = None):
        """今天的才用；缺任何一個大盤條件也不用（寧可照舊規則，不要用缺一半的分數）"""
        try:
            doc = json.loads((path or TODAY).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return cls(doc) if doc.get("date") == today and all(v is not None for v in doc["mk"].values()) else None

    def codes(self) -> list[str]:
        """要看開盤價的股票：20 日均成交 ≥ 5,000 萬的全部＋類股＋候選"""
        return sorted(set(self.doc["liq"]) | set(self.doc["s"]) | {p for x in self.doc["s"].values() for p in x.get("peers", [])})

    def opens(self, o: dict[str, float], ref: dict[str, float]):
        """{代號: 開盤價}、{代號: 今天的參考價}"""
        self.gap = {c: o[c] / ref[c] - 1 for c in o if o.get(c) and ref.get(c)}

    def ready(self) -> bool:
        u = self.doc["liq"]
        return bool(u) and sum(c in self.gap for c in u) >= MIN_OPEN * len(u)

    def _rank(self, k: str, x: float | None) -> float:
        """在樣本內排第幾百分位 − 0.5；缺值＝中間"""
        if x is None or not math.isfinite(x):
            return 0.0
        q = self.pct[k]
        i = bisect.bisect_left(q, x)
        if i == 0 or i >= len(q):
            return (-0.5 if i == 0 else 0.5)
        a, b = q[i - 1], q[i]
        return (i - 1 + (x - a) / (b - a if b > a else 1)) / (len(q) - 1) - 0.5

    def score(self, c: str) -> float | None:
        """None＝算不出來（還沒開盤或不在名單）"""
        s, g = self.doc["s"].get(c), self.gap
        if s is None or c not in g or not self.ready():
            return None
        m = lambda cs: (lambda v: sum(v) / len(v) if v else None)([g[x] for x in cs if x in g])  # noqa: E731
        pk, k1 = m(s.get("peers", [])), s.get("K類股1日")
        x = {**self.doc["mk"], "今開股池跳空": m(self.doc["liq"]), "K類股1日": k1, "K類股5日": s.get("K類股5日"), "K類股實體": s.get("K類股實體"),
             "個股減類股": s["個股1日"] - k1 if k1 is not None and s["個股1日"] is not None else None, "今開K類股跳空": pk, "今開減類股": g[c] - pk if pk is not None else None, "今開跳空": g[c]}
        return self.b["常數"] + sum(b * self._rank(k, x.get(k)) for k, b in self.b.items() if k != "常數")

    def best(self, key: str, c: str) -> float | None:
        """前一晚：開盤才知道的條件全部取最有利的值，今天最高可能幾分（只會高估、不會低估，所以不會誤刪過得了的）"""
        s = self.doc["s"].get(c)
        if s is None:
            return None
        k1 = s.get("K類股1日")
        x = {**self.doc["mk"], "K類股1日": k1, "K類股5日": s.get("K類股5日"), "K類股實體": s.get("K類股實體"),
             "個股減類股": s["個股1日"] - k1 if k1 is not None and s["個股1日"] is not None else None}
        v = self.b["常數"] + sum(b * self._rank(k, x.get(k)) for k, b in self.b.items() if k in x)
        v += sum(abs(self.b[k]) * 0.5 for k in ("今開股池跳空", "今開K類股跳空", "今開減類股") if k in self.b)
        return v + max(self.b["今開跳空"] * self._rank("今開跳空", g) for g in (0.0, GMAX[key]))

    def hopeless(self, key: str) -> list[str]:
        """前一晚就確定明天過不了門檻的股票"""
        th = self.cut[CUT[key]]
        return [c for c in self.doc["s"] if (v := self.best(key, c)) is not None and v < th]

    def passed(self, key: str, c: str) -> tuple[bool | None, float | None, float]:
        """(過不過；None＝算不出來, 分數, 門檻)"""
        v, th = self.score(c), self.cut[CUT[key]]
        return (None if v is None else v >= th), v, th


def excluded(key: str, day: str, data: Path | None = None) -> set[str]:
    """day 這天因為進場分數不做的股票（推播、網頁名單都不列；紙上紀錄照留）：
    前一晚＝最好情況也過不了門檻的；09:00 開盤判斷過之後＝實際低於門檻的"""
    st, out = (data or DATA) / "strategy", set()
    try:
        d = json.loads((st / "entry_score_today.json").read_text(encoding="utf-8"))
        if d.get("date") == day:
            out |= set((d.get("no") or {}).get(key) or [])
    except (OSError, ValueError):
        pass
    try:
        d = json.loads((st / "dtentry_fills.json").read_text(encoding="utf-8"))
        if d.get("date") == day:
            out |= {c for c, r in ((d.get("strats") or {}).get({"g85": "g85New"}.get(key, key)) or {}).items() if str(r.get("skip") or "").startswith("進場分數")}
    except (OSError, ValueError):
        pass
    return out


def matrix(n: int = 400):
    import research_dt50_live as R
    M = R.load(n)
    tw = [(json.loads((DATA / "daily" / f"{d}.json").read_text(encoding="utf-8")).get("ix") or [None])[0] for d in M["days"]]
    for i, v in enumerate(tw):
        tw[i] = v or tw[i - 1]
    return M, tw


def cand_codes() -> list[str]:
    """明天可能要算分數的：隔夜強日內弱名單、85g 候選（網站資料還沒產生就讀 public/data）"""
    out = set()
    try:
        out |= {r["code"] for r in json.loads((DATA / "strategy" / "dt50_today.json").read_text(encoding="utf-8")).get("H1") or []}
    except (OSError, ValueError):
        print("沒有 dt50_today.json")
    try:
        out |= {r["code"] for r in json.loads((ROOT / "public" / "data" / "85g.json").read_text(encoding="utf-8")).get("cand") or []}
    except (OSError, ValueError):
        print("沒有 85g.json")
    return sorted(out)


def build() -> int:
    from build_strategy import next_trading_day
    M, tw = matrix()
    t = len(M["days"]) - 1
    hol = set(json.loads((DATA / "calendar.json").read_text(encoding="utf-8")).get("holidays", []))
    nxt = next_trading_day(M["days"][t], hol)
    import numpy as np
    top = [M["codes"][j] for j in np.argsort(-np.nan_to_num(M["VAL"][t]), kind="stable")[:40]]      # 85g 名單早上才定案：成交值前 40 名都先算好
    doc = {"date": nxt, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), **pre(M, t, tw, otc_closes(), sorted(set(cand_codes()) | set(top)), nxt[:7])}
    if all(v is not None for v in doc["mk"].values()):   # 大盤條件有缺 → 明天不用分數篩，這裡也不排除
        E = EntryScore(doc)
        doc["no"] = {k: E.hopeless(k) for k in CUT}
        print("前一晚就確定過不了門檻：" + "、".join(f"{k} {len(v)}／{len(doc['s'])} 檔" for k, v in doc["no"].items()))
    TODAY.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    n = sum("peers" in x for x in doc["s"].values())
    if doc["s"] and n < len(doc["s"]) / 2:   # 2026-12-31：12 月 data/daily 不夠長（類股要月初前 120 天＋20 日均量暖身），整個月類股條件全缺、被當中間值
        msg = f"進場分數：{nxt} 類股條件只有 {n}／{len(doc['s'])} 檔算得出來（類股要上個月底以前 {WIN} 天走勢），缺的當中間值"
        print(f"::warning::{msg}")
        (Path("/tmp") / "entry_score_warn.txt").write_text(msg + "\n", encoding="utf-8")
    print(f"進場分數：{doc['asof']} 收盤 → {nxt}；大盤 {doc['mk']}；全市場 {len(doc['liq'])} 檔、候選 {len(doc['s'])} 檔（有類股的 {n}）")
    if any(v is None for v in doc["mk"].values()):
        print("::warning::大盤條件有缺，明天照舊規則推：", [k for k, v in doc["mk"].items() if v is None])
    return 0


def check() -> int:
    """最近的日子用 repo 日線重算，和研究（Yahoo 日線）的分數比：差多少、過不過門檻一不一致"""
    import numpy as np
    import research_dtentry as R
    SC, CO = R.scores()
    M, tw = matrix()
    otc = {r[0]: r[4] for r in json.loads((DATA / "research" / "otc_index.json").read_text(encoding="utf-8"))}
    ci, out = {c: j for j, c in enumerate(M["codes"])}, []
    for k, key in (("H", "H1"), ("G", "g85")):
        q = R.load(k).merge(SC, on=["d", "c"], how="left")
        q = q[q.d > M["days"][WIN + 2]]
        for d, g in q.groupby("d"):
            if d not in M["days"]:
                continue
            i = M["days"].index(d)
            E = EntryScore({"date": d, **pre(M, i - 1, tw, otc, list(g.c), d[:7])})
            E.opens({c: float(M["O"][i, j]) for c, j in ci.items() if np.isfinite(M["O"][i, j])}, {c: float(M["REF"][i, j]) for c, j in ci.items() if np.isfinite(M["REF"][i, j])})
            for c, s1 in zip(g.c, g.s1):
                ok, v, th = E.passed(key, c)
                out.append((key, d, c, s1, v, ok, s1 >= th, "peers" in E.doc["s"].get(c, {}), E.doc["mk"]["櫃買1日"] is not None))
    for key in CUT:
        z = [x for x in out if x[0] == key and x[4] is not None]
        a, b = np.array([x[3] for x in z]), np.array([x[4] for x in z])
        print(f"{key}：{z[0][1]}～{z[-1][1]} {len(z)} 筆（算不出 {sum(x[0] == key for x in out) - len(z)}、沒類股 {sum(not x[7] for x in z)}、沒櫃買 {sum(not x[8] for x in z)}）；相關 {np.corrcoef(a, b)[0, 1]:.3f}、平均差 {np.abs(a - b).mean():.3f}、過不過一致 {np.mean([x[5] == x[6] for x in z]) * 100:.1f}%")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit({"build": build, "check": check}[sys.argv[1]]())
