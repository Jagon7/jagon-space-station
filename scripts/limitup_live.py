"""
漲停隔日黑K（一家主鎖）開盤即時通知 → Telegram（由 flow_live.py 的逐筆成交餵資料，不另外連線）

候選：data/strategy/limitup_lock.json（limitup_lock.py，前一天收盤後產生；next＝今天、ready 才用）
09:01：推「今日標的」——每檔開盤價、跳空；開在 gapMin～gapMax%（參數同 daytrade_lab luLock）→ 放空，停損＝昨收 +7.5%
       （所有策略一律 +7.5%），13:25 回補；開太低、開太高（≥ 7.5% 已超過停損價）、還沒成交 → 列在不做
盤中：做的那幾檔成交到停損價 → 推停損（每檔一次）
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

OPEN_PUSH_AT = (9, 1)   # 09:01 推今日標的（開盤集合競價 09:00 撮合後）


class LimitupLive:
    def __init__(self, doc: dict, send=None, log=print):
        self.c = {x["code"]: x for x in doc.get("cand") or []}
        self.p = doc.get("params") or {}
        self.bt = doc.get("backtest") or {}
        self.send, self.log = send, log
        self.lock = threading.Lock()
        self.open: dict[str, float] = {}
        self.last: dict[str, float] = {}
        self.pushed_open = False
        self.go: dict[str, dict] = {}
        self.stopped: set = set()

    @classmethod
    def load(cls, path: Path, today: str, **kw):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if doc.get("next") != today or not doc.get("ready") or not doc.get("cand"):
            return None
        return cls(doc, **kw)

    def codes(self):
        return list(self.c)

    def feed(self, code: str, tm: datetime, price: float):
        if code not in self.c or not price or tm.hour < 9:
            return
        with self.lock:
            self.open.setdefault(code, price)
            self.last[code] = price

    def check(self, now: datetime):
        hits = []
        with self.lock:
            if not self.pushed_open and (now.hour, now.minute) >= OPEN_PUSH_AT:
                self.pushed_open = True
                self._push_open()
            for code, g in self.go.items():
                if code in self.stopped:
                    continue
                px = self.last.get(code)
                if px and px >= g["stop"] - 1e-6:
                    self.stopped.add(code)
                    hits.append((code, g, px, now.strftime("%H:%M")))
        if hits:
            self._push_stop(hits)

    def _push_open(self):
        lo, hi = self.p.get("gapMin", 2.0), min(self.p.get("gapMax", 7.5), 7.5)
        go, skip = [], []
        for code, x in self.c.items():
            o = self.open.get(code)
            if not o:
                skip.append((x, None, "還沒成交"))
                continue
            gap = round((o / x["close"] - 1) * 100, 2)   # 四捨五入：219／200 不要算成 9.4999%
            stop = x.get("stop") or round(x["close"] * 1.075, 2)
            if lo <= gap < hi and o < stop:
                self.go[code] = {"open": o, "gap": gap, "stop": stop}
                go.append((x, o, gap))
            else:
                skip.append((x, gap, "開太低" if gap < lo else "開太高（已過停損價）"))
        self.log("漲停隔日黑K 今日標的：" + ("、".join(f"{x['name']} 開 {g:+.1f}%" for x, o, g in go) or "沒有") +
                 "｜不做：" + "、".join(f"{x['name']}（{why}）" for x, g, why in skip))
        if not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg(f"🔻 漲停隔日黑K：今日標的 {len(go)} 檔", f"{datetime.now():%m/%d} 09:01・一家主鎖＋開高 {lo:g}～{hi:g}%", accent="#16A34A")
            if go:
                m.section("放空（開盤價附近空）", f"{len(go)} 檔")
                m.line(f"✅ 進場條件：已符合（開在昨收 +{lo:g}～+{hi:g}%）→ 開盤價附近放空；停損昨收 +7.5%（右欄）；13:25 前回補", bold=True)
                m.cols("開盤", "停損（昨收 +7.5%）")
                go.sort(key=lambda t: -(t[0].get("score") or 0))
                for x, o, gap in go:
                    sc = x.get("score") or 0
                    m.stock(("★★ " if sc >= 4 else "★ " if sc >= 3 else "") + x["name"], x["code"], f"{o:g}（{gap:+.1f}%）", f"{self.go[x['code']]['stop']:g}", color="#16A34A",
                            sub=f"集中分 {sc}（{x.get('scoreWhy') or '—'}）・主鎖 {x['main']} 佔買超 {x['top1'] * 100:.0f}%" + ("・偏黑K分點" if x.get("weak") else "") +
                                f"・昨鎖漲停 {x['close']:g}・成交 {x['valueYi']:g} 億")
            else:
                m.line("候選都沒開在進場區間，今天不做", color="#64748B")
            if skip:
                m.section("不做", f"{len(skip)} 檔")
                for x, gap, why in skip:
                    m.stock(x["name"], x["code"], "—" if gap is None else f"開 {gap:+.1f}%", why, color="#64748B")
            m.note(f"回測 2022 起每筆淨 {self.bt.get('net', 1.06):+.2f}%、勝率約 {self.bt.get('win', 48)}%（扣成本）；收盤後自動覆盤、每週六自動調參。只查行情，不會下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"漲停隔日黑K 推播失敗：{e}")

    def _push_stop(self, hits):
        self.log("漲停隔日黑K 停損：" + "、".join(f"{self.c[c]['name']} {t} 碰 {g['stop']:g}" for c, g, px, t in hits))
        if not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg("❌ 漲停隔日黑K：停損（昨收 +7.5%）", f"{hits[0][3]}・{len(hits)} 檔", accent="#64748B")
            for code, g, px, t in hits:
                x = self.c[code]
                loss = (g["stop"] / g["open"] - 1) * 100
                m.stock(x["name"], code, f"空 {g['open']:g}", f"回補 {g['stop']:g}（−{loss:.1f}%）", color="#E5484D")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"漲停隔日黑K 停損推播失敗：{e}")
