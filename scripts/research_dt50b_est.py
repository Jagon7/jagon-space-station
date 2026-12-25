'''當沖第二輪：1 分 K 還沒補齊前的暫估（本機）：①只算整天查齊的日子 ②缺的用日線開盤價代替（偏樂觀） → second/m1_est.json'''
import sys,json,gzip,numpy as np
EST={}
sys.path.insert(0,'scripts')
import research_dt50_final as F
from pathlib import Path
F.OUTD=Path('data/research/dt50/second')
B=F.sources()
sg=json.loads(gzip.decompress((F.OUTD/'signals.json.gz').read_bytes()))
K=['BA24','BA15','BA10','BA27']
sg={k:sg[k] for k in K}
tw=[x[0] for x in json.load(open('data/research/yahoo/_TWII.json'))['d'] if x[4]]
days=sorted({d for d in tw if '2020-06-01'<=d<='2026-12-18'}|{r[0] for v in sg.values() for r in v})
# all rows with bars, even on incomplete days
import glob
want={f"{r[0]}|{r[1]}" for v in sg.values() for r in v};M={}
for f in sorted(glob.glob('data/research/intraday_1m/*.json.gz')):
    for k,v in json.loads(gzip.decompress(open(f,'rb').read())).items():
        if k in want: M[k]=v
cst=.0033
for k in K:
    x5,xo,xd,miss,open_of_avail,m5=[],[],[],[],[],[]
    full={};bad=set()
    for r in sg[k]:
        q=M.get(f"{r[0]}|{r[1]}")
        o,h,c,ref=r[3],r[4],r[6],r[2]
        od=(-(max(ref*1.075,o)/o-1) if h>=ref*1.075 else -(c/o-1))-cst
        if q is None and f"{r[0]}|{r[1]}" not in M: bad.add(r[0]); miss.append(od); xo.append((r[0],od,0)); xd.append((r[0],None,od)); continue
        if not q or not q[1] or q[1][0][0]!=0: continue
        a=np.array(q[1],float); a[:,1:5]=o/(1+a[0,1]/1e4)*(1+a[:,1:5]/1e4)
        z=B.m1_ret(r,a,5)
        if z is None: continue
        g=z[0]-cst; open_of_avail.append(od); m5.append(g); xo.append((r[0],g,z[1])); xd.append((r[0],g,None))
    drift=np.mean(np.array(m5)-np.array(open_of_avail))
    pes=[(d,(g if g is not None else o+drift),0) for d,g,o in xd]
    print(k,'缺',len(miss),'缺的日線報酬',round(np.mean(miss)*100,3),'有的：日線',round(np.mean(open_of_avail)*100,3),'09:05',round(np.mean(m5)*100,3))
    for lab,x,ds in (('整天查齊',[z for z in xd if z[0] not in bad],[d for d in days if d not in bad]),('缺的用日線開盤代替',xo,days),('缺的再扣平均落差',pes,days)):
        s=F.summ([(a,b,0) if lab=='整天查齊' else (a,b,0) for a,b,_ in x],ds,.1)
        EST.setdefault(k,{'缺':len(miss)})[lab]={q:s[q] for q in ('n','avg','win','sharpe','sh1','sh2','ann','mdd','mddDays','avg2')}
        print('  ',lab,len(ds),{q:(round(s[q],2) if isinstance(s[q],float) else s[q]) for q in ('n','avg','win','sharpe','sh1','sh2','ann','mdd','mddDays','yearly','avg2')})

json.dump(EST,open(F.OUTD/'m1_est.json','w'),ensure_ascii=False,indent=1,default=float)
