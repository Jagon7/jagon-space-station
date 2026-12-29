#!/usr/bin/env python3
"""
量價齊揚（sw_climb_hybrid）盤中部分：flow_live.py 啟動後用永豐「快照」每 5 秒輪詢觀察名單（只看報價、不下單）
  觀察名單（data/strategy/climb_live.json 的 watch，前一晚 climb_live.py 算好）近一年中位 107 檔、最多 232 檔，
  超過單一連線逐筆訂閱 200 檔上限、也會擠掉資金流的股池 → 改用快照（一次最多 500 檔），延遲最多約 5 秒
規格（docs/research/sw_climb_live.md）：
  觸發（09:00～13:20，觸發後先不買）：累積量 ≥ 量門檻、現價 > 一年新高門檻、累積成交金額 ≥ 5,000 萬
  追價：觸發後第一次漲 ≥ 8.5%（對參考價）、13:20 前、還沒鎖漲停（離漲停 0.5% 以內算鎖）→ 即時推「做多 1 格，限價掛漲停價」；
        第一次到 8.5% 時已鎖 → 標「已鎖，不追」，當天之後打開也不追；每檔只追一次；先到先買
  收盤前確認：13:15 看一次，條件仍全部成立、沒漲停、今天沒追過 → 依當下累積成交金額由大到小補滿空格；13:25 以後不推
  候選彙整（使用者 12-23 要求盤中也要知道候選名單）：剛觸發、還沒到買點的，每 10 分鐘合併成一則（有新觸發才發），
        依累積成交金額排序，標明「候選，還不是買點」和追價點；10:00、12:00 還 0 檔觸發也發一則說明
  格子：10 格 −（目前持股 − 今天開盤要賣的）；滿了推「格子滿，不列入」
  晚到：程式晚啟動（09:05 以後才第一次看到）而已經過 8.5% 的 → 標「⏰ 補發，不要追」
紀錄：data/strategy/climb_today.json（events：觸發／追價／已鎖／格子滿；confirm：13:15 名單）→ 晚上 climb_live.py 記紙上成交
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
STATE = DATA / "strategy" / "climb_live.json"
OUT = DATA / "strategy" / "climb_today.json"
TPE = timezone(timedelta(hours=8))
CHASE, VMIN, TOL, POLL = 0.085, 5e7, 0.005, 5
CONFIRM, CHASE_END, CONFIRM_END = (13, 15), (13, 20), (13, 25)
DIGEST_MIN, ZERO_AT = 10, ((10, 0), (12, 0))
STOP_TXT = "不設固定停損；收盤跌破 20 日線隔天開盤賣"


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class ClimbWatch:
    def __init__(self, today: str, watch: list[dict], free: int, held: set, send=None, log=print):
        self.today, self.send, self.log = today, send, log
        self.w = {x["code"]: dict(x) for x in watch if x["code"] not in held}
        self.free = free
        self.events: list[dict] = []
        self.confirm: list[dict] = []
        self.trig: dict[str, str] = {}
        self.decided: set = set()          # 已追或已鎖（不再追）
        self.chased: set = set()
        self.seen: set = set()
        self.start = None
        self.done_confirm = False
        self.blind_at = None    # 快照回空值（永豐行情流量用完）的開始時間；有就不能說「0 檔」
        self.told: set = set()             # 已在候選彙整推過的
        self.last_digest = None
        self.zero_sent: set = set()
        self.lock = threading.Lock()

    @classmethod
    def load(cls, today: str, **kw):
        s = _load(STATE, None)
        if not s or s.get("next") != today or not s.get("watch"):
            return None
        held = {p["code"] for p in s.get("pos", []) if not p.get("exitTomorrow")}
        return cls(today, s["watch"], int(s.get("free", 0)), held, **kw)

    def codes(self) -> list[str]:
        return list(self.w)

    def set_ref(self, ref: dict, lu: dict):
        """永豐參考價／漲停價（除權息日已調整）：價格門檻等比例調"""
        for c, x in self.w.items():
            r = ref.get(c)
            if r and x["ref"] and abs(r / x["ref"] - 1) > 0.001:
                k = r / x["ref"]
                x["pxThr"] = round(max(x["pxThr"] * k, r), 2)
                self.log(f"量價齊揚：{c} 參考價 {x['ref']} → {r}（除權息），新高門檻改 {x['pxThr']}")
            if r:
                x["ref"] = r
            if lu.get(c):
                x["limitUp"] = lu[c]

    def _push(self, m):
        self.log(m.text())
        if self.send:
            try:
                self.send(m)
            except Exception as e:  # noqa: BLE001
                self.log(f"量價齊揚推播失敗：{e}")

    def _chase_msg(self, c, x, px, now, late):
        from line_flex import Msg
        m = Msg(("⏰ 補發 " if late else "") + "📈 量價齊揚・追價", f"{now:%m/%d %H:%M:%S}・盤中即時", accent="#DC2626")
        if late:
            m.line("⏰ 補發：程式晚啟動，漲過 8.5% 的時間可能更早 → 不要追（回測只測到晚 5 分鐘）", color="#DC2626", bold=True)
        m.plan(x["name"], c, "做多 1 格（本金 ÷ 10）", "現在（13:20 前）", f"{x['limitUp']:g}（漲停價），現價 {px:g}（{(px / x['ref'] - 1) * 100:+.1f}%）",
               "收盤跌破 20 日線的隔天 09:00～09:30", "開盤市價（前一晚會推）", STOP_TXT,
               why=f"{self.trig.get(c, '')} 觸發：量 ≥ {x['volThr'] // 1000:,} 張、價 > 一年新高 {x['pxThr']:g}、成交 ≥ 5,000 萬；剩 {self.free} 格")
        m.note("✅ 進場條件：觸發後第一次漲 ≥ 8.5%、還沒鎖漲停 → 追；只推播、不會下單")
        return m

    def poll(self, api, contracts):
        now = datetime.now(TPE)
        hm = (now.hour, now.minute)
        if self.start is None:
            self.start = now
        snaps = []
        for i in range(0, len(contracts), 400):     # 一次最多 500 檔
            try:
                snaps += list(api.snapshots(contracts[i:i + 400]))
            except Exception as e:  # noqa: BLE001
                self.log(f"量價齊揚快照失敗：{e}")
                return
        first_round = (now - self.start).total_seconds() < POLL * 2 and hm >= (9, 5)
        rows = {}
        for s in snaps:
            c = getattr(s, "code", None)
            x = self.w.get(c)
            if not x:
                continue
            px, tv, amt, hi = float(s.close or 0), float(s.total_volume or 0) * 1000, float(s.total_amount or 0), float(s.high or 0)
            if not px:
                continue
            rows[c] = (px, tv, amt)
            ok = tv >= x["volThr"] and px > x["pxThr"] and amt >= VMIN
            if ok and c not in self.trig and hm < CHASE_END:
                self.trig[c] = now.strftime("%H:%M:%S")
                self.events.append({"code": c, "name": x["name"], "action": "trigger", "time": self.trig[c], "px": px})
            if c in self.trig and c not in self.decided and hm < CHASE_END and px >= x["ref"] * (1 + CHASE):
                self.decided.add(c)
                late = first_round and hi >= x["ref"] * (1 + CHASE)
                if px >= x["limitUp"] * (1 - TOL):
                    self.events.append({"code": c, "name": x["name"], "action": "locked", "time": now.strftime("%H:%M:%S"), "px": px})
                    self.log(f"量價齊揚：{c} 漲 8.5% 時已鎖漲停，不追")
                elif self.free <= 0:
                    self.events.append({"code": c, "name": x["name"], "action": "full", "time": now.strftime("%H:%M:%S"), "px": px})
                    from line_flex import Msg
                    m = Msg("📈 量價齊揚・追價訊號（格子滿，不列入）", f"{now:%m/%d %H:%M:%S}", accent="#64748B")
                    m.stock(x["name"], c, f"現價 {px:g}", f"{(px / x['ref'] - 1) * 100:+.1f}%", up=True, sub="10 格都滿了，不買")
                    self._push(m)
                else:
                    self.chased.add(c)
                    if not late:
                        self.free -= 1
                    self.events.append({"code": c, "name": x["name"], "action": "buy" if not late else "late", "kind": "chase",
                                        "time": now.strftime("%H:%M:%S"), "px": px, "late": late})
                    self._push(self._chase_msg(c, x, px, now, late))
        if not rows and contracts:   # 快照全空：流量用完時不報錯、只回空值 → 不知道，不能當成 0 檔
            self._blind(now, hm)
            return
        if self.blind_at:
            self.log(f"量價齊揚：快照 {now:%H:%M} 恢復（{self.blind_at:%H:%M} 起拿不到）")
            self.blind_at = None
        if hm < CONFIRM:
            self._digest(rows, now, hm)
        if hm >= CONFIRM and not self.done_confirm:
            self.done_confirm = True
            if hm >= CONFIRM_END:
                self.log("量價齊揚：13:25 以後才跑到收盤確認，不推")
                return
            self._confirm(rows, now)

    def _blind(self, now, hm):
        from line_flex import Msg
        first = self.blind_at is None
        if first:
            self.blind_at = now
            self.log(f"量價齊揚：{now:%H:%M:%S} 快照拿不到（可能永豐行情流量用完）")
            if hm < CONFIRM:
                m = Msg("📈 量價齊揚・盤中快照斷了", f"{now:%m/%d %H:%M}", accent="#64748B")
                m.line(f"⚠️ {now:%H:%M} 起拿不到報價（可能永豐行情流量用完），盤中候選和追價推播暫停；恢復會照常推。這段時間有沒有觸發：不知道", color="#DC2626")
                self._push(m)
        if hm >= (13, 24) and not self.done_confirm:   # 迴圈 13:25 停，最後一分鐘還是空的就發
            self.done_confirm = True
            m = Msg("📈 量價齊揚・收盤前確認買進", f"{now:%m/%d}・13:15 判斷做不了", accent="#64748B")
            m.line(f"⚠️ 13:15～13:25 都拿不到報價（{self.blind_at:%H:%M} 起，可能永豐行情流量用完）→ 今天收盤確認不知道有沒有符合，不推名單；要做請自己看盤", color="#DC2626")
            self._push(m)

    def _digest(self, rows, now, hm):
        """剛觸發、還沒到追價點的候選：每 10 分鐘合併一則"""
        from line_flex import Msg
        if self.last_digest and (now - self.last_digest).total_seconds() < DIGEST_MIN * 60:
            return
        new = [c for c in self.trig if c not in self.told and c not in self.decided]
        if not new:
            z = next((t for t in ZERO_AT if hm >= t and t not in self.zero_sent), None)
            if z and not self.trig:
                self.zero_sent.add(z)
                self.last_digest = now
                m = Msg("📈 量價齊揚・盤中候選", f"{now:%m/%d %H:%M}", accent="#64748B")
                m.line(f"到 {z[0]}:00 0 檔觸發：觀察名單 {len(self.w)} 檔都還沒同時到「量 ≥ 門檻、價 > 一年新高、成交 ≥ 5,000 萬」", color="#64748B")
                self._push(m)
            return
        for t in ZERO_AT:
            if hm >= t:
                self.zero_sent.add(t)
        self.last_digest = now
        self.told.update(new)
        new.sort(key=lambda c: -(rows.get(c, (0, 0, 0))[2]))
        allc = [c for c in self.trig if c not in self.decided]
        m = Msg("📈 量價齊揚・盤中候選（還不是買點）", f"{now:%m/%d %H:%M}・新觸發 {len(new)} 檔・剩 {self.free} 格", accent="#F59E0B")
        m.section("新觸發", f"{len(new)} 檔")
        for c in new:
            x = self.w[c]
            px, _, amt = rows.get(c, (0, 0, 0))
            chase = round(x["ref"] * (1 + CHASE), 2)
            m.stock(x["name"], c, f"現價 {px:g}（{(px / x['ref'] - 1) * 100:+.1f}%）" if px else "現價不知道",
                    f"{amt / 1e8:.1f} 億", up=True, sub=f"{self.trig[c]} 觸發；漲到 {chase:g}（+8.5%）且沒鎖漲停才追，會另外即時推")
        old = [c for c in allc if c not in new]
        if old:
            m.line(f"先前觸發、還沒到追價點：{'、'.join(self.w[c]['name'] + c for c in old[:15])}{' 等' if len(old) > 15 else ''}（共 {len(old)} 檔）", color="#64748B")
        m.note("⚠️ 候選，還不是買點：觸發後要第一次漲 ≥ 8.5% 且沒鎖漲停才追（即時推）；沒追到的 13:15 仍符合才收盤買（13:15 推）。只推播、不會下單")
        self._push(m)

    def _confirm(self, rows, now):
        from line_flex import Msg
        ok = []
        for c, (px, tv, amt) in rows.items():
            x = self.w[c]
            if c in self.chased or not (tv >= x["volThr"] and px > x["pxThr"] and amt >= VMIN) or px >= x["limitUp"] * (1 - TOL):
                continue
            ok.append((amt, c, px))
        ok.sort(reverse=True)
        take, over = ok[:max(0, self.free)], ok[max(0, self.free):]
        m = Msg("📈 量價齊揚・收盤前確認買進", f"{now:%m/%d %H:%M}・13:15 判斷", accent="#DC2626")
        m.section("收盤集合競價買進", f"{len(take)} 檔・剩 {self.free} 格")
        for amt, c, px in take:
            x = self.w[c]
            m.plan(x["name"], c, "做多 1 格（本金 ÷ 10）", "13:25～13:30 收盤集合競價", f"{x['limitUp']:g}（漲停價），現價 {px:g}",
                   "收盤跌破 20 日線的隔天 09:00～09:30", "開盤市價（前一晚會推）", STOP_TXT,
                   why=f"累積成交 {amt / 1e8:.1f} 億；收盤若漲停就算沒買到")
            self.confirm.append({"code": c, "name": x["name"], "px": px, "amount": round(amt), "buy": True})
            self.events.append({"code": c, "name": x["name"], "action": "buy", "kind": "close", "time": now.strftime("%H:%M:%S"), "px": px})
        for amt, c, px in over:
            self.confirm.append({"code": c, "name": self.w[c]["name"], "px": px, "amount": round(amt), "buy": False, "why": "格子滿，不列入"})
        if over:
            m.line(f"格子滿，不列入：{'、'.join(self.w[c]['name'] + c for _, c, _ in over)}", color="#64748B")
        if not take:
            why = ("10 格都滿了" if self.free <= 0 and ok else
                   f"觀察名單 {len(self.w)} 檔中，13:15 沒有同時符合「量 ≥ 門檻、價 > 一年新高、成交 ≥ 5,000 萬、還沒漲停」的（追過的不重複）")
            m.line(f"0 檔：{why}", color="#64748B")
        m.note("✅ 進場條件：13:15 觸發條件仍全部成立、還沒漲停、今天沒追過 → 依當下累積成交金額補滿空格。只推播、不會下單")
        self.free -= len(take)
        self._push(m)

    def run(self, api, contracts_by_code: dict, until: tuple = CONFIRM_END):
        cons = [contracts_by_code[c] for c in self.w if contracts_by_code.get(c) is not None]
        self.log(f"量價齊揚：觀察 {len(cons)} 檔（快照每 {POLL} 秒）、空格 {self.free}")

        def loop():
            while True:
                now = datetime.now(TPE)
                if (now.hour, now.minute) >= until:
                    break
                if (now.hour, now.minute) >= (9, 0):
                    with self.lock:
                        try:
                            self.poll(api, cons)
                        except Exception as e:  # noqa: BLE001
                            self.log(f"量價齊揚輪詢失敗：{e}")
                time.sleep(POLL)
            self.save()

        th = threading.Thread(target=loop, daemon=True)
        th.start()
        return th

    def save(self):
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"date": self.today, "savedAt": datetime.now(TPE).isoformat(timespec="minutes"),
                                   "events": self.events, "confirm": self.confirm, "free": self.free}, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        self.log(f"量價齊揚：盤中紀錄 {len(self.events)} 筆 → {OUT}")
