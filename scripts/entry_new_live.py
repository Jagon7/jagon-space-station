#!/usr/bin/env python3
"""
當沖空新進場規則的開盤推播（2026-12-27 使用者選「三個都換，舊版照樣記錄」；研究 docs/research/dtentry.md；只推播、不下單）
  隔夜強日內弱：09:00:45 推 → 09:01 放空（最晚 09:03）。先照原規則取前 10 檔，再把進場分數低於門檻的拿掉（不遞補）
  85g         ：09:01 推 → 09:05 放空（最晚 09:07）。早上名單全部算分數，過門檻的照分數高到低取前 7 檔（不用舊的因子分數篩）
  漲停隔日黑K ：不用分數，只改時間，在 limitup_live.py
分數：entry_score.py；算不出來 → 不篩、照原名單推，並在推播寫明
09:01 是研究測過最好的時間：09:02 每筆 +0.23%、09:03 +0.22%，再晚沒測好處，所以最晚 09:03
紀錄：data/strategy/dtentry_fills.json（當天覆蓋；晚上 dtentry_paper.py 和舊版並排算損益）
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from dt_open_live import OpenWatch
from entry_score import EntryScore

STOP_TX = "停損昨收 +7.5%"
H1 = {"H1": {"title": "🌗 隔夜強日內弱", "at": (9, 0, 45), "entry_at": (9, 1), "late": (9, 3), "top": 10, "gapOpen": True, "gapIncl": True,
             "entry": "09:01 放空・最晚 09:03", "color": "#7C3AED", "side": "空（當沖）", "score": "H1",
             "cond": "✅ 進場條件：昨晚名單照 Z 往下，扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的取前 10 檔；再把進場分數最差的三成拿掉（不遞補）；"
                     f"09:01 限價掛當下成交價放空、最晚 09:03；{STOP_TX}；沒停損收盤回補。只推播、不下單"}}
G85 = {"g85New": {"title": "🎯 85g 開高走低", "at": (9, 1), "entry_at": (9, 5), "late": (9, 7), "lohi": True, "max": 7,
                  "entry": "09:05 放空・最晚 09:07", "color": "#D97706", "side": "空（當沖）", "score": "g85", "zlab": False,
                  "cond": "✅ 進場條件：早上名單裡開高 0～3%、開盤沒過停損價，進場分數在前一半的才空，照分數高到低最多 7 檔；"
                          f"09:05 限價掛當下成交價放空、最晚 09:07，之前碰停損不做；{STOP_TX}；沒停損收盤回補。只推播、不下單"}}
NO_SCORE = "⚠️ 今天算不出進場分數（{why}），沒有用分數篩，照原名單列；要做請自己減量"


def fresh(s, today: str) -> bool:
    """今天 09:00 以後有成交的快照才算（還沒開盤的股票，快照可能還是昨天的）；永豐 ts 是把台灣時間當 UTC"""
    t = datetime.fromtimestamp(int(s.ts) / 1e9, timezone.utc)
    return t.date().isoformat() == today and t.hour >= 9 and (s.total_volume or 0) > 0


class Opens:
    """全市場開盤價 → 進場分數；兩個策略共用一份"""

    def __init__(self, today: str, log=print, path: Path | None = None):
        self.E, self.log, self.api, self.today = EntryScore.load(today, path), log, None, today
        self.why = "" if self.E else "昨晚的大盤資料沒準備好"

    def refresh(self):
        if not self.E or not self.api:
            return
        o, ref = {}, {}
        try:
            cons = {}
            for c in self.E.codes():
                k = self.api.Contracts.Stocks[c]
                if k is not None and float(k.reference or 0) > 0:
                    cons[c] = k
                    ref[c] = float(k.reference)
            cs = list(cons)
            for i in range(0, len(cs), 480):   # 永豐一次最多 500 檔
                for s in self.api.snapshots([cons[c] for c in cs[i:i + 480]]):
                    if s.open and fresh(s, self.today):
                        o[s.code] = float(s.open)
        except Exception as e:  # noqa: BLE001
            self.log(f"進場分數：全市場快照失敗 {e}")
        self.E.opens(o, ref)
        self.why = "" if self.E.ready() else f"只拿到 {len(o)}／{len(self.E.codes())} 檔的開盤價"
        self.log(f"進場分數：開盤價 {len(o)}／{len(ref)} 檔" + (f"；{self.why}" if self.why else ""))


class EntryWatch(OpenWatch):
    def __init__(self, *a, opens: Opens | None = None, **kw):
        super().__init__(*a, **kw)
        self.opens = opens

    def _fresh(self, s) -> bool:
        return fresh(s, self.today)

    def _pick(self, k):
        cfg = self.S[k]
        go, skip = super()._pick(k)
        if go:
            self.opens.refresh()
        E, res = self.opens.E, {}
        if go and E and not self.opens.why:
            res = {x["code"]: E.passed(cfg["score"], x["code"]) for x, _ in go}
        ok = any(v[1] is not None for v in res.values())
        cfg["head"] = "" if ok or not go else NO_SCORE.format(why=self.opens.why or "候選都不在昨晚的名單")
        if ok:
            keep, cut = [], []
            for x, gap in go:
                p, v, th = res[x["code"]]
                x["_score"] = None if v is None else round(v, 3)
                if p:
                    x["_why"] = f"進場分數 {v:+.2f}（要 ≥ {th:.2f}）" + (f"・Z {x.get('z', 0):+.2f}・第 {x.get('rank', '?')} 名" if k == "H1" else "")
                    keep.append((x, gap))
                else:
                    cut.append((x, gap, "算不出進場分數" if v is None else f"進場分數 {v:+.2f}，低於 {th:.2f}"))
            go, skip = keep, cut + skip   # 被分數擋掉的列前面
            if cfg.get("max"):
                go.sort(key=lambda t: -t[0]["_score"])
        elif go:
            for x, _ in go:
                x["_why"] = "沒有進場分數" + (f"・Z {x.get('z', 0):+.2f}・第 {x.get('rank', '?')} 名" if k == "H1" else "")
        if cfg.get("max") and len(go) > cfg["max"]:
            skip += [(x, g, f"已滿 {cfg['max']} 檔" + (f"（進場分數 {x['_score']:+.2f}）" if x.get("_score") is not None else "")) for x, g in go[cfg["max"]:]]
            go = go[:cfg["max"]]
        return go, skip


def load(data: Path, today: str, send=None, log=print) -> list[EntryWatch]:
    op, rec = Opens(today, log, data / "strategy" / "entry_score_today.json"), data / "strategy" / "dtentry_fills.json"
    h = EntryWatch.load(data / "strategy" / "dt50_today.json", today, send=send, log=log, strats=H1, record=rec, opens=op)
    h.path = None   # 前一晚就有
    g = EntryWatch.load(data / "strategy" / "dt_morning.json", today, send=send, log=log, strats=G85, record=rec, opens=op)
    log(f"新進場規則：隔夜強日內弱 {len(h.codes())} 檔、85g {len(g.codes())} 檔；進場分數 {'準備好了' if op.E else '沒有今天的資料，照原名單推'}")
    return [h, g]
