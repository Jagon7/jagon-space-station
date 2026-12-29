#!/usr/bin/env python3
"""
首頁「交易推薦」的每日資料（2026-12-25 使用者要求）→ data/strategy/trade_picks.json；只算、不推播、不下單

三塊：
  dt     隔天最值得留意的 5 檔黑K當沖空：六個前一晚就有名單的黑K策略合起來，照「收黑機率、賺賠比、夏普」歷史值排序
  groups 接下來最有機會往上的族群裡最強的 5 檔（方法與驗證 research_trade_picks.py groups）
  tx     加權指數整體方向（20／60／200 日均線）
歷史值（每個策略 × 前 60 日波動分組的收黑機率、賺賠比、夏普、樣本數）由 scripts/research_trade_picks.py 算好放 data/research/trade_picks/stats.json。
散戶擁擠力竭、弱勢股急漲（研究判定不建議）只當標籤，不單獨進前 5 檔：散戶擁擠力竭是盤中才出訊號，前一晚的候選九成以上不會成交。
低於因子門檻（strat_score，推播不列的）也不進前 5。在 dt-evening.yml、g85-morning.yml 的名單步驟之後跑，讀同一次建好的 public/data/*.json；
名單的「下一個交易日」對不上就不用那個策略，整塊沒資料就寫 null。
用法：python scripts/trade_picks.py [--dry-run]
"""
from __future__ import annotations

import json
import math
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_strategy import DT_STOP, TPE, next_trading_day, tick  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

DT = {"A": "股性黑K", "B": "弱勢股急漲", "L": "漲停隔日黑K", "G": "85g", "W": "空族群弱勢", "F": "高當沖比"}
RANK = ("A", "L", "G", "W")   # 2026-12-27 使用者取消高當沖比反轉（F）； 進排序的；弱勢股急漲研究判定「不建議、只記錄」→ 只當標籤
VCUT = (0.02, 0.03)          # 前 60 日平均 |收盤÷開盤−1|：<2%、2～3%、≥3%
VNAME = ("波動小", "波動中", "波動大")
METRICS = ("bk", "pay", "shp")
SHRINK = 300                 # 小樣本往「該策略全部」再往「全體」拉回，等效 300 筆


def vq(vol) -> int:
    """波動分組；缺值當中間"""
    return 1 if vol is None or vol != vol else sum(vol >= x for x in VCUT)


def bucket_scores(stats: dict, metrics=METRICS) -> dict:
    """{'A|2': 0～1}：每個指標在 18 格裡的百分位，三個指標等權平均"""
    ks = [k for k in stats if "|" in k]
    out = dict.fromkeys(ks, 0.0)
    for m in metrics:
        v = sorted(stats[k]["s_" + m] for k in ks)
        for k in ks:
            x = stats[k]["s_" + m]
            out[k] += (sum(y < x for y in v) + sum(y <= x for y in v)) / 2 / len(v) / len(metrics)
    return out


def pick_bucket(strats, q: int, sc: dict) -> tuple[float, float, str]:
    """這一檔被哪些策略選到 → (最好那格的分數, 所有格子分數的平均（同分時用）, 最好那格)"""
    ks = [f"{k}|{q}" for k in strats]
    best = max(ks, key=lambda k: sc[k])
    return sc[best], sum(sc[k] for k in ks) / len(ks), best


# ------------------------------------------------------------------ 每日資料
DATA, PUB = ROOT / "data", ROOT / "public" / "data"
RES = DATA / "research" / "trade_picks"
OUT = DATA / "strategy" / "trade_picks.json"
TOP_N = 5
WATCH_N = 20                 # 股性黑K、弱勢股急漲只看前一晚前 20 名（同回測）


def _load(p: Path, default=None):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _r(x, n=2):
    return None if x is None or not math.isfinite(x) else round(float(x), n)


def _tick_floor(p: float) -> float:
    t = tick(p)
    return round(math.floor(p / t + 1e-6) * t, 2)


def _tick_ceil(p: float) -> float:
    t = tick(p)
    return round(math.ceil(p / t - 1e-6) * t, 2)


def quotes(n: int) -> list[tuple[str, dict]]:
    """最近 n 個交易日的官方日線（舊 → 新）"""
    return [(f.stem, (_load(f, {}) or {}).get("q") or {}) for f in sorted((DATA / "daily").glob("20*.json"))[-n:]]


def body_vol(code: str, days: list) -> float | None:
    """前 60 日平均 |收盤 ÷ 開盤 − 1|，至少 54 天；停牌當平盤（同回測）"""
    v, seen = [], False
    for _, q in days:
        r = q.get(code)
        if r and r[2] and r[5]:
            seen = True
            x = abs(r[5] / r[2] - 1)
            if x <= 0.25:
                v.append(x)
        elif seen:
            v.append(0.0)
    return sum(v) / len(v) if len(v) >= 54 else None


