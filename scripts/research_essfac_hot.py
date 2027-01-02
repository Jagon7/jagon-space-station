"""人氣王收紅小單比例：上線名單、金額門檻、股價分組的補充對照（研究用）。用法：python3 scripts/research_essfac_hot.py T|Y；先放好 data/research/round7/px_*.npz、essfac_*.npz"""
import csv,gzip,json,sys,glob
import numpy as np
sys.path.insert(0,__file__.rsplit('/',1)[0])
import research_essfac_all as E
T=E.SRC["人氣王收紅"]()
hot={(r['日期'],r['代號']) for r in csv.DictReader(open(glob.glob('data/research/reports/dt50b_hot*trades.csv')[0],encoding='utf-8-sig'))}
L=[q for q in T if (q['d'],q['c']) in hot]
print('線上名單',len(hot),'交集',len(L))
def show(nm,TT,f,slip=0):
    def sh(x):
        by={}
        for q in x: by[q['d']]=by.get(q['d'],0)+q['r']-slip
        v=np.array([by.get(d,0) for d in E.DL if '2020-07-03'<=d<='2026-12-18']);e=np.cumsum(v)/10
        return v.mean()/v.std()*245**.5,(e-np.maximum.accumulate(np.r_[0,e])[1:]).min()
    k=[(q,f(q)) for q in TT]; a=[q for q,v in k if v is True or v==1 and v is not None]; b=[q for q,v in k if v is not None and not v]
    m=lambda x:np.mean([q['r'] for q in x])-slip
    for w,s in (('全',lambda d:True),('~2023',lambda d:d<'2024'),('2024~',lambda d:d>='2024')):
        A=[q for q in a if s(q['d'])];B=[q for q in b if s(q['d'])]
        if len(A)>5 and len(B)>5: print(f"{nm} {w}: 符合{len(A)} {m(A):+.2f} 勝{np.mean([q['r']>slip for q in A]):.0%} | 不符{len(B)} {m(B):+.2f} | t {(m(A)-m(B))/(np.var([q['r'] for q in A])/len(A)+np.var([q['r'] for q in B])/len(B))**.5:.1f}")
    print('   夏普/DD(10份) 全部',sh(a+b),'只做符合',sh(a))
W=(sys.argv+['T'])[1]
f=E.f8s(W)
if __name__=='__main__':
    show('全部',T,f); show('線上名單',L,f); show('線上名單多0.1滑價',L,f,.1)
    for lim in (10,30,50,300): show(f'<{lim}萬',T,E.f8s(W,lim))
    s=E.small(W); print('比例分布',np.percentile(list(s.values()),[10,25,50,75,90]))
    ys={};[ys.setdefault(k[:4],[]).append(v) for k,v in s.items()]; print({y:round(float(np.median(v)),3) for y,v in ys.items()})
    # 五等分
    K=[(s[q['d']+'|'+q['c']],q) for q in T if q['d']+'|'+q['c'] in s]; c=np.percentile([x for x,_ in K],[20,40,60,80])
    for i in range(5): z=[q['r'] for x,q in K if np.searchsorted(c,x)==i]; print(i+1,len(z),round(np.mean(z),2))
    px=E.P['C']
    def pr(q): return px[E.DI[q['d']]-1, list(E.codes.astype(str)).index(q['c'])] if True else None
    cs={c:i for i,c in enumerate(E.codes.astype(str))}
    p=np.array([px[E.DI[q['d']]-1,cs[q['c']]] for _,q in K]); x=np.array([a for a,_ in K]); r=np.array([q['r'] for _,q in K])
    print('和股價的相關',np.corrcoef(x,np.log(p))[0,1])
    for lo,hi in ((0,60),(60,150),(150,1e9)):
        m=(p>=lo)&(p<hi); md=np.median(x[m]); print('股價',lo,hi,m.sum(),'高',round(r[m&(x>=md)].mean(),2),'低',round(r[m&(x<md)].mean(),2))
