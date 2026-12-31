#!/usr/bin/env python3
"""
自動下單的即時通知＋即時部位（2026-12-29 使用者：委託、成交、退單、停損都要即時知道；委託和成交要跳通知；網頁即時顯示標的、均價、張數、未實現、已實現損益）

只讀 Engine 的委託回報和報價，不碰下單介面 → 之後換環境可以沿用。
  通知（Telegram）：第一個事件後等 MERGE 秒，把同時發生的合併成一則、每筆委託一行（不省略）；停損、退單、異常馬上送。送不出去會留著重試
  網頁：每輪把最新狀態送到 {SITE_URL}/api/autotrade（要密碼 AUTOTRADE_PAGE_KEY 才讀得到），沒設定就不送
送出都在背景執行緒，網路慢不會拖到停損。張數、金額不寫進 log 和 repo（公開的）
"""
from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time

MERGE = 10          # 秒：同一波委託和成交併成一則
BEAT = 15           # 秒：沒有變化也要更新網頁的間隔（網頁用來判斷程式有沒有停）
LIVE = {"PendingSubmit", "PreSubmitted", "Submitted", "PartFilled"}
REJECT = {"Failed", "Inactive"}


def yuan(v):
    return "不知道" if v is None else f"{v:+,.0f} 元"


def token(key, use):
    return hmac.new(key.encode(), use.encode(), hashlib.sha256).hexdigest()


