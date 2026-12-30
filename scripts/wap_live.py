#!/usr/bin/env python3
"""
疑似投信連續賣（盤中參考名單，2026-12-17 使用者選 WAP 乙案；研究 scripts/research_wap.py、docs/research/wap.md，只做賣方）

flow_live.py 盤中把每筆成交依內外盤（永豐 tick_type：1 外盤＝主動買、2 內盤＝主動賣）累加成每檔每 5 分鐘的主動買、主動賣金額；
11:30 用 09:00～11:30 的 30 根 5 分鐘 bar 算（同 research_wap.feats()）：
  股池：前一個交易日成交金額前 100 大個股（不含 ETF；研究資料是近 20 日平均前 100 大，差不多同一批）
  每根失衡＝(買 − 賣) ÷ (買＋賣)（只算有成交的 bar）；至少 21 根有成交
  tstat＝平均 ÷ 母體標準差 × √根數；tstat ≤ −4.76 → 名單，取最小 5 檔；沒有就推「0 檔」
只當參考、不是交易訊號（順勢放空到收盤回測每筆 −0.4%，扣成本）；只看報價、不下單
存檔：data/flow/wap_list.json（給網站、研究月檢），收盤後 fill() 補投信實際買賣超（data/insti，T86／櫃買）與隔天投信
用法：python scripts/wap_live.py fill   （晚上 active-cost.yml 跑；補還沒填的日子）
"""
from __future__ import annotations

import json
import os
import statistics as st
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "flow" / "wap_list.json"
TPE = timezone(timedelta(hours=8))
TOP, KT, MIN_BARS, TH, NMAX = 100, 30, 21, -4.76, 5   # 前 100 大、11:30（bar < 30）、至少 21 根、門檻、最多 5 檔
NOTE = "只當參考，不是交易訊號；順勢放空到收盤回測每筆 −0.4%（扣成本），不要追"
ACC = ("準確度（樣本外 10/5～12/17）：投信當天賣超 ≥ 10% 成交量 32%（基準 8%）、≥ 20% 21%（基準 4%）、"
       "明天投信繼續賣 57%（基準 33%）；資料只有 126 天")


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def pool(q: dict) -> list[str]:
    """前一個交易日成交金額前 100 大個股（不含 ETF，同研究 orderflow_ticks 的股池）"""
    return sorted((c for c, v in q.items() if len(c) == 4 and c.isdigit() and c[0] != "0" and v and v[8]), key=lambda c: -q[c][8])[:TOP]


def feats(bars: dict) -> dict | None:
    """bars：{bar: [買金額, 賣金額]}；同 research_wap.feats()（只用 bar < 30）"""
    pre = [(b, x) for b, x in sorted(bars.items()) if 0 <= b < KT]
    if len(pre) < KT * 0.7:
        return None
    buy, sell = sum(x[0] for _, x in pre), sum(x[1] for _, x in pre)
    if buy + sell <= 0:
        return None
    per = [(x[0] - x[1]) / (x[0] + x[1]) for _, x in pre if x[0] + x[1] > 0]
    sd = st.pstdev(per) if len(per) > 2 else 0
    tstat = st.mean(per) / sd * len(per) ** 0.5 if sd else 0.0
    return {"imb": round((buy - sell) / (buy + sell), 4), "tstat": round(tstat, 2), "bars": len(pre),
            "buy": round(buy / 1e8, 2), "sell": round(sell / 1e8, 2)}


