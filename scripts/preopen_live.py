#!/usr/bin/env python3
"""
開盤前即時判斷（試撮）→ Telegram（由 flow_live.py 的逐筆餵資料，試撮 tick 也收；不另外連線、只查行情、不下單）

為什麼要在開盤前：1 分 K 研究（2026-12-12，docs/research/followup_2026-12-12.md）顯示恐慌開盤、連跌開低的反彈
  幾乎都在開盤第 1 分鐘內完成（恐慌開盤：開盤價進每筆 +2.28%、09:01 +0.96%、09:05 +0.28%、09:10 −0.17%），
  開盤後才判斷、才推播、才手動下單，利潤大部分不見 → 用 08:30～09:00 的試撮價先判斷，掛限價單進開盤集合競價
① 恐慌開盤（dt_panic_stop，試行）：08:58:40 用訂閱的成交金額前 200 名的試撮價算「試撮跌 ≥ 2% 的比例」，≥ 30% → 推
   試撮跌最多、跌 4%～9% 的 5 檔，建議限價＝參考價 × 0.96（開盤價 ≤ 限價才成交）；收盤前賣
   停損昨收 −9%（2026-12-31 使用者選；docs/research/dt_panic_stop.md）：試撮跌超過 9% 不列；有成交又碰到停損價 → 即時推一次；
   開盤就在停損價以下而成交 → 馬上賣。連跌開低（②）不適用，照舊不設停損
   回測（只用前 200 名、開盤價成交、一天 5 檔）：2014～2026 每筆 +1.85%、勝率 64%、夏普 1.31；試撮 → 開盤價的誤差沒有歷史資料，
   這裡每天記錄（flow 檔的 preopen）之後驗證
② 連跌開低（dt_margincall_pre，試行）：前一晚名單（data/strategy/margincall_pre.json）08:58:40 推試撮狀態：
   試撮在跌停 → 刪單；試撮跌 ≥ 4% → 大概會成交
09:00:45 再推一次實際開盤：哪些成交（開盤價 ≤ 限價）、哪些沒成交要刪單
③ 狂歡開盤放空（dt_euphoria，2026-12-17 上線）：08:58:40 前 200 大試撮開高 ≥ 2% 的比例 ≥ 30%，而且市場分數 ≥ 0
   （前一天加權跌 ≥ 1% +1；開高比例 ≥ 50% −1）→ 推試撮開高 4%～7.5%、因子分數 ≥ −1 的股票，開最高的優先、最多 10 檔；
   09:00 開盤價放空、停損昨收 +7.5%、收盤回補。08:58:40 沒趕上 → 09:00:45 用開盤價判斷，標「⏰ 補發…不要追」；沒訊號的日子不推
每天收盤後把候選和結果寫進 data/strategy/preopen_journal.json（給網站讀；flow_live.py 結束時呼叫 save_journal）
09:15:05 盤中檢查（研究，1 分 K 49 天）：09:15 加權比開盤低 ≥ 0.5% → 全部賣（恐慌開盤每筆 +2.34% → +2.87%，
   2020-22、2023+ 兩段都改善；連跌開低 40 筆 +1.53% → +1.90%）；這裡用前 200 大「相對開盤」的成交金額加權平均當加權指數的近似，
   推播會寫近似值，請看一眼加權指數再決定
"""
from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