def dt_lists(nxt: str) -> tuple[dict, list[str], bool]:
    """各策略的隔日名單 {策略: {代號: (名稱, 收盤, 進場條件)}}、沒進來的說明、當沖量到了沒"""
    out: dict = {k: {} for k in "ABLGWFX"}
    miss = []
    par = ((_load(DATA / "strategy" / "daytrade_params.json", {}) or {}).get("current") or {})

    def rng(close, lo, hi):
        a = f"≥ {_tick_ceil(close * (1 + lo / 100)):g}" if lo > -99 else ""
        b = f"≤ {_tick_floor(close * (1 + hi / 100)):g}" if hi < 99 else ""
        return "開盤 " + "、".join(x for x in (a, b) if x) if a or b else "開盤不是漲跌停"
    ok = lambda c: not c.get("noShort") and not c.get("disposed")  # noqa: E731
    bk = _load(DATA / "strategy" / "blackk2_today.json", {}) or {}
    if bk.get("date") == nxt:
        for k, key in (("A", "blackbody"), ("B", "weakpop")):
            for c in (bk.get(key) or [])[:WATCH_N]:
                if not c.get("block"):
                    out[k][c["code"]] = (c["name"], c["close"], f"開盤 < {c['stop']:g}、不是漲跌停 → 09:05 放空")
    else:
        miss.append("股性黑K")
    g = _load(PUB / "85g.json", {}) or {}
    if g.get("next") == nxt:
        for c in g.get("cand") or []:
            if ok(c) and not c.get("skip"):
                out["G"][c["code"]] = (c["name"], c["close"], f"開盤 {c['lo']:g}～{c['hi']:g}＋進場分數前一半 → 09:05 放空")
    else:
        miss.append("85g")
    w, p = _load(PUB / "group_weak.json", {}) or {}, par.get("gWeak") or {}
    if w.get("next") == nxt:
        for c in w.get("cand") or []:
            if ok(c):
                out["W"][c["code"]] = (c["name"], c["close"], rng(c["close"], p.get("gapMin", 0.0), p.get("gapMax", 99)) + " → 09:20 放空")
    else:
        miss.append("空族群弱勢")
    t = _load(PUB / "turnover.json", {}) or {}   # 高當沖比反轉 2026-12-27 使用者取消，不再進推薦；只用來看當沖量到了沒
    lu = _load(DATA / "strategy" / "limitup_lock.json", {}) or {}
    if lu.get("next") == nxt and lu.get("ready"):
        p = lu.get("params") or {}
        for c in lu.get("cand") or []:
            out["L"][c["code"]] = (c["name"], c["close"], rng(c["close"], p.get("gapMin", 2), min(p.get("gapMax", 7.5), 7.5)) + " → 09:01 放空")
    else:
        miss.append("漲停隔日黑K（分點還沒到齊）")
    x = _load(PUB / "exhaust.json", {}) or {}
    if x.get("next") == nxt:
        for c in x.get("cand") or []:
            out["X"][c["code"]] = (c["name"], c["close"], "")
    return out, miss, bool(t.get("next") == nxt and t.get("dtReady"))


