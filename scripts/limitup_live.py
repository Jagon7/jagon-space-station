"""
漲停隔日黑K（一家主鎖）開盤即時通知 → Telegram（由 flow_live.py 的逐筆成交餵資料，不另外連線）

候選：data/strategy/limitup_lock.json（limitup_lock.py，前一天收盤後產生；next＝今天、ready 才用）
09:00:45：推「今日標的」（2026-12-27 使用者改 09:01 放空、最晚 09:03，原本 09:05；研究 docs/research/dtentry.md）——每檔開盤價、跳空；開在 gapMin～gapMax%（參數同 daytrade_lab luLock）→ 放空，停損＝昨收 +7.5%
       （所有策略一律 +7.5%），13:25 回補；開太低、開太高（超過進場上限，或已過停損價）、還沒成交 → 列在不做
那時還沒成交的（延後開盤）09:03 前開出來且符合 → 補推；做的寫進 data/strategy/dtentry_fills.json（晚上和 09:05 舊版並排算）
盤中：做的那幾檔成交到停損價 → 推停損（每檔一次）
"""
from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path

OPEN_PUSH_AT = (9, 0, 45)   # 推今日標的（開盤集合競價 09:00 撮合後），09:01 放空
LATE = (9, 3)               # 最晚進場；延後開盤的補推到這裡為止


# 綜合分級（research_limitup_model.py：2022～2026/11，2024 起樣本外；集中分＝前 5 大 ≥90%、主要買超 ≤5 家、週轉 <5%、成交 <10 億）
#   A 最推薦：集中分 ≥ 3 且開高 2～4% → 每筆 +1.9%、勝率 63%、停損率 30%、最多連虧 4（開 2～3% 勝率 74%）
#   B 可做：集中分 ≥ 3 開 4～7.5%，或集中分 2 開 2～4% → 約 +1.3～2.3%、勝率 52～60%
#   C 觀察：其他（候選整體 +1.06%、勝率 48%、停損率 47%）
#   夜盤、費半、鎖漲停時間、打開次數、連板、當沖比、主鎖分點戰績都測過，兩段期間不穩定，沒採用
TIER_NOTE = {"A": "A 最推薦：回測勝率 63%、停損率 30%", "B": "B 可做：勝率 52～60%", "C": "C 觀察：勝率約 48%，不建議"}
#   融券餘額 ≥ 當天量 10%（軋空風險）一律 C


def tier(x: dict, gap: float) -> str:
    if x.get("squeeze"):   # 融券餘額 ≥ 當天量 10%：軋空風險（2026/5 起樣本：每筆 −1.03%、勝率 22%）
        return "C"
    sc = x.get("score") or 0
    if sc >= 3 and gap < 4:
        return "A"
    if (sc >= 3) or (sc >= 2 and gap < 4):
        return "B"
    return "C"


