#!/usr/bin/env python3
"""
漲停隔日黑K：籌碼越「亂」，隔天主力越難控盤 → 更容易黑K？各因子單獨與組合回測

樣本：research_limitup_lock.rows()（2022～2026/11 收盤鎖漲停、成交 ≥ 1 億，富邦買超／賣超前 15 分點）
交易（同上線 luLock）：隔天開高 2～7.5% 開盤空、漲到昨收 +7.5% 停損、收盤回補，扣 0.23%（日線、停損保守假設）
因子（都是漲停當天收盤後就知道）：
  籌碼：mTop1 合併同一人後主鎖佔比、nMajor 主要買超家數、top5、sellTop1 最大賣超佔前 15 賣超、sellPct 前 15 賣超÷當天量、
        lockPct 前 15 買超÷當天量、bigShare 隔日沖大戶佔買超、foreign 主鎖是外資
  交易熱度：dt 當沖比（dt_hist）、turn 週轉率（成交股數÷股數，shares.json 現在的股數近似）、volr 量比（÷20 日均量）
  型態：streak 連板、p5 近 5 日漲幅、ext 離 20 日均線、grp 同族群（theme_groups）當天漲停家數、value 成交金額
  盤中（1 分 K，2025 起約 4 成有）：lockT 最後一次鎖住的時間（分）、opens 鎖住後被打開次數
輸出 data/research/limitup_chaos.json；用法：python scripts/research_limitup_chaos.py
"""
from __future__ import annotations

import glob
import gzip
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import limitup_lock as LL  # noqa: E402
import research_limitup_lock as R  # noqa: E402
from build_strategy import DT_STOP, limit_up  # noqa: E402

DATA = R.DATA
COST = 0.23
GAP = (2.0, 7.5)


def build_rows():
    px = R.load_px()
    idx = {c: {x[0]: i for i, x in enumerate(d)} for c, d in px.items()}
    dt = {}
    for f in glob.glob(str(DATA / "research" / "dt_hist" / "20*.json")):
        for d, v in json.loads(Path(f).read_text(encoding="utf-8")).items():
            if v.get("tw") or v.get("tp"):
                dt[d] = {**(v.get("tw") or {}), **(v.get("tp") or {})}
    shares = (json.loads((DATA / "strategy" / "shares.json").read_text(encoding="utf-8")) or {}).get("shares", {})
    try:
        import theme_groups as tg
        G = tg.groups(DATA)
        grp_of = {}
        for g, cs in G.items():
            for c in cs:
                grp_of.setdefault(c, g)
    except Exception:  # noqa: BLE001
        grp_of = {}
    bars = {}
    for f in sorted((DATA / "research" / "intraday_1m").glob("*.json.gz")):
        for k, v in json.loads(gzip.decompress(f.read_bytes())).items():
            if v and v[1]:
                bars[k] = (v[0], {b[0]: b[1:] for b in v[1]})
    rows = []
    for f in sorted((DATA / "research" / "limitup_brokers").glob("*.json")):
        for key, rec in json.loads(f.read_text(encoding="utf-8")).items():
            if rec.get("none"):
                continue
            d, code = key.split("|")
            if code not in idx or d not in idx[code]:
                continue
            i = idx[code][d]
            dd = px[code]
            if i < 21 or i + 1 >= len(dd):
                continue
            _, o, h, lo, c, v = dd[i][:6]
            pc = dd[i - 1][4]
            if not pc or abs(c - limit_up(pc)) > 0.001 + 1e-6 * c or abs(h - c) > 0.001:
                continue
            o1, h1, l1, c1 = dd[i + 1][1:5]
            if not o1:
                continue
            gap = (o1 / c - 1) * 100
            stop = c * (1 + DT_STOP / 100)
            if o1 >= stop:
                ret, stopped = None, False
            elif h1 >= stop:
                ret, stopped = -(stop / o1 - 1) * 100 - COST, True
            else:
                ret, stopped = -(c1 / o1 - 1) * 100 - COST, False
            f_ = LL.features(rec)
            if not f_:
                continue
            buys = sorted((x[4] for x in rec.get("b", []) if x[4] > 0), reverse=True)
            sells = sorted((x[4] for x in rec.get("s", []) if x[4] > 0), reverse=True)
            vol = v / 1000
            tot_b, tot_s = sum(buys), sum(sells)
            streak, j = 0, i
            while j >= 1 and dd[j - 1][4] and abs(dd[j][4] - limit_up(dd[j - 1][4])) < 0.001 + 1e-6 * dd[j][4]:
                streak += 1
                j -= 1
            v20 = st.mean(x[5] for x in dd[i - 20:i]) or 1
            ma20 = st.mean(x[4] for x in dd[i - 19:i + 1])
            dtr = (dt.get(d) or {}).get(code)
            r = {"d": d, "code": code, "gap": gap, "ret": ret, "stopped": stopped,
                 "mTop1": f_["top1"], "bigShare": f_["big"], "foreign": f_["foreign"], "main": f_["main"],
                 "nMajor": sum(1 for x in buys if x >= max(vol * 0.01, 20)), "top5": sum(buys[:5]) / tot_b if tot_b else None,
                 "sellTop1": sells[0] / tot_s if tot_s else None, "sellPct": tot_s / vol * 100 if vol else None,
                 "lockPct": tot_b / vol * 100 if vol else None,
                 "dt": dtr / v * 100 if dtr and v else None, "turn": v / (shares[code] * 1) * 100 if shares.get(code) else None,
                 "volr": v / v20, "streak": streak, "p5": (c / dd[i - 5][4] - 1) * 100 if dd[i - 5][4] else None,
                 "ext": (c / ma20 - 1) * 100, "value": c * v / 1e8, "grp": grp_of.get(code)}
            b = bars.get(f"{d}|{code}")
            if b:
                pcb, m = b
                limbp = round((limit_up(pcb) / pcb - 1) * 1e4)
                ks = sorted(m)
                at = [k for k in ks if m[k][3] >= limbp - 1]     # 收在漲停的分鐘
                if at:
                    # 最後一次鎖住：最後一段連續收在漲停的起點；打開次數：收在漲停後下一根沒收在漲停的次數
                    last_start = at[-1]
                    for k in reversed(at):
                        if k - 1 in m and m[k - 1][3] >= limbp - 1:
                            last_start = k - 1
                        else:
                            break
                    r["lockT"] = last_start
                    r["opens"] = sum(1 for k in at if k + 1 in m and m[k + 1][3] < limbp - 1)
            rows.append(r)
    # 同族群當天鎖漲停家數
    cnt = defaultdict(int)
    for r in rows:
        if r["grp"]:
            cnt[(r["d"], r["grp"])] += 1
    for r in rows:
        r["grpN"] = cnt[(r["d"], r["grp"])] if r["grp"] else 0
    return rows


