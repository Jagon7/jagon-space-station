#!/usr/bin/env python3
"""
當沖空（85g、高當沖比、空族群弱勢）開盤後即時推播 → Telegram（flow_live.py 的逐筆成交餵資料；只看報價、不下單）
使用者 2026-12-23：「所有當沖策略在盤中觸發訊號都要發即時推播」。以前這三個只有 08:30 推候選＋條件，開盤後哪幾檔真的符合沒有推。
名單：data/strategy/dt_morning.json（notify.py 08:30 正式版實際推出的名單；date＝今天才用）
  85g      09:01 推：開盤價在 lo～hi（85g.json 的開高區間）而且 < 停損價 → 09:01～09:05 市價放空
  高當沖比 09:01 推：開盤跳空在 gapMin～gapMax% 而且 < 停損價 → 開盤掛單已成交（沒掛到的 09:01～09:05 不追高，回測是開盤價）
  空族群弱勢 09:19 推：開盤 ≥ 昨收 ×(1＋gapMin%)、< 昨收 ×(1＋gapMax%)、現價還沒碰停損 → 09:20 市價放空
  停損：做的那幾檔最高價碰到昨收 +7.5% → 推停損（每檔一次），13:25 後不推
價格：開盤價、現價、最高價一律用永豐快照（不靠逐筆訂閱，名單晚到也看得到）
名單晚到（08:30 推播排隊、flow_live 08:40 啟動時還沒提交）：08:50 起每分鐘重抓 origin/main 的 dt_morning.json；
  到 09:01／09:19 還是沒有 → 推「今天沒有 08:30 名單，無法判斷」（2026-12-23 使用者要求）
"""
from __future__ import annotations

import json
import subprocess
import threading
from datetime import datetime
from pathlib import Path

STRATS = {
    "g85": {"title": "🎯 85g 開高走低", "at": (9, 1), "entry": "09:01～09:05 市價放空", "color": "#D97706", "push": False},   # 2026-12-27 使用者換新規則（entry_new_live.py 推）；舊版只留 log
    # dtFade（高當沖比反轉）2026-12-27 使用者取消，不推
    "gWeak": {"title": "🟣 空族群弱勢", "at": (9, 19), "entry": "09:20 市價放空", "color": "#7C3AED"},
}
END = (13, 25)
# 2026-12-25 使用者開始試行（紙上、不下單）：股性黑K、弱勢股急漲（規格 docs/research/blackk2_live.md；前一晚名單 data/strategy/blackk2_today.json）
#   09:01 照名單順序往下（股性黑K 2026-12-30 起照偏黑分數、之前照 Z）扣掉不能先賣後買／開盤漲跌停／開盤 ≥ 停損價（弱勢股另要開盤位階 −3%～+7%）取前 10 檔推定案（不遞補）；
#   09:05 記進場（最晚 09:07）：09:05 前已碰停損或現價 ≥ 停損 → 不做；碰停損即時推
TRIAL = {
    "blackbody": {"title": "⚫ 股性黑K", "side": "空（當沖）",   # 2026-12-27 使用者：上線（規則、時間不變）
                  "at": (9, 1), "entry_at": (9, 5), "late": (9, 7), "top": 10,
                  "entry": "09:05 放空・最晚 09:07", "color": "#334155",
                  "cond": "✅ 進場條件：昨晚名單照偏黑分數往下，扣掉不能先賣後買、開盤漲跌停、開盤 ≥ 停損價（昨收 +7.5%）的取前 10 檔（不遞補）；"
                          "09:05 限價掛當下成交價放空，09:05 前已碰停損不做；沒停損收盤回補。只推播、不下單"},
    "weakpop": {"title": "🧪【不建議・只記錄】弱勢股急漲", "at": (9, 1), "entry_at": (9, 5), "late": (9, 7), "top": 10,
                "entry": "09:05 放空・最晚 09:07", "color": "#0F766E", "gapOpen": True, "push": False,   # 2026-12-27 使用者取消：只記錄、不推
                "cond": "✅ 進場條件：昨晚名單照 Z 往下，扣掉不能先賣後買、開盤漲跌停、開盤 ≥ 停損價、開盤位階不在 −3%～+7% 的取前 10 檔（不遞補）；"
                        "09:05 限價掛當下成交價放空；沒停損收盤回補。回測不建議，只記錄、不會下單"},
}

