#!/usr/bin/env python3
"""資產雙動能：回看期 1～12 個月比較（弱勢抱美債或現金），python scripts/research_dual_momentum_lookback.py"""
import sys,json; sys.path.insert(0, __import__('os').path.dirname(__file__))
import research_dual_momentum as RD, strat_metrics
e=json.load(open(__import__('os').path.join(__import__('os').path.dirname(__file__), '..', 'data', 'research', 'dm_assets.json')))
raw=RD.clean({k:{d:a for d,_c,a in v if a} for k,v in e.items()})
cal=sorted(d for d in raw['0050.TW'] if d>='2009-01-01' and d in raw['^TWII'])
fx=raw['TWD=X']
A={'TW':RD.ffill(raw['0050.TW'],cal),'US':RD.twd(raw['^SP500TR'],fx,cal),'TLT':RD.twd(raw['TLT'],fx,cal),'CASH':{d:1.0 for d in cal}}
tb=RD.tbill_12m(raw['^IRX'],cal)
def mk(defn,thr=True):
    def rule(r,d):
        if 'TW' not in r or 'US' not in r: return None
        b=max(('TW','US'),key=lambda k:r[k]); h=tb.get(d,0)*LB/12 if thr else 0
        return b if r[b]>h else defn
    return rule
def parts(eq):
    o=[]
    for a,b in (('2012','2019'),('2019','2023'),('2023','2100')):
        s={d:v for d,v in eq.items() if a<=d<b}; r=strat_metrics.report(s); o.append(f"{r['cagr']:+.0f}/{r['mdd']:.0f}/{r['sharpe']:.2f}")
    return " ".join(o)
for defn in ('TLT','CASH'):
  for LB in (1,2,3,4,6,9,12):
    eq,tr=RD.backtest(A,cal,mk(defn),lb=LB,delay=1,start='2012-01-01')
    r=strat_metrics.report(eq)
    print(f"弱→{defn:4s} 回看{LB:2d}月 年化 {r['cagr']:5.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:6.1f}% 最長DD {r['mddDays']:4d}天 換{len(tr)/14.9:4.1f}次/年 | {parts(eq)}")
eq={d:A['TW'][d] for d in cal if d>='2012-01-01'}; r=strat_metrics.report(eq); print('0050',r['cagr'],r['sharpe'],r['mdd'],parts(eq))