class WapWatch:
    def __init__(self, codes: list[str], names: dict, send=None, log=print):
        self.codes = set(codes)
        self.names, self.send, self.log = names, send, log
        self.lock = threading.Lock()
        self.bars: dict[str, dict[int, list]] = {}
        self.px: dict[str, tuple] = {}
        self.done = False

    @classmethod
    def load(cls, **kw):
        daily = sorted((DATA / "daily").glob("20*.json"))
        q = (_load(daily[-1], {}) or {}).get("q") or {}
        codes = pool(q)
        return cls(codes, {c: q[c][0] for c in codes}, **kw) if codes else None

    def feed(self, code: str, tm: datetime, tick_type: int, amount: float, close: float = 0.0, chg: float = 0.0):
        if code not in self.codes or not amount:
            return
        b = (tm.hour * 60 + tm.minute - 540) // 5
        if b < 0 or b >= KT:
            return
        with self.lock:
            x = self.bars.setdefault(code, {}).setdefault(b, [0.0, 0.0])
            if tick_type == 1:
                x[0] += amount
            elif tick_type == 2:
                x[1] += amount
            self.px[code] = (close, chg)

    def check(self, now: datetime):
        if self.done or (now.hour, now.minute) < (11, 30):
            return
        self.done = True
        cut = getattr(self, "cut_at", None)   # flow_live 永豐流量快用完、11:30 前停訂了股池 → 資料不完整，不出名單
        if cut:
            from line_flex import Msg
            m = Msg("🕵️ 疑似投信連續賣（盤中參考）", f"{now:%m/%d} 11:30", accent="#64748B")
            why = getattr(self, "cut_why", None) or f"永豐行情流量快用完，{cut} 起停訂股池的逐筆"
            m.line(f"⚠️ 今天不出名單：{why}，09:00～11:30 資料不完整 → 有沒有符合：不知道", color="#DC2626")
            self.log(m.text())
            if self.send:
                try:
                    self.send(m)
                except Exception as e:  # noqa: BLE001
                    self.log(f"疑似投信連續賣推播失敗：{e}")
            return
        with self.lock:
            bars = {c: dict(v) for c, v in self.bars.items()}
            px = dict(self.px)
        rows, nok = [], 0
        for c in self.codes:
            f = feats(bars.get(c, {}))
            if f is None:
                continue
            nok += 1
            if f["tstat"] <= TH:
                cl, chg = px.get(c, (None, None))
                rows.append({"code": c, "name": self.names.get(c, c), **f, "px": cl, "chg": round(chg, 2) if chg is not None else None})
        rows.sort(key=lambda r: r["tstat"])
        rows = rows[:NMAX]
        day = now.date().isoformat()
        rec = {"date": day, "at": now.strftime("%H:%M"), "pool": len(self.codes), "valid": nok, "th": TH, "list": rows}
        save(rec)
        self.log(f"疑似投信連續賣：股池 {len(self.codes)}、有效 {nok}、名單 {len(rows)} 檔")
        self.push(rec)

    def push(self, rec: dict):
        from line_flex import Msg
        rows = rec["list"]
        m = Msg("🕵️ 疑似投信連續賣（盤中參考）", f"{rec['date'][5:].replace('-', '/')} {rec['at']}・前 {rec['pool']} 大成交", accent="#64748B")
        m.line(f"⚠️ {NOTE}", color="#DC2626", bold=True)
        m.section("名單", f"{len(rows)} 檔")
        if rows:
            for r in rows:
                m.stock(r["name"], r["code"], f"t {r['tstat']:.1f}", "" if r["chg"] is None else f"{r['chg']:+.1f}%", up=False,
                        sub=f"09:00～11:30 主動賣 {r['sell']:g} 億／主動買 {r['buy']:g} 億・失衡 {r['imb'] * 100:+.0f}%・{r['bars']} 根有成交")
        else:
            m.line(f"0 檔：{rec['valid']} 檔有足夠成交（≥ {MIN_BARS} 根 5 分鐘 bar），沒有一檔 t 值 ≤ {TH}", color="#64748B")
        m.line(f"條件：09:00～11:30 每 5 分鐘主動買賣失衡一路偏賣（t 值 ≤ {TH}，像演算法拆單在賣），取最低 {NMAX} 檔", color="#64748B")
        m.note(ACC + "。盤中看不到是誰在賣，這是型態推測；收盤後會對照投信實際買賣超。只看報價、不下單")
        self.log(m.text())
        if self.send:
            try:
                self.send(m)
            except Exception as e:  # noqa: BLE001
                self.log(f"疑似投信連續賣推播失敗：{e}")


def save(rec: dict, keep: int = 250):
    doc = _load(OUT, {}) or {}
    days = [x for x in doc.get("days") or [] if x.get("date") != rec["date"]] + [rec]
    days.sort(key=lambda x: x["date"])
    doc = {"updatedAt": datetime.now(TPE).isoformat(timespec="minutes"),
           "note": "疑似投信連續賣（盤中參考名單，scripts/wap_live.py）：11:30 用 09:00～11:30 的 5 分鐘主動買賣失衡 t 值 ≤ −4.76、最多 5 檔。"
                   "list[].trust＝投信當天買賣超（張）、trustPct＝÷ 當天成交張數 %、trustNext／trustNextPct＝下一個交易日；收盤後補（data/insti）。" + NOTE,
           "th": TH, "days": days[-keep:]}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")


def _trust(day: str, code: str):
    ins = _load(DATA / "insti" / f"{day}.json", None)
    if ins is None:
        return None, None
    q = (_load(DATA / "daily" / f"{day}.json", {}) or {}).get("q") or {}
    r = ins.get(code)
    net = r[3] if r and len(r) > 3 else 0   # [名稱, 市場, 外資, 投信, 自營, 合計]（張）；沒列＝0
    vol = (q.get(code) or [None] * 9)[7]
    return net, (round(net / vol * 100, 1) if vol else None)


def fill() -> int:
    doc = _load(OUT, {}) or {}
    days = doc.get("days") or []
    ins_days = sorted(p.stem for p in (DATA / "insti").glob("20*.json"))
    n = 0
    for rec in days:
        nxt = next((d for d in ins_days if d > rec["date"]), None)
        for r in rec.get("list") or []:
            if r.get("trust") is None:
                net, pct = _trust(rec["date"], r["code"])
                if net is not None:
                    r["trust"], r["trustPct"] = net, pct
                    n += 1
            if r.get("trustNext") is None and nxt:
                net, pct = _trust(nxt, r["code"])
                if net is not None:
                    r["trustNext"], r["trustNextPct"], r["nextDate"] = net, pct, nxt
                    n += 1
    if n:
        doc["days"] = days
        doc["updatedAt"] = datetime.now(TPE).isoformat(timespec="minutes")
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"疑似投信連續賣：補了 {n} 個投信買賣超欄位")
    return 0


if __name__ == "__main__":
    if (sys.argv[1] if len(sys.argv) > 1 else "") == "fill":
        sys.exit(fill())
    print(__doc__)