class Feed:
    def __init__(self, names, cost, mode="sim", send=None, post=None, log=print):
        """names＝策略字母 → 名稱；send(文字)→成功與否；post(狀態)"""
        self.names, self.cost, self.mode, self.send, self.post, self.log = names, cost, mode, send, post, log
        self.seen: dict[str, dict] = {}      # 委託 id → 上次看到的 {filled, status}
        self.told: set = set()               # 已通知的停損、退單
        self.first = True
        self.buf: dict[str, str] = {}        # 還沒送的（委託 id → 一行）
        self.n = {"委託": 0, "成交": 0, "刪單": 0}
        self.t0 = None
        self.last = None                     # 最近一次算出來的狀態
        self.events: list[dict] = []
        self.out: list[str] = []             # 等著發的 Telegram
        self.state = None                    # 等著送的網頁狀態
        self.sent_at = 0.
        self.lock, self.stop = threading.Lock(), False
        self.busy = False

    # ---------------- 狀態
    def rows(self, eng):
        out = []
        for key, p in eng.pos.items():
            s, c, e_live, x_live = eng.qty(key)
            val = lambda side: sum(x["value"] for x in eng.legs(key, side))  # noqa: B023,E731
            a = val("E") / s / 1000 if s else None
            b = val("X") / c / 1000 if c else None
            tk, q = eng.b.tick(key[1:]), eng.q.get(key[1:])
            last = tk[0] if tk else q["last"] if q else None      # 逐筆優先：不算流量，流量用完時快照是舊的
            left = s - c
            r = {"strat": self.names[key[0]], "code": key[1:], "name": p["name"], "side": "空", "stop": p.get("stop"), "last": last,
                 "qty": s, "covered": c, "left": left, "entry": a and round(a, 3), "exit": b and round(b, 3), "orderE": e_live, "orderX": x_live, "why": p.get("exit"),
                 "real": round((a - b - a * self.cost) * c * 1000) if c else 0,
                 "unreal": round((a - last - a * self.cost) * left * 1000) if left > 0 and last else 0 if left <= 0 else None}
            r["status"] = ("已平倉" if left <= 0 else "回補中" if p.get("exit") else "持有中") if s else "委託中" if e_live else "沒做" if p.get("skip") else "等進場"
            if r["status"] == "沒做":
                r["skip"] = p["skip"]
            out.append(r)
        return out

    def snapshot(self, now, eng):
        R = self.rows(eng)
        op = [r for r in R if r["left"] > 0]
        un = None if any(r["unreal"] is None for r in op) else sum(r["unreal"] for r in op)
        return {"mode": self.mode, "at": now.isoformat(timespec="seconds"), "synced": eng.synced and eng.synced.isoformat(timespec="seconds"), "halt": eng.halt,
                "open": len(op), "openValue": round(sum(r["entry"] * r["left"] * 1000 for r in op)), "used": round(eng.used()),
                "real": sum(r["real"] for r in R), "unreal": un, "rows": R, "events": self.events[-300:]}

    # ---------------- 事件
    def _event(self, now, kind, text):
        self.events.append({"t": now.strftime("%H:%M:%S"), "kind": kind, "text": text})

    def _who(self, eng, tag):
        k = tag[:-1]
        return f"{eng.pos.get(k, {}).get('name', '')}{k[1:]}"

    def _orders(self, now, eng):
        urgent = []
        for x in eng.o:
            tag = x["tag"]
            if len(tag) < 3 or tag[0] not in self.names or tag[-1] not in "EX":
                continue
            old = self.seen.get(x["id"])
            cur = {"filled": x["filled"], "status": x["status"]}
            if old == cur:
                continue
            self.seen[x["id"]] = cur
            side, who = "空" if tag[-1] == "E" else "補", self._who(eng, tag)
            head = f"{side} {who}（{self.names[tag[0]]}）委託 {x['qty']} 張 @{x['price']:g}"
            parts = []
            if old is None:
                self.n["委託"] += 1
                self._event(now, "委託", head)
            if x["filled"] > (old or {"filled": 0})["filled"]:
                self.n["成交"] += 1
                t = f"成交 {x['filled']}/{x['qty']} 張，均價 {x['value'] / x['filled'] / 1000:g}"
                if side == "補":
                    r = next((r for r in self.last["rows"] if r["code"] == tag[1:-1] and r["strat"] == self.names[tag[0]]), None)
                    t += f"，這檔已實現 {yuan(r and r['real'])}"
                parts.append(t)
                self._event(now, "成交", f"{side} {who}（{self.names[tag[0]]}）{t}")
            if x["status"] in REJECT and (not old or old["status"] not in REJECT):
                t = f"⛔ 退單：{head}，原因：{x['msg'] or '券商沒說'}"
                self._event(now, "退單", t)
                urgent.append(t)
                self.buf.pop(x["id"], None)
                continue
            if x["status"] == "Cancelled" and (not old or old["status"] != "Cancelled"):
                self.n["刪單"] += 1
                t = f"刪單（{x['qty'] - x['filled']} 張沒成交）"
                parts.append(t)
                self._event(now, "刪單", f"{side} {who} {t}")
            base = self.buf.get(x["id"])
            self.buf[x["id"]] = " → ".join(([base] if base else [head]) + parts)
            self.t0 = self.t0 or now
        return urgent

    def _pos(self, now, eng):
        """停損觸發、送單當下就被券商拒絕（不會出現在回報裡）"""
        urgent = []
        for key, p in eng.pos.items():
            who = f"{p['name']}{key[1:]}（{self.names[key[0]]}）"
            if p.get("exit") == "停損" and (key, "stop") not in self.told:
                self.told.add((key, "stop"))
                r = next(r for r in self.last["rows"] if r["code"] == key[1:] and r["strat"] == self.names[key[0]])
                urgent.append(f"🛑 停損：{who} 碰到 {p['stop']:g}，現價 {r['last'] or '不知道'}，空單 {r['left']} 張回補中；進場均價 {r['entry']:g}")
                self._event(now, "停損", urgent[-1])
            if p.get("err", 0) and (key, "err", p["err"]) not in self.told and p["err"] <= 3:
                self.told.add((key, "err", p["err"]))
                urgent.append(f"⛔ 退單：{who} {'回補' if p.get('exit') else '進場'}委託被拒（{p.get('errType', '原因不知道')}）" + ("，持續重試" if p.get("exit") else "，不再進場"))
                self._event(now, "退單", urgent[-1])
        return urgent

    def foot(self):
        s = self.last
        return f"未平倉 {s['open']} 檔｜未實現 {yuan(s['unreal'])}｜已實現 {yuan(s['real'])}（扣估計成本）"

    def flush(self):
        if self.buf:
            t = "、".join(f"{k} {v} 筆" for k, v in self.n.items() if v)
            self.say("\n".join([f"🔔 {t}"] + ["・" + v for v in self.buf.values()] + [self.foot()]))
        self.buf, self.t0, self.n = {}, None, dict.fromkeys(self.n, 0)

    def update(self, now, eng):
        """每輪叫一次"""
        self.last = self.snapshot(now, eng)
        if self.first and eng.synced:
            self.first = False
            old = [x for x in eng.o if x["tag"][:1] in self.names]
            if old:      # 程式中途重開：不重發每一筆
                self.seen = {x["id"]: {"filled": x["filled"], "status": x["status"]} for x in old}
                self.told |= {(k, "stop") for k, p in eng.pos.items() if p.get("exit") == "停損"}
                self._event(now, "重開", f"程式重開，接回今天 {len(old)} 筆委託")
                self.say(f"♻️ 程式重開，接回今天的委託 {len(old)} 筆（重開期間的成交請看網頁）\n{self.foot()}")
        urgent = self._orders(now, eng) + self._pos(now, eng)
        if urgent:
            self.say("\n".join(urgent + [self.foot()]))
        if self.buf and (now - self.t0).total_seconds() >= MERGE:
            self.flush()
        self.last["events"] = self.events[-300:]
        with self.lock:
            self.state = self.last

    # ---------------- 背景送出
    def say(self, text):
        with self.lock:
            self.out.append(text)

    def pump(self):
        """送一輪；回傳還有沒有沒送完的 Telegram"""
        with self.lock:
            msg, st = (self.out[0] if self.out else None), self.state
        if st and self.post:
            sig = {k: v for k, v in st.items() if k not in ("at", "synced")}
            if sig != getattr(self, "_sig", None) or time.time() - self.sent_at >= BEAT:
                try:
                    self.post(st)
                    self._sig, self.sent_at, self._bad = sig, time.time(), None
                except Exception as e:  # noqa: BLE001  不印網址
                    if getattr(self, "_bad", None) != type(e).__name__:
                        self._bad = type(e).__name__
                        self.log(f"即時部位送不出去（{self._bad}），下一輪再送")
        if msg is not None:
            ok = False
            try:
                ok = bool(self.send(msg)) if self.send else True
            except Exception as e:  # noqa: BLE001
                self.log(f"Telegram 發送失敗 {type(e).__name__}，稍後重送")
            if ok:
                with self.lock:
                    self.out.pop(0)
        return bool(self.out)

    def run(self):
        while not self.stop:
            time.sleep(10 if self.pump() and self._stuck() else 1)

    def _stuck(self):
        """上一輪之後最前面那則還在＝沒送成功"""
        head = self.out[0] if self.out else None
        same, self._head = head is not None and head is getattr(self, "_head", None), head
        return same

    def start(self):
        self.th = threading.Thread(target=self.run, daemon=True)
        self.th.start()
        return self

    def close(self, sec=60):
        """收盤：剩下的送完再結束"""
        self.flush()
        self.stop = True
        self.th.join(sec)
        end = time.time() + sec
        self.sent_at = 0.
        while self.pump() and time.time() < end:
            time.sleep(2)
        if self.out:
            self.log(f"還有 {len(self.out)} 則 Telegram 沒送出去")


