#!/usr/bin/env python3
"""
當沖策略自動下單：**只進永豐模擬環境**（2026-12-25 使用者：只做當沖、先接永豐模擬、每個策略每檔上限＋每日進場總額上限）

鎖死只能模擬（要接正式環境得使用者另外同意、改程式、過 PR）：
  1. 連線一律 simulation=True，程式裡沒有切換選項，也不載入憑證
  2. 金鑰用獨立的 SHIOAJI_SIM_*；和看行情的正式金鑰相同就拒跑（模擬金鑰請不要勾「正式環境」權限）
  3. 金額上限讀環境變數（repo 是公開的，不寫進檔案），沒設定就不跑
策略（2026-12-29 使用者改成六個；訊號直接用現有盤中程式的判斷，不另寫一份、不推播、不寫檔）：
  漲停隔日黑K、隔夜強日內弱 09:01 空，最晚 09:03；85g 開高走低、股性黑K 09:05 空，最晚 09:07；空族群弱勢 09:20 空，最晚 09:22；
  早盤力竭反轉（只做散戶擁擠）5 分 K 收完出訊號就空（09:10～09:45），最晚訊號後 2 分鐘，跌到訊號價往下 2 檔以外不追
額度：每個策略每天一份、六份加起來就是每日總額，互不搶（金額見 caps()）
策略內怎麼分（scripts/research_autotrade_size.py，2022～2026）：等額；只有股性黑K 照偏黑分數加減碼（最高 1.5：最低約 0.6，多賺的 t 2024 起 2.9、2022～2023 2.0），其他五個試過 9～11 種加減碼都沒有兩段期間都變好
  單檔最多半份、不超過前一天成交金額 1%；力竭訊號陸續出現、不知道會有幾檔，每檔最多 1/3 份；股價太高、分到的錢不夠一張的，額度排得下就做一張
下單：
  進場 限價賣在買一（現股先賣），20 秒沒成交就刪單改價，最多 3 次；停損 昨收 +7.5% → 限價買在漲停價（等於市價，鎖漲停就排隊）
  13:20 起全部回補（實測 13:20 補夏普 2.49、收盤補 2.37），留 10 分鐘處理沒補到的
收盤前一定出清（2026-12-30 使用者規定；鎖漲停沒人賣時做不到，只能排隊和通知）：
  回補掛漲停價，一直排到 13:30 收盤集合競價；被退單每 5 秒重送；13:25、13:29 還有沒補的發 Telegram；收盤後再核對部位是不是 0
  程式當掉、卡住 4 分鐘、3 分鐘對不到帳 → workflow 立刻重新啟動，從永豐回報認回部位
  另一個工作 autotrade-guard.yml（guard）：主程式不在了就接手停損和回補；主程式還在也從 13:21:30 起核對，沒人處理滿 1 分鐘才補，避免兩邊重複
部位完全由券商回報推算（委託的自訂欄位＝策略字母＋代號＋E 進場／X 回補）→ 程式重開不會重複送單；送單結果不明時先對帳、不盲目重送
紀錄：data/strategy/autotrade_sim.json（只有價格、報酬、滑價檔數，不寫張數和金額）；委託、成交、退單、停損、異常、收盤總結發 Telegram，即時部位送到網頁 /autotrade（autotrade_feed.py）
用法：python scripts/autotrade_sim.py run｜guard（備援，只回補、不進場）｜daily（收盤後的明細和進出場圖，見 autotrade_daily.py）｜check（只驗證登入和設定，不下單）｜watch（flow-live 08:40 啟動時檢查今天的 run 有沒有在跑，沒有就發 Telegram）
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import autotrade_feed  # noqa: E402
from bt import costs  # noqa: E402
from build_strategy import tick  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "strategy" / "autotrade_sim.json"
TPE = timezone(timedelta(hours=8))
COST = costs.cost("stock_daytrade")
STOP = 0.075
# 策略：字母（自訂欄位用）、名稱、最早／最晚進場。順序＝同一輪誰先送單
STRATS = {
    "luLock": ("L", "漲停隔日黑K", (9, 1), (9, 3)),
    "H1": ("H", "隔夜強日內弱", (9, 1), (9, 3)),
    "g85New": ("G", "85g 開高走低", (9, 5), (9, 7)),
    "blackbody": ("B", "股性黑K", (9, 5), (9, 7)),
    "exhaust": ("C", "早盤力竭反轉", (9, 10), (9, 47)),
    "gWeak": ("W", "空族群弱勢", (9, 20), (9, 22)),
}
SHARE = {"exhaust": 1 / 3}      # 單檔最多佔策略額度多少；沒寫的一半
VOL_CAP = .01                   # 單檔不超過前一天成交金額的 1%
BY_LETTER = {v[0]: k for k, v in STRATS.items()}
REPRICE_SEC, MAX_TRY = 20, 3
IDLE_SYNC_SEC = 30       # 沒有在途委託時隔幾秒才對帳一次（部位只會因為自己的委託改變）；有在途的每輪都對
METER_MIN = 15           # 隔幾分鐘記一次行情流量
HELD_QUOTE_SEC = 30      # 已進場的主要用逐筆盯（不算流量），快照只當備援，隔幾秒才抓一次
EXIT_AT, END_AT = (13, 20), (13, 34)      # 13:30 收盤；個股延後收盤最晚 13:33
WARN_AT = ((13, 25), (13, 29))   # 還沒補完就通知
GUARD_AT = (13, 21, 30)  # 備援：主程式還在跑也從這時起核對
PATIENCE = 60            # 備援：主程式還在時，沒人處理滿幾秒才由備援補
HANG_SEC, LOST_SEC = 240, 180    # 主迴圈卡住、對不到帳多久就重新啟動
ACTIVE = {"PendingSubmit", "PreSubmitted", "Submitted", "PartFilled"}


def log(*a):
    print(datetime.now(TPE).strftime("%H:%M:%S"), *a, flush=True)


def stop_config(why):
    """設定有錯：重試也沒用 → 結束碼 2，workflow 不再重新啟動"""
    log(why)
    raise SystemExit(2)


BEAT = [0.]


def beat():
    BEAT[0] = time.monotonic()


def watchdog():
    """主迴圈卡住（永豐套件沒回應）就結束程式，讓 workflow 重新啟動"""
    beat()

    def loop():
        while time.monotonic() - BEAT[0] < HANG_SEC:
            time.sleep(5)
        log(f"主迴圈 {HANG_SEC} 秒沒有動，結束後重新啟動")
        os._exit(3)
    threading.Thread(target=loop, daemon=True).start()


class Unknown(Exception):
    """送單結果不明（逾時、斷線）：可能已經送到，不能直接重送"""


class Quotes:
    """快照；永豐流量用完時快照整檔不回、逐筆照收（12-29～12-31 實測）→ 沒回的用最後一筆逐筆代替，還沒訂閱的先訂閱，下一筆成交就有價。
    逐筆沒有買一賣一，用最後成交價代替"""
    MAX_SUBS, MAX_ASK = 190, 150     # 一個連線約 200 檔；全市場開盤價那種一次幾百檔的不加訂，留位子給名單上的

    def __init__(self, broker):
        self.b, self.last, self.extra, self.used = broker, {}, set(), 0
        self.empty = 0      # 連續幾次整批空的；滿 3 次才當成斷線（少回一兩檔可能只是停牌）

    @property
    def Contracts(self):  # noqa: N802  和永豐 api 同名，盤中程式直接拿來用
        return self.b.api.Contracts

    def snapshots(self, cons):
        try:
            got = list(self.b.api.snapshots(cons))
        except Exception as e:  # noqa: BLE001
            log(f"快照失敗 {type(e).__name__}")
            got = []
        self.empty = 0 if got or not cons else self.empty + 1
        have = {s.code for s in got}
        miss = [c for c in (getattr(k, "code", None) for k in cons) if c and c not in have]
        if not miss:
            return got
        fill = [self._snap(self.last[c]) for c in miss if c in self.last]
        new = [c for c in miss if c not in self.b.subs()][:max(0, self.MAX_SUBS - len(self.b.subs()))] if len(cons) <= self.MAX_ASK else []
        for c in new:
            try:
                self.b.ticks([c])
                self.extra.add(c)
            except Exception as e:  # noqa: BLE001
                log(f"{c} 逐筆訂閱失敗 {type(e).__name__}")
        if not self.used:
            log(f"快照少回 {len(miss)} 檔，改用逐筆 {len(fill)} 檔、加訂 {len(new)} 檔")
        self.used += 1
        return got + fill

    @staticmethod
    def _snap(t):
        from types import SimpleNamespace
        px = float(t.close)
        ts = int(t.datetime.replace(tzinfo=timezone.utc).timestamp() * 1e9)      # 永豐快照的 ts 是把台灣時間當 UTC
        return SimpleNamespace(code=t.code, ts=ts, open=float(t.open or 0), high=float(t.high or 0), low=float(t.low or 0), close=px, buy_price=px, sell_price=px, total_volume=float(t.total_volume or 0))


class SimBroker:
    """永豐模擬環境。唯一會碰到下單介面的地方"""
    n_quote = [0, 0]      # 快照叫了幾次、共幾檔次（算自己用多少行情流量）
    n_tick = n_sync = 0   # 收到幾筆逐筆、對帳幾次

    def __init__(self):
        key, sec = os.environ.get("SHIOAJI_SIM_API_KEY", ""), os.environ.get("SHIOAJI_SIM_SECRET_KEY", "")
        if not key or not sec:
            stop_config("沒有設定模擬金鑰 SHIOAJI_SIM_API_KEY／SHIOAJI_SIM_SECRET_KEY")
        if key == os.environ.get("SHIOAJI_API_KEY"):
            stop_config("模擬金鑰和看行情的正式金鑰相同，拒絕執行")
        import shioaji as sj
        self.sj = sj
        self.api = sj.Shioaji(simulation=True)   # 只准 True
        self._feeds: dict[str, list] = {}
        self._tk: dict[str, tuple] = {}
        self.src = Quotes(self)
        self._mk: dict[str, float] = {}      # 部位 → 開始進場後的最高成交價
        self.api.login(api_key=key, secret_key=sec)
        self.api.set_order_callback(lambda *a: None)   # 登入後才能設；不設的話套件會把每筆委託（帳號、張數）印到公開的 log
        for _ in range(120):   # 等商品檔下載
            try:
                if self.api.Contracts.Stocks["2330"] is not None:
                    return
            except Exception:  # noqa: BLE001
                pass
            time.sleep(1)
        raise SystemExit("等不到商品檔")

    def info(self, code):
        """(可否先賣後買, 參考價, 漲停, 跌停)；查不到 → None"""
        try:
            c = self.api.Contracts.Stocks[code]
        except Exception:  # noqa: BLE001
            c = None
        if c is None:
            return None
        dt = c.day_trade
        return str(getattr(dt, "value", dt)) == "Yes", float(c.reference), float(c.limit_up), float(c.limit_down)

    def name(self, code):
        try:
            return str(self.api.Contracts.Stocks[code].name)
        except Exception:  # noqa: BLE001
            return ""

    def holdings(self):
        """永豐庫存裡還有張數的 {代號: 是不是空單}；查不到 → None"""
        try:
            return {str(x.code): str(getattr(x.direction, "value", x.direction)) == "Sell" for x in self.api.list_positions(self.api.stock_account) if x.quantity}
        except Exception as e:  # noqa: BLE001
            log(f"庫存查不到 {type(e).__name__}")
            return None

    def quotes(self, codes):
        """{code: {last, open, high, bid, ask}}"""
        cons = [self.api.Contracts.Stocks[c] for c in codes]
        self.n_quote = [self.n_quote[0] + bool(codes), self.n_quote[1] + len(codes)]
        return {s.code: {"last": float(s.close or 0), "open": float(s.open or 0), "high": float(s.high or 0), "bid": float(s.buy_price or 0), "ask": float(s.sell_price or 0)}
                for s in (self.src.snapshots([c for c in cons if c is not None]) if codes else []) if s.close}   # 流量用完會回空值，不是報錯

    def send(self, action, code, price, qty, tag):
        sj = self.sj
        o = sj.StockOrder(action=getattr(sj.Action, action), price=price, quantity=qty, price_type=sj.StockPriceType.LMT, order_type=sj.OrderType.ROD,
                          order_lot=sj.StockOrderLot.Common, order_cond=sj.StockOrderCond.Cash, daytrade_short=action == "Sell", custom_field=tag,
                          account=self.api.stock_account)
        try:
            self.api.place_order(self.api.Contracts.Stocks[code], o, timeout=10000)
        except (sj.OrderOutcomeUnknownError, sj.ShioajiTimeoutError, sj.ShioajiConnectionError, TimeoutError) as e:
            raise Unknown(type(e).__name__) from e

    def ticks(self, codes, feed=None):
        """訂閱逐筆成交（不算行情流量）；記現價和訂閱後最高價給停損用，有 feed 就再轉給 feed(代號, 時間, 成交價)；試撮、零股不算"""
        sj = self.sj
        if not self._feeds:
            self.api.set_on_tick_stk_v1_callback(self._on_tick)
        for c in codes:
            new = c not in self._feeds
            L = self._feeds.setdefault(c, [])
            if feed:
                L.append(feed)
            if new:
                try:
                    self.api.subscribe(self.api.Contracts.Stocks[c], quote_type=sj.QuoteType.Tick, version=sj.QuoteVersion.v1)
                except Exception:
                    del self._feeds[c]
                    raise

    def subs(self):
        return set(self._feeds)

    def drop(self, code):
        """退訂逐筆；現價和最高價一起清掉，之後再訂閱不會拿到舊的"""
        self.api.unsubscribe(self.api.Contracts.Stocks[code], quote_type=self.sj.QuoteType.Tick, version=self.sj.QuoteVersion.v1)
        self._feeds.pop(code, None)
        self._tk.pop(code, None)
        self.src.last.pop(code, None)

    def _on_tick(self, _exchange, t):
        self.n_tick += 1
        px = float(t.close or 0)
        if not px or getattr(t, "simtrade", False) or getattr(t, "intraday_odd", False):
            return
        self.src.last[t.code] = t
        self._tk[t.code] = (px, max(px, self._tk.get(t.code, (0, 0))[1]))
        for k in [k for k in self._mk if k[1:] == t.code]:
            self._mk[k] = max(px, self._mk[k])
        for f in self._feeds.get(t.code, ()):
            f(t.code, t.datetime, px)

    def tick(self, code):
        """(逐筆現價, 訂閱後最高價)；還沒有成交 → None"""
        return self._tk.get(code)

    def mark(self, key):
        self._mk[key] = 0.

    def high(self, key):
        """開始進場後的最高成交價；沒標記過 → 訂閱後的最高"""
        return self._mk.get(key, self._tk.get(key[1:], (0, 0))[1])

    def left_mb(self):
        """今天剩下的行情流量 MB；查不到 → None"""
        try:
            return self.api.usage().remaining_bytes / 1e6
        except Exception:  # noqa: BLE001
            return None

    def _trades(self):
        return self.api.list_trades()

    def cancel(self, oid):
        for t in self._trades():
            if t.status.id == oid:
                self.api.cancel_order(t, timeout=10000)

    def orders(self):
        self.n_sync += 1
        self.api.update_status(self.api.stock_account, timeout=10000)
        out = []
        for t in self._trades():
            deals = [(float(d.price), int(d.quantity)) for d in t.status.deals]
            st = t.status.status
            out.append({"id": t.status.id, "deals": [(float(d.price), int(d.quantity), float(d.ts)) for d in t.status.deals], "tag": t.order.custom_field or "", "status": str(getattr(st, "value", st)), "msg": t.status.msg or "",
                        "price": float(t.order.price), "qty": int(t.order.quantity), "filled": sum(q for _, q in deals), "value": sum(p * q for p, q in deals) * 1000})
        return out


class Engine:
    def __init__(self, broker, strat_cap, day_cap, signals, alert=lambda s: None, halt=False, turnover=None):
        self.b, self.strat_cap, self.day_cap, self.signals, self.alert, self.halt = broker, strat_cap, day_cap, signals, alert, halt
        self.turnover = turnover or {}      # 代號 → 前一天成交金額
        self.pos: dict[str, dict] = {}      # 策略字母＋代號 → 狀態
        self.o: list[dict] = []
        self.q: dict[str, dict] = {}        # 最近一輪的快照（給即時部位用）
        self.alerted: set = set()
        self.synced: datetime | None = None
        self.q_at: dict[str, datetime] = {}      # 代號 → 最後一次去抓快照
        self.q_ok: dict[str, datetime] = {}      # 代號 → 最後一次拿到快照
        self.watched: set = set()                # 已訂閱逐筆的代號
        self.patience = 0                        # 備援用：沒人處理滿幾秒才補（0＝馬上）
        self.warn_at = WARN_AT

    # ---------------- 由委託回報推算
    def legs(self, key, side):
        return [x for x in self.o if x["tag"] == key + side]

    def qty(self, key):
        """(空單成交, 回補成交, 進場在途, 回補在途) 張"""
        e, x = self.legs(key, "E"), self.legs(key, "X")
        live = lambda L: sum(z["qty"] - z["filled"] for z in L if z["status"] in ACTIVE)  # noqa: E731
        return sum(z["filled"] for z in e), sum(z["filled"] for z in x), live(e), live(x)

    def used(self, key=None):
        """已用的進場金額：成交照成交價、在途照委託價；剛送出還沒在回報裡的、結果不明的先算進去"""
        L = [z for z in self.o if z["tag"].endswith("E") and (key is None or z["tag"] == key + "E")]
        unk = sum(p[f][2] for k, p in self.pos.items() for f in ("wait", "unknown") if p.get(f) and p[f][0] == "E" and key in (None, k))
        return sum(z["value"] + ((z["qty"] - z["filled"]) * z["price"] * 1000 if z["status"] in ACTIVE else 0) for z in L) + unk

    def _alloc(self, strat, new):
        """同一輪出現的訊號一起分額度 → p["lots"] 目標張數。new＝[(key, 訊號)]，照名單順序"""
        letter, w, px = STRATS[strat][0], {}, {}
        left = self.strat_cap - sum(self.used(k) if p.get("skip") or p.get("recovered") else max(self.used(k), p.get("plan", 0)) for k, p in self.pos.items() if k[0] == letter)
        for key, x in new:
            i, p = self.b.info(key[1:]), self.pos[key]
            if not i or not i[0]:
                p["skip"] = "不能先賣後買（永豐商品檔）"
            else:
                w[key], px[key] = x.get("w", 1.), (x.get("px") or i[1]) * 1000
        lots: dict[str, int] = {}
        while w:
            most = {k: min(self.strat_cap * (SHARE[strat] if strat in SHARE else min(.5, v / sum(w.values()))), VOL_CAP * self.turnover.get(k[1:], 1e18)) for k, v in w.items()}
            lots = {k: max(1, int(a // px[k])) for k, a in most.items()}      # 不夠一張的先給一張
            total = lambda: sum(n * px[k] for k, n in lots.items())  # noqa: B023,E731
            top = max(w, key=px.get)
            if total() > left and not (len(w) > 1 and px[top] > self.strat_cap / 2):     # 一張就超過半份的，和別檔擠不下就不做它，不壓縮別檔
                while total() > left and (many := [k for k, n in lots.items() if n > 1]):
                    lots[max(many, key=lambda k: lots[k] * px[k])] -= 1  # noqa: B023
            if total() <= left:
                break
            del w[top]                                                       # 還是排不下：拿掉一張最貴的，重新分
            lots = {}
            self.pos[top]["skip"] = "策略額度剩下的不夠一張"
        for k, n in lots.items():
            self.pos[k].update(lots=n, plan=n * px[k])

    def once(self, k, text):
        if k not in self.alerted:
            self.alerted.add(k)
            log("⚠", text)
            self.alert(text)

    def _send(self, now, key, side, price, qty):
        p, action = self.pos[key], "Sell" if side == "E" else "Buy"
        n0 = len(self.legs(key, side))
        amt = price * qty * 1000 if side == "E" else 0
        p["sent_" + side] = now
        try:
            self.b.send(action, key[1:], price, qty, key + side)
            p["wait"] = (side, n0, amt, now)      # 等這筆出現在回報裡再做下一步
        except Unknown as e:
            p["unknown"] = (side, n0, amt, now)
            self.once((key, "unk", now), f"{p['name']}{key[1:]} 送單結果不明（{e}），先對帳、不重送")
        except Exception as e:  # noqa: BLE001  券商明確退單
            p["err"], p["errType"] = p.get("err", 0) + 1, type(e).__name__
            if side == "E":
                p["skip"] = f"委託失敗（{type(e).__name__}）"
            else:
                self.once((key, "xerr"), f"{p['name']}{key[1:]} 回補委託失敗（{type(e).__name__}），持續重試；請準備手動處理")

    def _settle(self, now, key):
        """上一筆還沒在回報裡出現 → 先不送（busy）。不明的 30 秒（回補）後仍查不到就當作沒送到；進場不明一律不再送"""
        p = self.pos[key]
        p["busy"] = False
        for f in ("wait", "unknown"):
            if not p.get(f):
                continue
            side, n0, t = p[f][0], p[f][1], p[f][-1]
            if len(self.legs(key, side)) > n0:
                p[f] = None
            elif (now - t).total_seconds() < 30:
                p["busy"] = True
            else:
                p[f] = None
                if side == "E":
                    p["skip"] = "送單後 30 秒查不到委託，不再重送"

    # ---------------- 主循環
    def step(self, now):
        hm = (now.hour, now.minute)
        try:
            if self._sync_due(now):
                self.o = self.b.orders()
                self.synced = now
        except Exception as e:  # noqa: BLE001
            if self.synced is None or (now - self.synced).total_seconds() > 60:
                self.once(("sync", hm), f"超過 1 分鐘拿不到委託回報（{type(e).__name__}），暫停送單")
            return       # 沒對帳就不送任何單
        for tag in {x["tag"] for x in self.o}:   # 程式重開：從回報認回今天的部位
            key = tag[:-1]
            if len(tag) > 2 and tag[0] in BY_LETTER and tag[-1] in "EX" and key not in self.pos:
                i = self.b.info(key[1:])
                self.pos[key] = {"name": self.b.name(key[1:]), "stop": i[1] * (1 + STOP) if i else None, "high0": 0, "try": MAX_TRY, "recovered": True}
        for key in self.pos:
            self._settle(now, key)
        if hm < EXIT_AT:
            new: dict[str, list] = {}
            try:
                sig = self.signals(now)
            except Exception as e:  # noqa: BLE001  找訊號出錯不能擋到停損
                self.once(("signals", type(e).__name__, now.hour), f"找進場訊號時出錯（{type(e).__name__}），停損和回補照常")
                sig = []
            for strat, code, x in sig:
                key = STRATS[strat][0] + code
                if key not in self.pos:
                    self.pos[key] = {"name": x.get("name", ""), "stop": x["stop"], "try": 0, "until": x.get("until"), "floor": x.get("floor", 0)}
                    new.setdefault(strat, []).append((key, x))
            for strat, L in new.items():
                self._alloc(strat, L)
        live = [k for k in self.pos if self._needs_quote(k, hm)]
        held = {k[1:] for k in live if self._in_market(k)}     # 只訂閱已進場、進場中的；還在等進場的用快照（幾乎不算流量）
        for c in held - self.watched:   # 停損同時用逐筆盯：快照拿不到時還有一份
            try:
                self.b.ticks([c])
                self.watched.add(c)
            except Exception as e:  # noqa: BLE001  下一輪再訂閱
                log(f"{c} 逐筆訂閱失敗 {type(e).__name__}")
        self._drop_ticks(held, hm)
        ask = sorted({k[1:] for k in live if self._ask(now, k)})
        self.q_at.update(dict.fromkeys(ask, now))
        try:
            q = self.b.quotes(ask) if ask else {}
        except Exception as e:  # noqa: BLE001
            log(f"快照失敗 {type(e).__name__}")
            q = {}
        self.q.update(q)
        if getattr(getattr(self.b, "src", None), "empty", 0) >= 3:
            self.once("tickonly", "永豐快照拿不到（流量可能用完），進場和停損改用逐筆成交價。買一用最後成交價代替；剛加訂的股票要等下一筆成交才有價，可能晚幾秒到幾分鐘")
        self._quote_alert(now, [k for k in live if k[1:] in ask], q)
        order = list(STRATS)
        for key in sorted(self.pos, key=lambda k: order.index(BY_LETTER[k[0]])):
            try:
                self._one(now, hm, key, q.get(key[1:]))
            except Exception as e:  # noqa: BLE001  一檔出錯不能擋到別檔的停損和回補
                self.once((key, "one", type(e).__name__, now.hour), f"{self.pos[key]['name']}{key[1:]} 處理時出錯（{type(e).__name__}），其他檔照常；請看這一檔的部位")
        for t in self.warn_at:
            if t <= hm < (13, 30) and (left := self.left()[0]):
                self.once(("warn", t), f"{t[0]}:{t[1]} 還沒平倉：{'、'.join(left)}。回補單掛漲停價排隊，13:30 收盤集合競價還會撮合一次")

    def left(self):
        """(還沒補回的, 補過頭的) 名稱代號"""
        f = lambda sign: sorted(f"{p['name']}{k[1:]}" for k, p in self.pos.items() if (self.qty(k)[0] - self.qty(k)[1]) * sign > 0)  # noqa: E731
        return f(1), f(-1)

    def _mine(self, now, key):
        """備援：同一檔的缺口和回補委託滿 patience 秒都沒變（主程式沒在處理）才輪到我"""
        p, state = self.pos[key], (len(self.legs(key, "X")), self.qty(key))
        if p.get("gap") != state:
            p.update(gap=state, gap_at=now)
        return (now - p["gap_at"]).total_seconds() >= self.patience

    def _in_market(self, key):
        s, c, e, _ = self.qty(key)
        return s > c or e > 0 or bool(self.pos[key].get("wait") or self.pos[key].get("unknown"))

    def _sync_due(self, now):
        busy = any(x["status"] in ACTIVE for x in self.o) or any(p.get("wait") or p.get("unknown") for p in self.pos.values())
        return busy or self.patience or (now.hour, now.minute) >= EXIT_AT or self.synced is None or (now - self.synced).total_seconds() >= IDLE_SYNC_SEC

    def _extra(self, hm):
        """快照斷了才加訂的：進場時間過了（09:47）才退"""
        src = getattr(self.b, "src", None)
        return src.extra if src and hm <= (9, 47) else set()

    def _drop_ticks(self, held, hm):
        """平倉的、力竭看完訊號又沒進場的 → 退訂逐筆省流量；退訂失敗就留著，下一輪再試"""
        for c in self.b.subs() - held - getattr(self.signals, "need", set()) - self._extra(hm):
            try:
                self.b.drop(c)
                self.watched.discard(c)
            except Exception as e:  # noqa: BLE001
                log(f"{c} 逐筆退訂失敗 {type(e).__name__}")

    def _ask(self, now, key):
        """這輪要不要抓快照：要進場的每輪抓（要買一價）；只剩停損要盯、逐筆也有價的，隔 HELD_QUOTE_SEC 秒抓一次"""
        s, c, e, _ = self.qty(key)
        p, t = self.pos[key], self.q_at.get(key[1:])
        entering = e > 0 or (not p.get("skip") and not p.get("exit") and (now.hour, now.minute) <= self._until(key))
        return entering or not self.b.tick(key[1:]) or t is None or (now - t).total_seconds() >= HELD_QUOTE_SEC

    def _quote_alert(self, now, live, q):
        """快照報錯或回空值（流量用完）滿 1 分鐘 → 發警告；同樣的情況每小時最多一次"""
        for k in live:
            if k[1:] in q:
                self.q_ok[k[1:]] = now
            else:
                self.q_ok.setdefault(k[1:], now)
        bad = {k[1:] for k in live if (now - self.q_ok[k[1:]]).total_seconds() >= 60}
        held = {k[1:] for k in live if self.qty(k)[0] > self.qty(k)[1]} & bad
        blind = sorted(c for c in held if not self.b.tick(c))
        if blind:
            self.once(("blind", tuple(blind), now.hour), f"超過 1 分鐘拿不到快照、逐筆也沒有成交，停損沒有在盯：{'、'.join(blind)}；請自己看價格")
        if held - set(blind):
            self.once(("quote", now.hour), f"超過 1 分鐘拿不到快照（可能行情流量用完），{len(held) - len(blind)} 檔停損改用逐筆成交價盯")
        if bad - held:
            self.once(("noentry", now.hour), "超過 1 分鐘拿不到快照，還沒進場的不進場")

    def _until(self, key):
        return self.pos[key].get("until") or STRATS[BY_LETTER[key[0]]][3]

    def _needs_quote(self, key, hm):
        s, c, e, _ = self.qty(key)
        p = self.pos[key]
        return s > c or e > 0 or (not p.get("skip") and not s and hm <= self._until(key))

    def _one(self, now, hm, key, q):
        p, code = self.pos[key], key[1:]
        short, cov, e_live, x_live = self.qty(key)
        if short > cov and not p.get("exit") and p.get("stop"):
            tk, line = self.b.tick(code), p["stop"] - 1e-6
            if (tk and max(tk[0], self.b.high(key)) >= line) or (q and (q["last"] >= line or (q["high"] >= line and q["high"] > p.get("high0", 0)))):
                p["exit"] = "停損"
        if hm >= EXIT_AT and short > cov and not p.get("exit"):
            p["exit"] = "13:20 回補"
        if p.get("busy"):
            return
        if p.get("exit") or hm >= EXIT_AT:
            if e_live:
                self._cancel(key, "E")
            need = short - cov - x_live
            if need > 0 and not self._mine(now, key):
                return
            if need > 0 and not (p.get("sent_X") and (now - p["sent_X"]).total_seconds() < 5):   # 被退單時最快 5 秒重送一次
                self._send(now, key, "X", self.b.info(code)[2], need)
            elif x_live and p.get("sent_X") and (now - p["sent_X"]).total_seconds() > 60:
                self.once((key, "stuck"), f"{p['name']}{code} 回補單 1 分鐘還沒全部成交{'（現價就是漲停）' if (self.b.tick(code) or (0,))[0] >= self.b.info(code)[2] - 1e-6 else '（沒有鎖漲停，可能是成交量小或模擬撮合慢）'}，已掛漲停價排隊；收盤沒補到要借券")
            return
        self._entry(now, hm, key, q, short, e_live)

    def _entry(self, now, hm, key, q, short, e_live):
        p, code = self.pos[key], key[1:]
        t0, t1 = STRATS[BY_LETTER[key[0]]][2], self._until(key)
        if e_live:
            if hm > t1 or (p.get("sent_E") and (now - p["sent_E"]).total_seconds() >= REPRICE_SEC):
                self._cancel(key, "E")
            return
        if p.get("skip") or hm < t0:
            return
        if p.get("recovered") or p["try"] >= MAX_TRY or hm > t1:
            p["skip"] = "部分成交，剩下的不追" if short else "掛 3 次都沒成交，不追" if p["try"] >= MAX_TRY else p["wait_why"] if p.get("wait_why") else f"超過最晚進場時間 {t1[0]:02d}:{t1[1]:02d}"
            return
        if self.halt:
            p["skip"] = "暫停開關打開，不進場"
            return
        i = self.b.info(code)
        if not i or not i[0]:
            p["skip"] = "不能先賣後買（永豐商品檔）"
            return
        if not q or not q["bid"]:
            p["wait_why"] = "拿不到買價，不進場"
            return    # 還沒有買價，下一輪再看
        seen = 0 if key[0] == "C" and not p["try"] else self.b.high(key) if key[0] == "C" else max(q["high"], (self.b.tick(code) or (0, 0))[1])
        if max(q["last"], seen) >= p["stop"] - 1e-6:       # 早盤力竭照回測：訊號前拉高碰過停損價、現在跌回來的還是做，只看現價和進場後的最高
            p["skip"] = "進場前已碰停損價" if not short else "碰停損價，剩下的不追"
            return
        px = max(q["bid"], i[3])
        if px < p.get("floor", 0) - 1e-6:
            p["wait_why"] = f"買一跌到 {p['floor']:g} 以下（訊號價往下 2 檔以外），不追"
            return
        p["wait_why"] = None
        n = p["lots"] - short
        if n < 1:
            p["skip"] = "張數已滿"
            return
        mine = sum(self.used(k) for k in self.pos if k[0] == key[0])
        if (fit := int((self.strat_cap - mine) // (px * 1000))) < 1:
            p["skip"] = "部分成交，策略額度剩下不足一張" if short else "策略額度剩下的不夠一張"
            return
        if (day := int((self.day_cap - self.used()) // (px * 1000))) < 1:
            p["skip"] = "每日進場總額已滿"
            return
        if not p["try"]:
            p.update(ref=q["last"], high0=q["high"], bid0=q["bid"])
            if key[0] == "C":
                self.b.mark(key)
        p["try"] += 1
        self._send(now, key, "E", px, min(n, fit, day))

    def _cancel(self, key, side):
        for x in self.legs(key, side):
            if x["status"] in ACTIVE:
                try:
                    self.b.cancel(x["id"])
                except Exception as e:  # noqa: BLE001  下一輪對帳後再刪
                    log(f"{key[1:]} 刪單失敗 {type(e).__name__}")

    # ---------------- 收盤紀錄
    def report(self, day):
        rows = []
        for key, p in self.pos.items():
            s, c, _, _ = self.qty(key)
            r = {"strat": BY_LETTER[key[0]], "code": key[1:], "name": p["name"], "stop": p.get("stop")}
            if s:
                a = sum(x["value"] for x in self.legs(key, "E")) / s / 1000
                r.update(entry=round(a, 3), why=p.get("exit"))
                if p.get("ref"):
                    r["slipTicks"] = round((p["ref"] - a) / tick(p["ref"]), 2)
                if c:
                    b = sum(x["value"] for x in self.legs(key, "X")) / c / 1000
                    r.update(exit=round(b, 3), ret=round((-(b / a - 1) - COST) * 100, 2))
                if c != s:
                    r["uncovered"] = True
            else:
                r["skip"] = p.get("skip") or "沒成交"
            rows.append(r)
        return {"date": day, "rows": rows}


def make_signals(today, broker, alert=lambda s: None, now=None):
    """現有盤中程式的判斷（不推播、不寫檔）→ 每輪回傳 [(策略, 代號, {name, stop, px[, w, until, floor]})]"""
    import dt_open_live as D
    import entry_new_live as N
    import exhaust_live as X
    import limitup_live as U
    S = DATA / "strategy"
    now = now or datetime.now(TPE)
    op = N.Opens(today, log, S / "entry_score_today.json")
    api = getattr(broker, "src", None) or broker.api      # 快照斷了會用逐筆補
    op.api = api
    kw = {"log": log}
    h = N.EntryWatch.load(S / "dt50_today.json", today, strats=N.H1, opens=op, **kw)
    g = N.EntryWatch.load(S / "dt_morning.json", today, strats=N.G85, opens=op, **kw)
    b = D.OpenWatch.load(S / "blackk2_today.json", today, strats={"blackbody": D.TRIAL["blackbody"]}, **kw)
    w = D.OpenWatch.load(S / "dt_morning.json", today, strats={"gWeak": D.STRATS["gWeak"]}, **kw)
    h.path = b.path = None       # 前一晚就有
    # 85g、股性黑K 09:05 才進場：09:01:20 才判斷，不擋 09:01 的單
    watch = [(h, "隔夜強日內弱", (9, 0, 45), (9, 5)), (b, "股性黑K", (9, 1, 20), (9, 9)), (g, "85g 開高走低", (9, 1, 20), (9, 9)), (w, "空族群弱勢", (9, 19, 0), (9, 25))]
    for z, name, *_ in watch:
        z.api = api
        if z.doc is None and z.path is None:
            alert(f"今天沒有{name}名單，這個策略不跑")
    lu = U.LimitupLive.load(S / "limitup_lock.json", today, **kw)
    if lu is None:
        log("漲停隔日黑K：現在還沒有今天的名單，08:50 起每分鐘重抓")
    lu_try = [None]

    def relist(now):
        """08:50～08:59 從 main 重讀：早上 08:25 才補到分點的名單 08:30 才存進來，比這支程式啟動晚。讀到今天的就用新的"""
        nonlocal lu
        if not (8, 50) <= (now.hour, now.minute) < (8, 59) or lu_try[0] == "ok" or (lu_try[0] and (now - lu_try[0]).total_seconds() < 55):
            return
        lu_try[0] = now
        try:
            new = remote_limitup(today, **kw)
        except Exception as e:  # noqa: BLE001  讀不到就用原本的
            log(f"漲停隔日黑K 名單重抓失敗 {type(e).__name__}")
            return
        if new:
            log(f"漲停隔日黑K：{now:%H:%M} 重讀到今天的名單 {len(new.codes())} 檔")
            lu, lu_try[0] = new, "ok"
    ex = X.Exhaust.load(ROOT / "public" / "data" / "exhaust.json", today, **kw)
    if ex is None:
        alert("今天沒有早盤力竭反轉的名單，這個策略不跑")
    elif (now.hour, now.minute) >= (9, 0):   # 少了開盤那幾筆，5 分 K 和開盤價會錯
        alert("程式 09:00 後才啟動，早盤力竭反轉缺開盤的成交，今天不跑")
        ex = None
    else:
        try:
            broker.ticks(ex.codes(), ex.feed)
            log(f"早盤力竭反轉：盯 {len(ex.codes())} 檔")
        except Exception as e:  # noqa: BLE001
            alert(f"早盤力竭反轉訂閱逐筆失敗（{type(e).__name__}），今天不跑")
            ex = None
    seen: dict = {}
    said: set = set()
    pool: dict = {}      # (策略, 代號) → {name, close, why}：名單上每一檔為什麼沒選（空字串＝選了）

    def note(z):
        """接在盤中程式自己的紀錄點上：選了誰、沒選誰和原因"""
        def rec(k, _now, go, skip=(), stop=None, entries=None):
            for x, *_ in go:
                pool[(k, x["code"])] = {"name": x["name"], "close": x["close"], "why": ""}
            for x, gap, why in skip:
                pool[(k, x["code"])] = {"name": x["name"], "close": x["close"], "why": plain(why, gap)}
            for c, v in (entries or {}).items():
                if v.get("skip") and (k, c) in pool:
                    pool[(k, c)]["why"] = v["skip"]
        z._record = rec
    for z, *_ in watch:
        note(z)

    def limitup(naive):
        """開盤價用快照拿（程式晚啟動也對）；09:00:45 起判斷，還沒開出來的 09:03 前補"""
        miss = [c for c in lu.codes() if c not in lu.open]
        try:
            for s in api.snapshots([k for k in (broker.api.Contracts.Stocks[c] for c in miss) if k is not None]) if miss else []:
                if s.open and N.fresh(s, today):
                    lu.open[s.code], lu.last[s.code] = float(s.open), float(s.close)
        except Exception as e:  # noqa: BLE001
            log(f"漲停隔日黑K 快照失敗 {type(e).__name__}")
        lu.check(naive)
        for c, v in lu.go.items():
            seen.setdefault(("luLock", c), {"name": lu.c[c]["name"], "stop": v["stop"], "px": v["open"]})
        if lu.pushed_open and lu.codes() and not lu.open and "luLock" not in said:
            said.add("luLock")
            alert("漲停隔日黑K：判斷時還拿不到開盤價，09:03 前拿到再進場")

    def f(now):
        naive, hm = now.replace(tzinfo=None), (now.hour, now.minute)
        relist(now)
        if lu is None and hm >= (9, 0) and "lu" not in said:
            said.add("lu")
            alert("今天沒有漲停隔日黑K 名單（分點資料缺，或沒有候選），這個策略不跑")
        if (9, 0, 45) <= (*hm, now.second) and hm <= STRATS["luLock"][3] and lu:
            limitup(naive)
        for z, name, at, end in watch:
            if hm < (8, 50) or (9, 0, 0) <= (*hm, now.second) < at or hm > end:     # 08:50～09:00 重抓 08:30 才定案的名單
                continue
            try:
                z.check(naive)
            except Exception as e:  # noqa: BLE001  一個策略出錯不能擋到其他策略
                if (name, "err") not in said:
                    said.add((name, "err"))
                    alert(f"{name}：判斷時出錯（{type(e).__name__}），下一輪再試")
                continue
            if z.doc is None and z.path and hm >= (9, 0) and (name, "doc") not in said:
                said.add((name, "doc"))
                alert(f"{name}：還沒有今天早上的名單，進場時間前拿不到就不做")
            if z.pushed and z.codes() and not z.open and name not in said:
                said.add(name)
                alert(f"{name}：判斷時拿不到開盤價（快照沒資料，可能行情流量用完），今天不進場")
            if z.pushed and z in (h, g) and op.why and "score" not in said:
                said.add("score")
                alert(f"今天算不出進場分數（{op.why}），隔夜強日內弱、85g 照原名單做，沒有用分數篩")
            new = [(k, c, v) for (k, c), v in z.go.items() if (k, c) not in seen]
            size = z is b and (z.doc or {}).get("mode") == "score" and all(z.c[k][c].get("_score") is not None for k, c, _ in new)
            rank = {c: i for i, (_, c, _) in enumerate(sorted(new, key=lambda t: z.c[t[0]][t[1]]["_score"]), 1)} if size else {}
            for k, c, v in new:
                seen[(k, c)] = {"name": z.c[k][c]["name"], "stop": v["stop"], "px": v["open"], "w": .5 + rank[c] / len(new) if size else 1.}
        if ex and (9, 10) <= hm <= (9, 46):
            ex.check(naive - timedelta(seconds=2))   # 等最後幾筆成交到齊
            for c, s in ex.fired.items():
                t = datetime.strptime(s["time"], "%H:%M") + timedelta(minutes=2)
                seen[("exhaust", c)] = {"name": ex.c[c]["name"], "stop": s["stop"], "px": s["px"], "until": (t.hour, t.minute), "floor": round(s["px"] - 2 * tick(s["px"]), 2)}
        f.need = set(ex.codes()) if ex and hm <= (9, 46) else set()      # 力竭要用逐筆組 5 分 K，看完就可以退訂
        return [(k, c, x) for (k, c), x in seen.items()]
    f.need = set(ex.codes()) if ex else set()

    def why_not():
        """名單上沒送單的每一檔 [(策略, 代號, 名稱, 昨收, 原因)]；程式沒判斷到的寫不知道"""
        P = {(k, c): (x["name"], x["close"], "不知道（程式沒有判斷到）") for z, *_ in watch for k, v in z.c.items() for c, x in v.items()}
        P.update({k: (v["name"], v["close"], v["why"]) for k, v in pool.items()})
        for (k, c), (n, pc, why) in list(P.items()):      # 排在前 10 檔之後的，補看分數：先取前 10 檔再砍分數、不遞補（同回測）
            if k == "H1" and "選滿" in why and op.E and not op.why and (z := op.E.passed("H1", c))[0] is False:
                P[(k, c)] = (n, pc, f"進場分數 {z[1]:+.2f}，低於 {z[2]:.2f}；排名也在前 10 檔之後")
        if lu:
            lo, hi = lu.p.get("gapMin", 2.), min(lu.p.get("gapMax", 7.5), 7.5)
            for c, x in lu.c.items():
                o = lu.open.get(c)
                gap = o and (o / x["close"] - 1) * 100
                P[("luLock", c)] = (x["name"], x["close"], "09:03 前拿不到開盤價" if not o else f"開盤 {gap:+.1f}%，要在 {lo:+g}%～{hi:+g}%")
        if ex:
            P.update({("exhaust", c): (x["name"], x["close"], exhaust_why(ex, c)) for c, x in ex.c.items()})
        return [(k, c, *v) for (k, c), v in P.items() if (k, c) not in seen]
    f.why_not = why_not
    return f


def remote_limitup(today, **kw):
    """main 上最新的 limitup_lock.json → LimitupLive；不是今天的、還沒準備好 → None"""
    import subprocess
    import tempfile
    import limitup_live as U
    subprocess.run(["git", "-C", str(ROOT), "fetch", "-q", "origin", "main"], timeout=15, check=True)
    out = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:data/strategy/limitup_lock.json"], capture_output=True, text=True, encoding="utf-8", timeout=15, check=True).stdout
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "limitup_lock.json"
        p.write_text(out, encoding="utf-8")
        return U.LimitupLive.load(p, today, **kw)


def plain(why, gap):
    """盤中程式的原因 → 給人看的（加上開盤漲跌幅）"""
    if why.startswith("已滿"):
        return f"符合條件，但排名在後面，前面已選滿 {why.split()[1]} 檔"
    if why == "還沒成交":
        return "判斷時拿不到開盤價（還沒成交）"
    return f"開盤 {gap:+.1f}%，{why}" if why.startswith("開太") and gap is not None else why


def exhaust_why(ex, code):
    """早盤力竭 09:45 前沒出訊號的原因；和 exhaust_live._eval 同一套條件"""
    import exhaust_live as X
    B, pc = {k: b for k, b in ex.bars[code].items() if k < X.BARS}, ex.c[code]["close"]
    if 0 not in B:
        return "09:00～09:05 沒有成交資料"
    pct = lambda p: (p / pc - 1) * 100  # noqa: E731
    op, top = pct(B[0][0]), max(B, key=lambda k: (B[k][1], -k))
    hi = pct(B[top][1])
    if op * 100 >= X.GAP_MAX:
        return f"開盤 {op:+.1f}%，開高 3% 以上不做"
    if (hi - op) * 100 < X.RISE:
        return f"09:45 前最多只比開盤拉高 {hi - op:.2f}%，要 2% 以上"
    if hi * 100 < X.LO:
        return f"09:45 前最高只到 {hi:+.2f}%，要 +3% 以上"
    if hi * 100 >= min(X.HI, pct(X._limit_up(pc)) * 100 - 10):
        return f"09:45 前最高 {hi:+.1f}%，到 +9% 或接近漲停的不做"
    if any(i - 1 in B and B[i][3] < B[i - 1][2] for i in B if i > top):
        return f"最高 {hi:+.1f}%，但沒有連續 2 根以上 5 分 K 創高"
    return f"最高 {hi:+.1f}%，但 09:45 前沒有 5 分 K 收盤跌破前一根低點"


def caps():
    """(每策略上限, 每日總額)。使用者 12-25 設的兩個 secrets 是「單檔、三個策略總額」＝1：20；12-29 改成每策略 5 倍單檔、總額 30 倍單檔
    secrets 之後改成新的（每策略、總額）也能用：比例不是 1：20 就直接照設定"""
    try:
        n, d = float(os.environ["AUTOTRADE_NAME_CAP"]), float(os.environ["AUTOTRADE_DAY_CAP"])
    except (KeyError, ValueError):
        stop_config("沒有設定金額上限 AUTOTRADE_NAME_CAP／AUTOTRADE_DAY_CAP，不執行")
    if not 0 < n <= d:
        stop_config("金額上限不合理：要 0 < 單檔上限 ≤ 每日總額")
    return (5 * n, 30 * n) if d == 20 * n else (n, d)


def turnover(today):
    """前一個交易日每檔成交金額；拿不到 → 空的（不限）"""
    f = max((p for p in (DATA / "daily").glob("20*.json") if p.stem < today), default=None)
    try:
        return {c: x[8] for c, x in json.loads(f.read_text(encoding="utf-8"))["q"].items() if len(x) > 8 and x[8]}
    except (AttributeError, OSError, ValueError, KeyError):
        log("拿不到前一天成交金額，單檔不用成交量限制")
        return {}


def telegram(text):
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        try:
            import notify
            notify.send_telegram("🧪【模擬下單】" + text)
        except Exception as e:  # noqa: BLE001
            log(f"Telegram 發送失敗 {type(e).__name__}")


def summary(rep):
    done = [r for r in rep["rows"] if "ret" in r]
    out = [f"{rep['date']} 當沖模擬：成交 {len(done)} 檔、沒做 {sum('skip' in r for r in rep['rows'])} 檔"]
    if done:
        sl = [r["slipTicks"] for r in done if "slipTicks" in r]
        out.append(f"平均每檔 {sum(r['ret'] for r in done) / len(done):+.2f}%（扣成本），進場滑價平均 " + (f"{sum(sl) / len(sl):.2f} 檔" if sl else "不知道"))
    return "\n".join(out + ["明細和進出場圖幾分鐘後另外發；這是永豐模擬環境，不是真的成交"])


def running(runs, today):
    """GitHub 的執行紀錄裡，今天 08:00 後有沒有正在跑的"""
    t = lambda r: datetime.fromisoformat(r["created_at"].replace("Z", "+00:00")).astimezone(TPE)  # noqa: E731
    return any(r["status"] == "in_progress" and t(r).strftime("%Y-%m-%d") == today and t(r).hour >= 8 for r in runs)


def closing(b, eng):
    """收盤核對：(有沒有問題, 說明)。以永豐的委託成交為準，再對一次永豐庫存"""
    try:
        eng.o = b.orders()
    except Exception as e:  # noqa: BLE001
        return True, f"⚠️ 收盤核對失敗（{type(e).__name__}），部位是不是 0 不知道，請登入永豐模擬帳號看"
    left, over = eng.left()
    hold = b.holdings()
    traded = {k[1:] for k in eng.pos if eng.qty(k)[0]}
    bad = sorted(c for c, short in (hold or {}).items() if short or c in traded)      # 只看今天做過的和任何空單；模擬帳戶裡本來就有一檔不是程式買的 2890
    out = []
    if left:
        out.append(f"🚨 收盤後還有空單沒補回：{'、'.join(left)}。正式環境遇到這種情況要在當天借券")
    if over:
        out.append(f"🚨 補過頭、變成多單：{'、'.join(over)}")
    if bad and not left and not over:
        out.append(f"⚠️ 委託算起來是 0，但永豐庫存還有：{'、'.join(bad)}")
    return bool(out), "\n".join(out) or "✅ 收盤核對：部位 0" + ("（永豐庫存查不到，只用委託成交算）" if hold is None else "")


def alive(today):
    """主程式的工作還在不在跑；查不到 → None"""
    try:
        return running(runs(), today)
    except Exception as e:  # noqa: BLE001
        log(f"查不到主程式狀態 {type(e).__name__}")
        return None


def guard(today, clock=lambda: datetime.now(TPE), sleep=time.sleep, broker=SimBroker, is_alive=alive, say=None):
    """備援（autotrade-guard.yml，另一台機器）：不進場，只負責停損和回補"""
    said = set()

    def tell_(text, key=None):
        if key not in said:
            said.add(key or text)
            log("⚠", text)
            (say or telegram)("［備援］" + text)
    b = eng = polled = None
    dead, took = 0, False
    while ((now := clock()).hour, now.minute) < END_AT:
        beat()
        if polled is None or (now - polled).total_seconds() >= 60:
            polled, a = now, is_alive(today)
            dead = dead + 1 if a is False else 0
        gone = dead >= 2      # 連兩次（約 1 分鐘）都不在才算
        if (now.hour, now.minute) >= (9, 0) and (gone or (now.hour, now.minute, now.second) >= GUARD_AT):
            if gone and not took:
                took = True
                tell_("主程式沒在跑，由備援接手：不再進場，已進場的照停損和 13:20 回補", "took")
            try:
                if b is None:
                    b = broker()
                    eng = Engine(b, 0, 0, lambda now: [], tell_, halt=True)
                    eng.warn_at, t0 = WARN_AT if gone else WARN_AT[1:], now
                eng.patience = 0 if gone else PATIENCE
                eng.step(now)
                if (now - (eng.synced or t0)).total_seconds() > LOST_SEC:
                    b = None      # 連線斷了：重新登入
            except (Exception, SystemExit) as e:  # noqa: BLE001
                tell_(f"出錯（{type(e).__name__}），持續重試", ("err", type(e).__name__, now.hour))
                sleep(15)
        sleep(3 if b else 15)
    if eng is None or b is None:
        tell_("收盤前登入不了永豐，部位是不是 0 不知道，請登入模擬帳號看")
        return
    bad, text = closing(b, eng)
    log("備援收盤核對：", text)
    if bad or took:
        tell_(text)


def runs():
    import requests
    h = {"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}"} if os.environ.get("GITHUB_TOKEN") else {}
    r = requests.get(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/autotrade-sim.yml/runs?per_page=10", headers=h, timeout=20)
    r.raise_for_status()
    return r.json()["workflow_runs"]


def watch(today):
    try:
        ok, why = running(runs(), today), "還沒啟動"
    except Exception as e:  # noqa: BLE001
        ok, why = False, f"查不到有沒有啟動（{type(e).__name__}）"
    log("模擬下單", "正在跑" if ok else why)
    if not ok:
        telegram(f"⚠️ 今天的模擬下單{why}，六個策略可能都不會送單")


def limits(extra=None):
    """三條檢討線 → Telegram（autotrade_limits.py）；log 是公開的，只印有沒有碰到"""
    import autotrade_limits as L
    try:
        pnl = {x["date"]: x.get("pnl") for x in autotrade_feed.day_list(os.environ["SITE_URL"], os.environ["AUTOTRADE_PAGE_KEY"])} | (extra or {})
        rule = json.loads((DATA / "strategy" / "dt_review.json").read_text(encoding="utf-8"))["days"]
        res = L.check(pnl, json.loads(OUT.read_text(encoding="utf-8"))["days"], rule, caps()[1])
    except Exception as e:  # noqa: BLE001
        log(f"檢討線檢查失敗 {type(e).__name__}")
        telegram(f"⚠️ 今天的檢討線沒檢查成（{type(e).__name__}），有沒有碰到不知道")
        return False
    log("檢討線：", "、".join(f"{i} {'碰到' if h else '沒碰到' if h is False else '還不能判斷'}" for i, (h, _) in enumerate(res, 1)))
    telegram(L.text(res))
    return True


def daily(today):
    """收盤後：當天明細＋進出場圖 → 網頁（要密碼）和 Telegram"""
    import autotrade_daily as Y
    rep = next((x for x in json.loads(OUT.read_text(encoding="utf-8"))["days"] if x["date"] == today), None)
    if rep is None:
        raise SystemExit("今天沒有模擬單紀錄")
    b = SimBroker()

    def getbars(c):
        for _ in range(3):
            try:
                return Y.bars(b.api.kbars(b.api.Contracts.Stocks[c], start=today, end=today), today)
            except Exception as e:  # noqa: BLE001
                log(f"{c} 1 分 K 失敗 {type(e).__name__}")
                time.sleep(3)
        return []
    done = b.orders()
    if todo := [x for x in rep.get("pool", []) if x["strat"] == "exhaust" and not x["why"]]:      # 盤中沒記到原因的，用 1 分 K 補
        import exhaust_live as X
        ex = X.Exhaust({x["code"]: x for x in todo}, log=log)
        for x in todo:
            try:
                ex.bars[x["code"]] = Y.five(b.api.kbars(b.api.Contracts.Stocks[x["code"]], start=today, end=today), today)
                x["why"] = exhaust_why(ex, x["code"]) if not ex._eval(x["code"], X.BARS - 1) else "不知道（1 分 K 看起來有訊號，盤中沒有出）"
            except Exception as e:  # noqa: BLE001
                x["why"] = f"不知道（1 分 K 拿不到：{type(e).__name__}）"
            log("力竭沒進場", x["code"], x["why"])
    make = lambda: Y.build(today, done, rep, {k: (v, STRATS[v][1]) for k, v in BY_LETTER.items()}, COST, getbars, b.info)  # noqa: E731
    d = make()
    late = bool(d["charts"]) and not any(c["bars"] for c in d["charts"].values())     # 行情流量用完 → 等下午重置再補圖
    want = sum("skip" not in r for r in rep["rows"])
    log("每日結果", len(d["rows"]), "筆（紀錄", want, "筆），1 分 K", sum(bool(c["bars"]) for c in d["charts"].values()), "/", len(d["charts"]), "檔")
    if len(d["rows"]) != want:
        raise SystemExit("券商回報的成交和當天紀錄對不上，不發布")
    if os.environ.get("DAILY_QUIET") == "true":
        import base64
        import gzip
        z = base64.b64encode(gzip.compress(json.dumps(d["charts"]).encode(), mtime=0)).decode()   # 1 分 K 是公開行情；明細不印
        print("\n".join("BARS " + z[i:i + 4000] for i in range(0, len(z), 4000)))
        log("只試跑：不更新網頁、不發 Telegram")
        return
    post = autotrade_feed.poster(os.environ.get("SITE_URL", ""), os.environ.get("AUTOTRADE_PAGE_KEY", ""), "?day=" + today)
    bad = []
    if late:
        log("1 分 K 全部拿不到（多半是行情流量用完），先發明細，等流量重置再補圖")
        try:
            post(d)
        except Exception as e:  # noqa: BLE001
            log(f"網頁先發明細失敗（{type(e).__name__}）")
        telegram(Y.text(d) + "\n\n今天的行情流量用完了，進出場圖等下午重置後補發（最晚 14:50）")
        while (now := datetime.now(TPE)).hour * 60 + now.minute < 14 * 60 + 50 and (b.left_mb() or 0) < 50:
            time.sleep(120)
        d = make()
        log("補抓 1 分 K", sum(bool(c["bars"]) for c in d["charts"].values()), "/", len(d["charts"]), "檔")
    try:
        post(d)
        log("網頁每日結果已更新")
    except Exception as e:  # noqa: BLE001
        bad.append(f"網頁（{type(e).__name__}）")
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        if not late:
            telegram(Y.text(d))
        pics = [(f"{c}.png", next(r["name"] for r in d["rows"] if r["code"] == c) + c, Y.draw(d, c)) for c, x in d["charts"].items() if x["bars"]]
        if not Y.album(os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"], pics, log):
            bad.append("Telegram 圖")
    if not limits({today: d["sum"]["pnl"]}):
        bad.append("檢討線")
    if bad:
        raise SystemExit("沒送出去：" + "、".join(bad))


def meter(b):
    mb = b.left_mb()
    log("流量紀錄：剩", "不知道" if mb is None else f"{mb:.1f} MB", f"；本程式累計逐筆 {b.n_tick} 筆（現在訂閱 {len(b.subs())} 檔）、快照 {b.n_quote[0]} 次 {b.n_quote[1]} 檔次、對帳 {b.n_sync} 次")


def quota(b, wait=75):
    """收盤、額度重置後跑：量「查委託」和「快照」各算多少行情流量（用量會晚記，每段後等一下）；不下單"""
    def used():
        time.sleep(wait)
        return b.api.usage().bytes
    con = ["2330", "2317", "2454", "2308", "2303", "3037", "2368", "8046", "3189", "2382"]
    u = used()
    v = used()
    log(f"什麼都不做：{(v - u) / 1e3:.1f} KB；現在有 {len(b.orders())} 筆委託")
    for name, fn, n in (("查委託", b.orders, 200), ("快照 10 檔", lambda: b.quotes(con), 200)):
        u = used()
        for _ in range(n):
            fn()
        log(f"{name} {n} 次：{(used() - u) / 1e3:.1f} KB")


def tell(feed, now, eng):
    try:
        feed.update(now, eng)
    except Exception as e:  # noqa: BLE001  通知出錯不能影響下單和停損
        eng.once(("feed", type(e).__name__, now.hour), f"即時通知出錯（{type(e).__name__}），委託和停損照常執行")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd not in ("run", "guard", "check", "watch", "daily", "quota", "limits"):
        raise SystemExit("用法：autotrade_sim.py run｜guard｜check｜watch｜daily｜quota｜limits")
    if cmd == "limits":
        if not limits():
            raise SystemExit(1)
        return
    now = datetime.now(TPE)
    today = now.strftime("%Y-%m-%d")
    hol = json.loads((DATA / "calendar.json").read_text(encoding="utf-8")).get("holidays", [])
    if cmd not in ("check", "quota") and (now.weekday() > 4 or today in hol):
        log("今天休市")
        return
    if cmd == "watch":
        watch(today)
        return
    if cmd == "guard":
        if (now.hour, now.minute) >= END_AT:      # 排在後面的備援，收盤後才輪到
            log("已經收盤，備援結束")
            return
        watchdog()
        guard(today)
        return
    again = int(os.environ.get("AUTOTRADE_TRY") or 1) > 1      # workflow 在程式中斷後重新啟動
    if cmd == "run" and (now.hour, now.minute) >= (END_AT if again else EXIT_AT):   # GitHub 備援排程常晚到下午才跑，不能蓋掉當天紀錄
        log("太晚啟動，不跑")
        return
    if cmd == "daily":
        daily(today)
        return
    if cmd == "check":
        log("即時部位網頁：", autotrade_feed.check(os.environ.get("SITE_URL", ""), os.environ.get("AUTOTRADE_PAGE_KEY", "")))
    n, d = caps()
    if cmd == "run":
        watchdog()
        if again:
            telegram("⚠️ 程式中斷後重新啟動，從永豐的委託回報認回部位，繼續停損和回補")
    b = SimBroker()
    log("模擬環境登入成功、商品檔已載入")
    mb = b.left_mb()
    log("額度：", "每策略 5 倍、總額 30 倍單檔設定" if d == 6 * n and float(os.environ["AUTOTRADE_NAME_CAP"]) != n else "照設定")
    log("剩餘行情流量", "不知道" if mb is None else f"{mb:.0f} MB")
    if cmd == "quota":
        quota(b)
        return
    if cmd == "check":
        log("委託回報可讀，今天模擬委託", len(b.orders()), "筆；沒有送單")
        b.ticks(["2330"])
        eng = Engine(b, 0, 0, lambda now: [], halt=True)      # 新登入的連線能不能從永豐回報認回部位（備援靠這個）
        bad, text = closing(b, eng)
        tags = {x["tag"][:-1] for x in eng.o if len(x["tag"]) > 2 and x["tag"][0] in BY_LETTER}
        eng.pos = {k: {"name": b.name(k[1:])} for k in tags}
        log("從委託回報認回", len(tags), "筆部位，還沒補回", len(eng.left()[0]), "、補過頭", len(eng.left()[1]), "；", "庫存有剩" if bad else text)
        h = b.holdings()
        log("永豐庫存", "查不到" if h is None else f"{len(h)} 檔")
        for x in b.api.list_positions(b.api.stock_account) if h else []:      # 張數不印（log 是公開的），只看來源
            same = [k for k in tags if k[1:] == str(x.code)]
            log("庫存", x.code, str(getattr(x.direction, "value", x.direction)), "張數為 0" if not x.quantity else "有張數", "昨天就有" if getattr(x, "yd_quantity", 0) else "今天才有",
                "今天委託張數相同" if any(eng.qty(k)[0] == x.quantity for k in same) else "今天委託張數不同" if same else "今天沒有委託", str(getattr(x, "cond", "")))
        log("逐筆訂閱、快照可用：2330 可先賣後買", b.info("2330")[0], "快照", len(b.quotes(["2330"])), "檔")
        return
    if mb is not None and mb < 100:
        telegram(f"行情流量只剩 {mb:.0f} MB，盤中快照可能會斷")
    feed = autotrade_feed.from_env({k: STRATS[v][1] for k, v in BY_LETTER.items()}, COST, log).start()   # 通知在背景送，不擋停損
    eng = Engine(b, n, d, (lambda now: []) if (now.hour, now.minute) > STRATS["exhaust"][3] else make_signals(today, b, feed.say), feed.say, halt=os.environ.get("AUTOTRADE_HALT", "") == "1", turnover=turnover(today))
    metered = t0 = None
    while ((now := datetime.now(TPE)).hour, now.minute) < END_AT:
        beat()
        if (now.hour, now.minute) >= (8, 50):
            try:
                eng.step(now)
            except Exception as e:  # noqa: BLE001  一輪出錯不能讓停損停掉
                eng.once(("step", type(e).__name__, now.hour), f"程式這一輪出錯（{type(e).__name__}），下一輪繼續")
            t0 = t0 or now
            if (now - (eng.synced or t0)).total_seconds() > LOST_SEC:
                log(f"{LOST_SEC} 秒對不到帳，結束後重新登入")
                raise SystemExit(4)
        tell(feed, now, eng)
        if metered is None or (now - metered).total_seconds() >= METER_MIN * 60:
            metered = now
            meter(b)
        time.sleep(1 if (9, 0) <= (now.hour, now.minute) <= (9, 7) else 3)   # 09:01、09:05 進場晚了明顯變差
    beat()
    bad, flat = closing(b, eng)
    tell(feed, datetime.now(TPE), eng)
    meter(b)
    rep = eng.report(today)
    try:
        rep["pool"] = [{"strat": k, "code": c, "name": n, "why": w or "不知道（有選到，但沒有送單紀錄）"} for k, c, n, _, w in eng.signals.why_not() if STRATS[k][0] + c not in eng.pos]
    except Exception as e:  # noqa: BLE001  重新啟動過就沒有；不能影響紀錄
        log(f"整理沒進場原因失敗 {type(e).__name__}")
    try:
        doc = json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        doc = {"note": "永豐模擬環境的當沖自動下單紀錄，不是真的成交；ret＝扣成本 %；slipTicks＝進場比訊號當下成交價差幾檔（正的＝比較差）；張數與金額不公開", "days": []}
    for x in doc["days"][:-9]:      # 每檔原因只留最近 10 天（網頁自己有存）
        x.pop("pool", None)
    doc["days"] = [x for x in doc["days"] if x["date"] != today] + [rep]
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
    beat()
    feed.flush()
    feed.say(flat + "\n" + summary(rep))
    feed.close()
    log("完成", len(rep["rows"]), "檔")
    if os.environ.get("GITHUB_OUTPUT"):      # 有真的跑完一天才接著做每日結果
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write("ran=1\n")


if __name__ == "__main__":
    code = 0
    try:
        main()
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 1 if e.code else 0
        if isinstance(e.code, str):
            log(e.code)
    except BaseException:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)   # 不等 shioaji 背景連線關閉（出錯時也是，才能馬上重新啟動）
