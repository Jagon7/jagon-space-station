#!/usr/bin/env python3
"""
自動下單每日結果（2026-12-29 使用者：每天要明細表＋每檔進出場點圖，網頁一個分頁、Telegram 推播）
收盤後由 autotrade_sim.py daily 呼叫（另一個步驟，出錯不影響下單）：
  券商當天的委託成交（時間、張數、均價）＋ 1 分 K → 網頁 /autotrade「每日結果」（要密碼）＋ Telegram（明細文字＋圖）
張數、金額不寫進 log 和 repo（公開的）
"""
from __future__ import annotations

import io
import json
import time
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))
hms = lambda s: f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"  # noqa: E731


def sec(ts):
    """成交時間 → 當天第幾秒（台灣時間）"""
    t = datetime.fromtimestamp(ts, TPE)
    return t.hour * 3600 + t.minute * 60 + t.second


def bars(k, day):
    """永豐 kbars → [[分, 最高, 最低, 收, 量(張)], ...]；分＝0 是 09:00 那一分鐘。永豐的 ts 是台灣時間當成 UTC、K 棒標結束時間"""
    out = {}
    for ts, h, lo, c, v, amt in zip(k.ts, k.High, k.Low, k.Close, k.Volume, k.Amount):
        t = datetime.fromtimestamp(ts / 1e9, timezone.utc)
        if t.date().isoformat() == day:
            out[(t.hour - 9) * 60 + t.minute] = [float(h), float(lo), float(c), int(v), float(amt)]
    shift = 1 if out and min(out) >= 1 else 0
    return [[m - shift, *x] for m, x in sorted(out.items()) if 0 <= m - shift <= 270]


