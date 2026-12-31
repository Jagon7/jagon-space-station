"""
早盤力竭反轉：盤中即時偵測 → Telegram（盤中訊號不佔 LINE 額度）（由 flow_live.py 的逐筆成交餵資料，不另外連線）

候選：public/data/exhaust.json（build_exhaust.py；2026-12-20 起只有散戶擁擠 A，高週轉 B 不列）；開高 ≥ 3% 的不做
規則（同 research_intraday2.py ①，09:00 起的 5 分 K）：
  前 9 根（09:00～09:40，最晚 09:45 進場；使用者 2026-12-11 改；12-06～12-11 是 5 根到 09:30、之前 12 根到 10:00）內：盤中最高比開盤高 ≥ 2%（昨收的 2%）、最高漲幅 +3%～+9%（還沒漲停）、
  最後一段連續創高的 5 分 K ≥ 2 根；之後第一根收盤跌破前一根 5 分 K 最低 → 訊號（下一分鐘放空）
  停損：昨收 +7.5%（所有策略一律 +7.5%，使用者規定；1 分 K 回測跟「當天最高」停損差不多：每筆 +0.57% vs +0.56%，勝率 58% vs 54%）；13:25 前回補
每檔每天只推一次；同一分鐘多檔合併一則
"""
from __future__ import annotations

import json
import math
import threading
from datetime import datetime
from pathlib import Path

BARS = 9           # 09:00～09:40 的 5 分 K（收完就進場，最晚 09:45 進場）；使用者 2026-12-11 指定 09:45 前（回測 2020-03 起：09:30 夏普 2.38、09:45 2.92、10:00 2.62）
RISE, LO, HI = 200, 300, 900   # bp（相對昨收）
GAP_MAX = 300   # 開高 ≥ 3% 不做（回測只 +0.15%）


def _tick(p):
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5


def _limit_up(pc):
    raw = pc * 1.1
    t = _tick(raw)
    return round(math.floor(raw / t + 1e-6) * t, 2)


