#!/usr/bin/env python3
"""漲停隔日黑K（luLock）回報 SOP 用：基準＋10 個優化點＋和每日紀錄逐筆比對。用法：python3 scripts/research_lulock_sop.py"""
import sys, json, glob, statistics as st
from pathlib import Path
from collections import defaultdict
sys.path.insert(0, "scripts")
import research_scorecard as S
import limitup_lock as LL
import strat_metrics as M
from build_strategy import limit_up

P = S.params()["luLock"]
recs = {}
for f in glob.glob("data/research/limitup_brokers/20*.json"):
    recs.update(json.loads(Path(f).read_text(encoding="utf-8")))
shares = (json.loads(Path("data/strategy/shares.json").read_text(encoding="utf-8")) or {}).get("shares", {})
tw = S._twii(); tws = sorted(tw)
first = min(k.split("|")[0] for k in recs)
print("分點資料起訖", first, max(k.split("|")[0] for k in recs), "筆數", len(recs))

# 全部鎖漲停事件（不設 top1／外資條件），記下特徵
ev = []
nolock = nobroker = 0
for t, xs in S.by_day().items():
    if t < first: continue
    for c, i in xs:
        d = S.px()[c]; cl, pc = d[i][4], d[i-1][4]
        if not (S.is_lu(cl, pc) and abs(d[i][2]-cl) < 0.006 and cl*d[i][5] >= LL.MIN_VALUE): continue
        rec = recs.get(f"{t}|{c}")
        f = LL.features(rec) if rec else None
        if not f: nobroker += 1; continue
        buys = sorted((x[4] for x in rec.get("b", []) if x[4] > 0), reverse=True)
        vol = d[i][5]/1000
        top5 = sum(buys[:5])/sum(buys)
        nmaj = sum(1 for x in buys if x >= max(vol*0.01, 20))
        turn = d[i][5]/shares[c]*100 if shares.get(c) else None
        sc = (top5>=0.9)+(nmaj<=5)+(turn is not None and turn<5)+(cl*d[i][5]<1e9)
        # 大盤：前一天加權在 MA20 上？
        k = [x for x in tws if x <= t][-21:]
        bull = tw[k[-1]] > st.mean(tw[x] for x in k[-20:]) if len(k) >= 20 else None
        ev.append(dict(t=t, c=c, i=i, top1=f["top1"], foreign=f["foreign"], main=f["main"], score=sc, bull=bull))
print("鎖漲停且成交≥1億、有分點：", len(ev), "沒分點", nobroker)

def run(sel, lo=P["gapMin"], hi=P["gapMax"], stop=7.5, cost=0.23, stop_mode="prev", top=None):
    trades, byd = [], defaultdict(list)
    cand = defaultdict(list)
    for e in sel:
        d = S.px()[e["c"]]; i = e["i"]
        if i+1 >= len(d): continue
        cl = d[i][4]; o1, h1, l1, c1 = d[i+1][1:5]
        if abs(c1/cl-1) > 0.11: continue
        gap = round((o1/cl-1)*100, 2)
        if gap <= -9.5 or gap >= 7.5 or not (lo <= gap < hi): continue
        if stop_mode == "prev": sp = cl*(1+stop/100)
        elif stop_mode == "entry": sp = o1*(1+stop/100)
        else: sp = None
        hit = sp is not None and h1 >= sp
        ex = sp if hit else c1
        r = -(ex/o1-1)*100 - cost
        cand[d[i+1][0]].append((e["top1"], r, hit, e["c"], gap))
    for dd, xs in cand.items():
        xs.sort(reverse=True)
        for top1, r, hit, c, gap in (xs[:top] if top else xs):
            trades.append({"in": dd, "out": dd, "ret": r/100, "hold": 0, "code": c, "stopped": hit, "gap": gap})
            byd[dd].append(r)
    return trades, byd

def rep(trades, byd):
    if not trades: return None
    r = S._dt_rep(trades, byd, "x")
    return r

def line(name, tr, byd):
    r = rep(tr, byd)
    if not r: print(f"{name:28s} 無交易"); return r
    t = r["trades"]
    print(f"{name:28s} n{t['n']:4d} 每筆{t['avg']:+.2f}% 中位{t['med']:+.2f}% 勝率{t['win']:.0f}% 夏普{r['sharpe']:.2f} DD{r['mdd']:.1f}% 停損{r['stopRate']:.0f}% 每年佔本金{r['perYearPct']:+.0f}% 本金{r['capital']:.0f}")
    return r