def stat(xs):
    r = [x["ret"] for x in xs]
    if len(r) < 20:
        return None
    yrs = sorted({x["d"][:4] for x in xs})
    yr = {y: round(st.mean([x["ret"] for x in xs if x["d"][:4] == y]), 2) for y in yrs if sum(1 for x in xs if x["d"][:4] == y) >= 10}
    return {"n": len(r), "net": round(st.mean(r), 2), "win": round(sum(v > 0 for v in r) / len(r) * 100), "stop": round(sum(x["stopped"] for x in xs) / len(xs) * 100),
            "years": yr, "allPos": bool(yr) and min(yr.values()) > 0}


def fmt(s):
    return "—" if not s else f"n{s['n']:>5} 淨 {s['net']:+.2f}% 勝 {s['win']}% 停損 {s['stop']}%｜" + " ".join(f"{y[2:]}:{v:+.1f}" for y, v in s["years"].items()) + (" ✓" if s["allPos"] else "")


BINS = {
    "mTop1": [0, 0.3, 0.45, 0.6, 0.75, 1.01], "nMajor": [0, 3, 6, 9, 12, 99], "top5": [0, 0.6, 0.7, 0.8, 0.9, 1.01],
    "sellTop1": [0, 0.2, 0.3, 0.45, 1.01], "sellPct": [0, 10, 20, 30, 999], "lockPct": [0, 20, 30, 45, 60, 999],
    "bigShare": [0, 0.2, 0.4, 0.6, 0.8, 1.01], "dt": [0, 20, 30, 40, 50, 101], "turn": [0, 2, 5, 10, 20, 999],
    "volr": [0, 1.5, 2.5, 4, 999], "streak": [1, 2, 3, 99], "p5": [-99, 10, 20, 35, 999], "ext": [-99, 10, 20, 30, 999],
    "grpN": [0, 1, 2, 4, 99], "value": [0, 3, 10, 30, 99999], "lockT": [0, 30, 120, 240, 999], "opens": [0, 1, 2, 4, 999],
}


def main():
    rows = build_rows()
    trade = [r for r in rows if r["ret"] is not None and GAP[0] <= r["gap"] < GAP[1]]
    cand = [r for r in trade if r["mTop1"] >= 0.6 and not r["foreign"]]
    print(f"樣本 {len(rows)}；隔天開高 {GAP[0]:g}～{GAP[1]:g}% 可交易 {len(trade)}；其中上線候選（主鎖 ≥ 60%、非外資）{len(cand)}")
    print(f"全部可交易：{fmt(stat(trade))}\n上線候選  ：{fmt(stat(cand))}")
    out = {"n": len(rows), "trade": stat(trade), "cand": stat(cand), "factors": {}}
    for k, edges in BINS.items():
        print(f"■ {k}")
        out["factors"][k] = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            s_all = stat([r for r in trade if r.get(k) is not None and lo <= r[k] < hi])
            s_c = stat([r for r in cand if r.get(k) is not None and lo <= r[k] < hi])
            out["factors"][k].append({"bin": f"{lo:g}～{hi:g}", "all": s_all, "cand": s_c})
            if s_all:
                print(f"  {lo:g}～{hi:g}：全部 {fmt(s_all)}\n  {'':{len(f'{lo:g}～{hi:g}')}}  候選 {fmt(s_c)}")
    (DATA / "research" / "limitup_chaos.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    import pickle
    (Path("/tmp") / "limitup_chaos_rows.pkl").write_bytes(pickle.dumps(rows))


if __name__ == "__main__":
    main()