class Exhaust:
    def __init__(self, cands: dict, send=None, log=print, record: Path | None = None, today: str = "", low: list | None = None):
        self.c = cands            # code -> {name, close(昨收), stopCap, rank, tier, dt}
        self.send, self.log = send, log
        self.record, self.today = record, today   # 2026-12-30：每日復盤照規則重播要用（data/strategy/exhaust_fills.json，當天覆蓋）
        self.lock = threading.Lock()
        self.bars: dict[str, dict[int, list]] = {c: {} for c in cands}
        self.fired: dict[str, dict] = {}
        self.done: set = set()
        self._save(low or [])

    @classmethod
    def load(cls, path: Path, today: str, **kw):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("next") != today:
            return None
        cands = doc.get("cand") or []
        low: list = []
        log = kw.get("log") or print
        try:   # 因子評分（strat_score.py，2026-12-12）：分數低於門檻的今天不盯（回測 −2 分那組樣本外每筆 −0.34%）
            import strat_score as SS
            cands, low = SS.rank("exhaust", cands, SS.Ctx(today))
            if low:
                log("力竭反轉：分數低於門檻、今天不盯 " + "、".join(f"{x['name']}（{x['_score']['score']:+d}）" for x in low))
        except Exception as e:  # noqa: BLE001
            log(f"力竭反轉評分失敗（全部照盯）：{e}")
        return cls({x["code"]: x for x in cands}, today=today, low=low, **kw)

    def codes(self):
        return list(self.c)

    def feed(self, code: str, tm: datetime, price: float):
        if code not in self.c or not price:
            return
        m = (tm.hour - 9) * 60 + tm.minute
        if not (0 <= m < BARS * 5):
            return
        k = m // 5
        with self.lock:
            b = self.bars[code].get(k)
            if b is None:
                self.bars[code][k] = [price, price, price, price]
            else:
                b[1] = max(b[1], price)
                b[2] = min(b[2], price)
                b[3] = price

    def _eval(self, code: str, upto: int):
        """用已收完的 5 分 K（第 0～upto 根）判斷；回傳訊號 dict 或 None"""
        pc = self.c[code]["close"]
        bp = lambda p: (p / pc - 1) * 1e4  # noqa: E731
        lim = bp(_limit_up(pc))
        bars = self.bars[code]
        if 0 not in bars:
            return None
        op = bp(bars[0][0])
        if op >= GAP_MAX:
            return None
        ext = ext_i = None
        run, best = [], []
        for i in range(0, upto + 1):
            b = bars.get(i)
            if not b:
                continue
            h = bp(b[1])
            if ext is None or h > ext:
                run = run + [i] if (ext_i is not None and ext_i == i - 1 and run) else [i]
                ext, ext_i, best = h, i, list(run)
                continue
            pb = bars.get(i - 1)
            if i == 0 or not pb or not (b[3] < pb[2]):
                continue
            if ext - op < RISE or not (LO <= ext < min(HI, lim - 10)) or len(best) < 2:
                continue
            hi = max(x[1] for k, x in bars.items() if k <= i)
            stop = self.c[code].get("stopCap") or round(pc * 1.075, 2)   # 昨收 +7.5%（build_exhaust.py 已往下取到檔位）
            return {"bar": i, "px": b[3], "high": hi, "highPct": round(ext / 100, 2), "stop": stop, "openPct": round(op / 100, 2)}
        return None

    def check(self, now: datetime):
        """每分鐘呼叫：剛收完的 5 分 K 有訊號就推"""
        m = (now.hour - 9) * 60 + now.minute
        upto = min(m // 5 - 1, BARS - 1)   # 已收完的最後一根
        if upto < 1:
            return []
        hits = []
        with self.lock:
            for code in self.c:
                if code in self.fired or code in self.done:
                    continue
                s = self._eval(code, upto)
                if s:
                    s["time"] = f"{9 + (s['bar'] + 1) * 5 // 60:02d}:{(s['bar'] + 1) * 5 % 60:02d}"
                    self.fired[code] = s
                    hits.append((code, s))
            if m // 5 >= BARS:
                self.done |= set(self.c)
        if hits:
            self._push(hits)
        return hits

    def _save(self, low=None):
        """候選、分數低於門檻沒盯的、已出訊號的 → record（失敗不影響推播）"""
        if not self.record:
            return
        try:
            doc = json.loads(self.record.read_text(encoding="utf-8")) if self.record.exists() else {}
            if doc.get("date") != self.today:
                doc = {"date": self.today, "cands": {}, "low": {}, "hits": {}}
            for c, x in self.c.items():
                doc["cands"][c] = {"name": x["name"], "close": x["close"], "stop": x.get("stopCap") or round(x["close"] * 1.075, 2),
                                   "score": (x.get("_score") or {}).get("score")}
            for x in low or []:
                doc["low"][x["code"]] = {"name": x["name"], "close": x["close"], "score": (x.get("_score") or {}).get("score")}
            for c, h in self.fired.items():
                doc["hits"][c] = {k: h.get(k) for k in ("time", "bar", "px", "high", "highPct", "stop", "openPct")}
            self.record.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.log(f"力竭反轉紀錄失敗：{e}")

    def _push(self, hits):
        self._save()
        lines = []
        for code, s in hits:
            x = self.c[code]
            lines.append(f"{x['name']} {code}：{s['time']} 跌破前一根 5 分 K 低點（收 {s['px']:g}），今高 {s['high']:g}（{s['highPct']:+.1f}%）")
        self.log("力竭反轉訊號：" + "；".join(lines))
        if not self.send:
            return
        try:
            from line_flex import Msg
            first = hits[0][1]["time"]
            m = Msg("⚡ 散戶擁擠力竭反轉：放空訊號", f"{first} 5 分 K 收盤確認・{len(hits)} 檔", accent="#0891B2")
            m.line("✅ 進場條件：已符合（開高 < 3%、拉高 ≥ 2%、最高 +3～+9%、5 分 K 收破前一根低點）→ 下一分鐘放空；"
                   "停損昨收 +7.5%；13:25 前回補", bold=True)
            hits = sorted(hits, key=lambda h: -((self.c[h[0]].get("_score") or {}).get("score", 0)))
            for code, s in hits:
                x = self.c[code]
                r = x.get("_score") or {}
                lim = s["px"] - 2 * _tick(s["px"])
                m.plan(x["name"], code, "空（當沖）", f"{s['time']} 起（下一分鐘）", f"賣 {round(lim, 2):g} 以上（訊號價 {s['px']:g} 往下 2 檔內，跌更多不追）",
                       "13:25 前", "市價回補", f"{s['stop']:g}（昨收 {x['close']:g} +7.5%）",
                       score=(f"{r['score']:+d} 分".replace("-", "−") if r else ""), color="#0891B2",
                       why=f"今高 {s['high']:g}（{s['highPct']:+.1f}%）・開 {s['openPct']:+.1f}%・週轉第 {x.get('rank')} 名" +
                           (f"・{'・'.join(r['parts'])}" if r.get("parts") else ""))
            m.note("1 分 K 回測（2025/6 起、名單 A＋B 組、停損昨收 +7.5%、扣成本）每筆 +0.57%、勝率 58%")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"力竭反轉推播失敗：{e}")