base = [e for e in ev if e["top1"] >= P["top1"] and not e["foreign"]]
print("\n目前參數", P)
tr, byd = run(base); R0 = line("基準（目前參數）", tr, byd)
st_ = [x for x in tr if x["stopped"]]
print(f"停損 {len(st_)}/{len(tr)} 筆；停損筆平均 {st.mean(x['ret'] for x in st_)*100:+.2f}%；未停損平均 {st.mean(x['ret'] for x in tr if not x['stopped'])*100:+.2f}%")
for a,b in ((1,3),(3,5),(5,7.5)):
    xs=[x for x in tr if a<=x["gap"]<b]
    if xs: print(f"  開高 {a}~{b}%: n{len(xs)} 每筆{st.mean(x['ret'] for x in xs)*100:+.2f}% 停損{sum(x['stopped'] for x in xs)/len(xs)*100:.0f}%")
print("逐年", {y: round(v) for y, v in R0["yearly"].items()})
for y in sorted({x["in"][:4] for x in tr}):
    xs=[x for x in tr if x["in"][:4]==y]; print(f"  {y} n{len(xs)} 每筆{st.mean(x['ret'] for x in xs)*100:+.2f}% 勝率{sum(x['ret']>0 for x in xs)/len(xs)*100:.0f}%")
print("\n1) 主鎖佔比門檻")
for th in (0.5, 0.6, 0.7, 0.8, 0.9):
    line(f"top1≥{th}", *run([e for e in ev if e["top1"]>=th and not e["foreign"]]))
print("2) 開高區間")
for lo,hi in ((-99,7.5),(0,7.5),(1,7.5),(2,7.5),(3,7.5),(1,5),(2,5)):
    line(f"開高 {lo}~{hi}%", *run(base, lo, hi))
print("3) 停損")
line("昨收+7.5%（現行）", *run(base))
line("昨收+5%", *run(base, stop=5))
line("昨收+9%（約漲停）", *run(base, stop=9.0))
line("進場價+3%", *run(base, stop=3, stop_mode="entry"))
line("進場價+5%", *run(base, stop=5, stop_mode="entry"))
line("不停損（收盤出）", *run(base, stop_mode="none"))
print("4) 外資主鎖")
line("含外資主鎖", *run([e for e in ev if e["top1"]>=P["top1"]]))
line("只有外資主鎖", *run([e for e in ev if e["top1"]>=P["top1"] and e["foreign"]]))
print("5) 籌碼集中分數（股本用現在的）")
for s in (0,2,3,4):
    line(f"分數≥{s}", *run([e for e in base if e["score"]>=s]))
print("6) 大盤濾網（前一天加權 vs MA20）")
line("大盤在 MA20 上", *run([e for e in base if e["bull"]]))
line("大盤在 MA20 下", *run([e for e in base if e["bull"] is False]))
print("7) 成本壓力")
line("成本 0.46%", *run(base, cost=0.46))
line("成本 0.60%", *run(base, cost=0.60))
print("8) 每天只做前 N 檔（主鎖佔比高的先）")
for n in (1,2):
    line(f"每天前{n}檔", *run(base, top=n))
print("9) 樣本內外")
line("2022-23", *run([e for e in base if e["t"]<"2024"]))
line("2024-26", *run([e for e in base if e["t"]>="2024"]))
print("10) 弱勢分點標記")
line("主鎖在 WEAK 名單", *run([e for e in base if e["main"] in LL.WEAK]))
line("主鎖不在 WEAK", *run([e for e in base if e["main"] not in LL.WEAK]))

print("\n舊參數 top1≥0.6、開高 2~7.5%（12/05 前線上用的）")
old = [e for e in ev if e["top1"] >= 0.6 and not e["foreign"]]
tr2, b2 = run(old, 2, 7.5); line("舊參數全期", tr2, b2)
bt = {(x["in"], x["code"]): x for x in tr2 if x["in"] >= "2026-11-10"}
jd = json.load(open("data/strategy/daytrade_journal.json"))
jr = {}
for k in jd:
    for x in ((jd[k].get("result") or {}).get("luLock") or []):
        if x.get("trig"): jr[(k, x["code"])] = x
both = set(bt) & set(jr)
print("11/10 後 回測", len(bt), "筆、紀錄", len(jr), "筆、兩邊都有", len(both))
print("  只在回測：", sorted(set(bt) - set(jr)))
print("  只在紀錄：", sorted(set(jr) - set(bt)))
dif = [(k, round(bt[k]["ret"]*100, 2), jr[k]["net"]) for k in sorted(both) if abs(bt[k]["ret"]*100 - jr[k]["net"]) > 0.3]
print("  兩邊都有但報酬差 >0.3%：", dif)
if both:
    print(f"  共同筆數平均 回測 {st.mean(bt[k]['ret']*100 for k in both):+.2f}% vs 紀錄 {st.mean(jr[k]['net'] for k in both):+.2f}%")
