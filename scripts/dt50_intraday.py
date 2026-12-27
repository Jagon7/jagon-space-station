"""
當沖比暴增（V1X）盤中：等力竭再空 → Telegram 即時推（只推播、不下單）。由 flow_live.py 的逐筆成交餵資料、每圈呼叫 check()
2026-12-27 使用者上線；規則照研究 scripts/research_dt50_live.py 的 picks()／exhaust()（同一套，不改）：
  候選：前一晚 data/strategy/dt50_today.json 的 V1X 名單（dt50_live.py build），09:01 照名次扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5%（含）的取前 10 檔（不遞補）
  力竭：09:00 起每 5 分鐘一根（09:00～09:45，最後一根 09:40～09:45），盤中最高比開盤高 ≥ 昨收的 2%、最高漲幅 +3%～+9%，
        且這根 5 分 K 收盤 < 前一根最低 → 下一分鐘（這根收完的那一分鐘）放空；09:45 前沒出現＝不做
  停損：昨收 +7.5%（進場前已碰到不做）；沒停損收盤回補
推出的訊號、停損記在 data/strategy/dt50_fills.json（strats.V1X；和 H1／HOT 同檔），給之後比對研究的 1 分 K 重播
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

LAST = 45                 # 09:45 前（最後一根 09:40～09:45）
UP, LO, HI = 0.02, 0.03, 0.09
TOP = 10
TITLE = "📈 當沖比暴增"
try:   # 名稱和網站對齊（scripts/site_names.py）
    from site_names import LIVE as _SN
    TITLE = "📈 " + _SN["dt50_V1X"][0]
except Exception:  # noqa: BLE001
    pass
COLOR = "#0891B2"
COND = ("✅ 進場條件：昨天當沖比比自己前 20 日平均高 ≥ 15 個百分點、收紅沒收漲停；今天開盤在 0～+5%、可先賣後買的前 10 檔當候選；"
        "09:45 前盤中最高比開盤高 ≥ 昨收的 2%、最高漲幅 +3%～+9%，5 分 K 收盤跌破前一根最低 → 下一分鐘放空；停損昨收 +7.5%；沒停損收盤回補。只推播、不下單")


class V1XWatch:
    def __init__(self, doc: dict, send=None, log=print, record: Path | None = None, today: str = ""):
        self.doc, self.send, self.log, self.record, self.today = doc, send, log, record, today
        self.rows = [x for x in doc.get("V1X") or []]
        self.c = {x["code"]: x for x in self.rows}
        self.api = None
        self.lock = threading.Lock()
        self.bars: dict[str, dict[int, list]] = {c: {} for c in self.c}
        self.open: dict[str, float] = {}
        self.cand: dict[str, dict] = {}     # 09:01 定案的候選
        self.picked = False
        self.fired: dict[str, dict] = {}
        self.stopped: set = set()
        self.last: dict[str, float] = {}
        self.done = False

    @classmethod
    def load(cls, path: Path, today: str, **kw):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("date") != today or not doc.get("V1X"):
            return None
        return cls(doc, today=today, **kw)

    def codes(self):
        return list(self.c)

    def feed(self, code: str, tm: datetime, price: float):
        if code not in self.c or not price or tm.hour < 9:
            return
        m = (tm.hour - 9) * 60 + tm.minute
        with self.lock:
            self.open.setdefault(code, price)
            self.last[code] = price
            if m >= LAST:
                return
            k = m // 5
            b = self.bars[code].get(k)
            if b is None:
                self.bars[code][k] = [price, price, price, price]
            else:
                b[1], b[2], b[3] = max(b[1], price), min(b[2], price), price

    def _snap_open(self, codes):
        if not self.api:
            return {}
        out = {}
        try:
            cons = [self.api.Contracts.Stocks[c] for c in codes]
            for s in self.api.snapshots([k for k in cons if k is not None]):
                if s.open:
                    out[s.code] = float(s.open)
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 開盤快照失敗：{e}")
        return out

    def _pick(self, now: datetime):
        """09:01：照名次扣掉不能做的取前 10 檔（研究 block()：開盤漲跌停、開盤不在 0～+5%；暫停先賣後買等前一晚已標 block）"""
        snap = self._snap_open(list(self.c))
        go, skip = [], []
        with self.lock:
            for c, o in snap.items():
                self.open[c] = o   # 快照的開盤比第一筆逐筆準
            for x in self.rows:
                c, o = x["code"], self.open.get(x["code"])
                gap = None if not o else round((o / x["close"] - 1) * 100, 2)
                why = (f"不能先賣後買（{x['block']}）" if x.get("block") else "還沒成交" if not o else
                       "開盤漲停" if o >= x["lu"] - 1e-6 else "開盤跌停" if o <= x["ld"] + 1e-6 else
                       f"開盤位階 {gap:+.1f}% 不在 0～+5%" if not (-1e-9 <= gap <= 5 + 1e-9) else
                       f"已滿 {TOP} 檔" if len(go) >= TOP else "")
                if why:
                    skip.append((x, gap, why))
                else:
                    go.append((x, o, gap))
                    self.cand[c] = x
        self.picked = True
        self._record({x["code"]: {"name": x["name"], "rank": x["rank"], "close": x["close"], "stop": x["stop"], "open": o, "gap": g, "picked": True}
                      for x, o, g in go} | {x["code"]: {"name": x["name"], "rank": x["rank"], "close": x["close"], "stop": x["stop"],
                                                        "open": self.open.get(x["code"]), "gap": g, "picked": False, "skip": w}
                                            for x, g, w in skip if not w.startswith("已滿")})
        self.log(f"{TITLE} 候選：" + ("、".join(f"{x['name']} 開 {g:+.1f}%" for x, o, g in go) or "沒有") +
                 "｜不做：" + "、".join(f"{x['name']}（{w}）" for x, g, w in skip))
        if not self.send:
            return
        try:
            from line_flex import Msg
            late = (now.hour, now.minute) > (9, 6)
            m = Msg(("⏰ 補發 " if late else "") + f"{TITLE}：今天候選 {len(go)} 檔（要等力竭才空）", f"{now:%m/%d %H:%M}・開盤後確認", accent=COLOR)
            if late:
                m.line(f"⏰ 補發：程式 {now:%H:%M} 才判斷", color="#DC2626", bold=True)
            m.line("現在還不是進場點：09:45 前出現力竭（5 分 K 收破前一根低點）才會另外推「放空」", bold=True)
            for x, o, g in go:
                m.stock(x["name"], x["code"], f"開 {o:g}（{g:+.1f}%）", f"停損 {x['stop']:g}", color=COLOR,
                        sub=f"第 {x['rank']} 名・當沖比 +{x.get('dtrJump', 0):g} 個百分點・力竭前最高要在 {max(x['close'] * (1 + LO), o + x['close'] * UP):.2f}～{x['close'] * (1 + HI):.2f}")
            if not go:
                m.line(f"0 檔：昨晚名單 {len(self.rows)} 檔都不符合開盤條件（原因見下）", color="#64748B")
            sk = [z for z in skip if not z[2].startswith("已滿")][:15]
            if sk:
                m.section("不做", f"{len(sk)} 檔")
                for x, g, w in sk:
                    m.stock(x["name"], x["code"], "—" if g is None else f"開 {g:+.1f}%", w, color="#64748B")
            m.note(COND)
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 候選推播失敗：{e}")

    def _eval(self, code: str, upto: int):
        """同研究 exhaust()：依序看第 0～upto 根 5 分 K；回傳訊號或 None"""
        x = self.cand[code]
        ref, bars = x["close"], self.bars[code]
        o = self.open.get(code)
        if not o:
            return None
        lo, hi = None, 0.0
        for k in range(0, upto + 1):
            b = bars.get(k)
            if not b:
                continue
            if lo is not None and hi - o >= UP * ref and LO <= hi / ref - 1 <= HI and b[3] < lo:
                return {"bar": k, "px": b[3], "high": hi, "highPct": round((hi / ref - 1) * 100, 2), "prevLow": lo,
                        "time": f"09:{(k + 1) * 5:02d}"}
            hi, lo = max(hi, b[1]), b[2]
        return None

    def check(self, now: datetime):
        hm = (now.hour, now.minute)
        if not self.picked:
            if hm >= (9, 1):
                self._pick(now)
            return
        m = (now.hour - 9) * 60 + now.minute
        hits, stops = [], []
        with self.lock:
            if not self.done:
                upto = min(m // 5 - 1, LAST // 5 - 1)
                for code in self.cand:
                    if code in self.fired or upto < 1:
                        continue
                    s = self._eval(code, upto)
                    if s is None:
                        continue
                    x = self.cand[code]
                    hi_all = max(b[1] for k, b in self.bars[code].items() if k <= s["bar"])
                    late = m - (s["bar"] + 1) * 5 > 2
                    if hi_all >= x["stop"] - 1e-6 or s["px"] >= x["stop"] - 1e-6:
                        s["skip"] = "進場前已碰停損價，不做"
                    elif late:
                        s["skip"] = f"⏰ {now:%H:%M} 才判斷，晚了，不做"
                    s["at"] = now.strftime("%H:%M:%S")
                    self.fired[code] = s
                    hits.append((code, s))
                if m >= LAST + 1:
                    self.done = True
            if hm < (13, 25):
                for code, s in self.fired.items():
                    if s.get("skip") or code in self.stopped:
                        continue
                    px = self.last.get(code)
                    if px and px >= self.cand[code]["stop"] - 1e-6:
                        self.stopped.add(code)
                        stops.append((code, px, now.strftime("%H:%M")))
        if hits:
            self._push(hits, now)
        if stops:
            self._push_stop(stops)

    def _push(self, hits, now):
        self._record({c: {"signal": s["time"], "px": s["px"], "high": s["high"], "pushAt": s["at"], **({"skip": s["skip"]} if s.get("skip") else {})}
                      for c, s in hits})
        self.log(f"{TITLE} 力竭：" + "；".join(f"{self.cand[c]['name']} {s['time']} 收 {s['px']:g} < 前一根低 {s['prevLow']:g}" + (f"（{s['skip']}）" if s.get("skip") else "")
                                              for c, s in hits))
        if not self.send:
            return
        try:
            from line_flex import Msg
            ok = [(c, s) for c, s in hits if not s.get("skip")]
            m = Msg(f"{TITLE}：力竭，放空 {len(ok)} 檔", f"{now:%m/%d %H:%M}・5 分 K 收盤確認", accent=COLOR)
            m.line("✅ 進場條件：已符合（開盤 0～+5%、拉高 ≥ 昨收 2%、最高 +3%～+9%、5 分 K 收破前一根低點）→ 下一分鐘放空；停損昨收 +7.5%；沒停損收盤回補", bold=True)
            for c, s in ok:
                x = self.cand[c]
                m.plan(x["name"], c, "空（當沖）", f"{s['time']} 起（下一分鐘）", f"限價掛當下成交價（訊號價 {s['px']:g}）",
                       "收盤", "收盤回補", f"{x['stop']:g}（昨收 {x['close']:g} +7.5%）", color=COLOR,
                       why=f"今高 {s['high']:g}（{s['highPct']:+.1f}%）・開 {self.open.get(c, 0):g}・第 {x['rank']} 名")
            for c, s in hits:
                if s.get("skip"):
                    m.stock(self.cand[c]["name"], c, f"{s['time']} 力竭", s["skip"], color="#64748B")
            m.note("回測 2020-06 起：夏普 1.41、每筆 +0.41%、勝率 58%、最大回撤 −12%（2022、2023 每筆是虧的）。只推播、不下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 推播失敗：{e}")

    def _push_stop(self, stops):
        self._record({c: {"stopAt": t, "stopPx": px} for c, px, t in stops})
        self.log(f"{TITLE} 停損：" + "、".join(f"{self.cand[c]['name']} {t}" for c, px, t in stops))
        if not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg("❌ 當沖空單停損（昨收 +7.5%）", f"{stops[0][2]}・{len(stops)} 檔", accent="#64748B")
            for c, px, t in stops:
                x, s = self.cand[c], self.fired[c]
                m.stock(x["name"], c, f"空 {s['px']:g}", f"回補 {x['stop']:g}（−{(x['stop'] / s['px'] - 1) * 100:.1f}%）", color="#E5484D", sub=TITLE)
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 停損推播失敗：{e}")

    def _record(self, upd: dict):
        if not self.record:
            return
        try:
            try:
                doc = json.loads(self.record.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = {}
            if doc.get("date") != self.today:
                doc = {"date": self.today, "strats": {}}
            st = doc.setdefault("strats", {}).setdefault("V1X", {})
            for c, u in upd.items():
                st.setdefault(c, {}).update(u)
            self.record.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 紀錄寫入失敗：{e}")