def build_dt(asof: str, nxt: str) -> dict | None:
    stats, res = _load(RES / "stats.json"), _load(RES / "dt.json")
    if not stats or not res:
        return None
    L, miss, ready = dt_lists(nxt)
    if not any(L[k] for k in RANK) and len(miss) == 4:
        return None
    cell = stats["cells"]
    sc = bucket_scores({k: v for k, v in cell.items() if k[0] in RANK})
    low = set()
    try:                     # 低於因子門檻、推播不列的，這裡也不推薦
        import strat_score as SS
        ctx = SS.Ctx(nxt)
        for k, key in (("G", "g85"), ("W", "gWeak"), ("F", "dtFade"), ("X", "exhaust")):
            low |= {(k, c) for c in L[k] if (SS.score(key, c, ctx) or {}).get("status") == "no"}
    except Exception as e:  # noqa: BLE001
        print(f"因子評分失敗，這次不篩門檻：{e}")
    try:                     # 85g 進場分數怎麼開都過不了門檻的（推播不列）
        import entry_score
        low |= {("G", c) for c in entry_score.excluded("g85", nxt) if c in L["G"]}
    except Exception as e:  # noqa: BLE001
        print(f"進場分數讀不到，這次不排除：{e}")
    days = [x for x in quotes(60) if x[0] <= asof]
    rows, pool = [], {c for k in RANK for c in L[k] if (k, c) not in low}
    for c in pool:
        ks = [k for k in RANK if c in L[k] and (k, c) not in low]
        q = vq(body_vol(c, days))
        s1, s2, b = pick_bucket(ks, q, sc)
        name, close, _ = L[ks[0]][c]
        st = cell[b]
        val = (days[-1][1].get(c) or [None] * 9)[8]
        tags = [DT[k] for k in ks] + (["弱勢股急漲"] if c in L["B"] else []) + (["散戶擁擠力竭（盤中才確認）"] if c in L["X"] and ("X", c) not in low else [])
        rows.append({"code": c, "name": name, "strats": tags, "winRate": _r(st["bk"], 1), "winN": st["n"], "payoff": _r(st["pay"]), "sharpe": _r(st["shp"]), "ev": _r(st["ev"]),
                     "score": _r(s1 * 100, 0), "close": close, "stop": _tick_floor(close * (1 + DT_STOP / 100)), "cond": L[b[0]][c][2],
                     "why": f"用「{DT[b[0]]}・{VNAME[q]}」的歷史值（扣成本每筆 {st['ev']:+.2f}%，{st['nTrade']:,} 筆成交）" + ("；股性黑K 12-30 起改用偏黑分數排，歷史值是舊排法的" if b[0] == "A" else ""),
                     "_k": (-s1, -s2, -(val or 0))})
    rows.sort(key=lambda r: r.pop("_k"))
    m, rnd = res["main"], res["random"]
    note = (f"{'定案' if ready else '初版（當沖量還沒公布，晚點會更新）'}：{len(pool)} 檔候選取前 {min(TOP_N, len(rows))}。收黑機率、賺賠比、夏普是「同一個策略、同樣波動」過去的紀錄，不是這一檔自己的；"
            "收黑機率以全部候選計，賺賠比和夏普以有成交的計（夏普以每天做一筆換算）")
    if miss:
        note += "。還沒算進來：" + "、".join(miss)
    valid = (f"2023 年起每天照這個排序取 5 檔：每筆 {m['avg']:+.2f}%、夏普 {m['sharpe']:.2f}；隨機挑 5 檔平均 {rnd['avg'][0]:+.2f}%、{rnd['sharpe'][0]:.2f}。"
             f"賺比較多是因為賺的時候賺得大，收黑機率只差 {m['bk'] - rnd['bk'][0]:.0f} 個百分點（{m['bk']:.0f}% 對 {rnd['bk'][0]:.0f}%）")
    return {"note": note, "valid": valid, "poolN": len(pool), "stage": "final" if ready else "draft", "rows": rows[:TOP_N]}


def twii(asof: str) -> list[tuple[str, float]]:
    s = {r[0]: r[4] for r in (_load(DATA / "research" / "yahoo" / "_TWII.json", {}) or {}).get("d", []) if r[4]}
    for f in sorted((DATA / "daily").glob("20*.json"))[-15:]:      # 研究用的日線可能晚一天，用官方收盤補
        ix = (_load(f, {}) or {}).get("ix")
        if ix and ix[0]:
            s[f.stem] = ix[0]
    return [x for x in sorted(s.items()) if x[0] <= asof]


def build_tx(asof: str) -> dict | None:
    s, res = twii(asof), _load(RES / "tx.json")
    if len(s) < 200 or s[-1][0] != asof or not res:
        return None
    px = s[-1][1]
    ma = {n: sum(v for _, v in s[-n:]) / n for n in (20, 60, 200)}
    up = sum(px > v for v in ma.values())
    d = "up" if up == 3 else "down" if up == 0 else "flat"
    P = res["parts"]["全期"]
    a, b = P[d], P["all"]
    why = [f"加權 {px:,.0f}，" + "、".join(f"{'高於' if px > v else '低於'} {n} 日均線 {v:,.0f}（{(px / v - 1) * 100:+.1f}%）" for n, v in ma.items())]
    why.append(f"2005 年起這種狀態之後：隔天上漲 {a['1']['up']:.0f}%（平常 {b['1']['up']:.0f}%）、20 天後上漲 {a['20']['up']:.0f}%（平常 {b['20']['up']:.0f}%）、20 天平均 {a['20']['avg']:+.1f}%（平常 {b['20']['avg']:+.1f}%）")
    win = None if d == "flat" else _r(a["20"]["up"] if d == "up" else 100 - a["20"]["up"], 0)
    valid = {"up": "向上只是描述現在的趨勢，之後的上漲機率和平常幾乎一樣，不能單獨拿來做多",
             "down": f"向下之後比平常弱，但 20 天後續跌的比例只有約一半，2012～2019 年還完全沒用；不同的下跌段只有 {a['runs']} 次，不能單獨拿來放空",
             "flat": "三條均線方向不一致，不判斷"}[d]
    return {"dir": d, "label": {"up": "整體向上", "down": "整體向下", "flat": "不明"}[d], "why": why, "winRate": win, "winN": a["20"]["n"] if win is not None else None, "winNote": "20 個交易日後照這個方向走的比例", "valid": valid, "asof": asof}


