#!/usr/bin/env python3
"""
盤中即時資金流（永豐 Shioaji 行情，只訂閱報價、不會下單；金鑰只開「行情／資料＋正式環境」權限）

每個交易日 08:45 由 GitHub Actions 啟動（.github/workflows/flow-live.yml），跑到 13:35：
  1. 用前一個交易日成交金額前 200 名（永豐單一連線訂閱上限 200 檔）訂閱逐筆成交
  2. 每筆成交依內外盤分類：外盤（成交在賣價，主動買）、內盤（成交在買價，主動賣），累計金額
     中途才開始訂閱的股票，用永豐提供的累計外盤／內盤張數 × 均價補回之前的部分
  3. 每 60 秒按產業彙整「外盤 − 內盤」＝主動買賣淨額，連同每 15 分鐘切片，寫成 flow.json 推到 live 分支（網頁每分鐘讀）
  4. 收盤後把當天完整結果存到 main 的 data/flow/YYYY-MM-DD.json
  13:30 收盤集合競價不是主動買賣，不算進外盤／內盤（另記 auc）；沒有內外盤標記的成交另記 unk
  09:15 另存各股外盤／內盤快照 snap915（台指期「權值股內外盤懸殊 → 突破盤」研究用）
  盤後驗證：scripts/validate_flow.py 用永豐逐筆完整資料（orderflow_ticks.py）重算對照，結果在 data/flow/validation.json
用法：python scripts/flow_live.py [--until 13:35] [--interval 60] [--no-push]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
TPE = timezone(timedelta(hours=8))
TOP = 200
SLICE_MIN = 15
LIVE_DIR = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "flow-live"


BOOT_FAILS: list[str] = []   # 啟動時「沒啟動」的模組（12/30 融券回補放空缺 numpy 沒啟動，只留一行 log）
BOOT_FAIL_FILE = Path("/tmp/flow_boot_fail.txt")   # workflow 最後一步讀它，有內容就把工作標成失敗


def log(*a):
    msg = " ".join(str(x) for x in a)
    print(f"[{datetime.now(TPE):%H:%M:%S}]", msg, flush=True)
    if "沒啟動" in msg and not msg.startswith("快照計數"):   # 快照計數只是記錄用
        BOOT_FAILS.append(msg)
        try:
            BOOT_FAIL_FILE.write_text("\n".join(BOOT_FAILS), encoding="utf-8")
        except OSError:
            pass


def universe(extra=()):
    """前一天成交金額前 TOP 名；extra（早盤力竭反轉候選）一定要訂閱，擠掉成交金額最小的"""
    daily = sorted((DATA / "daily").glob("20*.json"))
    q = json.loads(daily[-1].read_text(encoding="utf-8"))["q"]
    codes = sorted((c for c in q if len(c) == 4 and c.isdigit() and c[0] != "0" and q[c][8]), key=lambda c: -q[c][8])
    total = sum(q[c][8] for c in codes)
    top = codes[:TOP]
    add = [c for c in extra if c in q and c not in top]
    if add:
        top = codes[:TOP - len(add)] + add
    sec = {}
    for name, rows in (json.loads((DATA / "sector-stocks.json").read_text(encoding="utf-8")).get("data") or {}).items():
        for r in rows:
            sec.setdefault(r["code"], name)
    cover = sum(q[c][8] for c in top) / total if total else None
    universe.natural = [c for c in top if c not in add]   # 成交金額自然排進前 TOP 名的（不含為策略加訂的）
    return top, {c: q[c][0] for c in top}, {c: sec.get(c, "其他") for c in top}, cover


class Flow:
    def __init__(self, names, sectors):
        self.names, self.sectors = names, sectors
        self.lock = threading.Lock()
        self.s: dict[str, dict] = {}
        self.slices: list[tuple[str, dict]] = []  # (切片開始時間, 各產業截至切片結束的累計淨額)
        self.votes = {True: 0, False: 0}  # True＝trade_ask_vol_sum 是外盤
        self.ex = None   # 早盤力竭反轉偵測（exhaust_live.Exhaust）
        self.lu = None   # 漲停隔日黑K 開盤即時通知（limitup_live.LimitupLive）
        self.dto = None  # 85g／高當沖比／空族群弱勢 開盤即時通知（dt_open_live.OpenWatch）
        self.pre = None  # 開盤前試撮判斷：恐慌開盤、連跌開低（preopen_live.PreopenLive）
        self.nh = None   # 大型低當沖比新高（試行）盤中停損（nh_lowdt_live.StopWatch）
        self.v1x = None  # 當沖比暴增等力竭（dt50_intraday.V1XWatch）
        self.wap = None  # 疑似投信連續賣（wap_live.WapWatch）：每 5 分鐘主動買賣金額，11:30 推參考名單
        self.feeds: list = []   # 其他只靠快照的盤中推播（股性黑K、隔夜強日內弱／人氣王收紅、新進場規則）：逐筆也餵一份，快照斷了停損照判斷（2027-01-02）
        self.sampled: set = set()   # 改成取樣的股票：用累計外盤／內盤張數×均價，不逐筆累加（SAMPLE）
        self.fresh: set = set()     # 這一輪取樣有收到的

    def on_tick(self, _exchange, t):
        if getattr(t, "intraday_odd", False):
            return  # 盤中零股不算
        sim = bool(getattr(t, "simtrade", False))
        if self.pre is not None:   # 開盤前試撮判斷（preopen_live）：試撮 tick 也要
            try:
                self.pre.feed(t.code, t.datetime, float(t.close or 0), sim)
            except Exception:  # noqa: BLE001
                pass
        if sim:
            return  # 試撮不算成交
        code = t.code
        if self.ex is not None:
            try:
                self.ex.feed(code, t.datetime, float(t.close or 0))
            except Exception:  # noqa: BLE001
                pass
        if self.v1x is not None:
            try:
                self.v1x.feed(code, t.datetime, float(t.close or 0))
            except Exception:  # noqa: BLE001
                pass
        if self.wap is not None:
            try:
                self.wap.feed(code, t.datetime, int(t.tick_type or 0), float(t.amount or 0), float(t.close or 0), float(t.pct_chg or 0))
            except Exception:  # noqa: BLE001
                pass
        if self.nh is not None:
            try:
                self.nh.feed(code, t.datetime, float(t.close or 0))
            except Exception:  # noqa: BLE001
                pass
        if self.lu is not None:
            try:
                self.lu.feed(code, t.datetime, float(t.close or 0))
            except Exception:  # noqa: BLE001
                pass
        if self.dto is not None:
            try:
                self.dto.feed(code, t.datetime, float(t.close or 0))
            except Exception:  # noqa: BLE001
                pass
        for w in self.feeds:
            try:
                w.feed(code, t.datetime, float(t.close or 0))
            except Exception:  # noqa: BLE001
                pass
        TICKS.put(t)
        if self.pre is not None:
            try:
                self.pre.feed_val(code, float(t.amount or 0))
            except Exception:  # noqa: BLE001
                pass
        v = float(t.volume or 0)
        ask, bid = float(getattr(t, "trade_ask_vol_sum", 0) or 0), float(getattr(t, "trade_bid_vol_sum", 0) or 0)
        if code in self.sampled:   # 取樣：整天累計張數 × 均價（第一筆就是累計，不扣）
            if t.datetime.hour * 60 + t.datetime.minute >= 13 * 60 + 30:
                return
            with self.lock:
                self.s[code] = {"out": 0.0, "in": 0.0, "a0": ask, "b0": bid, "avg": float(t.avg_price or t.close or 0),
                                "close": float(t.close), "chg": float(t.pct_chg or 0), "amt": float(t.total_amount or 0), "ts": t.datetime.strftime("%H:%M:%S")}
                self.fresh.add(code)
            return
        with self.lock:
            st = self.s.get(code)
            if st is None:
                # 第一次收到：記下累計的兩個方向張數（扣掉這一筆）與均價，訂閱前那段之後依判定的對應換算成金額
                avg = float(t.avg_price or t.close or 0)
                st = self.s[code] = {"out": 0.0, "in": 0.0, "a0": ask, "b0": bid, "avg": avg, "first": True}
            else:
                # 用逐筆成交校正：外盤成交（tick_type=1）時哪個累計欄位增加，那個欄位就是外盤
                if v and t.tick_type in (1, 2):
                    da, db = ask - st.get("pa", ask), bid - st.get("pb", bid)
                    if (da > 0) != (db > 0):
                        self.votes[(t.tick_type == 1) == (da > 0)] += 1
            st["pa"], st["pb"] = ask, bid
            amt = float(t.amount or 0)
            tm = t.datetime
            if tm.hour * 60 + tm.minute >= 13 * 60 + 30:   # 收盤集合競價：不是主動買賣
                st["auc"] = st.get("auc", 0.0) + amt
            elif t.tick_type == 1:
                st["out"] += amt
            elif t.tick_type == 2:
                st["in"] += amt
            else:
                st["unk"] = st.get("unk", 0.0) + amt
            if st.pop("first", False):  # 第一筆已含在累計張數裡，基準扣掉它
                if t.tick_type == 1:
                    st["sub"] = v
                elif t.tick_type == 2:
                    st["subin"] = v
            st.update(close=float(t.close), chg=float(t.pct_chg or 0), amt=float(t.total_amount or 0), ts=t.datetime.strftime("%H:%M:%S"))

    def base(self, st):
        """訂閱前那段的外盤、內盤金額（依校正結果決定 trade_ask_vol_sum 是外盤還是內盤）"""
        ask_is_out = self.votes[True] >= self.votes[False]
        o0, i0 = (st["a0"], st["b0"]) if ask_is_out else (st["b0"], st["a0"])
        o0 -= st.get("sub", 0)
        i0 -= st.get("subin", 0)
        return max(o0, 0) * 1000 * st["avg"], max(i0, 0) * 1000 * st["avg"]

    def totals(self, st):
        bo, bi = self.base(st)
        return st["out"] + bo, st["in"] + bi

    def by_sector(self):
        out: dict[str, dict] = {}
        for code, st in self.s.items():
            g = out.setdefault(self.sectors[code], {"out": 0.0, "in": 0.0, "amt": 0.0, "n": 0})
            o, i = self.totals(st)
            g["out"] += o
            g["in"] += i
            g["amt"] += st.get("amt", 0)
            g["n"] += 1
        return out

    def snapshot(self, cover, status):
        with self.lock:
            secs = self.by_sector()
            stocks = []
            for c, st in self.s.items():
                o, i = self.totals(st)
                stocks.append({"code": c, "name": self.names[c], "sector": self.sectors[c], "close": st.get("close"), "chg": round(st.get("chg", 0), 2),
                               "amt": round(st.get("amt", 0) / 1e8, 2), "out": round(o / 1e8, 2), "in": round(i / 1e8, 2), "net": round((o - i) / 1e8, 2),
                               "auc": round(st.get("auc", 0) / 1e8, 2), "unk": round(st.get("unk", 0) / 1e8, 2)})
            votes = dict(self.votes)
            slices = list(self.slices)
        labels = [s[0] for s in slices]
        sectors = []
        for name, g in secs.items():
            cum = [s[1].get(name, 0.0) for s in slices]
            sl = [round((cum[i] - (cum[i - 1] if i else 0)) / 1e8, 2) for i in range(len(cum))]
            sectors.append({"name": name, "net": round((g["out"] - g["in"]) / 1e8, 2), "out": round(g["out"] / 1e8, 2), "in": round(g["in"] / 1e8, 2),
                            "amt": round(g["amt"] / 1e8, 2), "n": g["n"], "slices": sl})
        sectors.sort(key=lambda x: -x["net"])
        stocks.sort(key=lambda x: -x["net"])
        tot_out, tot_in = sum(g["out"] for g in secs.values()), sum(g["in"] for g in secs.values())
        return {"v": 2, "updatedAt": datetime.now(TPE).isoformat(timespec="seconds"), "date": datetime.now(TPE).date().isoformat(), "status": status,
                "n": len(stocks), "cover": round(cover * 100, 1) if cover else None, "sliceMin": SLICE_MIN, "slices": labels,
                "total": {"net": round((tot_out - tot_in) / 1e8, 2), "out": round(tot_out / 1e8, 2), "in": round(tot_in / 1e8, 2)},
                "calib": {"askIsOut": votes[True], "askIsIn": votes[False]}, "sectors": sectors, "stocks": stocks,
                "snap915": getattr(self, "snap915", None), "preopen": self.pre.record() if self.pre is not None else None}

    def close_slice(self, label):
        with self.lock:
            self.slices.append((label, {k: v["out"] - v["in"] for k, v in self.by_sector().items()}))
            if label == "09:00":
                # 09:15 各股外盤／內盤（億）快照：研究「權值股內外盤懸殊 → 突破盤」用（09:15 台指期規則判斷的同一時間）
                self.snap915 = {c: [round(o / 1e8, 3), round(i / 1e8, 3)] for c, st in self.s.items() for o, i in [self.totals(st)]}


def publish(doc, push: bool):
    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    (LIVE_DIR / "flow.json").write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if not push:
        return
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        return
    g = ["git", "-C", str(LIVE_DIR)]
    if not (LIVE_DIR / ".git").exists():
        subprocess.run(g + ["init", "-q", "-b", "live"], check=True)
        subprocess.run(g + ["config", "user.name", "github-actions[bot]"], check=True)
        subprocess.run(g + ["config", "user.email", "github-actions[bot]@users.noreply.github.com"], check=True)
    # live 分支只留一個 commit（每次覆蓋），不讓 repo 越長越大
    subprocess.run(g + ["checkout", "-q", "--orphan", "tmp"], capture_output=True)
    subprocess.run(g + ["add", "flow.json"], check=True)
    subprocess.run(g + ["commit", "-q", "-m", f"flow {doc['updatedAt']}"], capture_output=True)
    r = subprocess.run(g + ["push", "-q", "-f", f"https://x-access-token:{token}@github.com/{repo}.git", "HEAD:live"], capture_output=True, text=True)
    if r.returncode:
        log("推送 live 分支失敗：", r.stderr.strip()[-200:])
    subprocess.run(g + ["branch", "-D", "live"], capture_output=True)
    subprocess.run(g + ["branch", "-m", "live"], capture_output=True)


class TickCache:
    """每檔最後一筆逐筆（TickSTKv1 帶當天開高低、累計量和金額）。永豐流量用完時快照回空值、逐筆照收（12/29～12/31 實測），
    快照少回的股票就用這裡的最後一筆代替；還沒訂閱的，訂閱起來，下一筆成交就有（2027-01-02）"""
    MAX_SUBS = 190   # 永豐一個連線最多約 200 檔逐筆訂閱

    def __init__(self):
        self.last: dict = {}
        self.lock = threading.Lock()
        self.shed = None       # Shed：現在訂閱中的股票（shed.on）
        self.extra: set = set()   # 因為快照斷了才加訂的股票（停訂時要留）
        self.used = 0          # 用逐筆代替快照的檔次
        self.warned = None
        self.send = None

    def put(self, t):
        with self.lock:
            self.last[t.code] = t

    def fill(self, api, asked: list, got: list):
        """快照沒回的股票用逐筆補；回傳補上的假快照"""
        have = {getattr(s, "code", None) for s in got}
        miss = [k for k in asked if getattr(k, "code", None) and k.code not in have]
        if not miss or self.shed is None:
            return []
        out, need = [], []
        with self.lock:
            for k in miss:
                t = self.last.get(k.code)
                if t is not None and k.code in self.shed.on:
                    out.append(_tick_snap(t))
                elif k.code not in self.shed.on:
                    need.append(k)
        room = self.MAX_SUBS - len(self.shed.on)
        added = []
        for k in need[:max(room, 0)]:
            try:
                api.subscribe(k, quote_type=self.shed.sj.QuoteType.Tick, version=self.shed.sj.QuoteVersion.v1)
                self.shed.on.add(k.code)
                self.extra.add(k.code)
                added.append(k.code)
            except Exception:  # noqa: BLE001
                pass
        self.used += len(out)
        if self.warned is None:
            self.warned = datetime.now(TPE).strftime("%H:%M")
            log(f"快照少回 {len(miss)} 檔（永豐流量可能用完）：改用逐筆 {len(out)} 檔、加訂 {len(added)} 檔" + (f"、訂不下 {len(need) - len(added)} 檔" if len(need) > len(added) else ""))
            if self.send:
                try:
                    from line_flex import Msg
                    m = Msg("⚠️ 永豐快照斷了，改用逐筆報價", f"{datetime.now(TPE):%m/%d %H:%M}", accent="#DC2626")
                    m.line("流量可能用完：快照回空值。盤中推播、停損、13:15 判斷改用逐筆成交價；原本沒訂閱的股票要等下一筆成交才有價（可能晚幾秒到幾分鐘）。"
                           "買一賣一拿不到。請自己再看一下部位", color="#DC2626")
                    if len(need) > len(added):
                        m.line(f"逐筆訂閱滿了，有 {len(need) - len(added)} 檔拿不到報價", color="#DC2626")
                    self.send(m)
                except Exception as e:  # noqa: BLE001
                    log(f"快照斷線通知推播失敗：{e}")
        return out


def _tick_snap(t):
    from types import SimpleNamespace
    tm = t.datetime
    ts = int(datetime(tm.year, tm.month, tm.day, tm.hour, tm.minute, tm.second, tzinfo=timezone.utc).timestamp() * 1e9)   # 永豐快照 ts 是把台灣時間當 UTC
    g = lambda n: float(getattr(t, n, 0) or 0)  # noqa: E731
    return SimpleNamespace(code=t.code, ts=ts, open=g("open"), close=g("close"), high=g("high"), low=g("low"),
                           total_volume=g("total_volume"), total_amount=g("total_amount"), volume=g("volume"),
                           buy_price=0.0, sell_price=0.0, buy_volume=0.0, sell_volume=0.0, fromTick=True)


TICKS = TickCache()


class SnapMeter:
    """永豐行情流量：記本程式各檔案叫了幾次快照／K 線／ticks、共幾檔，每 5 分鐘連同總用量寫進 log。
    流量每天下午約 14 點重置，上限約 524 MB，盤中曾用爆；12/30 收盤後還找不到每 5 分鐘 21 MB 的來源，所以每 5 分鐘都記。
    12/30 包 api.snapshots 失敗（實例屬性唯讀，AttributeError）→ 改包類別方法"""

    def __init__(self, api):
        self.api, self.n, self.last, self.left = api, {}, None, None
        cls = type(api)
        for name in ("snapshots", "kbars", "ticks"):
            try:
                raw = getattr(cls, name)

                def wrap(self_api, *a, _raw=raw, _name=name, **kw):
                    f = sys._getframe(1).f_code.co_filename.rsplit("/", 1)[-1].removesuffix(".py")
                    c = self.n.setdefault((_name, f), [0, 0])
                    c[0] += 1
                    arg = a[0] if a else kw.get("contracts", kw.get("contract"))
                    c[1] += len(arg) if isinstance(arg, (list, tuple)) else 1
                    r = _raw(self_api, *a, **kw)
                    if _name == "snapshots" and isinstance(arg, (list, tuple)) and arg and not r:   # 流量用完時整批回空值；少幾檔（暫停交易等）不算
                        try:   # 流量用完：快照少回的用逐筆補（TickCache）
                            r = list(r or []) + TICKS.fill(self_api, list(arg), list(r or []))
                        except Exception as e:  # noqa: BLE001
                            print(f"[{datetime.now(TPE):%H:%M:%S}] 逐筆代替快照失敗：{e}", flush=True)
                    return r

                setattr(cls, name, wrap)
            except Exception as e:  # noqa: BLE001  包不起來就只記總用量
                print(f"[{datetime.now(TPE):%H:%M:%S}] 流量計數（{name}）包不起來：{type(e).__name__}", flush=True)

    def report(self, now, force=False):
        if not force and self.last and (now - self.last).total_seconds() < 5 * 60:
            return
        self.last = now
        try:
            u = self.api.usage()
            self.left = u.remaining_bytes / 1e6
            mb = f"已用 {u.bytes / 1e6:.1f} MB，剩 {u.remaining_bytes / 1e6:.0f} MB，連線 {getattr(u, 'connections', '?')}"
        except Exception as e:  # noqa: BLE001
            mb = f"讀不到（{type(e).__name__}）"
        per = "、".join(f"{k[1]} {k[0]} {v[0]} 次 {v[1]} 檔" for k, v in sorted(self.n.items(), key=lambda t: -t[1][1]))
        log(f"永豐流量：{mb}；本程式累計 {per or '0 次'}")


# 省流量日（2026-12-30 coordinator 依推薦選定，只停 12/31 一天；使用者回來可改）：09:00 起只訂推播、停損、進場要用的股票，
# 資金流向頁和疑似投信 11:30 名單當天停。12/30 盤中光逐筆就用了約 617 MB，上限 524 MB。
LEAN_DAYS = {"2026-12-31": "今天省永豐行情流量，只訂推播和停損要用的股票，資金流向不更新"}
SHED_MB, WAP_DROP_MB = 420, 120   # 剩不到 420 MB 開始停訂（12/29 盤中用了約 745 MB，上限只有 524 MB）；剩不到 120 MB 連疑似投信股池也停（快照要留給模擬單進場、量價齊揚、13:15／13:20 判斷）
WAP_END, ENTRY_END = (11, 30), (9, 47)   # 09:47 以後當沖都進場完了：只留有部位（還沒停損）的逐筆


def active_codes(w) -> set:
    """監控程式裡還需要逐筆的股票：有部位、還沒停損的；看不出來就全部"""
    go, fired = getattr(w, "go", None), getattr(w, "fired", None)
    if isinstance(go, dict):
        st = getattr(w, "stopped", set())
        return {k[1] if isinstance(k, tuple) else k for k in go if k not in st}
    if isinstance(fired, dict):
        st = getattr(w, "stopped", set())
        return {c for c in fired if c not in st}
    return set(w.codes())


# 資金流向「每 5 分鐘短暫訂閱」（使用者 12/29：改成 5 分鐘更新一次；12/31 實測短暫訂閱第一筆就帶當天累計外盤＋內盤）
#   on＝True：from 之後，只給資金流向用的股票（推播、停損、疑似投信股池以外）改成每 every 分鐘訂閱 secs 秒、拿到累計就退訂；
#   推播和停損要盯的照舊連續訂閱。13:25 後不再取樣（13:30 收盤集合競價不算主動買賣）。2026-12-31 使用者在決定卡選「改成每 5 分鐘（加開關）」，1/4 起開。
SAMPLE = {"on": True, "from": (9, 16), "every": 5, "secs": 15, "last": (13, 25)}


class Sampler(threading.Thread):
    def __init__(self, api, sj, flow, shed, keep_fn, codes):
        super().__init__(daemon=True)
        self.api, self.sj, self.flow, self.shed, self.keep_fn, self.codes = api, sj, flow, shed, keep_fn, list(codes)
        self.rounds, self.got = 0, []

    def _sub(self, c, on: bool):
        k = self.api.Contracts.Stocks[c]
        (self.api.subscribe if on else self.api.unsubscribe)(k, quote_type=self.sj.QuoteType.Tick, version=self.sj.QuoteVersion.v1)

    def run(self):
        try:
            self._run()
        except Exception as e:  # noqa: BLE001
            log(f"資金流向取樣停了：{e}")

    def _run(self):
        start = datetime.now(TPE).replace(hour=SAMPLE["from"][0], minute=SAMPLE["from"][1], second=0, microsecond=0)
        while datetime.now(TPE) < start:
            time.sleep(5)
        now = datetime.now(TPE)
        keep = set(self.keep_fn(now, 1e9))
        drop = sorted(self.shed.on - keep)
        for c in drop:   # 只給資金流向用的：改成取樣
            try:
                self._sub(c, False)
            except Exception:  # noqa: BLE001
                pass
            self.shed.on.discard(c)
        log(f"資金流向改成每 {SAMPLE['every']} 分鐘取樣：{len(drop)} 檔停連續訂閱，留 {len(self.shed.on)} 檔給推播")
        last = now.replace(hour=SAMPLE["last"][0], minute=SAMPLE["last"][1])
        while True:
            now = datetime.now(TPE)
            if now > last:
                return
            todo = [c for c in self.codes if c not in self.shed.on]
            with self.flow.lock:
                self.flow.sampled |= set(todo)
                self.flow.fresh = set()
            for c in todo:
                try:
                    self._sub(c, True)
                except Exception:  # noqa: BLE001
                    pass
            time.sleep(SAMPLE["secs"])
            for c in todo:
                if c not in self.shed.on:
                    try:
                        self._sub(c, False)
                    except Exception:  # noqa: BLE001
                        pass
            self.rounds += 1
            self.got.append((now.strftime("%H:%M"), len(self.flow.fresh & set(todo)), len(todo)))
            if self.rounds % 6 == 1:
                log(f"資金流向取樣 {now:%H:%M}：{len(self.flow.fresh & set(todo))}／{len(todo)} 檔有成交")
            nxt = (now + timedelta(minutes=SAMPLE["every"])).replace(second=0, microsecond=0)
            nxt = nxt.replace(minute=nxt.minute - nxt.minute % SAMPLE["every"])
            while datetime.now(TPE) < nxt:
                time.sleep(1)


class Shed:
    """永豐流量快用完時，停掉「只給資金流向頁用」的逐筆訂閱。推播要用的（停損、力竭、開盤推播、疑似投信 11:30 前的股池）照留。
    流量用完時快照只回空值（12/29 10:37 起快照全斷，量價齊揚 13:15、動能輪動 13:20 都沒做到）；逐筆是主要用量（推測：快照 4,000 檔次 < 0.1 MB）"""

    def __init__(self, api, sj, codes, keep_fn, send=None):
        self.api, self.sj, self.on, self.keep_fn, self.send = api, sj, set(codes), keep_fn, send
        self.at = None

    def check(self, now, left, why=None):
        if left is None or left >= SHED_MB:
            return
        keep = set(self.keep_fn(now, left))
        drop = sorted(self.on - keep)
        if not drop:
            return
        first = self.at is None
        self.at = self.at or now.strftime("%H:%M")
        bad = 0
        for c in drop:
            try:
                self.api.unsubscribe(self.api.Contracts.Stocks[c], quote_type=self.sj.QuoteType.Tick, version=self.sj.QuoteVersion.v1)
            except Exception:  # noqa: BLE001
                bad += 1
            self.on.discard(c)
        log(f"{why or f'永豐流量剩 {left:.0f} MB'}：停訂 {len(drop)} 檔逐筆（失敗 {bad}），留 {len(self.on)} 檔給推播")
        if first and self.send:
            try:
                from line_flex import Msg
                if why:
                    m = Msg("ℹ️ 今天省永豐行情流量", f"{now:%m/%d %H:%M}", accent="#64748B")
                    m.line(f"{why}：停訂 {len(drop)} 檔逐筆，留推播要盯的 {len(self.on)} 檔；09:47 後只留有部位的。"
                           "停損、開盤推播、13:15 判斷照常；疑似投信 11:30 今天不出名單", color="#DC2626")
                    self.send(m)
                    return
                m = Msg("⚠️ 永豐行情流量快用完", f"{now:%m/%d %H:%M}", accent="#64748B")
                m.line(f"剩 {left:.0f} MB（上限約 524 MB，每天下午約 14 點重置）→ 資金流向頁停掉 {len(drop)} 檔逐筆，"
                       f"只留推播要盯的 {len(self.on)} 檔；停損、盤中推播照常，資金流向 {self.at} 以後只算留下的股票"
                       f"；09:47 後只留有部位的，剩不到 {WAP_DROP_MB} MB 時疑似投信 11:30 名單也停", color="#DC2626")
                self.send(m)
            except Exception as e:  # noqa: BLE001
                log(f"流量通知推播失敗：{e}")


def fast_wait(sec: float, watch: list, clock=lambda: datetime.now(TPE), sleep=time.sleep):
    """等 sec 秒；08:59～09:08 改成每 3 秒看一次進場（09:01 晚一分鐘每筆就少約 0.08%）。
    快到 09:01、09:05 時先不回主迴圈，免得卡在 git 推送或其他快照"""
    end = clock() + timedelta(seconds=sec)
    while True:
        now = clock()
        hms = (now.hour, now.minute, now.second)
        hold = (9, 0, 35) <= hms < (9, 1, 12) or (9, 4, 50) <= hms < (9, 5, 12)
        if now >= end and not hold:
            return
        if not (8, 59) <= hms < (9, 8):
            sleep(max(min((end - now).total_seconds(), 60), 0.1) if now.hour != 8 or now.minute < 58 else max(min((end - now).total_seconds(), 5), 0.1))
            continue
        for name, w in watch if hms >= (9, 0, 45) else []:
            try:
                w.check(clock())
            except Exception as e:  # noqa: BLE001
                log(f"{name}檢查失敗：{e}")
        sleep(3 if hms >= (9, 0, 45) else 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default="13:35")
    ap.add_argument("--interval", type=int, default=60)
    ap.add_argument("--no-push", action="store_true")
    a = ap.parse_args()
    today = datetime.now(TPE).date()
    hol = set(json.loads((DATA / "calendar.json").read_text(encoding="utf-8")).get("holidays", [])) if (DATA / "calendar.json").exists() else set()
    if today.weekday() >= 5 or today.isoformat() in hol:
        log("今天休市")
        return 0
    if datetime.now(TPE).hour < 8:
        # GitHub 備援排程有時延遲一整天（2026/12/3 06:02 才跑前一天 08:41 的排程）：太早啟動會撞到 6 小時上限、
        # 而且同組排隊會擋住 08:40 的正規觸發 → 直接結束，交給 08:40 那次
        log("08:00 前啟動（延遲的排程），不跑，交給 08:40 的正規觸發")
        return 0
    hh, mm = map(int, a.until.split(":"))
    if datetime.now(TPE) >= datetime.now(TPE).replace(hour=hh, minute=mm, second=0, microsecond=0):
        log("已經收盤，不啟動（避免排隊中的重複執行覆蓋今天的結果）")
        return 0
    import shioaji as sj

    ex = None
    sys.path.insert(0, str(ROOT / "scripts"))
    send = None
    try:
        if os.environ.get("LINE_CHANNEL_TOKEN") or os.environ.get("TELEGRAM_BOT_TOKEN"):
            import notify
            send = notify.send_telegram   # 盤中即時訊號只發 Telegram（LINE 額度留給每日固定推播）
    except Exception as e:  # noqa: BLE001
        log(f"推播模組載入失敗：{e}")
    try:
        import exhaust_live
        ex = exhaust_live.Exhaust.load(ROOT / "public" / "data" / "exhaust.json", today.isoformat(), send=send, log=log,
                                       record=DATA / "strategy" / "exhaust_fills.json")
        log(f"早盤力竭反轉：偵測 {len(ex.codes())} 檔" if ex else "早盤力竭反轉：沒有今天的候選（public/data/exhaust.json）")
    except Exception as e:  # noqa: BLE001
        log(f"早盤力竭反轉偵測沒啟動：{e}")
    lu = None
    try:
        import limitup_live
        lu = limitup_live.LimitupLive.load(DATA / "strategy" / "limitup_lock.json", today.isoformat(), send=send, log=log)
        try:
            _lk = json.loads((DATA / "strategy" / "limitup_lock.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _lk = {}
        if lu is None and _lk.get("next") == today.isoformat() and not _lk.get("ready"):   # 前一晚分點缺太多（ready=false）：08:25 85g 早盤會重抓 → 08:52 前每分鐘從 main 重讀（2026-12-30 富邦分點 410；模擬單 PR 796 同樣做法）
            import subprocess
            import tempfile
            while lu is None and (datetime.now(TPE).hour, datetime.now(TPE).minute) < (8, 52):
                try:
                    subprocess.run(["git", "-C", str(ROOT), "fetch", "-q", "origin", "main"], timeout=20, check=True)
                    raw = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:data/strategy/limitup_lock.json"],
                                         capture_output=True, text=True, encoding="utf-8", timeout=20, check=True).stdout
                    with tempfile.TemporaryDirectory() as tdir:
                        tp = Path(tdir) / "limitup_lock.json"
                        tp.write_text(raw, encoding="utf-8")
                        lu = limitup_live.LimitupLive.load(tp, today.isoformat(), send=send, log=log)
                    if lu is not None:
                        log("漲停隔日黑K：從 main 讀到早上重抓好的名單")
                        break
                except Exception as e:  # noqa: BLE001
                    log(f"漲停隔日黑K 重讀 main 失敗：{e}")
                time.sleep(60)
        log(f"漲停隔日黑K：開盤判斷 {len(lu.codes())} 檔" if lu else "漲停隔日黑K：沒有今天的候選（data/strategy/limitup_lock.json）")
    except Exception as e:  # noqa: BLE001
        log(f"漲停隔日黑K 開盤通知沒啟動：{e}")
    dto = None
    try:   # 85g、高當沖比、空族群弱勢：開盤後推今日標的＋停損（2026-12-23 使用者要所有當沖策略都即時推）
        import dt_open_live
        dto = dt_open_live.OpenWatch.load(DATA / "strategy" / "dt_morning.json", today.isoformat(), send=send, log=log,
                                          record=DATA / "strategy" / "dtopen_fills.json")   # 每日復盤用（2026-12-30）
        log(f"當沖開盤推播：盯 {len(dto.codes())} 檔")
    except Exception as e:  # noqa: BLE001
        log(f"當沖開盤推播沒啟動：{e}")
    bko = None
    try:   # 試行（紙上）：股性黑K、弱勢股急漲 09:05 推今日標的＋停損，進場價記 data/strategy/blackk2_fills.json（2026-12-25 使用者要試行）
        import dt_open_live
        bko = dt_open_live.OpenWatch.load(DATA / "strategy" / "blackk2_today.json", today.isoformat(), send=send, log=log,
                                          strats=dt_open_live.TRIAL, record=DATA / "strategy" / "blackk2_fills.json")
        bko.path = None   # 前一晚就有名單，不用重抓
        log(f"股性黑K／弱勢股急漲試行：盯 {len(bko.codes())} 檔")
    except Exception as e:  # noqa: BLE001
        log(f"股性黑K／弱勢股急漲試行沒啟動：{e}")
    d50 = v1x = None
    try:   # 2026-12-27 使用者上線（只推播、不下單）：隔夜強日內弱、人氣王收紅 09:01 推定案、09:05 放空、碰停損推；當沖比暴增等力竭（09:45 前）即時推
        import dt_open_live
        import dt50_intraday
        rec = DATA / "strategy" / "dt50_fills.json"
        d50 = dt_open_live.OpenWatch.load(DATA / "strategy" / "dt50_today.json", today.isoformat(), send=send, log=log, strats=dt_open_live.DT50, record=rec)
        d50.path = None
        v1x = dt50_intraday.V1XWatch.load(DATA / "strategy" / "dt50_today.json", today.isoformat(), send=send, log=log, record=rec)
        log(f"隔夜強日內弱／人氣王收紅：盯 {len(d50.codes())} 檔；當沖比暴增：" + (f"盯 {len(v1x.codes())} 檔" if v1x else "今天沒有名單"))
    except Exception as e:  # noqa: BLE001
        log(f"隔夜強日內弱／人氣王收紅／當沖比暴增沒啟動：{e}")
    new = []
    try:   # 2026-12-27 使用者換新進場規則（只推播、不下單）：隔夜強日內弱 09:01、85g 09:05，都看進場分數；舊版 d50／dto 照樣記、不推
        import entry_new_live
        new = entry_new_live.load(DATA, today.isoformat(), send=send, log=log)
        if lu is not None:
            lu.record = lambda k, now, go: new[0]._record(k, now, go)   # 漲停隔日黑K 做的也記同一份
    except Exception as e:  # noqa: BLE001
        log(f"新進場規則沒啟動：{e}")
        try:   # 換舊規則推，不要整天沒有
            for S, ks in ((dt_open_live.STRATS, "g85"), (dt_open_live.DT50, "H1")):
                S[ks]["push"] = True
        except Exception as e2:  # noqa: BLE001
            log(f"舊規則也接不上：{e2}")
    ovn = None
    try:   # 2026-12-27 使用者上線（只推播、不下單）：鎖漲停打開低接（隔日沖）09:01 推溢價開關；開著每分鐘看股池快照，觸發即時推買
        import ovndip_intraday
        ovn = ovndip_intraday.OvnWatch.load(DATA / "strategy" / "ovndip_today.json", today.isoformat(), send=send, log=log,
                                            record=DATA / "strategy" / "ovndip_fills.json")
        log(f"鎖漲停打開低接：股池 {len(ovn.pool)} 檔" if ovn else "鎖漲停打開低接：沒有今天的股池（data/strategy/ovndip_today.json）")
    except Exception as e:  # noqa: BLE001
        log(f"鎖漲停打開低接沒啟動：{e}")
    mc = None
    try:   # 連跌開低（開盤前掛單版）昨晚名單：開盤前試撮檢查要訂閱
        mc = json.loads((DATA / "strategy" / "margincall_pre.json").read_text(encoding="utf-8"))
        if mc.get("next") != today.isoformat():
            mc = None
    except (OSError, ValueError):
        mc = None
    mc_codes = [x["code"] for x in (mc or {}).get("cand") or []]
    nh = None
    try:
        import nh_lowdt_live
        nh = nh_lowdt_live.StopWatch.load(today.isoformat(), send=send, log=log)
        log(f"大型低當沖比新高停損監控：{len(nh.codes())} 檔" if nh else "大型低當沖比新高：沒有持倉或今天要買的")
    except Exception as e:  # noqa: BLE001
        log(f"大型低當沖比新高停損監控沒啟動：{e}")
    codes, names, sectors, cover = universe((ex.codes() if ex else []) + (lu.codes() if lu else []) + (dto.codes() if dto else []) + (bko.codes() if bko else []) + (d50.codes() if d50 else []) + (v1x.codes() if v1x else []) + mc_codes + (nh.codes() if nh else []))
    log(f"訂閱成交金額前 {len(codes)} 名，約占全市場成交 {cover * 100:.0f}%")
    flow = Flow(names, sectors)
    flow.ex = ex
    flow.lu = lu
    flow.dto = dto
    flow.nh = nh
    flow.v1x = v1x
    wap = None
    try:
        import wap_live
        wap = wap_live.WapWatch.load(send=send, log=log)
        miss = [c for c in (wap.codes if wap else []) if c not in names]
        log(f"疑似投信連續賣：股池 {len(wap.codes)} 檔" + (f"（{len(miss)} 檔沒訂閱到）" if miss else "") if wap else "疑似投信連續賣：沒有股池")
    except Exception as e:  # noqa: BLE001
        log(f"疑似投信連續賣沒啟動：{e}")
    flow.wap = wap
    api = sj.Shioaji()
    api.login(api_key=os.environ["SHIOAJI_API_KEY"], secret_key=os.environ["SHIOAJI_SECRET_KEY"], subscribe_trade=False)
    meter = SnapMeter(api)
    watchers = [w for w in (ex, lu, dto, bko, d50, v1x, nh, *new) if w is not None]

    def keep_codes(now, left):
        hm = (now.hour, now.minute)
        k = set().union(*(active_codes(w) if hm >= ENTRY_END else set(w.codes()) for w in watchers))
        if wap is not None and hm < WAP_END:
            if left >= WAP_DROP_MB:
                k |= set(wap.codes)
            elif not getattr(wap, "cut_at", None):
                wap.cut_at = now.strftime("%H:%M")   # 11:30 改推「今天不出名單」
        return k | TICKS.extra

    shed = Shed(api, sj, codes, keep_codes, send=send)
    TICKS.shed, TICKS.send = shed, send
    flow.feeds = [w for w in (bko, d50, *new) if w is not None]
    api.set_on_tick_stk_v1_callback(flow.on_tick)
    if dto is not None:
        dto.api = api
    if bko is not None:
        bko.api = api
    if d50 is not None:
        d50.api = api
    if v1x is not None:
        v1x.api = api
    if ovn is not None:
        ovn.api = api
    for w in new:
        w.api = w.opens.api = api
    for _ in range(120):  # 等登入後背景下載的商品檔
        try:
            if api.Contracts.Stocks["2330"] is not None:
                break
        except Exception:  # noqa: BLE001
            pass
        time.sleep(1)
    if nh is not None:   # 除權息日：永豐參考價和紀錄的收盤不同 → 停損價等比例調
        try:
            nh.set_ref({c: float(api.Contracts.Stocks[c].reference or 0) for c in nh.codes() if api.Contracts.Stocks[c] is not None})
        except Exception as e:  # noqa: BLE001
            log(f"大型低當沖比新高參考價讀取失敗：{e}")
    climb = None
    try:   # 量價齊揚（sw_climb_hybrid）：觀察名單用快照每 5 秒輪詢（名單最多 200 多檔，不占逐筆訂閱）
        import climb_intraday
        climb = climb_intraday.ClimbWatch.load(today.isoformat(), send=send, log=log)
        if climb is not None:
            ks = {c: api.Contracts.Stocks[c] for c in climb.codes()}
            climb.set_ref({c: float(k.reference or 0) for c, k in ks.items() if k is not None},
                          {c: float(k.limit_up or 0) for c, k in ks.items() if k is not None})
            climb.run(api, ks)
        else:
            log("量價齊揚：沒有今天的觀察名單（data/strategy/climb_live.json）")
    except Exception as e:  # noqa: BLE001
        log(f"量價齊揚盤中監控沒啟動：{e}")
    try:   # 創新高動能：13:15 看一次觀察名單，符合就推收盤集合競價買（2026-12-24 起）
        import newhigh_intraday
        nhw = newhigh_intraday.NewHighWatch.load(today.isoformat(), send=send, log=log)
        if nhw is not None:
            nhw.run(api, {c: api.Contracts.Stocks[c] for c in nhw.codes()})
    except Exception as e:  # noqa: BLE001
        log(f"創新高動能 13:15 判斷沒啟動：{e}")
    try:   # 融券最後回補日隔天放空（2026-12-27 使用者同意上線，只記錄不下單）：記股票價和個股期買賣價 → data/strategy/covernext_fills.json
        import covernext_intraday
        covernext_intraday.start(api, today.isoformat(), send=send, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"融券最後回補日隔天放空沒啟動：{e}")
        if send:   # 2026-12-30 沒啟動卻只寫在 log，使用者沒收到任何通知
            try:
                from line_flex import Msg
                send(Msg("⚠️ 融券最後回補日隔天放空：今天盤中程式沒啟動", f"{today:%m/%d}", accent="#DC2626")
                     .line("09:00 定案和停損不會推，請看昨晚的名單；報價收盤後會補記"))
            except Exception as e2:  # noqa: BLE001
                log(f"沒啟動的通知也推播失敗：{e2}")
    try:   # 動能輪動改法驗證（docs/research/verify3.md，2026-12-28 起只記錄）：13:20 快照記觀察名單價格 → data/strategy/momo_px13.json
        import momo_px13
        momo_px13.start(api, today.isoformat(), log)
    except Exception as e:  # noqa: BLE001
        log(f"動能輪動 13:20 價格紀錄沒啟動：{e}")
    try:   # 開盤前試撮判斷（恐慌開盤、連跌開低）：參考價、跌停價用永豐商品檔（除權息日也對）
        import preopen_live
        ref, ldn = {}, {}
        for c in codes:
            k = api.Contracts.Stocks[c]
            if k is not None:
                ref[c], ldn[c] = float(k.reference or 0), float(k.limit_down or 0)
        pre = preopen_live.PreopenLive(ref, ldn, names, getattr(universe, "natural", codes), mc, send=send, log=log)
        flow.pre = pre
        pre.start()
        log(f"開盤前試撮判斷：股池 {len(pre.pool)} 檔、連跌開低名單 {len(mc_codes)} 檔")
    except Exception as e:  # noqa: BLE001
        log(f"開盤前試撮判斷沒啟動：{e}")
    ok = 0
    for c in codes:
        try:
            api.subscribe(api.Contracts.Stocks[c], quote_type=sj.QuoteType.Tick, version=sj.QuoteVersion.v1)
            ok += 1
        except Exception as e:  # noqa: BLE001
            log(f"{c} 訂閱失敗：{e}")
    log(f"已訂閱 {ok} 檔")
    sampler = None
    if SAMPLE["on"] and not LEAN_DAYS.get(today.isoformat()):
        sampler = Sampler(api, sj, flow, shed, keep_codes, codes)
        sampler.start()
    other = [x for x in BOOT_FAILS if not x.startswith("融券最後回補日")]   # 融券那個自己會推
    if other and send:
        try:
            from line_flex import Msg
            m = Msg("🛠 盤中監控有程式沒啟動", f"{today:%m/%d} 開盤前", accent="#DC2626")
            for x in other:
                m.line(x[:200])
            m.line("這些今天盤中不會推播；營運會修。其他照常")
            send(m)
        except Exception as e:  # noqa: BLE001
            print(f"沒啟動的通知推播失敗：{e}", flush=True)

    end = datetime.now(TPE).replace(hour=hh, minute=mm, second=0, microsecond=0)
    open_t = datetime.now(TPE).replace(hour=9, minute=0, second=0, microsecond=0)
    next_slice = open_t
    while next_slice + timedelta(minutes=SLICE_MIN) <= datetime.now(TPE):
        next_slice += timedelta(minutes=SLICE_MIN)  # 中途啟動：之前的切片併到第一個
    fast = [("新進場規則", w) for w in new] + [(n, w) for n, w in (("漲停隔日黑K", lu), ("當沖開盤推播", dto), ("隔夜強日內弱（舊）／人氣王收紅", d50)) if w is not None]
    while True:
        now = datetime.now(TPE)
        while now >= next_slice + timedelta(minutes=SLICE_MIN) and next_slice < open_t.replace(hour=13, minute=30):
            flow.close_slice(next_slice.strftime("%H:%M"))
            next_slice += timedelta(minutes=SLICE_MIN)
        done = now >= end
        if ex is not None:
            try:
                ex.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"力竭反轉檢查失敗：{e}")
        if wap is not None:
            try:
                wap.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"疑似投信連續賣檢查失敗：{e}")
        if nh is not None:
            try:
                nh.check(now, names)
            except Exception as e:  # noqa: BLE001
                log(f"大型低當沖比新高停損檢查失敗：{e}")
        if lu is not None:
            try:
                lu.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"漲停隔日黑K 檢查失敗：{e}")
        if dto is not None:
            try:
                dto.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"當沖開盤推播檢查失敗：{e}")
        if bko is not None:
            try:
                bko.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"試行開盤推播檢查失敗：{e}")
        if d50 is not None:
            try:
                d50.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"隔夜強日內弱／人氣王收紅檢查失敗：{e}")
        if v1x is not None:
            try:
                v1x.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"當沖比暴增檢查失敗：{e}")
        for w in new:
            try:
                w.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"新進場規則檢查失敗：{e}")
        if ovn is not None:
            try:
                ovn.check(now)
            except Exception as e:  # noqa: BLE001
                log(f"鎖漲停打開低接檢查失敗：{e}")
        meter.report(now, done)
        try:
            lean = LEAN_DAYS.get(today.isoformat()) if now >= open_t else None
            if lean and wap is not None and not getattr(wap, "cut_why", None):
                wap.cut_why = "今天省永豐行情流量，股池沒有訂閱逐筆"
            shed.check(now, 0 if lean else meter.left, why=lean)
        except Exception as e:  # noqa: BLE001
            log(f"停訂檢查失敗：{e}")
        doc = flow.snapshot(cover, "closed" if done else ("live" if now >= open_t else "pre"))
        if LEAN_DAYS.get(today.isoformat()) and now >= open_t:
            doc["paused"] = LEAN_DAYS[today.isoformat()] + f"（{shed.at or '09:00'} 起只剩推播要盯的股票）"
        if sampler is not None and now >= open_t.replace(hour=SAMPLE["from"][0], minute=SAMPLE["from"][1]):
            doc["sampleEvery"] = SAMPLE["every"]   # 網站標「每 5 分鐘更新」
            doc["sampleFrom"] = "%02d:%02d" % SAMPLE["from"]
        if shed.at:
            doc["shedAt"] = shed.at   # 這個時間以後只有留下的股票有逐筆
        publish(doc, not a.no_push)
        log(f"{len(flow.s)} 檔有成交，總淨額 {doc['total']['net']:+.1f} 億，內外盤校正 {flow.votes}")
        if done:
            break
        fast_wait(a.interval, fast)
    if next_slice < open_t.replace(hour=13, minute=30):
        flow.close_slice(next_slice.strftime("%H:%M"))
    doc = flow.snapshot(cover, "closed")
    publish(doc, not a.no_push)
    out = DATA / "flow" / f"{doc['date']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shutil.copy(out, DATA / "flow" / "latest.json")
    log(f"收盤：{out}")
    if climb is not None and not climb_intraday.OUT.exists():
        climb.save()
    if flow.pre is not None:   # 恐慌開盤、連跌開低的候選和結果 → data/strategy/preopen_journal.json（給網站）
        try:
            j = flow.pre.save_journal(doc["date"])
            log(f"開盤前試撮紀錄：恐慌 {j['nPanic']} 檔、連跌 {j['nMc']} 檔、成交 {j['nFilled']} 檔（{j['panicWhy']}）")
        except Exception as e:  # noqa: BLE001
            log(f"開盤前試撮紀錄寫入失敗：{e}")
    return 0


if __name__ == "__main__":
    rc = main()
    sys.stdout.flush()
    os._exit(rc)  # 不等 shioaji 背景連線關閉