# 2026-12-27 使用者上線（只推播、不下單）：隔夜強日內弱（H1）、人氣王收紅（HOT）（規格 docs/research/dt50_live.md；前一晚名單 data/strategy/dt50_today.json，dt50_live.py build）
#   09:01 照名次往下扣掉不能先賣後買／開盤漲跌停／開盤不在 0～+5%（含）取前 10 檔推定案；09:05 記進場（最晚 09:07，之前碰停損不做）；碰停損即時推
#   當沖比暴增（V1X）要等力竭，另由 dt50_intraday.V1XWatch 處理
DT50 = {
    "H1": {"title": "🌗 隔夜強日內弱（舊版 09:05）", "at": (9, 1), "entry_at": (9, 5), "late": (9, 7), "top": 10, "gapOpen": True, "gapIncl": True, "push": False,   # 2026-12-27 使用者換新規則（entry_new_live.py 推）；舊版照樣記錄、不推
           "entry": "09:05 放空・最晚 09:07", "color": "#7C3AED", "side": "空（當沖）",
           "cond": "✅ 進場條件：昨晚名單照 Z 往下，扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的取前 10 檔（不遞補）；"
                   "09:05 限價掛當下成交價放空，09:05 前已碰停損不做；停損昨收 +7.5%；沒停損收盤回補。只推播、不下單"},
    "HOT": {"title": "🔥 人氣王收紅", "at": (9, 1), "entry_at": (9, 5), "late": (9, 7), "top": 10, "gapOpen": True, "gapIncl": True,
            "entry": "09:05 放空・最晚 09:07", "color": "#DB2777", "side": "空（當沖）", "zlab": False,
            "cond": "✅ 進場條件：昨天成交值前 10 名、漲 ≥ 3%、收紅、週轉率 ≥ 10%；扣掉不能先賣後買、開盤漲跌停、開盤不在 0～+5% 的，"
                    "09:05 限價掛當下成交價放空，09:05 前已碰停損不做；停損昨收 +7.5%；沒停損收盤回補。只推播、不下單"},
}