def build_groups(asof: str, tx: dict | None, shorts: set) -> dict | None:
    """族群相對強度離一年高最近的 5 個族群，各拿離一年高最近的 1 檔（同分看 60 日漲幅）；20 日已漲 ≥ 30% 的不追、同股票不重複"""
    ti, res = _load(DATA / "strategy" / "main_groups.json", {}) or {}, (_load(RES / "groups.json") or {}).get("live")
    if ti.get("asof") != asof or not res:
        return None
    q = quotes(1)[-1][1]
    rows, used = [], set()
    for g in sorted(ti.get("groups") or [], key=lambda x: -x["gap"]):
        ms = [m for m in g["members"] if (m.get("valYi") or 0) >= 0.5 and (q.get(m["code"]) or [0] * 9)[5] and q[m["code"]][5] >= 10 and m.get("hi250")]
        cand = sorted((m for m in ms if m["code"] not in used and (m.get("r20") if m.get("r20") is not None else 999) < 30), key=lambda m: (-m["hi250"], -(m.get("r60") or -999)))
        if not cand:
            continue
        m = cand[0]
        used.add(m["code"])
        lead = max(ms, key=lambda x: x["valYi"])
        rows.append({"group": g["group"], "code": m["code"], "name": m["name"], "role": "龍頭＋最強" if lead is m else "最強", "ret": m["r20"], "winRate": None, "winN": None, "ev": None,
                     "close": q[m["code"]][5], "score": _r(100 + g["gap"], 0),
                     "why": (f"族群相對大盤的強度{'創一年新高' if g['gap'] >= 0 else '離一年高只差 %.1f%%' % -g['gap']}；個股收盤是一年高點的 {m['hi250']:.0f}%、日均成交 {m['valYi']:g} 億"
                             + ("" if lead is m else f"；成交最大的龍頭是{lead['name']}（{lead['code']}）") + ("；⚠ 同時在上面的黑K名單，方向相反" if m["code"] in shorts else ""))})
        if len(rows) >= TOP_N:
            break
    a = res["all"]
    d = (tx or {}).get("dir")
    st = {"up": "三均線之上", "down": "三均線之下"}.get(d)
    b = ((res["opt"].get(f"9 {st}才做") or {}).get("all") if st else None) or a
    for r in rows:
        r.update(winRate=_r(b["win"], 0), winN=b["n"], ev=_r(b["avg"]))
    valid = f"2012 年起照這個排序取 5 檔抱 20 天，每筆平均 {a['avg']:+.1f}%（同期全部股票 {a['avg'] - a['exPool']:+.1f}%），漲 20% 以上的機率 {a['p20']:.0f}%；勝率只有 {a['win']:.0f}%，靠少數大漲的賺。"
    if st:
        good = b["tPool"] >= 2
        valid += (f"現在加權在三條均線{'上' if d == 'up' else '下'}，這種時候每筆 {b['avg']:+.1f}%、比全部股票多 {b['exPool']:+.1f}%"
                  + ("" if good else "，等於沒有優勢 → 只當觀察名單，不建議照單買"))
    return {"note": "20 天內已漲超過 30% 的不列（追高，歷史上較差）。每檔股票只歸一個主要業務；用現在的分類，歷史數字會偏樂觀。買賣時點用隔天收盤買、第 20 個交易日後的早盤賣", "valid": valid, "horizon": "20 個交易日", "rows": rows}


def main() -> int:
    last = quotes(1)
    if not last:
        print("沒有日線，不產生")
        return 0
    asof = last[0][0]
    nxt = next_trading_day(asof, set((_load(DATA / "calendar.json", {}) or {}).get("holidays", [])))
    doc = {"asof": asof, "for": nxt, "updatedAt": datetime.now(TPE).isoformat(timespec="minutes"), "dt": None, "groups": None, "tx": None}

    def part(k, fn):
        try:
            doc[k] = fn()
        except Exception as e:  # noqa: BLE001
            print(f"{k} 失敗，寫 null：{type(e).__name__} {e}")
    part("dt", lambda: build_dt(asof, nxt))
    part("tx", lambda: build_tx(asof))
    part("groups", lambda: build_groups(asof, doc["tx"], {r["code"] for r in (doc["dt"] or {}).get("rows", [])}))
    old = _load(OUT, {}) or {}
    if old.get("asof", "") > asof:
        print(f"已有較新的 {old['asof']}，不覆蓋")
        return 0
    if old.get("for") == nxt:                      # 同一天重跑：這次算不出來的那塊沿用前一次
        for k in ("dt", "groups", "tx"):
            doc[k] = doc[k] or old.get(k)
    print(json.dumps(doc, ensure_ascii=False, indent=1))
    if "--dry-run" not in sys.argv:
        OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
