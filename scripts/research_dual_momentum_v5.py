#!/usr/bin/env python3
"""雙動能第三輪：只做個股＋波動控制的參數穩定度、隨機對照、空餘資金抱 GEM 資產（用法：python scripts/research_dual_momentum_v5.py）"""
import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
import research_dual_momentum_stocks as D, strat_metrics, numpy as np
D.prep(); G=D.G
def line(lab,e,tr=None,extra=""):
    r=strat_metrics.report(e,tr); ps=" ".join(f"{k}:{v['cagr']:+.0f}/{v['mdd']:.0f}/{v['sharpe']:.2f}" for k,v in D.parts(e).items())
    print(f"{lab:30s} 年化 {r['cagr']:5.1f}% 夏普 {r['sharpe']:.2f} DD {r['mdd']:5.1f}% 最長DD {r['mddDays']}天{extra} | {ps}")
def scaled_gem(eq, tg):
    ev,w = D.volscale_w(eq,tg)
    # 沒投入的 (1-w) 抱 GEM 資產：近似成 with_gem，expo=曝險
    ds=sorted(eq); ti={d:i for i,d in enumerate(G['days'])}
    # 重新跑一次取得每天 w
    r=np.array([eq[ds[i]]/eq[ds[i-1]]-1 for i in range(1,len(ds))]); w=1.0; ws={}
    for i in range(1,len(ds)):
        k=i-1; ws[ds[i-1]]=w
        if k+1>=63 and G['wk'][ti[ds[i]]]:
            vol=r[k+1-63:k+1].std()*np.sqrt(245); w=min(1.0,tg/vol) if vol>0 else 1.0
    ws[ds[-1]]=w
    return D.with_gem(ev, ws)
base={**D.LIVE_CFG,"mkt":"none"}
for N,buf,fq in ((10,2,"wm"),(10,2,"w"),(10,2,"m"),(20,1,"wm"),(15,2,"wm"),(5,2,"wm")):
    e,tr,ex=D.sim({**base,"N":N,"buf":buf,"freq":fq})
    for tg in (0.20,0.25,0.30):
        ev,w=D.volscale_w(e,tg); line(f"N{N} K{buf}N {fq} 目標{tg:.0%}",ev,extra=f" 曝險{w*100:.0f}%")
e,tr,ex=D.sim(base)
for tg in (0.20,0.25,0.30):
    line(f"N10 目標{tg:.0%} 空餘抱GEM資產",scaled_gem(e,tg))
rs=[]
for sd in range(5):
    e3,_,_=D.sim(base,seed=sd); rs.append(strat_metrics.report(D.volscale_w(e3,0.25)[0])['cagr'])
print("隨機挑＋25%：",np.round(rs,1),np.mean(rs))
ev,w=D.volscale_w(e,0.25); r=strat_metrics.report(ev,tr); print(strat_metrics.fmt(r)); print(r['yearly'])
for sd in (0,1,2):
    pass
