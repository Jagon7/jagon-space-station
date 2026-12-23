#!/usr/bin/env python3
"""
當沖空（85g、高當沖比、空族群弱勢）開盤後即時推播 → Telegram（flow_live.py 的逐筆成交餵資料；只看報價、不下單）
使用者 2026-12-23：「所有當沖策略在盤中觸發訊號都要發即時推播」。以前這三個只有 08:30 推候選＋條件，開盤後哪幾檔真的符合沒有推。
名單：data/strategy/dt_morning.json（notify.py 08:30 正式版實際推出的名單；date＝今天才用）
  85g      09:01 推：開盤價在 lo～hi（85g.json 的開高區間）而且 < 停損價 → 09:01～09:05 市價放空
  高當沖比 09:01 推：開盤跳空在 gapMin～gapMax% 而且 < 停損價 → 開盤掛單已成交（沒掛到的 09:01～09:05 不追高，回測是開盤價）
  空族群弱勢 09:19 推：開盤 ≥ 昨收 ×(1＋gapMin%)、< 昨收 ×(1＋gapMax%)、現價還沒碰停損 → 09:20 市價放空
  停損：做的那幾檔成交到昨收 +7.5% → 推停損（每檔一次），13:25 後不推
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

STRATS = {
    "g85": {"title": "🎯 85g 開高走低", "at": (9, 1), "entry": "09:01～09:05 市價放空", "color": "#D97706"},
    "dtFade": {"title": "📉 高當沖比＋開高走低", "at": (9, 1), "entry": "開盤掛單已成交；沒掛到的 09:01～09:05 市價放空（回測是開盤價，不追高）", "color": "#B45309"},
    "gWeak": {"title": "🟣 空族群弱勢", "at": (9, 19), "entry": "09:20 市價放空", "color": "#7C3AED"},
}
END = (13, 25)


class OpenWatch:
    def __init__(self, doc: dict, send=None, log=print):
        self.c = {k: {x["code"]: x for x in doc.get(k) or []} for k in STRATS}
        self.send, self.log = send, log
        self.lock = threading.Lock()
        self.open: dict[str, float] = {}
        self.last: dict[str, float] = {}
        self.pushed: set = set()
        self.go: dict[tuple, dict] = {}
        self.stopped: set = set()

    @classmethod
    def load(cls, path: Path, today: str, **kw):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("date") != today:
            (kw.get("log") or print)(f"當沖開盤推播：dt_morning.json 是 {doc.get('date')} 的，不是今天")
            return None
        return cls(doc, **kw)

    def codes(self):
        return sorted({c for v in self.c.values() for c in v})

    def feed(self, code: str, tm: datetime, price: float):
        if not price or tm.hour < 9 or not any(code in v for v in self.c.values()):
            return
        with self.lock:
            self.open.setdefault(code, price)
            self.last[code] = price

    def check(self, now: datetime):
        hm = (now.hour, now.minute)
        todo, hits = [], []
        with self.lock:
            for k, cfg in STRATS.items():
                if k in self.pushed or hm < cfg["at"]:
                    continue
                self.pushed.add(k)
                if hm >= (9, 10) and not self.open:
                    self.log(f"{cfg['title']}：盤中才啟動、沒有開盤價，不推")
                    continue
                todo.append(k)
            if hm < END:
                for key, g in self.go.items():
                    if key in self.stopped:
                        continue
                    px = self.last.get(key[1])
                    if px and px >= g["stop"] - 1e-6:
                        self.stopped.add(key)
                        hits.append((key, g, px, now.strftime("%H:%M")))
        for k in todo:
            self._push_open(k, now)
        if hits:
            self._push_stop(hits)

    def _judge(self, k, x):
        o, last = self.open.get(x["code"]), self.last.get(x["code"])
        if not o:
            return None, "還沒成交"
        gap = round((o / x["close"] - 1) * 100, 2)
        stop = x["stop"]
        if o >= stop - 1e-6:
            return gap, "開盤已過停損價"
        if k == "g85":
            if o < x["lo"] - 1e-6:
                return gap, f"開太低（< {x['lo']:g}）"
            if o > x["hi"] + 1e-6:
                return gap, f"開太高（> {x['hi']:g}）"
        else:
            lo, hi = x.get("gapMin", -99), x.get("gapMax", 99)
            if gap < lo:
                return gap, f"開太低（< {lo:+g}%）"
            if gap >= hi:
                return gap, f"開太高（≥ {hi:+g}%）"
        if k == "gWeak" and last and last >= stop - 1e-6:
            return gap, "09:20 前已碰停損價"
        return gap, ""

    def _push_open(self, k, now):
        cfg = STRATS[k]
        go, skip = [], []
        with self.lock:
            for code, x in self.c[k].items():
                gap, why = self._judge(k, x)
                if why:
                    skip.append((x, gap, why))
                else:
                    self.go[(k, code)] = {"open": self.open[code], "gap": gap, "stop": x["stop"]}
                    go.append((x, self.open[code], gap, self.last.get(code)))
        late = (now.hour * 60 + now.minute) - (cfg["at"][0] * 60 + cfg["at"][1]) > 5
        self.log(f"{cfg['title']} 今日標的：" + ("、".join(f"{x['name']} 開 {g:+.1f}%" for x, o, g, _ in go) or "沒有") +
                 "｜不做：" + "、".join(f"{x['name']}（{w}）" for x, g, w in skip))
        if not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg(("⏰ 補發 " if late else "") + f"{cfg['title']}：今日標的 {len(go)} 檔", f"{now:%m/%d %H:%M}・開盤後確認", accent=cfg["color"])
            if late:
                m.line(f"⏰ 補發：程式 {now:%H:%M} 才判斷，已過進場時間，不要追", color="#DC2626", bold=True)
            if go:
                m.section(f"放空（{cfg['entry']}）", f"{len(go)} 檔")
                for x, o, gap, last in go:
                    m.plan(x["name"], x["code"], "空 1 單位（當沖）", cfg["entry"].split("（")[0], f"市價（開盤 {o:g}，{gap:+.1f}%" + (f"、現價 {last:g}" if last else "") + "）",
                           "13:25 前", "市價回補", f"{x['stop']:g}（昨收 {x['close']:g} +7.5%）", color=cfg["color"])
            else:
                m.line(f"0 檔：08:30 名單 {len(self.c[k])} 檔都沒開在進場區間" if self.c[k] else "0 檔：08:30 正式版沒有名單", color="#64748B")
            if skip:
                m.section("不做", f"{len(skip)} 檔")
                for x, gap, why in skip:
                    m.stock(x["name"], x["code"], "—" if gap is None else f"開 {gap:+.1f}%", why, color="#64748B")
            m.note("✅ 進場條件：08:30 推的名單裡，開盤落在進場區間、還沒碰停損（昨收 +7.5%）的才做；停損會再即時推。只查行情，不會下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{cfg['title']} 推播失敗：{e}")

    def _push_stop(self, hits):
        self.log("當沖停損：" + "、".join(f"{STRATS[k]['title']} {self.c[k][c]['name']} {t} 碰 {g['stop']:g}" for (k, c), g, px, t in hits))
        if not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg("❌ 當沖空單停損（昨收 +7.5%）", f"{hits[0][3]}・{len(hits)} 檔", accent="#64748B")
            for (k, code), g, px, t in hits:
                x = self.c[k][code]
                loss = (g["stop"] / g["open"] - 1) * 100
                m.stock(x["name"], code, f"空 {g['open']:g}", f"回補 {g['stop']:g}（−{loss:.1f}%）", color="#E5484D", sub=STRATS[k]["title"])
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"當沖停損推播失敗：{e}")