class OpenWatch:
    def __init__(self, doc: dict | None, send=None, log=print, path: Path | None = None, today: str = "", strats: dict | None = None,
                 record: Path | None = None):
        self.S = strats or STRATS
        self.record = record   # 試行：09:05 進場價、停損記到這個檔（盤後 blackk2_live.py fill 算損益）
        self.doc = doc
        self.c = {k: {x["code"]: x for x in (doc or {}).get(k) or []} for k in self.S}
        self.send, self.log, self.path, self.today = send, log, path, today
        self.api = None
        self.last_try = None
        self.none_sent = False
        self.lock = threading.Lock()
        self.open: dict[str, float] = {}
        self.high: dict[str, float] = {}
        self.ba: dict[str, tuple] = {}
        self.last: dict[str, float] = {}
        self.pushed: set = set()
        self.go: dict[tuple, dict] = {}
        self.stopped: set = set()
        self.pending: dict[tuple, dict] = {}   # 試行：09:01 定案、等 09:05 進場
        self.entered: set = set()

    @classmethod
    def load(cls, path: Path, today: str, **kw):
        doc = cls._read(path, today)
        if doc is None:
            (kw.get("log") or print)("當沖開盤推播：還沒有今天的 dt_morning.json，08:50 起每分鐘重抓")
        return cls(doc, path=path, today=today, **kw)

    @staticmethod
    def _read(path: Path, today: str, remote: bool = False):
        try:
            if remote:   # 重抓 main 上最新的（08:30 推播晚提交）
                root = path.resolve().parents[2]
                subprocess.run(["git", "-C", str(root), "fetch", "-q", "origin", "main"], timeout=30, check=False)
                rel = path.resolve().relative_to(root).as_posix()
                out = subprocess.run(["git", "-C", str(root), "show", f"origin/main:{rel}"], capture_output=True, text=True, timeout=30)
                doc = json.loads(out.stdout) if out.returncode == 0 else None
            else:
                doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, subprocess.SubprocessError):
            return None
        return doc if doc and doc.get("date") == today else None

    def _snap(self, codes):
        """{code: (開盤, 現價, 最高)}；永豐快照"""
        if not self.api or not codes:
            return {}
        out = {}
        try:
            cons = [self.api.Contracts.Stocks[c] for c in codes]
            for s in self.api.snapshots([k for k in cons if k is not None]):
                if not self._fresh(s):
                    continue
                out[s.code] = (float(s.open or 0), float(s.close or 0), float(s.high or 0))
                self.ba[s.code] = (float(getattr(s, "buy_price", 0) or 0), float(getattr(s, "sell_price", 0) or 0))
        except Exception as e:  # noqa: BLE001
            self.log(f"當沖開盤推播快照失敗：{e}")
        return out

    def _fresh(self, s) -> bool:
        return True

    def codes(self):
        return sorted({c for v in self.c.values() for c in v})

    def feed(self, code: str, tm: datetime, price: float):
        if not price or tm.hour < 9 or not any(code in v for v in self.c.values()):
            return
        with self.lock:
            self.open.setdefault(code, price)
            self.last[code] = price

    def check(self, now: datetime):
        hm = (now.hour, now.minute, now.second)   # at／entry_at 可以寫到秒（(9, 0, 45)）；只寫到分也能比
        todo, hits = [], []
        if self.doc is None and (8, 50) <= hm < (9, 25) and self.path and (self.last_try is None or (now - self.last_try).total_seconds() >= 55):
            self.last_try = now
            doc = self._read(self.path, self.today, remote=True)
            if doc is not None:
                self.doc = doc
                with self.lock:
                    self.c = {k: {x["code"]: x for x in doc.get(k) or []} for k in self.S}
                self.log(f"當沖開盤推播：{now:%H:%M} 重抓到今天的名單 {len(self.codes())} 檔")
        if self.doc is None:
            if hm >= (9, 1) and not self.none_sent:
                self.none_sent = True
                if self.S is STRATS:
                    self._push_none(now)
                else:
                    self.log("試行名單：今天沒有（前一晚沒產生），不推")
            return
        need_entry = any(cfg.get("entry_at") and k not in self.entered and k in self.pushed and hm >= cfg["entry_at"] for k, cfg in self.S.items())
        snap = self._snap(self.codes()) if (any(k not in self.pushed and hm >= c["at"] for k, c in self.S.items())
                                             or (self.go and hm < END) or need_entry or (self.pending and hm < END)) else {}
        with self.lock:
            for c, (o, last, hi) in snap.items():
                if o:
                    self.open[c] = o
                if hi:
                    self.high[c] = max(hi, self.high.get(c, 0))
                if last:
                    self.last[c] = max(last, hi or 0) if any(k[1] == c for k in self.go) else last
            for k, cfg in self.S.items():
                if k in self.pushed or hm < cfg["at"]:
                    continue
                self.pushed.add(k)
                todo.append(k)
            if hm < END:
                for key, g in self.go.items():
                    if key in self.stopped:
                        continue
                    px = self.last.get(key[1])
                    if px and px >= g["stop"] - 1e-6:
                        self.stopped.add(key)
                        hits.append((key, g, px, now.strftime("%H:%M")))
        for k in todo:
            self._push_open(k, now)
        for k, cfg in self.S.items():
            if cfg.get("entry_at") and k in self.pushed and k not in self.entered and hm >= cfg["entry_at"]:
                self.entered.add(k)
                self._enter(k, now)
        if hits:
            self._push_stop(hits)

    def _judge(self, k, x):
        o, last = self.open.get(x["code"]), self.last.get(x["code"])
        if not o:
            return None, "還沒成交"
        gap = round((o / x["close"] - 1) * 100, 2)
        stop = x["stop"]
        if x.get("block"):
            return gap, f"不能先賣後買（{x['block']}）"
        if x.get("lu") and o >= x["lu"] - 1e-6:
            return gap, "開盤漲停"
        if x.get("ld") and o <= x["ld"] + 1e-6:
            return gap, "開盤跌停"
        if o >= stop - 1e-6:
            return gap, "開盤已過停損價"
        if self.S[k].get("entry_at"):   # 試行
            if self.S[k].get("gapOpen") and not ((x["gapMin"] - 1e-9 <= gap <= x["gapMax"] + 1e-9) if self.S[k].get("gapIncl") else (x["gapMin"] < gap < x["gapMax"])):
                return gap, f"開盤位階 {gap:+.1f}% 不在 {x['gapMin']:+g}%～{x['gapMax']:+g}%"
            if not self.S[k].get("lohi"):
                return gap, ""
        if k == "g85" or self.S[k].get("lohi"):
            if o < x["lo"] - 1e-6:
                return gap, f"開太低（< {x['lo']:g}）"
            if o > x["hi"] + 1e-6:
                return gap, f"開太高（> {x['hi']:g}）"
        else:
            lo, hi = x.get("gapMin", -99), x.get("gapMax", 99)
            if gap < lo:
                return gap, f"開太低（< {lo:+g}%）"
            if gap >= hi:
                return gap, f"開太高（≥ {hi:+g}%）"
        if k == "gWeak" and last and last >= stop - 1e-6:
            return gap, "09:20 前已碰停損價"
        return gap, ""

    def _pick(self, k):
        """照名單順序判斷 → (做 [(x, gap)], 不做 [(x, gap, 原因)])"""
        cfg, go, skip = self.S[k], [], []
        for x in self.c[k].values():
            gap, why = self._judge(k, x)
            if not why and cfg.get("top") and len(go) >= cfg["top"]:
                why = f"已滿 {cfg['top']} 檔（照分數排，後面的遞補用）"
            if why:
                skip.append((x, gap, why))
            else:
                go.append((x, gap))
        return go, skip

    def _push_open(self, k, now):
        cfg = self.S[k]
        go = []
        with self.lock:
            picked, skip = self._pick(k)
            for x, gap in picked:
                code = x["code"]
                g = {"open": self.open[code], "gap": gap, "stop": x["stop"]}
                if cfg.get("entry_at"):
                    self.pending[(k, code)] = g
                else:
                    self.go[(k, code)] = g
                go.append((x, self.open[code], gap, self.last.get(code)))
        self._record(k, now, go, skip)
        at, lt = (f"{t[0]:02d}:{t[1]:02d}" for t in (cfg.get("entry_at") or (9, 5), cfg.get("late") or (9, 7)))
        late = (now.hour * 60 + now.minute) - (cfg["at"][0] * 60 + cfg["at"][1]) > 5
        self.log(f"{cfg['title']} 今日標的：" + ("、".join(f"{x['name']} 開 {g:+.1f}%" for x, o, g, _ in go) or "沒有") +
                 "｜不做：" + "、".join(f"{x['name']}（{w}）" for x, g, w in skip))
        if not self.send or cfg.get("push") is False:
            return
        try:
            from line_flex import Msg
            m = Msg(("⏰ 補發 " if late else "") + f"{cfg['title']}：今日標的 {len(go)} 檔", f"{now:%m/%d %H:%M}・開盤後確認", accent=cfg["color"])
            if cfg.get("head"):
                m.line(cfg["head"], bold=True)
            if late:
                m.line(f"⏰ 補發：程式 {now:%H:%M} 才判斷，已過進場時間，不要追", color="#DC2626", bold=True)
            if go:
                m.section(f"放空（{cfg['entry']}）", f"{len(go)} 檔")
                for x, o, gap, last in go:
                    if cfg.get("entry_at"):
                        m.plan(x["name"], x["code"], cfg.get("side", "空（當沖・紙上）"), f"{at}（最晚 {lt}）", f"限價掛 {at} 當下成交價（開盤 {o:g}，{gap:+.1f}%）",
                               cfg.get("exit", "收盤"), "收盤回補", f"{x['stop']:g}（昨收 {x['close']:g} +7.5%；{at} 前碰到就不做）",
                               why=x["_why"] if x.get("_why") else (f"Z {x.get('z', 0):+.2f}・" if cfg.get("zlab", True) else "") + f"第 {x.get('rank', '?')} 名", color=cfg["color"])
                        continue
                    m.plan(x["name"], x["code"], "空 1 單位（當沖）", cfg["entry"].split("（")[0], f"市價（開盤 {o:g}，{gap:+.1f}%" + (f"、現價 {last:g}" if last else "") + "）",
                           "13:25 前", "市價回補", f"{x['stop']:g}（昨收 {x['close']:g} +7.5%）", color=cfg["color"])
            else:
                src = "昨晚" if cfg.get("entry_at") else "08:30"
                m.line(f"0 檔：{src}名單 {len(self.c[k])} 檔都不符合進場條件（原因見下）" if self.c[k] else (f"0 檔：{src}名單就是 0 檔（原因見昨晚推播）" if self.doc is not None and cfg.get("entry_at") else f"0 檔：{src}沒有名單"), color="#64748B")
            if skip:
                low = sum(z[2].startswith("進場分數") for z in skip)   # 2026-12-29 使用者：分數不到門檻的不列名單，只寫檔數（紙上紀錄照留）
                rest = [z for z in skip if not z[2].startswith("進場分數")]
                shown = [z for z in rest if not z[2].startswith("已滿")][:15]
                m.section("不做", f"{len(skip)} 檔" + ("（只列前 15 檔）" if len(shown) == 15 < len(rest) else ""))
                if low:
                    m.line(f"進場分數不到門檻，已排除 {low} 檔", color="#64748B")
                for x, gap, why in shown:
                    m.stock(x["name"], x["code"], "—" if gap is None else f"開 {gap:+.1f}%", why, color="#64748B")
            m.note(cfg.get("cond") or "✅ 進場條件：08:30 推的名單裡，開盤落在進場區間、還沒碰停損（昨收 +7.5%）的才做；停損會再即時推。只查行情，不會下單")
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"{cfg['title']} 推播失敗：{e}")

    def _enter(self, k, now):
        """試行 09:05 進場：記當下成交價、買一賣一；09:05 前已碰停損或現價 ≥ 停損 → 不做；09:07 以後才判斷 → 不做"""
        cfg = self.S[k]
        late = (now.hour, now.minute) > cfg["late"]
        at, lt = (f"{t[0]:02d}:{t[1]:02d}" for t in (cfg["entry_at"], cfg["late"]))
        ent, out = {}, []
        with self.lock:
            for (kk, code), g in list(self.pending.items()):
                if kk != k:
                    continue
                del self.pending[(kk, code)]
                last, hi = self.last.get(code), self.high.get(code, 0)
                bid, ask = self.ba.get(code, (0, 0))
                if late:
                    ent[code] = {"picked": False, "skip": f"⏰ {now:%H:%M} 才判斷，超過 {lt} 不做"}
                elif not last:
                    ent[code] = {"picked": False, "skip": f"{at} 沒有成交價"}
                elif hi >= g["stop"] - 1e-6 or last >= g["stop"] - 1e-6:
                    ent[code] = {"picked": False, "skip": f"{at} 前已碰停損價，不做也不遞補"}
                else:
                    g["open"] = last
                    self.go[(k, code)] = g
                    ent[code] = {"entry": last, "entryAt": now.strftime("%H:%M:%S"), "bid": bid or None, "ask": ask or None,
                                 "slipEst": round((last - bid) / last, 4) if bid else None}
                    out.append(f"{self.c[k][code]['name']} {last:g}")
        self._record(k, now, (), (), entries=ent)
        self.log(f"{cfg['title']} {at} 進場：" + ("、".join(out) or "沒有") + "｜不做：" +
                 "、".join(f"{self.c[k][c]['name']}（{v['skip']}）" for c, v in ent.items() if v.get("skip")))

    def _push_none(self, now):
        self.log("當沖開盤推播：到 09:01 還沒有今天的 08:30 名單")
        if not self.send:
            return
        try:
            from line_flex import Msg
            m = Msg("⚠️ 85g／空族群弱勢：今天沒有名單，無法判斷", f"{now:%m/%d %H:%M}", accent="#DC2626")
            m.line("08:30 正式版的名單到現在還沒存進系統（多半是 GitHub 排程排隊），盤中程式無法判斷哪幾檔開在進場區間；"
                   "09:25 前會繼續重抓，抓到就補推（標⏰補發、不要追）。請以 08:30 的推播自行判斷開盤區間", bold=True)
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"當沖開盤推播失敗：{e}")

    def _record(self, k, now, go, skip=(), stop=None, entries=None):
        """試行紀錄：{date, strats: {k: {code: {name, close, stop, open, gap, entry, entryAt, skip, stopAt}}}}；盤後 blackk2_live.py fill 讀"""
        if not self.record:
            return
        try:
            try:
                doc = json.loads(self.record.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                doc = {}
            if doc.get("date") != self.today:
                doc = {"date": self.today, "strats": {}}
            st = doc["strats"].setdefault(k, {})
            doc["asof"] = (self.doc or {}).get("asof")
            for x, o, gap, last in go:
                st[x["code"]] = {"name": x["name"], "z": x.get("z"), "rank": x.get("rank"), "close": x["close"], "stop": x["stop"], "open": o, "gap": gap,
                                 "picked": True, "pushAt": now.strftime("%H:%M:%S"), **self._extra(x)}
            for x, gap, why in skip:
                if why.startswith("已滿"):
                    continue
                st[x["code"]] = {"name": x["name"], "z": x.get("z"), "rank": x.get("rank"), "close": x["close"], "stop": x["stop"], "gap": gap,
                                 "open": self.open.get(x["code"]), "picked": False, "skip": why, **self._extra(x)}
            for code, upd in (entries or {}).items():
                st.setdefault(code, {}).update(upd)
            if stop:
                code, px, t = stop
                if code in st:
                    st[code].update({"stopAt": t, "stopPx": px})
            self.record.write_text(json.dumps(doc, ensure_ascii=False, indent=0), encoding="utf-8")
        except Exception as e:  # noqa: BLE001
            self.log(f"試行紀錄寫入失敗：{e}")

    def _extra(self, x) -> dict:
        """紀錄要多存的欄位（新規則：進場分數）"""
        return {"score": x["_score"]} if x.get("_score") is not None else {}

    def _push_stop(self, hits):
        for (k, c), g, px, t in hits:
            self._record(k, None, (), (), stop=(c, px, t))
        self.log("當沖停損：" + "、".join(f"{self.S[k]['title']} {self.c[k][c]['name']} {t} 碰 {g['stop']:g}" for (k, c), g, px, t in hits))
        hits = [h for h in hits if self.S[h[0][0]].get("push") is not False]
        if not self.send or not hits:
            return
        try:
            from line_flex import Msg
            m = Msg("❌ 當沖空單停損（昨收 +7.5%）", f"{hits[0][3]}・{len(hits)} 檔", accent="#64748B")
            for (k, code), g, px, t in hits:
                x = self.c[k][code]
                loss = (g["stop"] / g["open"] - 1) * 100
                m.stock(x["name"], code, f"空 {g['open']:g}", f"回補 {g['stop']:g}（−{loss:.1f}%）", color="#E5484D", sub=self.S[k]["title"])
            self.send(m)
        except Exception as e:  # noqa: BLE001
            self.log(f"當沖停損推播失敗：{e}")