def poster(site, key, query=""):
    """→ post(狀態)；沒設定網址或密碼 → None"""
    if not site or not key:
        return None
    import requests
    s, h = requests.Session(), {"x-write": token(key, "write")}

    def post(st):
        r = s.put(site.rstrip("/") + "/api/autotrade" + query, json=st, headers=h, timeout=30 if query else 8)
        if r.status_code != 200:
            raise RuntimeError(str(r.status_code))
    return post


def day_list(site, key):
    """每日結果的日期清單 [{date, pnl, n, …}]（要密碼的那份）"""
    import requests
    r = requests.get(site.rstrip("/") + "/api/autotrade?days=1", headers={"x-read": token(key, "read")}, timeout=30)
    r.raise_for_status()
    return r.json()["days"]


def check(site, key):
    """上線檢查：沒密碼要被擋、讀和寫的密碼要通過；不改到現有資料（寫入故意送錯格式，通過密碼才會回 400）"""
    if not site or not key:
        return "沒設定密碼或網址"
    import requests
    u = site.rstrip("/") + "/api/autotrade"
    got = [requests.get(u, timeout=20).status_code, requests.get(u, headers={"x-read": token(key, "read")}, timeout=20).status_code,
           requests.put(u, data="x", headers={"x-write": token(key, "write")}, timeout=20).status_code]
    return "正常" if got == [401, 200, 400] else f"不對：沒密碼／讀／寫 應為 401／200／400，實際 {got}"


def from_env(names, cost, log):
    def send(text):
        if not os.environ.get("TELEGRAM_BOT_TOKEN"):
            return True
        import notify
        return notify.send_telegram("🧪【模擬下單】" + text)
    post = poster(os.environ.get("SITE_URL", ""), os.environ.get("AUTOTRADE_PAGE_KEY", ""))
    log("即時部位網頁", "會更新" if post else "沒設定密碼或網址，不更新")
    return Feed(names, cost, send=send, post=post, log=log)
