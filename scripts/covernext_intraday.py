#!/usr/bin/env python3
"""
融券最後回補日隔天放空盤中紀錄：只看報價、不下單。flow_live.py 啟動後呼叫 start()，自己一條執行緒。
名單：data/strategy/covernext_live.json（前一晚 covernext_live.py build；next＝今天才用）→ 紀錄 data/strategy/covernext_fills.json
  09:00 起每 5 秒看一次，股票一開盤就記：股票開盤價、個股期買一賣一（進場用買一）→ 推「今天定案」
  之後每 10 秒：股票最高碰到昨收 +7.5% → 記個股期賣一（停損回補）並即時推
  09:05、13:24 各多記一次（看延後進場、提早回補差多少）；13:30 收盤後記個股期賣一（出場）
個股期用「今天以後才到期」的最近月；標準（2000 股）沒有買價才改用小型（100 股）。沒有買一或賣一就寫原因，不猜。
流量：最多 10 檔股票＋20 個期貨契約，一次一個快照請求。
補記（backfill）：盤中程式沒跑、或永豐流量用完拿不到報價時，傍晚流量重置後用永豐的歷史逐筆（每筆附當時的買一賣一）補回缺的欄位，標 backfill。
用法：python scripts/covernext_intraday.py --backfill [日期] [--dry-run]   補今天缺的；沒有缺就不登入
      python scripts/covernext_intraday.py --check 2454 5483   登入永豐只看行情，印對到的契約和快照（檢查用）
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timezone

from covernext_live import COLOR, DATA, FILLS, NAME, OUT, TPE, _load, _w, md

LATE = (9, 5)      # 09:05 以後才看到開盤 → 期貨進場價不算


def _num(v):
    return float(v) if v else None


def quote(s) -> dict:
    return {"last": _num(s.close), "bid": _num(s.buy_price), "ask": _num(s.sell_price), "bidVol": _num(s.buy_volume), "askVol": _num(s.sell_volume),
            "vol": int(s.total_volume or 0)}


def opened(s, today: str) -> bool:
    """快照是今天開盤後的（永豐的 ts 是台灣時間當 UTC 存；若改成真 UTC，09:00＝01:00，也判得出來）"""
    d = datetime.fromtimestamp(int(s.ts) / 1e9, timezone.utc)
    return d.date().isoformat() == today and (d.hour >= 9 or 1 <= d.hour <= 5) and bool(s.open)


def contracts(api, codes, today: str) -> dict:
    """{股票代號: {"std": 契約, "mini": 契約}}；data/settlement/contracts.json 對照期交所契約代號"""
    ref = json.loads((DATA / "settlement" / "contracts.json").read_text(encoding="utf-8"))["contracts"]
    want = {k: (v[0], "std" if v[1] == 2000 else "mini") for k, v in ref.items() if v[0] in codes and v[1] in (2000, 100)}
    out: dict = {}
    for k, (code, kind) in want.items():
        cat = getattr(api.Contracts.Futures, f"{k}F", None)   # 只能用屬性取，用 ["DVF"] 會 KeyError（1.7.9 實測）
        items = [cat[c] if isinstance(c, str) else c for c in (cat if cat is not None else [])]
        items = [c for c in items if not str(c.code).endswith(("R1", "R2"))]
        live = [(str(c.delivery_date).replace("/", "-"), c) for c in items]
        live = sorted(((d, c) for d, c in live if d > today), key=lambda x: x[0])   # 今天到期的不用
        if live:
            out.setdefault(code, {})[kind] = live[0][1]
    return out


class Watch:
    def __init__(self, rows: list, today: str, send=None, log=print, path=FILLS):
        self.rows, self.today, self.send, self.log, self.path = {x["code"]: x for x in rows}, today, send, log, path
        self.rec = {c: {} for c in self.rows}
        self.api, self.fut, self.marks, self.announced = None, {}, set(), False

    @classmethod
    def load(cls, today: str, **kw):
        try:
            doc = json.loads(OUT.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return cls(doc["cand"], today, **kw) if doc.get("next") == today and doc.get("cand") else None

    def attach(self, api):
        self.api = api
        self.stk = {c: api.Contracts.Stocks[c] for c in self.rows}
        for c, k in self.stk.items():
            if k is not None and k.limit_up:
                self.rows[c]["lu"], self.rows[c]["ld"] = float(k.limit_up), float(k.limit_down)
        self.fut = contracts(api, set(self.rows), self.today)

    def snap(self) -> dict:
        ks = [k for k in self.stk.values() if k is not None] + [k for v in self.fut.values() for k in v.values()]
        return {s.code: s for s in self.api.snapshots(ks)}

    def futq(self, sn: dict, code: str) -> dict:
        return {kind: {"code": k.code, **quote(sn[k.code])} for kind, k in self.fut.get(code, {}).items() if k.code in sn}

    def step(self, now: datetime, sn: dict):
        """用一次快照更新紀錄"""
        hm, at, stops = (now.hour, now.minute), now.strftime("%H:%M:%S"), []
        for c, x in self.rows.items():
            r, s = self.rec[c], sn.get(c)
            if s is None or not opened(s, self.today):
                continue
            q = self.futq(sn, c)
            if "open" not in r:
                self.enter(x, r, s, q, hm, at)
            if r.get("skip"):
                continue
            use = q.get(r.get("kind")) or {}
            if "stopAt" not in r and hm < (13, 31) and float(s.high) >= x["stop"] - 1e-6:
                r.update(stopAt=at, futStop=use.get("ask"))
                if r.get("futIn") and not r["futStop"]:
                    r["futWhy"] = "停損當下個股期沒有賣價"
                stops.append((x, r))
            for name, t in (("0905", (9, 5)), ("1324", (13, 24))):
                if hm == t and name not in r:
                    r[name] = {"at": at, "stock": _num(s.close), "fut": q}
            if (13, 30) <= hm and "closeAt" not in r and self.closed(s, now):
                r.update(closeAt=at, stockClose=_num(s.close), futOut=use.get("ask"), futClose=q, futVol=use.get("vol"))
                if r.get("futIn") and "stopAt" not in r and not r["futOut"]:
                    r["futWhy"] = "收盤時個股期沒有賣價"
        if not self.announced and hm >= (9, 0) and (all("open" in r for r in self.rec.values()) or hm >= (9, 2)):
            self.announced = True
            self.push_open(now)
        if stops:
            self.push_stop(stops)

    @staticmethod
    def closed(s, now) -> bool:
        """收盤集合競價已撮合（快照時間到 13:30），或已過 13:32 就用當下的"""
        d = datetime.fromtimestamp(int(s.ts) / 1e9, timezone.utc)
        return (d.hour in (13, 5) and d.minute >= 30) or (now.hour, now.minute) >= (13, 32)

    def enter(self, x, r, s, q, hm, at):
        o = float(s.open)
        r.update(open=o, openAt=at, futOpen=q)
        if o >= x["lu"] - 1e-6 or o <= x["ld"] + 1e-6:
            r["skip"] = "開盤漲停" if o >= x["lu"] - 1e-6 else "開盤跌停"
            return
        if o >= x["stop"] - 1e-6:
            r["skip"] = "開盤已超過停損價"
            return
        kind = next((k for k in ("std", "mini") if (q.get(k) or {}).get("bid")), None)
        if hm >= LATE:
            r["futWhy"] = f"程式 {at[:5]} 才看到開盤，太晚，不算期貨進場價"
        elif not q:
            r["futWhy"] = "永豐沒有對到個股期契約"
        elif not kind:
            r["futWhy"] = "開盤當下個股期沒有買價"
        else:
            r.update(kind=kind, futIn=q[kind]["bid"], contract=q[kind]["code"] + ("（小型）" if kind == "mini" else ""))

    def save(self):
        self.path.write_text(json.dumps({"date": self.today, "rows": self.rec}, ensure_ascii=False, indent=0), encoding="utf-8")

    # ---- 推播
    def _msg(self, title, now_s):
        from line_flex import Msg
        return Msg(title, now_s, accent=COLOR)

    def _send(self, m):
        self.log(m.title)
        if self.send:
            try:
                self.send(m)
            except Exception as e:  # noqa: BLE001
                self.log(f"{NAME}推播失敗：{e}")

    def open_msg(self, now):
        go = [(x, self.rec[c]) for c, x in self.rows.items() if self.rec[c].get("open") and not self.rec[c].get("skip")]
        late = (now.hour, now.minute) >= LATE
        m = self._msg(("⏰ 補發 " if late else "") + f"📉 當沖空：{NAME} 今天 {len(go)} 檔", f"{md(self.today)} {now:%H:%M}・開盤後確認")
        m.line("⏰ 已過進場時間，不要追" if late else "程式只推播和記錄，不會下單", color="#DC2626" if late else "#64748B", bold=True)
        for x, r in go:
            fq = (r.get("futOpen") or {}).get(r.get("kind")) or {}
            px = f"限價 {r['futIn']:g}（{r['contract']} 買價；賣價 {fq['ask']:g}）" if r.get("futIn") and fq.get("ask") else \
                f"限價 {r['futIn']:g}（{r['contract']} 買價）" if r.get("futIn") else f"限價：不知道（{r.get('futWhy')}）"
            m.plan(x["name"], x["code"], "空（個股期）", "09:00 開盤", px, "13:30 收盤後", "限價掛個股期當下賣價",
                   f"股票碰到 {x['stop']:g}（昨收 {x['close']:g} +7.5%）", why=f"股票開盤 {r['open']:g}（{(r['open'] / x['close'] - 1) * 100:+.1f}%）", color=COLOR)
        no = [(x, self.rec[c].get("skip") or "還沒開盤") for c, x in self.rows.items() if not self.rec[c].get("open") or self.rec[c].get("skip")]
        if not go:
            m.line("0 檔：名單都不符合開盤條件", color="#64748B")
        if no:
            m.section("不做", f"{len(no)} 檔")
            for x, why in no:
                m.stock(x["name"], x["code"], "", why, color="#64748B")
        m.note("✅ 進場條件：昨天是融券最後回補日、有個股期；今天開盤沒有漲停或跌停")
        return m

    def push_open(self, now):
        self._send(self.open_msg(now))

    def push_stop(self, stops):
        m = self._msg(f"❌ 當沖空停損：{NAME}", f"{stops[0][1]['stopAt'][:5]}・{len(stops)} 檔")
        for x, r in stops:
            m.stock(x["name"], x["code"], f"股票碰到 {x['stop']:g}", f"個股期 {r['futIn']:g} → {r['futStop']:g}" if r.get("futIn") and r.get("futStop") else "個股期：不知道", color="#E5484D")
        self._send(m)

    # ---- 主迴圈
    def loop(self):
        fails = 0
        while True:
            now = datetime.now(TPE)
            hm = (now.hour, now.minute)
            if hm >= (13, 34) or all("closeAt" in r or r.get("skip") for r in self.rec.values()):
                break
            if hm < (9, 0) and len(self.fut) < len(self.rows):   # 期貨商品檔登入後才在背景下載，還沒到就再對一次
                try:
                    self.attach(self.api)
                except Exception as e:  # noqa: BLE001
                    self.log(f"{NAME}契約讀取失敗：{e}")
            if hm >= (9, 0):
                try:
                    self.step(now, self.snap())
                    self.save()
                except Exception as e:  # noqa: BLE001
                    fails += 1
                    if fails <= 5:
                        self.log(f"{NAME}快照失敗：{e}")
            time.sleep(5 if hm < (9, 5) or hm >= (13, 29) else 10)
        self.save()
        self.log(f"{NAME}：盤中紀錄結束，對到個股期 {len(self.fut)}／{len(self.rows)} 檔")


def start(api, today: str, send=None, log=print):
    w = Watch.load(today, send=send, log=log)
    if w is None:
        log(f"{NAME}：今天沒有名單")
        return None
    w.attach(api)
    log(f"{NAME}：盯 {len(w.rows)} 檔，對到個股期 {len(w.fut)} 檔")
    threading.Thread(target=w.loop, daemon=True).start()
    return w


def login():
    import shioaji as sj
    api = sj.Shioaji()
    api.login(api_key=os.environ["SHIOAJI_API_KEY"], secret_key=os.environ["SHIOAJI_SECRET_KEY"], subscribe_trade=False)
    for _ in range(60):
        try:
            if api.Contracts.Stocks["2330"] is not None and list(api.Contracts.Futures.CDF):
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    return api


# ---- 補記
def hms(ts) -> str:
    return datetime.fromtimestamp(int(ts) / 1e9, timezone.utc).strftime("%H:%M:%S")


def add_sec(t: str, n: int) -> str:
    h, m, s = map(int, t.split(":"))
    v = h * 3600 + m * 60 + s + n
    return f"{v // 3600:02d}:{v // 60 % 60:02d}:{v % 60:02d}"


def ticks(api, k, day: str, a: str, b: str) -> list[dict]:
    from shioaji.constant import TicksQueryType
    t = api.ticks(k, day, query_type=TicksQueryType.RangeTime, time_start=a, time_end=b)
    return [{"t": hms(x), "px": float(p), "bid": _num(bi), "ask": _num(ak)} for x, p, bi, ak in zip(t.ts, t.close, t.bid_price, t.ask_price)]


def as_of(rows: list[dict], t: str) -> dict | None:
    """t 當下最後一筆成交附的買賣價"""
    return next((r for r in reversed(rows) if r["t"] <= t), None)


def recover(x: dict, r: dict, fut: dict, stk, get, bars) -> dict:
    """補一檔缺的欄位；get(契約, 起, 迄) → 逐筆，bars(股票) → [(時間, 高)]。盤中已記到的不改"""
    if r.get("skip") or not fut:
        return {**r, "futWhy": r.get("futWhy") or ("" if r.get("skip") else "永豐沒有對到個股期契約")}
    first = next(iter(get(stk, "09:00:00", "09:10:00")), None)
    if not first:
        return {**r, "futWhy": r.get("futWhy") or "補記時拿不到股票逐筆"}
    out = {**r, "backfill": True}
    if "open" not in r:
        out.update(open=first["px"], openAt=first["t"])
        o = first["px"]
        why = "開盤漲停" if o >= x["lu"] - 1e-6 else "開盤跌停" if o <= x["ld"] + 1e-6 else "開盤已超過停損價" if o >= x["stop"] - 1e-6 else None
        if why:
            return {**out, "skip": why}
    if not out.get("futIn"):
        t = add_sec(first["t"], 5)
        for kind in ("std", "mini"):
            q = as_of(get(fut[kind], "08:45:00", t), t) if kind in fut else None
            if q and q["bid"]:
                out.update(kind=kind, futIn=q["bid"], futInAt=q["t"], contract=fut[kind].code + ("（小型）" if kind == "mini" else ""),
                           futOpen={kind: {"code": fut[kind].code, "last": q["px"], "bid": q["bid"], "ask": q["ask"]}})
                out.pop("futWhy", None)
                break
        else:
            return {**out, "futWhy": "開盤當下個股期沒有買價"}
    k = fut[out["kind"]]
    if not out.get("stopAt"):
        hit = next((t for t, h in bars(stk) if h >= x["stop"] - 1e-6), None)   # 永豐 1 分 K 的時間是那一分鐘結束
        if hit:   # 用逐筆找第一次碰到停損價的那一秒（一分鐘內價格可能差很多）
            one = next((r["t"] for r in get(stk, add_sec(hit, -60), add_sec(hit, 60)) if r["px"] >= x["stop"] - 1e-6), hit)
            out["stopAt"] = add_sec(one, 5)
    if out.get("stopAt") and not out.get("futStop"):
        q = as_of(get(k, "08:45:00", out["stopAt"]), out["stopAt"])
        out["futStop"] = q and q["ask"]
    if not out.get("futOut"):
        q = as_of(get(k, "13:00:00", "13:30:10"), "13:30:10")
        out.update(futOut=q and q["ask"], futOutAt=q and q["t"], closeAt="13:30:10")
    if not out.get("futStop" if out.get("stopAt") else "futOut"):
        out["futWhy"] = "補記也沒有個股期賣價"
    return out


def backfill(day: str, dry: bool) -> int:
    doc = _load(OUT, {}) or {}
    rows = [dict(x) for x in (doc.get("lists") or {}).get(day) or []]
    done = {(t["date"], t["code"]) for t in doc.get("trades") or []}
    fl = _load(FILLS, {}) or {}
    rec = (fl.get("rows") or {}) if fl.get("date") == day else {}
    need = [x for x in rows if (day, x["code"]) not in done and not (r := rec.get(x["code"]) or {}).get("skip") and not r.get("backfill")
            and not (r.get("futIn") and (r.get("futStop") if r.get("stopAt") else r.get("futOut")))]
    now = datetime.now(TPE)
    if not need or (day == now.date().isoformat() and (now.hour, now.minute) < (13, 46)):
        print(f"{NAME}：{day} 沒有要補的報價")
        return 0
    api = login()
    w = Watch(need, day)
    w.attach(api)
    get = lambda k, a, b: ticks(api, k, day, a, b)  # noqa: E731

    def bars(k):
        kb = api.kbars(k, start=day, end=day)
        return [(hms(t), float(h)) for t, h in zip(kb.ts, kb.High)]
    for x in need:
        c = x["code"]
        try:
            rec[c] = recover(x, rec.get(c) or {}, w.fut.get(c) or {}, w.stk[c], get, bars)
            print(f"{x['name']} {c}：", json.dumps(rec[c], ensure_ascii=False), flush=True)
        except Exception as e:  # noqa: BLE001
            print(f"{x['name']} {c} 補記失敗：{type(e).__name__} {e}", flush=True)
    if not dry:
        _w(FILLS, {"date": day, "rows": rec})
    api.logout()
    return 0


def check(codes: list[str]) -> int:
    api = login()
    w = Watch([{"code": c, "name": c, "close": 1.0, "stop": 1e9, "lu": 1e9, "ld": 0.0} for c in codes], datetime.now(TPE).date().isoformat())
    w.attach(api)
    sn = w.snap()
    for c in codes:
        s = sn.get(c)
        print(c, "股票", s and (datetime.fromtimestamp(s.ts / 1e9, timezone.utc).isoformat(), s.open, s.high, s.close, s.buy_price, s.sell_price), flush=True)
        for kind, k in w.fut.get(c, {}).items():
            print("  ", kind, k.code, k.name, "到期", k.delivery_date, quote(sn[k.code]) if k.code in sn else "沒有快照", flush=True)
    api.logout()
    return 0


if __name__ == "__main__":
    if sys.argv[1:2] == ["--backfill"]:
        days = [a for a in sys.argv[2:] if not a.startswith("--")]
        rc = backfill(days[0] if days else datetime.now(TPE).date().isoformat(), "--dry-run" in sys.argv)
        sys.stdout.flush()
        os._exit(rc)
    if sys.argv[1:2] == ["--check"]:
        rc = check(sys.argv[2:])
        sys.stdout.flush()
        os._exit(rc)