class LimitupLive:
    def __init__(self, doc: dict, send=None, log=print, record=None):
        self.record, self.today = record, doc.get("next")   # record(k, now, go)：記到 dtentry_fills.json
        self.wait: set = set()                              # 09:00:45 還沒成交的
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
        try:   # 因子評分（strat_score.py）：只排序（低分組也還賺，不設門檻）
            import strat_score as SS
            ctx = SS.Ctx(today)
            for x in doc["cand"]:
                x["_score"] = SS.score("luLock", x["code"], ctx)
        except Exception as e:  # noqa: BLE001
            (kw.get("log") or print)(f"漲停隔日黑K 評分失敗：{e}")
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
            if not self.pushed_open and (now.hour, now.minute, now.second) >= OPEN_PUSH_AT:
                self.pushed_open = True
                if (now.hour, now.minute) >= (9, 10) and not self.open:
                    # 盤中才啟動（例：12/3 11:34 接手的第二次執行）：沒有開盤價，不推「今日標的」，避免推出全部「還沒成交」的誤導訊息
                    self.log("漲停隔日黑K：盤中才啟動、沒有開盤價，不推今日標的")
                else:
                    self._push_open(now)
            elif self.pushed_open and self.wait and (now.hour, now.minute) < LATE and any(c in self.open for c in self.wait):
                self._push_open(now, only={c for c in self.wait if c in self.open})
            for code, g in self.go.items():
                if code in self.stopped:
                    continue
                px = self.last.get(code)
                if px and px >= g["stop"] - 1e-6:
                    self.stopped.add(code)
                    hits.append((code, g, px, now.strftime("%H:%M")))
        if hits:
            self._push_stop(hits)

    def _push_open(self, now: datetime, only: set | None = None):
        """only＝補推剛開出來的（延後開盤）"""
        lo, hi = self.p.get("gapMin", 2.0), min(self.p.get("gapMax", 7.5), 7.5)
        go, skip = [], []
        for code, x in self.c.items():
            if only is not None and code not in only:
                continue
            o = self.open.get(code)
            self.wait.discard(code)
            if not o:
                self.wait.add(code)
                skip.append((x, None, "還沒成交"))
                continue
            gap = round((o / x["close"] - 1) * 100, 2)   # 四捨五入：219／200 不要算成 9.4999%
            stop = x.get("stop") or round(x["close"] * 1.075, 2)
            if lo <= gap < hi and o < stop:
                self.go[code] = {"open": o, "gap": gap, "stop": stop}
                go.append((x, o, gap))
            else:
                why = ("開太低" if gap < lo else "開太高（已過停損價）" if o >= stop
                       else f"開太高（超過 +{hi:g}%）")   # 12/30 仁大資訊 +5.5%：超過進場上限、還沒到停損
                skip.append((x, gap, why))
        self.log("漲停隔日黑K 今日標的：" + ("、".join(f"{x['name']} 開 {g:+.1f}%" for x, o, g in go) or "沒有") +
                 "｜不做：" + "、".join(f"{x['name']}（{why}）" for x, g, why in skip))
        if self.record and go:
            self.record("luLock", now, [({"code": x["code"], "name": x["name"], "close": x["close"], "stop": self.go[x["code"]]["stop"], "rank": None}, o, g, None) for x, o, g in go])
        if not self.send or (only is not None and not go):
            return
        late = (now.hour, now.minute) > LATE
        try:
            from line_flex import Msg
            na = sum(1 for x, o, g in go if tier(x, g) == "A")
            m = Msg(("⏰ 補發 " if late else "延後開盤補推 " if only is not None else "") + f"🔻 漲停隔日黑K：今日標的 {len(go)} 檔" + (f"（A {na}）" if na else ""), f"{now:%m/%d %H:%M}・一家主鎖＋開高 {lo:g}～{hi:g}%", accent="#16A34A")
            if late:
                m.line(f"⏰ 補發：程式 {now:%H:%M} 才判斷，已過進場時間，不要追", color="#DC2626", bold=True)
            if go:
                cnt = {t: sum(1 for x, o, g in go if tier(x, g) == t) for t in "ABC"}
                m.section("放空（09:01 市價空・最晚 09:03）", f"A {cnt['A']}・B {cnt['B']}・C {cnt['C']}")
                m.line("分級：🅰 A 最推薦（集中分 ≥3＋開 2～4%：勝率 63%、停損率 30%、最多連虧 4）；🅱 B 可做（勝率 52～60%）；C 觀察、不建議", color="#0F172A")
                m.line(f"✅ 進場條件：已符合（開在昨收 +{lo:g}～+{hi:g}%）→ 09:01 市價放空、最晚 09:03（2026-12-28 起，原本 09:05；放空前已碰到停損價不做）；停損昨收 +7.5%；13:25 前回補", bold=True)
                # 順位：A／B／C 分級 → 因子分數（融資買進佔量、20 日漲幅，strat_score.py）→ 開盤跳空小的先
                go.sort(key=lambda t: ("ABC".index(tier(t[0], t[2])), -((t[0].get("_score") or {}).get("score", 0)), t[2]))
                for x, o, gap in go:
                    sc = x.get("score") or 0
                    tg = tier(x, gap)
                    r = x.get("_score") or {}
                    m.plan({"A": "🅰 ", "B": "🅱 ", "C": "（觀察）"}[tg] + x["name"], x["code"], "空（當沖）", "09:01（最晚 09:03）", f"市價賣（開盤 {o:g}，{gap:+.1f}%；不追低）",
                           "13:25 前", "市價回補", f"{self.go[x['code']]['stop']:g}（昨收 {x['close']:g} +7.5%）",
                           score=f"{tg} 級" + (f"・因子 {r['score']:+d} 分".replace("-", "−") if r else ""), color="#16A34A",
                           why=f"{TIER_NOTE[tg]}" + (f"・⚠️ 融券 {x.get('shortBal'):g}% 量，軋空風險" if x.get("squeeze") else "") +
                               f"・集中分 {sc}（{x.get('scoreWhy') or '—'}）・主鎖 {x['main']} 佔買超 {x['top1'] * 100:.0f}%" +
                               (f"・{'・'.join(r['parts'])}" if r.get("parts") else ""))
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
