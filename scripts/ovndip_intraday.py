"""
鎖漲停打開低接（隔日沖）盤中：Telegram 即時推（只推播、不下單）。由 flow_live.py 每圈（約 60 秒）呼叫 check(now)
2026-12-27 使用者上線；規則照研究 research_ovndip.unlock()／research_ovndip_live.cands()（不改）：
  09:01 溢價開關：前一晚 data/strategy/ovndip_today.json 的近 19 晚＋今天強勢股（開盤 ÷ 參考價 − 1，|值| < 10.6%、除權息的不算）平均 > 0.33% 才開
        關著 → 推「今天不進場」，之後不再看；開著 → 推「今天開著」
  開著：每分鐘拿股池快照（永豐 snapshots，最多 500 檔一次）。股票要：開盤沒到漲停 −0.5%、當天最高 ≥ 漲停 −0.5%；
        「鎖住」＝那分鐘最後成交 ≥ 當天最高；鎖住累積 ≥ 30 分鐘後，第一次那分鐘最後成交 ≤ 當天最高 × 0.98 → 推「下一分鐘買」
        13:24 後不買；一天最多 10 檔，先觸發先推；第 11 檔起記錄不推
  研究是用 1 分 K 收盤，這裡是每分鐘一次快照的最後成交價（差在快照取的秒數），訊號約晚 0～1 分鐘
推過的買點記在 data/strategy/ovndip_fills.json（晚上 ovndip_live.py alert 提醒明天開盤賣）
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

TOL, K, X, TOP, LAST = 0.005, 30, 0.02, 10, (13, 24)
TITLE = "🟩 鎖漲停打開低接"
try:   # 名稱和網站對齊（scripts/site_names.py）
    from site_names import LIVE as _SN
    TITLE = "🟩 " + _SN["sw_ovndip"][0]
except Exception:  # noqa: BLE001
    pass
COLOR = "#16A34A"
MIN_MB = 300   # 永豐行情剩餘流量低於這個（MB）就停止每分鐘快照（避免吃光模擬單、紙上追蹤要用的額度）


class OvnWatch:
    def __init__(self, doc: dict, send=None, log=print, record: Path | None = None, today: str = ""):
        self.doc, self.send, self.log, self.record, self.today = doc, send, log, record, today
        self.pool = {x["code"]: x for x in doc.get("pool") or []}
        self.api = None
        self.gate = None          # None＝還沒算；True／False
        self.st: dict[str, dict] = {}    # code → {open, lu, hi, lock(分鐘集合), last_m, last_locked, done}
        self.buys: dict[str, dict] = {}
        self.over: list = []
        self.stopped = False
        self.last_m = None

    @classmethod
    def load(cls, path: Path, today: str, **kw):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("date") != today:
            return None
        return cls(doc, today=today, **kw)

    def codes(self):
        return []   # 不訂逐筆（股池 500 多檔超過訂閱上限），用快照

    def _snaps(self, codes):
        out = {}
        if not self.api:
            return out
        try:
            cons = [self.api.Contracts.Stocks[c] for c in codes]
            cons = [k for k in cons if k is not None]
            for i in range(0, len(cons), 500):
                for s in self.api.snapshots(cons[i:i + 500]):
                    out[s.code] = s
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 快照失敗：{e}")
        return out

    def _ref(self, c):
        try:
            k = self.api.Contracts.Stocks[c]
            return float(k.reference or 0), float(k.limit_up or 0)
        except Exception:  # noqa: BLE001
            return 0.0, 0.0

    def _quota_ok(self) -> bool:
        try:
            mb = self.api.usage().remaining_bytes / 1e6
        except Exception:  # noqa: BLE001
            return True   # 讀不到就照跑
        if mb < MIN_MB:
            self.log(f"{TITLE}：永豐行情剩 {mb:.0f} MB，低於 {MIN_MB} MB，停止盯盤")
            return False
        return True

    def _gate(self, now: datetime):
        strong = self.doc.get("strong") or []
        snap = self._snaps([c for c, _ in strong])
        on = []
        for c, close in strong:
            s = snap.get(c)
            ref, _ = self._ref(c)
            if not s or not s.open or not ref or abs(ref / close - 1) > 0.002:   # 除權息（參考價 ≠ 昨收）研究不算
                continue
            r = float(s.open) / ref - 1
            if abs(r) < 0.106:
                on.append(r)
        hist = [z for z in self.doc.get("hist") or [] if z is not None]
        today = sum(on) / len(on) if on else None
        val = None if today is None or len(hist) != self.doc.get("win", 20) - 1 else (sum(hist) + today) / (len(hist) + 1)
        self.gate = val is not None and val > self.doc.get("gate", 0.0033)
        self.gv = {"today": today, "val": val, "n": len(on)}
        self.log(f"{TITLE} 溢價開關：今天強勢股 {len(on)} 檔平均隔夜 {today * 100 if today is not None else float('nan'):+.3f}%，"
                 f"20 晚平均 {val * 100 if val is not None else float('nan'):+.3f}% → {'開' if self.gate else '關'}")
        self._save()
        if not self.send:
            return
        try:
            from line_flex import Msg
            if self.gate:
                m = Msg(f"{TITLE}（隔日沖）：今天開關開著，盯盤中", f"{now:%m/%d %H:%M}", accent=COLOR)
                m.line(f"溢價開關 {val * 100:+.3f}%（> 0.33%）：今天強勢股 {len(on)} 檔平均開盤 {today * 100:+.2f}%。"
                       f"股池 {len(self.pool)} 檔，鎖漲停 ≥ 30 分鐘後打開、跌到漲停 −2% 會即時推「下一分鐘買」（一天最多 10 檔）", bold=True)
            else:
                m = Msg(f"{TITLE}（隔日沖）：今天不進場", f"{now:%m/%d %H:%M}・溢價開關關著", accent="#64748B")
                if val is None:
                    m.line("今天的溢價開關算不出來（強勢股開盤或前 19 晚資料不完整）→ 照規則不進場", bold=True)
                else:
                    m.line(f"溢價開關 {val * 100:+.3f}%（≤ 0.33%）：今天強勢股 {len(on)} 檔平均開盤 {today * 100:+.2f}% → 今天不進場、不盯盤", bold=True)
            m.note("✅ 進場條件：溢價開關開著（最近 20 晚強勢股收盤買、隔天開盤賣平均 > 0.33%，含今天早上）才做；只推播、不下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 開關推播失敗：{e}")

    def check(self, now: datetime):
        hm = (now.hour, now.minute)
        if self.gate is None:
            if hm >= (9, 1):
                self._gate(now)
            return
        if not self.gate or self.stopped or hm > LAST:
            return
        m = (now.hour - 9) * 60 + now.minute - 1      # 剛走完的那一分鐘（研究的 1 分 K 序號）
        if m == self.last_m:
            return
        if m - getattr(self, "qm", -99) >= 15:
            self.qm = m
            if not self._quota_ok():
                self.stopped = True
                return
        snap = self._snaps(list(self.pool))
        hits = []
        for c, s in snap.items():
            x = self.pool[c]
            st = self.st.get(c)
            if st is None:
                ref, lu = self._ref(c)
                if not ref or not lu or abs(ref / x["close"] - 1) > 0.002:   # 除權息、減資當天不做（研究日線沒有參考價）
                    self.st[c] = {"done": True}
                    continue
                st = self.st[c] = {"lu": lu, "lock": 0, "prev": None, "done": False}
            if st["done"] or not s.open or not s.close:
                continue
            if float(s.open) >= st["lu"] * (1 - TOL) - 1e-9:     # 開盤就漲停（研究：開盤 ≥ 漲停 −0.5% 不做）
                st["done"] = True
                continue
            hi, last = float(s.high or 0), float(s.close)
            if hi < st["lu"] * (1 - TOL) - 1e-9:
                st["prev"] = m
                continue
            gap = 1 if st["prev"] is None else max(1, m - st["prev"])
            locked = last >= hi * (1 - 1e-4)
            if st["lock"] >= K and last <= hi * (1 - X) and hm <= LAST:
                st["done"] = True
                hits.append((c, x, hi, last))
            elif locked:
                st["lock"] += gap if st.get("was") else 1   # 漏看的分鐘：前後都鎖住才算鎖住
            st["was"], st["prev"] = locked, m
        self.last_m = m
        if hits:
            self._push(hits, now)

    def _push(self, hits, now):
        go = []
        for c, x, hi, last in hits:
            r = {"name": x["name"], "signal": now.strftime("%H:%M"), "px": last, "limit": hi, "lockMin": self.st[c]["lock"], "pushed": len(self.buys) < TOP}
            if r["pushed"]:
                self.buys[c] = r
                go.append((c, x, r))
            else:
                self.over.append({"code": c, **r})
        self._save()
        self.log(f"{TITLE} 觸發：" + "、".join(f"{x['name']} {last:g}（漲停 {hi:g}）" for c, x, hi, last in hits) + (f"；已滿 {TOP} 檔不推 {len(hits) - len(go)}" if len(go) < len(hits) else ""))
        if not go or not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg(f"{TITLE}（隔日沖）：買 {len(go)} 檔", f"{now:%m/%d %H:%M}・今天第 {len(self.buys) - len(go) + 1}～{len(self.buys)} 檔（最多 10）", accent=COLOR)
            m.line("✅ 進場條件：已符合（溢價開關開著、鎖漲停累積 ≥ 30 分鐘後第一次跌到漲停 −2%）→ 下一分鐘買；已經回到漲停就不買", bold=True)
            for c, x, r in go:
                m.plan(x["name"], c, "做多 1 格（本金 1/10）", f"{now:%H:%M} 下一分鐘", f"限價 {r['px']:g} 附近（現價；漲停 {r['limit']:g}，回到漲停不買）",
                       "明天開盤", "開盤市價（開盤跌停等收盤，整天跌停再隔天開盤）", "不設停損（回測不設）", color=COLOR,
                       why=f"鎖漲停約 {r['lockMin']} 分鐘後打開・20 日均成交 {x.get('val20Yi', 0):g} 億")
            m.note("盤中每分鐘看一次快照，比研究的 1 分 K 晚 0～1 分鐘。回測夏普 1.42、每筆 +0.71%；新資料驗證沒過（每筆 +0.30%、t 0.9）。只推播、不下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 推播失敗：{e}")

    def _save(self):
        if not self.record:
            return
        try:
            doc = {"date": self.today, "gate": self.gate, "gateVal": getattr(self, "gv", None), "buys": self.buys, "over": self.over}
            self.record.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.log(f"{TITLE} 紀錄寫入失敗：{e}")