TPE = timezone(timedelta(hours=8))
SHARE, GAP_ALL, GAP_BUY, TOPN, LIM = 0.30, -2.0, -4.0, 5, 0.04
T_SIM = (8, 58, 40)    # 試撮判斷＋推播
T_SNAP = (8, 59, 40)   # 再記一次試撮（研究：試撮 → 開盤價誤差）
T_OPEN = (9, 0, 45)    # 開盤確認
T_CHK = (9, 15, 5)     # 盤中檢查：大盤續弱 → 全部賣
P_STOP = 0.09          # 恐慌開盤：停損＝昨收 −9%，試撮跌超過 9% 也不買
CHK_TW = -0.5          # 加權（近似）比開盤低這麼多 → 賣
MIN_SIM = 100          # 試撮有價格的股票少於這個數就不判斷恐慌
EU = {"share": 0.30, "gapAll": 2.0, "hot": 0.50, "gapLo": 4.0, "gapHi": 7.5, "top": 10, "mprev": -1.0, "stop": 7.5, "th": -1}   # 狂歡開盤（docs/research/dt_euphoria.md）
T_EXIT = (13, 25)      # 出場價：13:25 前最後一筆成交（推播寫「13:25 前賣出」）
DATA = Path(os.environ.get("JSS_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
JOURNAL = DATA / "strategy" / "preopen_journal.json"
_EV = None


def ev_pct(strat: str, score) -> float | None:
    """預期每筆報酬（%，扣成本）：research_strat_ev.lookup(data/research/strat_ev.json, 策略, 分數)；查不到回 None"""
    global _EV
    if score is None:
        return None
    try:
        import research_strat_ev
        if _EV is None:
            _EV = json.loads((DATA / "research" / "strat_ev.json").read_text(encoding="utf-8"))
        return research_strat_ev.lookup(_EV, strat, int(score))
    except Exception:  # noqa: BLE001
        return None


def ev_text(strat: str, score) -> str:
    v = ev_pct(strat, score)
    return "" if v is None else f"預期每筆 {v:+.2f}%"


def _sc_text(strat: str, r: dict | None) -> str:
    if not r:
        return ""
    return "・".join(x for x in (f"{r['score']:+d} 分".replace("-", "−"), ev_text(strat, r["score"])) if x)


def _tick(p):
    return 0.01 if p < 10 else 0.05 if p < 50 else 0.1 if p < 100 else 0.5 if p < 500 else 1 if p < 1000 else 5


def floor_tick(p: float) -> float:
    t = _tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def ceil_tick(p: float) -> float:
    t = _tick(p)
    return round(math.ceil(p / t - 1e-6) * t, 2)


class PreopenLive:
    def __init__(self, ref: dict, limdn: dict, names: dict, pool, mc: dict | None, send=None, log=print):
        self.ref, self.limdn, self.names = ref, limdn, names
        self.pool = set(pool)   # 算恐慌比例的股池＝成交金額前 200 名（不含為了其他策略加訂的）
        self.mc = {x["code"]: x for x in ((mc or {}).get("cand") or [])}
        self.send, self.log = send, log
        self.lock = threading.Lock()
        self.sim: dict[str, float] = {}
        self.open: dict[str, float] = {}
        self.last: dict[str, float] = {}
        self.exit: dict[str, float] = {}   # 13:25 前最後一筆
        self.high: dict[str, float] = {}   # 開盤後最高（狂歡開盤判斷停損）
        self.euphoria: list = []
        self.mprev = None                  # 前一天加權漲跌 %（strat_score.Ctx）
        self.val: dict[str, float] = {}   # 開盤後成交金額（近似加權用）
        self.rec: dict = {}
        self.panic: list = []
        self.stops: dict[str, float] = {}      # 恐慌開盤候選的停損價
        self.stop_hit: dict[str, dict] = {}    # 有成交、碰到停損的：{代號: {time, px}}
        self.sold915 = False                   # 09:15 已經叫全賣 → 之後不再推停損

    def codes(self):
        return list(self.mc)

    def feed(self, code: str, tm: datetime, price: float, sim: bool):
        if not price:
            return
        with self.lock:
            if sim:
                if tm.hour < 9:
                    self.sim[code] = price
            elif tm.hour >= 9:
                if code not in self.open:
                    self.open[code] = price
                self.last[code] = price
                if price > self.high.get(code, 0.0):
                    self.high[code] = price
                if (tm.hour, tm.minute) < T_EXIT:
                    self.exit[code] = price
                    if self._stop_check(code, tm, price):
                        threading.Thread(target=self._stop_push, args=(code,), daemon=True).start()   # 不能卡住行情回呼

    def _stop_check(self, code: str, tm: datetime, price: float) -> bool:
        """恐慌開盤：有成交（開盤價 ≤ 限價）又第一次碰到停損價 → 記下來、回 True（呼叫時已拿到 lock）"""
        sp = self.stops.get(code)
        if sp is None or price > sp or code in self.stop_hit or self.sold915:
            return False
        lim = next((x["limit"] for x in self.panic if x["code"] == code), None)
        if lim is None or self.open[code] > lim:
            return False
        self.stop_hit[code] = {"time": f"{tm:%H:%M:%S}", "px": price}
        return True

    def _stop_push(self, code: str):
        h, sp, o = self.stop_hit[code], self.stops[code], self.open[code]
        self.log(f"恐慌開盤停損：{code} {h['time']} {h['px']:g} ≤ {sp:g}")
        if not self.send:
            return
        try:
            from line_flex import Msg
            locked = h["px"] <= (self.limdn.get(code) or 0)
            m = Msg("🛑 恐慌開盤：碰到停損，賣出", f"{datetime.now(TPE):%m/%d} {h['time']}", accent="#DC2626")
            m.line("✅ 出場條件：已符合 → 價格碰到昨收 −9%；有成交的馬上賣，賣掉後不買回", bold=True)
            m.cols("現價（相對開盤）", "停損價")
            m.stock(self.names.get(code, code), code, f"{h['px']:g}（{(h['px'] / o - 1) * 100:+.1f}%）", f"{sp:g}", color="#0F172A")
            if o <= sp:
                m.line("開盤就已經跌超過 9%，本來不該買；如果成交了，現在就賣")
            if locked:
                m.line("已經在跌停：掛跌停價排隊賣；今天賣不掉要準備全額交割款，隔天打開就賣", color="#DC2626", bold=True)
            m.note("已設觸價賣單的，請確認有沒有成交；只查行情，不會下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"恐慌開盤停損推播失敗：{e}")

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _wait(self, hms) -> bool:
        now = datetime.now(TPE)
        t = now.replace(hour=hms[0], minute=hms[1], second=hms[2], microsecond=0)
        if now > t + timedelta(seconds=30):
            return False
        time.sleep(max(0.0, (t - now).total_seconds()))
        return True

    def _run(self):
        try:
            sim_ok = self._wait(T_SIM)
            if sim_ok:
                self._sim_push()
            else:
                self.log("開盤前試撮：啟動太晚（過了 08:58:40），恐慌開盤、連跌開低今天不判斷；狂歡開盤改用開盤價判斷（補發）")
            if self._wait(T_SNAP):
                with self.lock:
                    self.rec["sim0859"] = {c: p for c, p in self.sim.items()}
            if self._wait(T_OPEN):
                if not sim_ok:
                    self._euphoria_late()
                self._open_push()
            if self._wait(T_CHK):
                self._chk_push()
        except Exception as e:  # noqa: BLE001
            self.log(f"開盤前試撮判斷失敗：{e}")

    def _gaps(self, px: dict) -> dict:
        return {c: (p / self.ref[c] - 1) * 100 for c, p in px.items() if self.ref.get(c)}

    @staticmethod
    def _is_low(score: dict | None) -> bool:
        return (score or {}).get("status") == "no"

    def _mc_rows(self) -> list:
        """開盤確認、09:15 檢查要列的連跌開低：低於門檻的不列（紀錄照留）"""
        return [(x["code"], x["limit"], "連跌") for x in self.rec.get("mc") or [] if not self._is_low(x.get("score"))]

    def _sim_push(self):
        with self.lock:
            sim = dict(self.sim)
        self.rec["sim0858"] = sim
        g = self._gaps(sim)
        pool = [c for c in g if c in self.pool and (self.ref.get(c) or 0) >= 10]
        share = sum(1 for c in pool if g[c] <= GAP_ALL) / len(pool) if len(pool) >= MIN_SIM else None
        self.rec["shareSim"] = None if share is None else round(share, 3)
        self.rec["nSim"] = len(pool)
        self.log(f"開盤前試撮：{len(pool)} 檔有試撮價，跌 ≥ 2% 比例 " + ("—" if share is None else f"{share:.0%}"))
        if share is not None and share >= SHARE:
            low = [c for c in pool if g[c] <= GAP_BUY]
            ok = [c for c in low if sim[c] > (self.limdn.get(c) or 0) * 1.005 and sim[c] > ceil_tick(self.ref[c] * (1 - P_STOP))]
            self.rec["panicDeep"] = len(low) - len(ok)   # 試撮跌超過 9%（含跌停）不買的檔數
            ok.sort(key=lambda c: g[c])
            self.panic = [{"code": c, "gap": round(g[c], 2), "sim": sim[c], "limit": floor_tick(self.ref[c] * (1 - LIM)),
                           "stop": ceil_tick(self.ref[c] * (1 - P_STOP))} for c in ok[:TOPN]]
            with self.lock:
                self.stops = {x["code"]: x["stop"] for x in self.panic}
        SS = ctx = None
        try:   # 因子評分（strat_score.py，2026-12-12）：恐慌開盤只排序（每組都賺）；連跌開低 < 0 分不建議（回測 < 0 分每筆 −0.17%）
            import strat_score as SS
            ctx = SS.Ctx(datetime.now(TPE).date().isoformat())
            for x in self.panic:
                x["score"] = SS.score("panic", x["code"], ctx)
            self.panic.sort(key=lambda x: -x["score"]["score"])
        except Exception as e:  # noqa: BLE001
            self.log(f"恐慌開盤評分失敗：{e}")
        self.rec["panic"] = self.panic
        if self.mprev is None and ctx is not None:
            try:
                mp = ctx.market().get("mprev")
                self.mprev = None if mp is None else mp * 100
            except Exception as e:  # noqa: BLE001
                self.log(f"前一天加權抓不到：{e}")
        eu_m = self._euphoria(sim, SS, ctx)
        mcs = []
        for c, x in self.mc.items():
            p = sim.get(c)
            ref = self.ref.get(c) or x.get("close")
            lim = floor_tick(ref * (1 - LIM)) if ref else x.get("limit")
            if p is None:
                st = "還沒有試撮價（開盤前自己看一下）"
            elif p <= (self.limdn.get(c) or 0) * 1.005:
                st = "試撮在跌停 → 刪單"
            elif p <= lim:
                st = "試撮 ≤ 限價 → 大概會成交"
            else:
                st = "試撮高於限價 → 大概不會成交（不用追）"
            sc = None
            if SS and ctx:
                try:
                    sc = SS.score("mcpre", c, ctx)
                    if self._is_low(sc):
                        st = f"分數 {sc['score']:+d} 低於門檻 → 建議刪單（{'・'.join(sc['parts'])}）；" + st
                except Exception as e:  # noqa: BLE001
                    self.log(f"連跌開低評分失敗：{e}")
            mcs.append({"code": c, "name": x.get("name"), "sim": p, "gap": None if p is None or not ref else round((p / ref - 1) * 100, 2),
                        "limit": lim, "status": st, "tier": x.get("tier"), "score": sc})
        self.rec["mc"] = mcs   # 紀錄照留全部；推播不列低於門檻的（2026-12-29 使用者）
        low, mcs = [x for x in mcs if self._is_low(x["score"])], [x for x in mcs if not self._is_low(x["score"])]
        if self.send and self.euphoria:
            self._euphoria_push(eu_m, late=False)
        if not self.send or (not self.panic and not mcs and not low):
            return
        try:
            from line_flex import Msg
            title = "⚠️ 恐慌開盤（試撮）" if self.panic else "🟢 連跌開低：開盤前試撮"
            m = Msg(title + "・試行", f"{datetime.now(TPE):%m/%d %H:%M:%S}・前 200 大試撮跌 ≥ 2%：" + ("—" if share is None else f"{share:.0%}"),
                    accent="#E5484D" if self.panic else "#16A34A")
            if self.panic:
                m.section("恐慌開盤搶反彈", f"{len(self.panic)} 檔")
                m.line(f"✅ 進場條件：已符合（前 200 大 {share:.0%} 試撮跌 ≥ 2%，門檻 30%）→ 09:00 前掛「限價買」＝右欄（參考價 −4%）；"
                       "開盤價 ≤ 限價才用開盤價成交，沒成交就刪單不追；成交的 13:25 前賣出（當沖）", bold=True)
                m.line("🛑 停損＝昨收 −9%：掛買單時就先設好觸價賣單，碰到的約一半 1 分鐘內就到跌停，等推播再賣可能來不及"
                       + (f"。另有 {self.rec['panicDeep']} 檔試撮跌超過 9%，不買" if self.rec.get("panicDeep") else ""), color="#DC2626")
                for x in self.panic:
                    r = x.get("score") or {}
                    m.plan(self.names.get(x["code"], x["code"]), x["code"], "多（當沖）", "09:00 前掛單（開盤成交）", f"買 {x['limit']:g}（參考價 −4%）",
                           "13:25 前", "市價賣出", f"{x['stop']:g}（昨收 −9%）", score=_sc_text("panic", r), color="#E5484D",
                           why=f"試撮 {x['sim']:g}（{x['gap']:+.1f}%）" + (f"・{'・'.join(r['parts'])}" if r.get("parts") else ""))
                m.line("回測（前 200 大、開盤價成交、一天 5 檔、停損昨收 −9%，2015-06～2026-12）：每筆 +1.47%、勝率 54%、夏普 1.47、最大回撤 −6.0%；"
                       "試撮和實際開盤價的差距還在記錄，先小量", color="#64748B")
            if low:   # 昨晚推的時候還不知道 VIX，可能已經掛單 → 名單不列，但要提醒刪單
                m.line(f"連跌開低：{len(low)} 檔今早分數低於門檻、不做，昨晚有掛單的請刪單（來不及刪而成交，一樣 13:25 前賣出）：" + "、".join(f"{x['name'] or x['code']}（{x['code']}）" for x in low), color="#DC2626", bold=True)
            if mcs:
                m.section("連跌開低（昨晚名單）", f"{len(mcs)} 檔")
                m.line("✅ 進場條件：昨晚名單已掛限價買（參考價 −4%）；試撮在跌停 → 刪單；09:00 沒成交 → 刪單", bold=True)
                for x in sorted(mcs, key=lambda x: -((x.get("score") or {}).get("score", 0))):
                    r = x.get("score") or {}
                    m.plan(("🅰 " if x.get("tier") == "A" else "") + (x["name"] or x["code"]), x["code"], "多（當沖）", "09:00 前已掛單", f"買 {x['limit']:g}（參考價 −4%）",
                           "13:25 前", "市價賣出", "不設停損（回測不設）", score=_sc_text("mcpre", r), color="#16A34A",
                           why=("試撮 —" if x["sim"] is None else f"試撮 {x['sim']:g}（{x['gap']:+.1f}%）") + f"・{x['status']}")
            m.note("只查行情，不會下單；09:00:45 會再推實際開盤價和成交狀況")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"開盤前試撮推播失敗：{e}")

    def _euphoria(self, px: dict, SS=None, ctx=None) -> dict:
        """狂歡開盤：用試撮價（或補發時用開盤價）判斷；結果放 self.euphoria、self.rec["euphoria"]"""
        g = self._gaps(px)
        pool = [c for c in g if c in self.pool and (self.ref.get(c) or 0) >= 10 and c[0] != "0"]   # 普通股（0 開頭是 ETF）
        share = sum(1 for c in pool if g[c] >= EU["gapAll"]) / len(pool) if len(pool) >= MIN_SIM else None
        mk = (1 if self.mprev is not None and self.mprev <= EU["mprev"] else 0) - (1 if share is not None and share >= EU["hot"] else 0)
        info = {"share": None if share is None else round(share, 3), "n": len(pool), "mprev": None if self.mprev is None else round(self.mprev, 2),
                "mktScore": mk, "triggered": False, "low": []}
        self.euphoria = []
        if share is not None and share >= EU["share"] and mk >= 0:
            info["triggered"] = True
            cand = [c for c in pool if EU["gapLo"] <= g[c] <= EU["gapHi"]
                    and px[c] < floor_tick(self.ref[c] * (1 + EU["stop"] / 100))]   # 已經在停損價以上的不列（一開盤就停損）
            cand.sort(key=lambda c: -g[c])   # 開最高的優先（研究規則）
            if SS is None:
                try:
                    import strat_score as SS
                    ctx = SS.Ctx(datetime.now(TPE).date().isoformat())
                except Exception as e:  # noqa: BLE001
                    self.log(f"狂歡開盤評分失敗：{e}")
                    SS = ctx = None
            out = []
            for c in cand:
                r = None
                if SS is not None and ctx is not None:
                    try:
                        r = SS.score("euphoria", c, ctx)
                    except Exception as e:  # noqa: BLE001
                        self.log(f"{c} 狂歡開盤評分失敗：{e}")
                x = {"code": c, "name": self.names.get(c, c), "gap": round(g[c], 2), "px": px[c], "ref": self.ref[c],
                     "stop": floor_tick(self.ref[c] * (1 + EU["stop"] / 100)), "score": r}
                if r and r["score"] < EU["th"]:
                    info["low"].append(x)
                    continue
                out.append(x)
                if len(out) >= EU["top"]:
                    break
            self.euphoria = out
        why = ("試撮資料不足" if share is None else
               f"前 200 大開高 ≥ 2% 比例 {share:.0%}（門檻 30%）、市場分數 {mk:+d}（前一天加權 "
               + ("不知道" if self.mprev is None else f"{self.mprev:+.2f}%") + "；前一天加權跌 ≥ 1% 才 +1、開高比例 ≥ 50% −1；要 ≥ 0）")
        info["why"] = why
        info["cand"] = self.euphoria
        self.rec["euphoria"] = info
        self.log("狂歡開盤：" + why + (f" → {len(self.euphoria)} 檔" if info["triggered"] else " → 沒訊號"))
        return info

    def _euphoria_push(self, info: dict, late: bool):
        try:
            from line_flex import Msg
            now = datetime.now(TPE)
            m = Msg(("⏰ 補發・" if late else "") + "🔥 狂歡開盤放空", f"{now:%m/%d %H:%M:%S}・前 200 大{'開盤' if late else '試撮'}開高 ≥ 2%：{info['share']:.0%}",
                    accent="#DC2626")
            if late:
                m.line("⏰ 補發：程式啟動晚了，08:58:40 沒判斷到，這是用開盤價判斷的 → 已經開盤，不要追", color="#D97706", bold=True)
            m.section("放空名單", f"{len(self.euphoria)} 檔")
            m.line("✅ 進場條件：已符合（" + info["why"] + "）→ 09:00 開盤價放空開高 4%～7.5% 的股票，開最高的優先；"
                   "停損昨收 +7.5%；沒停損就收盤回補", bold=True)
            for x in self.euphoria:
                m.plan(x["name"], x["code"], "空（當沖）", "09:00 開盤" if not late else "已開盤（不要追）",
                       ("開盤市價賣" if not late else f"開盤 {x['px']:g}（已過）") + f"（{'試撮' if not late else '開盤'} {x['px']:g}，+{x['gap']:.1f}%）",
                       "13:30 收盤", "收盤市價回補", f"{x['stop']:g}（昨收 {x['ref']:g} +7.5%）",
                       score=_sc_text("euphoria", x.get("score")), color="#DC2626",
                       why="・".join((x.get("score") or {}).get("parts") or []) or "因子都在中間")
            if info.get("low"):
                m.note(f"另有 {len(info['low'])} 檔分數低於 −1，已排除")
            m.note("回測 2014～2026：一年約 6 天有訊號、每筆 +0.59%（扣成本）、勝率 35%、夏普 0.83；大部分被停損、少數大跌賺很多，停損常被打到是正常的。"
                   "每筆 5～10 萬、一天最多 10 檔；只查行情，不會下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"狂歡開盤推播失敗：{e}")

    def _euphoria_late(self):
        """08:58:40 沒判斷到：用開盤價判斷狂歡開盤，有訊號就補發（標 ⏰ 不要追）"""
        with self.lock:
            op = dict(self.open)
        try:
            import strat_score as SS
            ctx = SS.Ctx(datetime.now(TPE).date().isoformat())
            mp = ctx.market().get("mprev")
            self.mprev = None if mp is None else mp * 100
        except Exception as e:  # noqa: BLE001
            self.log(f"狂歡開盤評分資料讀不到：{e}")
            SS = ctx = None
        info = self._euphoria(op, SS, ctx)
        info["late"] = True
        if self.send and self.euphoria:
            self._euphoria_push(info, late=True)

    def _open_push(self):
        with self.lock:
            op = dict(self.open)
        self.rec["open"] = op
        g = self._gaps(op)
        pool = [c for c in g if c in self.pool and (self.ref.get(c) or 0) >= 10]
        share = sum(1 for c in pool if g[c] <= GAP_ALL) / len(pool) if len(pool) >= MIN_SIM else None
        self.rec["shareOpen"] = None if share is None else round(share, 3)
        self.rec["shareUpOpen"] = (round(sum(1 for c in pool if g[c] >= EU["gapAll"]) / len(pool), 3)
                                   if len(pool) >= MIN_SIM else None)
        self.log("開盤：前 200 大開低 ≥ 2% 比例 " + ("—" if share is None else f"{share:.0%}") +
                 f"（試撮 {self.rec.get('shareSim')}）")
        rows = [(x["code"], x["limit"], "恐慌") for x in self.panic] + self._mc_rows()
        eu = [] if (self.rec.get("euphoria") or {}).get("late") else self.euphoria   # 補發那則已經用開盤價列過
        if self.send and eu:
            try:
                from line_flex import Msg
                m = Msg("🔥 狂歡開盤：開盤價確認", f"{datetime.now(TPE):%m/%d %H:%M}・前 200 大開高 ≥ 2%：" +
                        ("—" if self.rec.get("shareUpOpen") is None else f"{self.rec['shareUpOpen']:.0%}"), accent="#DC2626")
                m.cols("開盤（相對昨收）", "停損")
                for x in eu:
                    o = op.get(x["code"])
                    gp = "" if o is None else f"（{(o / x['ref'] - 1) * 100:+.1f}%）"
                    st = "還沒開出" if o is None else ("⚠️ 開盤已在停損價以上 → 不做" if o >= x["stop"] else f"空 {o:g}，停損 {x['stop']:g}，收盤回補")
                    m.stock(x["name"], x["code"], "—" if o is None else f"{o:g}{gp}", st, color="#0F172A")
                self.send(m)
            except Exception as e:  # noqa: BLE001
                self.log(f"狂歡開盤確認推播失敗：{e}")
        if not self.send or not rows:
            return
        try:
            from line_flex import Msg
            m = Msg("🔔 開盤成交確認（試行）", f"{datetime.now(TPE):%m/%d %H:%M}・前 200 大開低 ≥ 2%：" + ("—" if share is None else f"{share:.0%}"),
                    accent="#64748B")
            m.cols("開盤", "限價 → 狀態")
            for c, lim, kind in rows:
                o = op.get(c)
                if o is None:
                    st = "還沒開出（沒成交的單刪掉）"
                elif kind == "恐慌" and o <= self.stops.get(c, 0):
                    st = f"🛑 開盤已跌到停損價 {self.stops[c]:g} 以下 → 成交了就馬上賣"
                elif o <= (self.limdn.get(c) or 0) * 1.005:
                    st = "開跌停（應已刪單；成交了就收盤賣）"
                elif o <= lim:
                    st = "✅ 成交（開盤價），" + (f"停損 {self.stops[c]:g}，" if kind == "恐慌" and c in self.stops else "") + "13:25 前賣出"
                else:
                    st = "沒成交 → 刪單，不追"
                gp = "" if o is None or not self.ref.get(c) else f"（{(o / self.ref[c] - 1) * 100:+.1f}%）"
                m.stock(f"{kind}・{self.names.get(c, c)}", c, "—" if o is None else f"{o:g}{gp}", f"{lim:g} → {st}", color="#0F172A")
            nlow = sum(self._is_low(x.get("score")) for x in self.rec.get("mc") or [])
            if nlow:
                m.note(f"連跌開低另有 {nlow} 檔分數低於門檻不列；如果忘了刪單而成交，一樣 13:25 前賣出")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"開盤確認推播失敗：{e}")

    def feed_val(self, code: str, amount: float):
        with self.lock:
            self.val[code] = self.val.get(code, 0.0) + amount

    def _chk_push(self):
        with self.lock:
            op, last, val = dict(self.open), dict(self.last), dict(self.val)
        pool = [c for c in self.pool if c in op and c in last and val.get(c)]
        tot = sum(val[c] for c in pool)
        tw = sum(val[c] * (last[c] / op[c] - 1) for c in pool) / tot * 100 if tot and len(pool) >= MIN_SIM else None
        self.rec["chk0915"] = {"twApprox": None if tw is None else round(tw, 2), "n": len(pool),
                               "last": {c: last.get(c) for c in [x["code"] for x in self.panic] + list(self.mc)}}
        self.log("09:15 檢查：前 200 大相對開盤（成交金額加權）" + ("—" if tw is None else f"{tw:+.2f}%"))
        rows = [(x["code"], x["limit"], "恐慌") for x in self.panic] + self._mc_rows()
        rows = [(c, lim, k) for c, lim, k in rows if op.get(c) is not None and op[c] <= lim]   # 只看有成交的
        if tw is not None and tw <= CHK_TW:
            with self.lock:
                self.sold915 = True
        if not self.send or not rows or tw is None:
            return
        try:
            from line_flex import Msg
            sell = tw <= CHK_TW
            m = Msg("⏱ 09:15 盤中檢查（試行）", f"前 200 大相對開盤 {tw:+.2f}%（近似加權指數，請對一下加權）",
                    accent="#E5484D" if sell else "#16A34A")
            m.line(("✅ 出場條件：已符合 → 大盤比開盤低 ≥ 0.5%，有成交的全部賣出" if sell else
                    "✅ 出場條件：未符合（大盤沒比開盤低 0.5%）→ 續抱，13:25 前賣出"), bold=True)
            m.cols("現價（相對開盤）", "")
            for c, lim, kind in rows:
                p = last.get(c)
                m.stock(f"{kind}・{self.names.get(c, c)}", c, "—" if p is None else f"{p:g}（{(p / op[c] - 1) * 100:+.1f}%）",
                        "" if kind != "恐慌" or c not in self.stops else "已碰到停損，應已賣出" if c in self.stop_hit else f"停損 {self.stops[c]:g}")
            m.line("研究（1 分 K，恐慌開盤 49 天）：09:15 加權比開盤低 ≥ 0.5% 就賣，每筆 +2.34% → +2.87%；樣本小，試行", color="#64748B")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"09:15 檢查推播失敗：{e}")

    def record(self) -> dict:
        with self.lock:
            return dict(self.rec)

    def journal_day(self, day: str) -> dict:
        """當天的候選和結果（給網站）：每檔 試撮／限價／開盤／有沒有成交／09:15 價／13:25 前最後一筆／報酬（未扣成本）"""
        with self.lock:
            rec, op, ex, hits = dict(self.rec), dict(self.open), dict(self.exit), dict(self.stop_hit)
        chk = rec.get("chk0915") or {}
        tw, last915 = chk.get("twApprox"), chk.get("last") or {}
        sell915 = tw is not None and tw <= CHK_TW

        def row(strat: str, x: dict) -> dict:
            c, lim = x["code"], x["limit"]
            o = op.get(c)
            hit = hits.get(c) if strat == "panic" else None
            filled = o is not None and lim is not None and o <= lim and (strat == "panic" or o > (self.limdn.get(c) or 0) * 1.005)
            p915, p1325 = last915.get(c), ex.get(c)
            out_px = (hit["px"] if hit else p915 if sell915 and p915 else p1325) if filled else None
            sc = (x.get("score") or {}).get("score")
            return {"strat": strat, "code": c, "name": x.get("name") or self.names.get(c, c), "ref": self.ref.get(c),
                    "sim": x.get("sim"), "simGap": x.get("gap"), "limit": lim, "score": sc, "ev": ev_pct(strat, sc),
                    "status": x.get("status"), "tier": x.get("tier"), "open": o,
                    "openGap": None if o is None or not self.ref.get(c) else round((o / self.ref[c] - 1) * 100, 2),
                    "filled": filled, "stop": x.get("stop"), "stopAt": hit["time"] if hit else None, "px0915": p915, "px1325": p1325, "exit": out_px,
                    "exitRule": None if not filled else ("停損昨收 −9%" if hit else "09:15 大盤續弱賣" if sell915 and p915 else "13:25 前賣"),
                    "retPct": None if not filled or not out_px else round((out_px / o - 1) * 100, 2)}

        def eu_row(x: dict) -> dict:
            c = x["code"]
            o, hi, cl = op.get(c), self.high.get(c), self.last.get(c)
            entered = o is not None and o < x["stop"]
            stopped = entered and hi is not None and hi >= x["stop"]
            out_px = (x["stop"] if stopped else cl) if entered else None
            sc = (x.get("score") or {}).get("score")
            return {"strat": "euphoria", "code": c, "name": x["name"], "ref": x["ref"], "sim": x["px"], "simGap": x["gap"],
                    "limit": None, "stop": x["stop"], "score": sc, "ev": ev_pct("euphoria", sc), "status": None, "tier": None,
                    "open": o, "openGap": None if o is None else round((o / x["ref"] - 1) * 100, 2), "filled": entered,
                    "px0915": None, "px1325": None, "high": hi, "exit": out_px,
                    "exitRule": None if not entered else ("停損昨收 +7.5%" if stopped else "收盤回補"),
                    "retPct": None if not entered or not out_px else round((o / out_px - 1) * 100, 2)}   # 空單：進場價／回補價 − 1

        eur = rec.get("euphoria") or {}
        rows = ([row("panic", x) for x in rec.get("panic") or []] + [row("mcpre", x) for x in rec.get("mc") or []]
                + [eu_row(x) for x in eur.get("cand") or []])
        share = rec.get("shareSim")
        why = ("試撮資料不足（< %d 檔有試撮價）" % MIN_SIM if share is None else
               f"前 200 大試撮跌 ≥ 2% 比例 {share:.0%}，" + ("達門檻 30%" if share >= SHARE else "未達門檻 30% → 不做"))
        fr = [r for r in rows if r["retPct"] is not None]
        return {"date": day, "shareSim": share, "shareOpen": rec.get("shareOpen"), "nSim": rec.get("nSim"),
                "panicTriggered": bool(rec.get("panic")), "panicWhy": why, "twApprox0915": tw, "sell0915": sell915,
                "nPanic": sum(1 for r in rows if r["strat"] == "panic"), "nMc": sum(1 for r in rows if r["strat"] == "mcpre"),
                "euphoriaTriggered": bool(eur.get("triggered")), "euphoriaWhy": eur.get("why"), "euphoriaLate": bool(eur.get("late")),
                "shareUpSim": eur.get("share") if not eur.get("late") else None, "mktScore": eur.get("mktScore"),
                "nEuphoria": sum(1 for r in rows if r["strat"] == "euphoria"),
                "nFilled": len(fr), "avgRetPct": round(sum(r["retPct"] for r in fr) / len(fr), 2) if fr else None, "rows": rows}

    def save_journal(self, day: str, path: Path = JOURNAL, keep: int = 250) -> dict:
        """寫進 data/strategy/preopen_journal.json（同一天覆蓋、留最近 keep 個交易日）"""
        d = self.journal_day(day)
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        days = [x for x in doc.get("days") or [] if x.get("date") != day] + [d]
        days.sort(key=lambda x: x["date"])
        doc = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"),
               "note": "恐慌開盤（panic）、連跌開低（mcpre）、狂歡開盤（euphoria，空：開盤價放空、碰昨收 +7.5% 停損否則收盤回補）開盤前試撮判斷的候選與結果（scripts/preopen_live.py）。"
                       "成交＝開盤價 ≤ 限價（連跌開低不含開跌停）；恐慌開盤 2027-01-04 起先看停損：碰到昨收 −9% 用當下成交價；出場＝09:15 大盤（前 200 大近似）比開盤低 ≥ 0.5% 用 09:15 價，否則 13:25 前最後一筆；"
                       "retPct 未扣成本；ev＝研究的預期每筆（扣成本，data/research/strat_ev.json）",
               "days": days[-keep:]}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        return d
