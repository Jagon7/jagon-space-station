#!/usr/bin/env python3
"""
創新高動能（scan_new_high.py）13:15 盤中判斷：flow_live.py 啟動後在 13:15 用永豐快照看一次觀察名單（只看報價、不下單）
規格：docs/research/entry_timing_live.md 第 4 節（使用者 2026-12-23 決定「再加創新高當天收盤買」）
  前一晚 new_high.json 的 watch（合格：族群龍頭、突破日加權在季線上、營收加速 ≥ −3.1）
  13:15 現價全部成立才買：≥ 前高、> 最近 4 天收盤平均、≤ 今天開盤 × 1.003（收黑或十字）、還沒漲停
  → 推「13:25～13:30 收盤集合競價買，限價掛漲停價」；出場＝今天 +12 個交易日 09:00 開盤；不設停損
  不符合：當天不買（收盤才符合也不補）；0 檔也推原因；13:25 以後不推
最多同時 10 檔（2026-12-27 使用者決定；回測 research_scorecard.py 的 newhigh_trades(slots=10)、cap_slots()）：
  持有中＝前一晚 new_high.json 的合格部位、賣出日 > 今天（今天開盤賣的，今天收盤就空出來）；
  空格不夠時照 strat_score newHigh 分數（20 日、5 日漲幅，用 13:15 現價算，對齊回測的買進日收盤）排，同分比 20 日漲幅；
  被擋掉的標「已滿 10 檔，不買」，不記進 buys
紀錄：data/strategy/new_high_live.json（buys：每筆 code、date、px13、time；days：每天幾檔、原因）→ 晚上 scan_new_high.py 讀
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
SRC = DATA / "strategy" / "new_high.json"
OUT = DATA / "strategy" / "new_high_live.json"
TPE = timezone(timedelta(hours=8))
AT, END, DOJI, TOL, SELL_N = (13, 15), (13, 25), 0.003, 0.005, 12
SLOTS = 10   # 最多同時幾檔（2026-12-27 使用者決定）


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _known() -> list[str]:
    return sorted(f.stem for f in (DATA / "daily").glob("20*.json"))


def held(today: str, doc: dict | None = None) -> list[dict]:
    """今天 13:15 時還持有的新高法部位：前一晚 new_high.json 的合格「持有中＋當天新買點」，賣出日 > 今天（今天開盤賣的不算）"""
    doc = doc if doc is not None else (_load(SRC, {}) or {})
    rows = [r for r in (doc.get("holding") or []) + (doc.get("signals") or []) if r.get("qualified") and r.get("buy")]
    seen, out = set(), []
    for r in rows:
        k = (r["code"], r["buy"])
        if k not in seen and (r.get("sell") or "") > today:
            seen.add(k)
            out.append(r)
    return out


def rank_score(code: str, px: float, ctx) -> tuple[int, float, dict | None]:
    """strat_score newHigh 分數：20 日、5 日漲幅用 13:15 現價算（回測用買進日收盤 cl[b]/cl[b-20]、cl[b]/cl[b-5]）"""
    try:
        import strat_score as SS
        docs = ctx.docs
        c20 = docs[-20]["q"].get(code, [None] * 6)[5] if len(docs) >= 20 else None
        c5 = docs[-5]["q"].get(code, [None] * 6)[5] if len(docs) >= 5 else None
        ex = {"r20": px / c20 - 1 if px and c20 else None, "r5": px / c5 - 1 if px and c5 else None}
        r = SS.score("newHigh", code, ctx, extra=ex)
        return r["score"], ex["r20"] if ex["r20"] is not None else -9.0, r
    except Exception:  # noqa: BLE001
        return 0, -9.0, None


class NewHighWatch:
    def __init__(self, today: str, watch: list[dict], send=None, log=print):
        self.today, self.send, self.log = today, send, log
        self.w = {x["code"]: dict(x) for x in watch}
        self.done = False

    @classmethod
    def load(cls, today: str, **kw):
        import build_margin
        doc = _load(SRC, None)
        if not doc or not doc.get("date"):
            return None
        if build_margin.add_trading_days(DATA, doc["date"], 1, _known()) != today:
            kw.get("log", print)(f"創新高動能：觀察名單是 {doc['date']} 的，不是給今天 {today}")
            return None
        w = [x for x in doc.get("watch") or [] if x.get("qualified")]
        return cls(today, w, **kw)

    def codes(self):
        return list(self.w)

    def judge(self, api, contracts: dict, now: datetime):
        import build_margin
        from line_flex import Msg
        self.done = True
        sell = build_margin.add_trading_days(DATA, self.today, SELL_N, _known())
        md = lambda d: f"{int(d[5:7])}/{int(d[8:10])}"  # noqa: E731
        late = (now.hour, now.minute) >= END
        rows, buys = [], []
        cons = [contracts[c] for c in self.w if contracts.get(c) is not None]
        snaps = {}
        try:
            for s in api.snapshots(cons) if cons else []:
                snaps[s.code] = s
        except Exception as e:  # noqa: BLE001
            self.log(f"創新高動能快照失敗：{e}")
        for c, x in self.w.items():
            k_ = contracts.get(c)
            s = snaps.get(c)
            ref = float(getattr(k_, "reference", 0) or 0) if k_ is not None else 0
            lu = float(getattr(k_, "limit_up", 0) or 0) if k_ is not None else 0
            k = ref / x["lastClose"] if ref and x.get("lastClose") else 1.0   # 除權息：前高、4 日均等比例調
            prior, avg4 = x["prior"] * k, x.get("avg4", x["needAbove"]) * k
            px, op = (float(s.close or 0), float(s.open or 0)) if s else (0.0, 0.0)
            why = []
            if not px:
                why.append("沒有報價")
            else:
                if px < prior:
                    why.append(f"現價 {px:g} < 前高 {prior:.2f}")
                if px <= avg4:
                    why.append(f"現價 {px:g} ≤ 4 日均 {avg4:.2f}")
                if op and px > op * (1 + DOJI):
                    why.append(f"收紅（現價 {px:g} > 開盤 {op:g} × 1.003）")
                if lu and px >= lu * (1 - TOL):
                    why.append("已漲停")
            r = {"code": c, "name": x["name"], "px13": px, "open": op, "prior": round(prior, 2), "avg4": round(avg4, 2), "limitUp": lu,
                 "ok": not why, "why": "、".join(why), "time": now.strftime("%H:%M:%S")}
            rows.append(r)
            if not why:
                buys.append(r)
        # 最多同時 SLOTS 檔：空格不夠就照分數排，其餘標「已滿」
        hold = held(self.today)
        free = max(0, SLOTS - len(hold))
        blocked = []
        if buys:
            ctx = None
            try:
                import strat_score as SS
                ctx = SS.Ctx(self.today)
            except Exception as e:  # noqa: BLE001
                self.log(f"新高法評分失敗（照原本順序）：{e}")
            for r in buys:
                sc, r20, det = rank_score(r["code"], r["px13"], ctx) if ctx else (0, -9.0, None)
                r["score"], r["r20"] = sc, None if r20 == -9.0 else round(r20 * 100, 1)
                r["scoreParts"] = (det or {}).get("parts") or []
            buys.sort(key=lambda r: (-r["score"], -(r["r20"] if r["r20"] is not None else -999)))
            buys, blocked = buys[:free], buys[free:]
            for r in blocked:
                r["ok"], r["blocked"] = False, True
                r["why"] = f"已滿 {SLOTS} 檔，不買"
        st = _load(OUT, None) or {"buys": [], "days": {}}
        if not late:
            have = {(b["code"], b["date"]) for b in st["buys"]}
            st["buys"] += [{"code": r["code"], "name": r["name"], "date": self.today, "px13": r["px13"], "time": r["time"], "sell": sell}
                           for r in buys if (r["code"], self.today) not in have]
        st["days"][self.today] = {"watch": len(self.w), "buy": [r["code"] for r in buys] if not late else [], "rows": rows,
                                  "held": len(hold), "slots": SLOTS, "free": free, "blocked": [r["code"] for r in blocked],
                                  "late": late, "at": now.isoformat(timespec="seconds")}
        # days 全部保留（每週復盤重播讀 days[日期].rows[].px13，研究 12-23 要求不刪舊的）
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        if late:
            self.log(f"創新高動能：{now:%H:%M} 才判斷（13:25 以後），不推、不記買進")
            return
        m = Msg("🚀 創新高動能・13:15 收盤前買進", f"{now:%m/%d %H:%M}・觀察 {len(self.w)} 檔・" + ("拿不到報價" if self.w and not snaps else f"買 {len(buys)} 檔"), accent="#10B981")
        m.line(f"名額：持有中 {len(hold)} 檔（上限 {SLOTS}）→ 空格 {free} 檔" + (f"；符合 {len(buys) + len(blocked)} 檔超過空格，照分數取前 {free} 檔" if blocked else ""),
               bold=bool(blocked) or free == 0)
        for r in buys:
            m.plan(r["name"], r["code"], "做多 1 單位", "13:25～13:30 收盤集合競價", f"{r['limitUp']:g}（漲停價），現價 {r['px13']:g}",
                   f"{md(sell)} 09:00 開盤（訊號日 +{SELL_N} 個交易日）", "開盤市價（前一晚會推）", "不設停損",
                   score=(f"{r['score']:+d} 分".replace("-", "−") if "score" in r else ""),
                   why="・".join(x for x in (f"前高 {r['prior']:g}・4 日均 {r['avg4']:g}・開盤 {r['open']:g}", "、".join(r.get("scoreParts") or [])) if x))
        if not buys:
            m.line("⚠️ 不知道：13:15 拿不到報價（可能永豐行情流量用完），不知道有沒有符合，不推買進；要做請自己看盤" if self.w and not snaps
                   else "0 檔：" + ("前一晚沒有合格的觀察名單（要族群龍頭放量突破一年新高、突破日加權在季線上、營收沒明顯減速）" if not self.w
                               else f"已滿 {SLOTS} 檔，不買新的（有檔開盤賣出才會空出格子）" if blocked and free == 0
                               else "13:15 都不符合"), bold=True)
        for r in blocked:
            sg = "0" if r["score"] == 0 else f"{r['score']:+d}".replace("-", "−")
            r20s = "—" if r["r20"] is None else f"{r['r20']:+.1f}%".replace("-", "−")
            m.line(f"⛔ 已滿 {SLOTS} 檔，不買 {r['name']} {r['code']}（{sg} 分，20 日 {r20s}）", color="#64748B")
        for r in rows:
            if not r["ok"] and not r.get("blocked"):
                m.line(f"不買 {r['name']} {r['code']}：{r['why']}（收盤才符合也不補）", color="#64748B")
        m.note("✅ 進場條件：突破一年新高的族群龍頭，突破後 1～3 天 13:15 現價 ≥ 前高、站上 5 日線（> 最近 4 天收盤平均）、"
               "收黑或十字（≤ 開盤 × 1.003）、沒漲停 → 收盤集合競價買；抱到訊號日 +12 個交易日開盤賣。"
               f"最多同時 {SLOTS} 檔，空格不夠照分數（20 日、5 日漲幅大的優先）。只推播、不會下單")
        self.log(m.text())
        if self.send:
            try:
                self.send(m)
            except Exception as e:  # noqa: BLE001
                self.log(f"創新高動能推播失敗：{e}")

    def run(self, api, contracts: dict):
        self.log(f"創新高動能：觀察 {len(self.w)} 檔，13:15 判斷")

        def loop():
            while not self.done:
                now = datetime.now(TPE)
                if (now.hour, now.minute) >= AT:
                    try:
                        self.judge(api, contracts, now)
                    except Exception as e:  # noqa: BLE001
                        self.done = True
                        self.log(f"創新高動能判斷失敗：{e}")
                    break
                time.sleep(5)

        th = threading.Thread(target=loop, daemon=True)
        th.start()
        return th
