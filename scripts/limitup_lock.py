#!/usr/bin/env python3
"""
漲停隔日黑K（一家主鎖）：收盤後產生明天的放空候選

研究（scripts/research_limitup_lock.py／_open.py／_broker.py，2022～2026/11，15,933 筆鎖漲停）：
  鎖漲停當天的買超集中在一個買方（把「同一人」的 9 個隔日沖分點合併後，主鎖佔前 15 大買超 ≥ 60%），
  隔天常開高後出貨：開高 2～7.5% 開盤放空、漲到昨收 +7.5% 停損（所有策略一律 +7.5%，使用者規定）、收盤回補，
  每筆淨 +1.06%（扣 0.23% 成本，停損用保守假設）、勝率約 48%、2022～2026 每年都賺（停損改漲停價會是 +1.65%，但不用）；
  主鎖是外資（大摩、小摩、高盛、瑞銀…）多半是法人建倉、隔天續強 → 排除
候選條件（參數在 data/strategy/daytrade_params.json 的 luLock；使用者 2026-12-06 固定主鎖 ≥ 0.6、開高 2～5%，每週調參不再改）：
  今天收盤鎖漲停（收＝最高＝漲停價）、成交 ≥ 1 億；合併後主鎖佔比 ≥ top1；主鎖不是外資
隔天：開盤跳空在 gapMin～gapMax（%）才空（盤中由 limitup_live.py 開盤即時判斷推 Telegram）；漲到昨收 +7.5% 停損；13:25 回補
資料：data/daily（當天行情）、富邦個股分點（fetch_limitup_brokers.py 同一個來源，存 data/research/limitup_brokers/<YYYY>.json）
輸出 data/strategy/limitup_lock.json：{asof, next, ready, params, cand: [...], locked: [...今天所有鎖漲停的籌碼摘要]}
用法：python scripts/limitup_lock.py [build|fill]（fill：補抓 data/daily 裡還沒有分點的鎖漲停日，給調參用）
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import DT_STOP, STOCK, TPE, _load, limit_up, next_trading_day, tick  # noqa: E402
import fetch_limitup_brokers as F  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("JSS_DATA_DIR", ROOT / "data"))
OUT = DATA / "strategy" / "limitup_lock.json"
STORE = DATA / "research" / "limitup_brokers"
MIN_VALUE = 1e8
# 使用者提供：大量鎖漲停時高機率是同一個人（隔日沖大戶）
SAME = {"凱基-台北", "凱基-城中", "統一", "統一-城中", "國票-敦北法人", "國票-安和", "富邦證券", "群益金鼎", "群益金鼎-館前"}
BIG = "隔日沖大戶"
FOREIGN = {"美商高盛", "台灣摩根士丹利", "摩根大通", "新加坡商瑞銀", "瑞士商瑞銀", "美林", "港商野村", "花旗環球", "港商麥格理",
           "法銀巴黎", "德意志", "港商德意志", "台灣匯立", "香港上海匯豐", "大和國泰", "法國興業", "港商法國興業", "美商傑富瑞", "港商聯昌"}
# 研究：這些分點當主鎖時隔天也偏黑K（兩段期間同向）→ 名單上標註
WEAK = {"凱基", "凱基-松山", "凱基-站前", "台新-台北", "富邦-南屯", "永豐金證券", "元大證券"}
DEFAULT = {"top1": 0.6, "gapMin": 2.0, "gapMax": 7.5}
# 籌碼「集中」分數（research_limitup_chaos.py：2022-23 挑因子、2024-26 樣本外驗證）——不是越亂越黑K，反而越集中越容易被開高倒貨
#   前 5 大佔買超 ≥ 90%、主要買超（≥ 當天量 1% 且 ≥ 20 張）≤ 5 家、週轉率 < 5%、成交 < 10 億，各 1 分
#   候選全部樣本外每筆 +0.79%／勝率 45%；≥ 3 分 +2.21%／57%；4 分 +2.71%／62%
SCORE_STAR = 3


def log(*a):
    print(f"[{datetime.now(TPE):%H:%M:%S}]", *a, flush=True)


def merged(buyers):
    """[(分點, 買超張)] → 合併同一人後 [(買方, 買超)]（大到小）"""
    agg: dict[str, float] = {}
    for n, v in buyers:
        k = BIG if n in SAME else n
        agg[k] = agg.get(k, 0) + v
    return sorted(agg.items(), key=lambda x: -x[1])


def features(rec: dict) -> dict | None:
    """富邦買超前 15 → 合併後主鎖、佔比、大戶佔比、前 3 名（原始分點）"""
    buys = [(x[0], x[4]) for x in rec.get("b", []) if x[4] > 0]
    tot = sum(v for _, v in buys)
    if rec.get("none") or tot <= 0:
        return None
    m = merged(buys)
    return {"main": m[0][0], "top1": round(m[0][1] / tot, 3), "big": round(sum(v for n, v in buys if n in SAME) / tot, 3),
            "foreign": m[0][0] in FOREIGN, "weak": m[0][0] in WEAK,
            "top3": [[n, round(v)] for n, v in sorted(buys, key=lambda x: -x[1])[:3]], "buyTot": round(tot)}


def score(rec: dict, v: list, shares: dict, code: str) -> dict:
    """籌碼集中分數（各 1 分）：前 5 大佔買超 ≥ 90%、主要買超（≥ 當天量 1% 且 ≥ 20 張）≤ 5 家、週轉 < 5%、成交 < 10 億"""
    buys = sorted((x[4] for x in rec.get("b", []) if x[4] > 0), reverse=True)
    vol = v[7] or 0
    n_major = sum(1 for x in buys if x >= max(vol * 0.01, 20))
    top5 = sum(buys[:5]) / sum(buys) if buys else 0
    turn = vol * 1000 / shares[code] * 100 if shares.get(code) else None
    sc = {"前5大≥90%": top5 >= 0.9, "主要買超≤5家": n_major <= 5, "週轉<5%": turn is not None and turn < 5, "成交<10億": (v[8] or 0) < 1e9}
    return {"top5": round(top5, 3), "nMajor": n_major, "turn": round(turn, 2) if turn is not None else None,
            "score": sum(sc.values()), "scoreWhy": "、".join(k for k, ok in sc.items() if ok)}


def locked(q: dict) -> list[str]:
    """當天收盤鎖漲停（收＝最高＝漲停價）、成交 ≥ 1 億的股票"""
    out = []
    for c, v in q.items():
        if not STOCK.fullmatch(c) or len(v) < 9 or not v[5] or v[6] is None or not v[3]:
            continue
        prev = v[5] - v[6]
        if prev > 0 and abs(v[5] - limit_up(prev)) < 1e-6 and abs(v[3] - v[5]) < 1e-6 and (v[8] or 0) >= MIN_VALUE:
            out.append(c)
    return out


class Store:
    def __init__(self):
        self.y: dict[str, dict] = {}
        self.dirty: set[str] = set()
        self.sess = requests.Session()
        self.sess.headers["User-Agent"] = "Mozilla/5.0"
        self.fails = 0   # 連續整檔抓不到幾檔；≥ 3 檔就當網站掛了，後面不再等（2026-12-31：富邦 410，27 檔空等 14 分鐘，把 08:30 的 85g 推播拖到 08:40）

    def _year(self, y):
        if y not in self.y:
            self.y[y] = _load(STORE / f"{y}.json", {}) or {}
        return self.y[y]

    def get(self, d: str, c: str, fetch: bool = True):
        k = f"{d}|{c}"
        yr = self._year(d[:4])
        if k in yr and not yr[k].get("none"):
            return yr[k]
        if not fetch:
            return yr.get(k)
        if self.fails >= 3:
            return None
        for attempt in range(3):
            try:
                r = self.sess.get(f"{F.SITE}/z/zc/zco/zco.djhtm", params={"a": c, "e": d, "f": d}, timeout=30)
                r.raise_for_status()
                rec = F.parse(r.content.decode("big5", "ignore"))
                yr[k] = rec
                self.dirty.add(d[:4])
                self.fails = 0
                time.sleep(0.8)
                return rec
            except requests.RequestException as e:
                log(f"{d} {c} 分點抓取失敗（第 {attempt + 1} 次）：{e}")
                if getattr(getattr(e, "response", None), "status_code", None) in (404, 410):
                    break   # 網址不存在／已移除：重試也一樣
                time.sleep(5 * (attempt + 1))
        self.fails += 1
        if self.fails == 3:
            log("連續 3 檔分點都抓不到，當作富邦分點網站暫時不能用，其他股票這次不抓（名單會標沒準備好）")
        return None

    def save(self):
        STORE.mkdir(parents=True, exist_ok=True)
        for y in self.dirty:
            (STORE / f"{y}.json").write_text(json.dumps(self.y[y], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        self.dirty.clear()


def params() -> dict:
    P = (_load(DATA / "strategy" / "daytrade_params.json", {}) or {}).get("current", {})
    return {**DEFAULT, **(P.get("luLock") or {})}


def build():
    daily = sorted((DATA / "daily").glob("20*.json"))
    doc = _load(daily[-1], {}) or {}
    d0, q = doc.get("date") or daily[-1].stem, doc.get("q") or {}
    if doc.get("partial"):
        log(f"{d0} 行情還不完整，不產生候選")
        return 0
    holidays = set((_load(DATA / "calendar.json", {}) or {}).get("holidays", []))
    nxt = next_trading_day(d0, holidays)
    p = params()
    shares = (_load(DATA / "strategy" / "shares.json", {}) or {}).get("shares", {})
    st = Store()
    codes = locked(q)
    log(f"{d0} 鎖漲停（成交 ≥ 1 億）{len(codes)} 檔，抓分點")
    rows, missing = [], []
    for c in sorted(codes, key=lambda c: -(q[c][8] or 0)):
        rec = st.get(d0, c)
        f = features(rec) if rec else None
        if f is None:
            missing.append(c)
            continue
        v = q[c]
        f = {**f, **score(rec, v, shares, c)}
        # 軋空風險（2026/5 起融資融券，樣本 823 筆）：融券餘額 ≥ 當天量 10% → 隔天放空每筆 −1.03%、勝率 22% → 一律降成 C
        mg = (doc.get("m") or {}).get(c)
        sb = mg[2] / (v[7] or 1) * 100 if mg and v[7] else None
        f["shortBal"] = round(sb, 1) if sb is not None else None
        f["squeeze"] = bool(sb is not None and sb >= 10)
        raw = v[5] * (1 + DT_STOP / 100)
        stop = round(int(raw / tick(raw) + 1e-6) * tick(raw), 2)   # 昨收 +7.5% 往下取到檔位（同 85g 的「漲到 X 回補」）
        rows.append({"code": c, "name": v[0], "close": v[5], "valueYi": round((v[8] or 0) / 1e8, 1), "limitNext": limit_up(v[5]), "stop": stop, **f})
    st.save()
    cand = [r for r in rows if r["top1"] >= p["top1"] and not r["foreign"]]
    cand.sort(key=lambda r: (-r["score"], -r["top1"]))
    for r in cand:
        r["openLo"] = round(r["close"] * (1 + p["gapMin"] / 100), 2)
        r["openHi"] = round(r["close"] * (1 + p["gapMax"] / 100), 2)
    ready = len(missing) <= max(1, len(codes) // 10)
    out = {"asof": d0, "next": nxt, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "ready": ready,
           "params": p, "nLocked": len(codes), "missing": missing, "cand": cand,
           "locked": sorted(rows, key=lambda r: -r["top1"]),
           "backtest": {"n": 897, "net": 1.11, "win": 55, "perDay": 1.7, "years": "2022～2026 每年都賺（每筆 +1.6／+1.6／+0.8／+0.7／+1.4%）",
                        "note": "合併後主鎖 ≥ 60%、非外資、隔日開高 2～5%：開盤空、漲到昨收 +7.5% 停損、收盤補（日線、停損保守假設、扣 0.23%；research_scorecard.py 2026-12-06）"}}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"明天 {nxt} 候選 {len(cand)} 檔（鎖漲停 {len(codes)}、分點缺 {len(missing)}）：" + "、".join(f"{r['name']}（{r['main']} {r['top1'] * 100:.0f}%）" for r in cand))
    return 0


def fill(days: int = 140):
    """data/daily 最近 days 個交易日的鎖漲停，沒有分點的補抓（給 daytrade_lab 調參／覆盤用）"""
    st = Store()
    n = 0
    for f in sorted((DATA / "daily").glob("20*.json"))[-days:]:
        doc = _load(f, {}) or {}
        d, q = doc.get("date") or f.stem, doc.get("q") or {}
        for c in locked(q):
            if st.get(d, c, fetch=False) is None:
                st.get(d, c)
                n += 1
                if n % 50 == 0:
                    st.save()
                    log(f"補抓 {n} 筆（{d}）")
    st.save()
    log(f"補抓完成 {n} 筆")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "fill":
        fill()
        return 0
    return build()


if __name__ == "__main__":
    sys.exit(main())
