#!/usr/bin/env python3
"""
創新高動能（scan_new_high.py）13:15 盤中判斷：flow_live.py 啟動後在 13:15 用永豐快照看一次觀察名單（只看報價、不下單）
規格：docs/research/entry_timing_live.md 第 4 節（使用者 2026-12-23 決定「再加創新高當天收盤買」）
  前一晚 new_high.json 的 watch（合格：族群龍頭、突破日加權在季線上、營收加速 ≥ −3.1）
  13:15 現價全部成立才買：≥ 前高、> 最近 4 天收盤平均、≤ 今天開盤 × 1.003（收黑或十字）、還沒漲停
  → 推「13:25～13:30 收盤集合競價買，限價掛漲停價」；出場＝今天 +12 個交易日 09:00 開盤；不設停損
  不符合：當天不買（收盤才符合也不補）；0 檔也推原因；13:25 以後不推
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


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _known() -> list[str]:
    return sorted(f.stem for f in (DATA / "daily").glob("20*.json"))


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
        st = _load(OUT, None) or {"buys": [], "days": {}}
        if not late:
            have = {(b["code"], b["date"]) for b in st["buys"]}
            st["buys"] += [{"code": r["code"], "name": r["name"], "date": self.today, "px13": r["px13"], "time": r["time"], "sell": sell}
                           for r in buys if (r["code"], self.today) not in have]
        st["days"][self.today] = {"watch": len(self.w), "buy": [r["code"] for r in buys] if not late else [], "rows": rows,
                                  "late": late, "at": now.isoformat(timespec="seconds")}
        # days 全部保留（每週復盤重播讀 days[日期].rows[].px13，研究 12-23 要求不刪舊的）
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        if late:
            self.log(f"創新高動能：{now:%H:%M} 才判斷（13:25 以後），不推、不記買進")
            return
        m = Msg("🚀 創新高動能・13:15 收盤前買進", f"{now:%m/%d %H:%M}・觀察 {len(self.w)} 檔・買 {len(buys)} 檔", accent="#10B981")
        for r in buys:
            m.plan(r["name"], r["code"], "做多 1 單位", "13:25～13:30 收盤集合競價", f"{r['limitUp']:g}（漲停價），現價 {r['px13']:g}",
                   f"{md(sell)} 09:00 開盤（訊號日 +{SELL_N} 個交易日）", "開盤市價（前一晚會推）", "不設停損",
                   why=f"前高 {r['prior']:g}・4 日均 {r['avg4']:g}・開盤 {r['open']:g}")
        if not buys:
            m.line("0 檔：" + ("前一晚沒有合格的觀察名單（要族群龍頭放量突破一年新高、突破日加權在季線上、營收沒明顯減速）" if not self.w else "13:15 都不符合"), bold=True)
        for r in rows:
            if not r["ok"]:
                m.line(f"不買 {r['name']} {r['code']}：{r['why']}（收盤才符合也不補）", color="#64748B")
        m.note("✅ 進場條件：突破一年新高的族群龍頭，突破後 1～3 天 13:15 現價 ≥ 前高、站上 5 日線（> 最近 4 天收盤平均）、"
               "收黑或十字（≤ 開盤 × 1.003）、沒漲停 → 收盤集合競價買；抱到訊號日 +12 個交易日開盤賣。只推播、不會下單")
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
