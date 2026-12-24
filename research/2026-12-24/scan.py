import numpy as np
from base import NAMES,DUR,DAY0
from disl_f import vwap,fee
CUT=DAY0+10*86400
rows=[]
for k in (0,1):
    z=np.load(f'ds_{k}.npz');rt,W,E,K=z['rt'],z['W'],z['E'],z['K'];B=z['B'];tau=W+300-rt
    y=np.where(E>K,1.,np.where(E<K,0.,.5));y[~np.isfinite(E)]=np.nan
    dn=B[:,1].copy();dn[:,:,0]=1-dn[:,:,0]
    au,ad=vwap(B[:,0],20),vwap(dn,20);nx=np.r_[(W[1:]==W[:-1])&(np.diff(rt)<5),False]
    for (lo,hi) in ((0.3,5),(5,10),(10,20),(20,40),(40,70),(70,120),(120,180),(180,240),(240,285),(285,299)):
        for (pl,ph) in ((.01,.05),(.05,.1),(.1,.2),(.2,.3),(.3,.4),(.4,.5),(.5,.6),(.6,.7),(.7,.8),(.8,.9),(.9,.95),(.95,.98),(.98,.999)):
            r={}
            for nm,q0 in (('d',W<CUT),('h',W>=CUT)):
                res=[]
                for a,yy in ((au,y),(ad,1-y)):
                    i=np.flatnonzero(q0&(tau>=lo)&(tau<hi)&(a>=pl)&(a<ph)&np.isfinite(yy)&nx)
                    _,u=np.unique(W[i],return_index=True);i=i[u];j=i+1;g=a[j]<=a[i]+.01  # limit 1 tick above seen, fill next snap
                    j=j[g];res.append(np.c_[W[j],yy[j]-a[j]-fee(a[j]),a[j]])
                r[nm]=np.concatenate(res)
            d,h=r['d'],r['h']
            if len(d)<60: continue
            se=lambda x:np.sqrt(max(x[:,2].mean()*(1-x[:,2].mean()),1e-4)/len(x))
            rows.append((NAMES[k][:3],lo,hi,pl,ph,len(d),d[:,1].mean(),d[:,1].mean()/se(d),len(h),h[:,1].mean() if len(h) else np.nan,h[:,1].mean()/se(h) if len(h) else np.nan))
rows.sort(key=lambda r:-r[7]);print('cells',len(rows))
print('discovery-top 14 (holdout alongside)')
for r in rows[:14]: print('%s tau[%s,%s) px[%.2f,%.2f) disc n=%d ev %+.4f z %.2f | hold n=%d ev %+.4f z %.2f'%r)
D=np.array([[r[7],r[10]] for r in rows]);print('corr disc-hold z',np.corrcoef(D[np.isfinite(D).all(1)].T)[0,1],'mean ev disc',np.mean([r[6] for r in rows]),'cells ev>0 both',sum(r[6]>0 and r[9]>0 for r in rows))