def five(k, day):
    """永豐 kbars → 早盤力竭用的 5 分 K {第幾根: [開, 高, 低, 收]}"""
    out = {}
    L = [(datetime.fromtimestamp(t / 1e9, timezone.utc), *x) for t, *x in zip(k.ts, k.Open, k.High, k.Low, k.Close)]
    L = sorted(x for x in L if x[0].date().isoformat() == day)
    shift = 1 if L and (L[0][0].hour, L[0][0].minute) != (9, 0) else 0
    for t, o, h, lo, c in L:
        b = out.setdefault(((t.hour - 9) * 60 + t.minute - shift) // 5, [o, h, lo, c])
        b[1], b[2], b[3] = max(b[1], h), min(b[2], lo), c
    return out


def kind(why):
    """沒進場的原因分類"""
    for k, words in (("程式問題", ("程式比",)), ("額度不夠", ("額度", "總額")), ("名額已滿", ("選滿",)), ("不能先賣後買", ("不能先賣後買",)), ("不知道", ("不知道",)),
                     ("拿不到價格", ("拿不到", "沒有成交", "才判斷")), ("碰過停損價", ("停損價",)), ("掛單沒成交", ("都沒成交", "最晚進場", "委託", "不追"))):
        if any(w in why for w in words):
            return k
    return "不符進場條件"


def tally(L):
    """[{why}] → 名額已滿 68、不符進場條件 3"""
    G = {}
    for x in L:
        G[kind(x["why"])] = G.get(kind(x["why"]), 0) + 1
    return "、".join(f"{k} {n}" for k, n in sorted(G.items(), key=lambda t: -t[1]))


def vwap(B):
    """到每一分鐘為止的當日均價（成交金額 ÷ 成交量）"""
    a = v = 0
    out = []
    for *_, vol, amt in B:
        a, v = a + amt, v + vol
        out.append(round(a / v / 1000, 2) if v else None)
    return out


def reality(rows, charts, cost):
    """模擬成交價有些市場當分鐘根本沒出現過 → (成交筆數, 超出當分鐘高低價的筆數, 改用當分鐘碰得到的價格後的損益)"""
    n = odd = 0
    pnl = 0.
    for r in rows:
        B = {b[0]: b for b in charts[r["code"]]["bars"]}
        v = {"S": 0., "B": 0.}
        for t, s, px, q in r["fills"]:
            b = B.get(t // 60 - 540)
            c = min(max(px, b[2]), b[1]) if b else px
            n, odd = n + 1, odd + (abs(c - px) > 1e-6)
            v[s] += c * q
        if r["covered"] == r["qty"]:
            pnl += (v["S"] - v["B"] - v["S"] * cost) * 1000
    return n, odd, round(pnl)


def build(day, orders, rep, names, cost, getbars, info, mode="sim"):
    """orders＝SimBroker.orders()；rep＝當天的 autotrade_sim.json 紀錄；names＝字母 → (策略代碼, 名稱)"""
    meta = {(r["strat"], r["code"]): r for r in rep["rows"]}
    pos = {}
    for x in orders:
        tag = x["tag"]
        if len(tag) > 2 and tag[0] in names and tag[-1] in "EX":
            pos.setdefault(tag[:-1], {"E": [], "X": []})[tag[-1]] += x["deals"]
    rows = []
    for key, p in pos.items():
        if not p["E"]:
            continue
        sid, sname = names[key[0]]
        m = meta.get((sid, key[1:]), {})
        S = {s: sum(q for _, q, _ in p[s]) for s in "EX"}
        A = {s: sum(px * q for px, q, _ in p[s]) / S[s] if S[s] else None for s in "EX"}
        T = {s: sorted(sec(t) for *_, t in p[s]) for s in "EX"}
        r = {"strat": sname, "code": key[1:], "name": m.get("name", ""), "side": "空", "qty": S["E"], "covered": S["X"], "entry": round(A["E"], 3), "exit": A["X"] and round(A["X"], 3),
             "in": [hms(T["E"][0]), hms(T["E"][-1])], "out": [hms(T["X"][0]), hms(T["X"][-1])] if T["X"] else None, "amount": round(A["E"] * S["E"] * 1000),
             "stop": m.get("stop"), "why": m.get("why"), "slip": m.get("slipTicks"),
             "pnl": round((A["E"] - A["X"] - A["E"] * cost) * S["X"] * 1000) if S["X"] else None, "ret": round((1 - A["X"] / A["E"] - cost) * 100, 2) if S["X"] else None,
             "fills": sorted([sec(t), "S" if s == "E" else "B", px, q] for s in "EX" for px, q, t in p[s])}
        rows.append(r)
    order = [n for _, n in names.values()]
    rows.sort(key=lambda r: (order.index(r["strat"]), r["in"][0]))
    charts = {}
    for c in dict.fromkeys(r["code"] for r in rows):
        i, B = info(c), getbars(c)
        charts[c] = {"prev": i and i[1], "bars": [b[:5] for b in B], "vwap": vwap(B), "vol": sum(b[4] for b in B)}
    fills, odd, adj = reality(rows, charts, cost)
    done = [r for r in rows if r["ret"] is not None]
    label = {s: n for s, n in names.values()}
    out = lambda L, f: [{"strat": label.get(r["strat"], r["strat"]), "code": r["code"], "name": r["name"], "why": r[f], "kind": kind(r[f])} for r in L]  # noqa: E731
    skips = out([r for r in rep["rows"] if "skip" in r], "skip")
    pool = out(rep.get("pool", []), "why")
    return {"date": day, "mode": mode, "cost": cost, "rows": rows, "skips": skips, "pool": pool, "strats": order, "charts": charts,
            "sum": {"fills": fills, "odd": odd, "adj": adj, "n": len(rows), "win": sum(r["ret"] > 0 for r in done), "pnl": sum(r["pnl"] for r in done), "ret": round(sum(r["ret"] for r in done) / len(done), 2) if done else None,
                    "amount": sum(r["amount"] for r in rows), "stops": sum(r["why"] == "停損" for r in rows), "open": sum(r["qty"] > r["covered"] for r in rows)}}


def text(d):
    """Telegram 明細"""
    s = d["sum"]
    md = f"{int(d['date'][5:7])}/{int(d['date'][8:])}"
    out = [f"📋 {md} 每日結果：{s['n']} 筆，{s['win']} 賺 {s['n'] - s['win'] - s['open']} 賠，合計 {s['pnl']:+,} 元，平均每筆 {s['ret']:+.2f}%（扣估計成本）" if s["ret"] is not None else f"📋 {md} 每日結果：沒有已平倉的交易",
           f"累計進場 {s['amount'] / 1e4:,.0f} 萬、停損 {s['stops']} 筆、沒補回 {s['open']} 筆、沒進場 {len(d['skips'])} 筆"]
    if s["odd"]:
        out.append(f"模擬成交 {s['fills']} 筆中有 {s['odd']} 筆超出當分鐘真實高低價；改用碰得到的價格算約 {s['adj']:+,} 元（估計）")
    last = None
    for r in d["rows"]:
        if r["strat"] != last:
            last = r["strat"]
            G = [x for x in d["rows"] if x["strat"] == last]
            out += ["", f"【{last}】{len(G)} 筆，{sum(x['pnl'] or 0 for x in G):+,} 元"]
        out.append(f"・{r['name']}{r['code']} 空 {r['qty']} 張\n　進 {r['in'][0]} 均 {r['entry']:g} → " + (f"出 {r['out'][-1]} 均 {r['exit']:g}（{r['why']}）\n　{r['ret']:+.2f}%，{r['pnl']:+,} 元" if r["out"] else "還沒補回"))
    if d["skips"]:
        out += ["", "沒進場：" + "；".join(f"{x['name']}{x['code']}（{x['why']}）" for x in d["skips"])]
    if d.get("pool"):
        out += ["", f"候選名單裡其他沒進場的 {len(d['pool'])} 檔（每檔原因在網頁）："]
        out += [f"・{s}：{tally(L)}" for s in d["strats"] if (L := [x for x in d["pool"] if x["strat"] == s])]
    return "\n".join(out)


def merged(F):
    """同一分鐘同方向的成交合成一點 [(秒, 方向, 均價, 張數)]"""
    G = {}
    for t, s, px, q in F:
        G.setdefault((t // 60, s), []).append((t, px, q))
    return [(sum(t * q for t, _, q in L) / (n := sum(q for *_, q in L)), s, sum(p * q for _, p, q in L) / n, n) for (_, s), L in G.items()]


def pp(p, prev, sep="（{}）"):
    """價格（相對昨收的漲跌幅）"""
    return f"{p:g}" + (sep.format(f"{(p / prev - 1) * 100:+.2f}%") if prev else "")


def draw(d, code):
    """一檔一張：分時價、當日均價、昨收、停損、S 進場／B 回補、每分鐘成交量 → png bytes"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    have = {f.name for f in fm.fontManager.ttflist}
    plt.rcParams["font.family"] = [f for f in ("Noto Sans CJK TC", "Noto Sans CJK JP", "WenQuanYi Zen Hei", "DejaVu Sans") if f in have]
    C, R = d["charts"][code], [r for r in d["rows"] if r["code"] == code]
    B, prev = C["bars"], C["prev"]
    ink, dim, up, dn = "#e6ebf5", "#8b97ab", "#f05252", "#22a45a"
    fig, (a, b) = plt.subplots(2, 1, figsize=(9, 7), dpi=130, sharex=True, gridspec_kw={"height_ratios": [3, 1], "hspace": .04}, facecolor="#0a0f1a")
    x = [q[0] for q in B]
    for z in (a, b):
        z.set_facecolor("#0a0f1a")
        z.grid(color="#1d293b", lw=.7)
        z.tick_params(colors=dim, labelsize=10, length=0)
        for s in z.spines.values():
            s.set_color("#33415a")
    a.fill_between(x, [q[2] for q in B], [q[1] for q in B], color="#f5c542", alpha=.22, lw=0)
    a.plot(x, [q[3] for q in B], color="#f5c542", lw=1.5, label="股價")
    a.plot(x, C["vwap"], color="#c084fc", lw=1.2, label="當日均價")
    if prev:
        a.axhline(prev, color=dim, lw=1, label=f"昨收 {prev:g}")
    ys = [q[1] for q in B] + [q[2] for q in B] + [f[2] for r in R for f in r["fills"]] + ([prev] if prev else [])
    lo, hi = min(ys), max(ys)
    stop = next((r["stop"] for r in R if r["stop"]), None)
    wide = bool(prev) and max(hi / prev - 1, 1 - lo / prev) > .1005      # 新股等沒有漲跌幅限制的
    if stop and (prev or stop <= hi + (hi - lo) * .35):
        a.axhline(stop, color="#fb923c", lw=1.1, ls=(0, (5, 4)), label=f"停損 {pp(stop, prev)}")
        hi = max(hi, stop)
    pad = (hi - lo) * .12 or 1
    a.set_ylim(*((lo - pad, hi + pad) if wide or not prev else (prev * .9, prev * 1.1)))      # 2026-12-30 使用者：固定相對昨收 −10%～+10%
    if prev:      # 右軸：相對昨收 %，和左軸同一個刻度
        L, H = ((v / prev - 1) * 100 for v in a.get_ylim())
        st = next((v for v in (5, 10, 20, 50) if (H - L) / v <= 10), 100) if wide else 2
        pc = [k * st for k in range(-int(-L // st), int(H // st) + 1)] if wide else list(range(-10, 11, 2))
        at = [prev * (1 + v / 100) for v in pc]
        a.set_yticks(at, [f"{v:.2f}" if v < 100 else f"{v:.1f}" for v in at])
        z = a.secondary_yaxis("right")
        z.set_yticks(at, [f"{v:+g}%" if v else "0%" for v in pc])
        z.tick_params(colors=dim, labelsize=10, length=0)
        z.spines["right"].set_color("#33415a")
    edge = lambda p, dy: -dy if prev and not wide and (p / prev - 1) * dy > .085 * abs(dy) else dy      # 靠近上下緣的字放到裡面  # noqa: E731
    for q, i, w, dy in ((max(B, key=lambda q: q[1]), 1, "高", 7), (min(B, key=lambda q: q[2]), 2, "低", -7)):
        dy = edge(q[i], dy)
        a.annotate(f"{w} {pp(q[i], prev, ' {}')}", (q[0], q[i]), xytext=(0, dy), textcoords="offset points", color=ink, fontsize=10, ha="right" if q[0] > 160 else "left", va="bottom" if dy > 0 else "top", zorder=7)
    pts = [(m, i) for i, r in enumerate(R) for m in merged(r["fills"])]
    for (t, s, px, _), _i in pts:
        a.scatter([t / 60 - 540], [px], s=190, color=dn if s == "S" else up, edgecolors="white", linewidths=1.2, zorder=5, clip_on=False)
        a.text(t / 60 - 540, px, s, color="white", fontsize=9, weight="bold", ha="center", va="center_baseline", zorder=6)
    b.bar(x, [q[4] for q in B], color="#7aa2f7", width=.8)
    b.set_ylabel("每分鐘張數", color=dim, fontsize=10)
    b.set_xlim(-4, 274)
    b.set_xticks(range(0, 271, 30), [f"{9 + m // 60:02d}:{m % 60:02d}" for m in range(0, 271, 30)])
    a.legend(loc="lower center", bbox_to_anchor=(.5, 1.0), ncol=4, frameon=False, labelcolor=dim, fontsize=10)
    L = [f"{r['name']} {code}　{r['strat']}　空 {r['qty']} 張　" + (f"{r['ret']:+.2f}%　{r['pnl']:+,} 元" if r["ret"] is not None else "還沒補回") for r in R]
    for r in R:
        L.append(f"S 進場 {r['in'][0]}～{r['in'][1]} 均 {pp(round(r['entry'], 2), prev)}" + (f"　B 回補 {r['out'][0]}～{r['out'][1]} 均 {pp(round(r['exit'], 2), prev)}（{r['why']}）" if r["out"] else ""))
    L.append(f"{d['date']}　當天總成交量 {C['vol']:,} 張" + ("　模擬單" if d["mode"] == "sim" else "") + "　括號是相對昨收漲跌幅" + ("　沒有漲跌幅限制，刻度超過 ±10%" if wide else ""))
    n = len(L)
    fig.subplots_adjust(left=.09, right=.925, bottom=.05, top=1 - (.075 + .036 * n))
    for i, t in enumerate(L):
        fig.text(.09, .975 - .036 * i, t, color=ink if i < len(R) else dim, fontsize=13 if i < len(R) else 10.5, weight="bold" if i < len(R) else "normal", va="top")
    f = io.BytesIO()
    fig.savefig(f, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    return f.getvalue()


def album(tok, chat, pics, log=print):
    """[(檔名, 說明, png)] → Telegram 相簿，每則最多 10 張；送不出去回 False"""
    import requests
    ok = True
    tok = tok.strip().removeprefix("bot")
    for i in range(0, len(pics), 10):
        P = pics[i:i + 10]
        if len(P) == 1:
            url, data, files = "sendPhoto", {"chat_id": chat, "caption": P[0][1]}, {"photo": (P[0][0], P[0][2])}
        else:
            media = [{"type": "photo", "media": f"attach://p{j}", "caption": c} for j, (_, c, _) in enumerate(P)]
            url, data, files = "sendMediaGroup", {"chat_id": chat, "media": json.dumps(media, ensure_ascii=False)}, {f"p{j}": (n, b) for j, (n, _, b) in enumerate(P)}
        good = False
        for n in range(3):
            try:
                r = requests.post(f"https://api.telegram.org/bot{tok}/{url}", data=data, files=files, timeout=90)
                good = r.status_code == 200
                log("Telegram 圖", r.status_code)
                if good or r.status_code == 400:
                    break
                time.sleep(min(60, ((r.json().get("parameters") or {}).get("retry_after") or 5) + 1))
            except (requests.RequestException, ValueError) as e:   # 不印內容：網址裡有機器人金鑰
                log(f"Telegram 圖連線錯誤 {type(e).__name__}")
                time.sleep(5)
        ok = ok and good
    return ok
