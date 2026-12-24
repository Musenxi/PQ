import numpy as np
from base import NAMES,DUR,DAY0
CUT=DAY0+10*86400
fee=lambda p:.02*np.minimum(p,1-p)
def vwap(lad,usd):
    p=lad[:,:,0].astype(float);s=np.nan_to_num(lad[:,:,1]).astype(float);pp=np.nan_to_num(p,nan=1.);n=pp*s
    c=np.cumsum(n,1);prev=np.concatenate([np.zeros((len(c),1)),c[:,:-1]],1);tk=np.clip(usd-prev,0,n);sh=(tk/pp).sum(1);sp=tk.sum(1)
    return np.where(sp>=usd-1e-6,sp/np.maximum(sh,1e-12),np.nan)
for k in (0,1,2,3,4):
    z=np.load(f'ds_{k}.npz');rt,W,E,K,f=z['rt'],z['W'],z['E'],z['K'],z['fair'];B=z['B']
    y=np.where(E>K,1.,np.where(E<K,0.,.5));y[~np.isfinite(E)]=np.nan
    dn=B[:,1].copy();dn[:,:,0]=1-dn[:,:,0]
    au,ad=vwap(B[:,0],20),vwap(dn,20)
    nx=np.r_[(W[1:]==W[:-1])&(np.diff(rt)<5),False]
    print('==',NAMES[k],'snaps',len(rt))
    for nm,q0 in (('disc',W<CUT),('hold',W>=CUT)) if k<2 else (('all',W>0),):
        if nm=='hold' : continue
        for x in (.02,.04,.07,.12,.2):
            out=''
            res=[];resn=[];pers=0;tot=0
            for side,a,ff,yy in ((1,au,f,y),(-1,ad,1-f,1-y)):
                q=q0&(ff-a-fee(a)>x)&np.isfinite(yy)
                i=np.flatnonzero(q);
                # first per window-side
                _,u=np.unique(W[i],return_index=True);i=i[u]
                res.append(np.c_[W[i],yy[i]-a[i]-fee(a[i]),a[i]])
                j=i[nx[i]]+1; lim=a[j-1]+.005; good=a[j]<=lim   # still there next snapshot, fill at next price
                tot+=len(j);pers+=good.sum();g=j[good];resn.append(np.c_[W[g],yy[g]-a[g]-fee(a[g]),a[g]])
            r=np.concatenate(res);rn=np.concatenate(resn)
            d=lambda r:'n=%d avgpx %.3f pnl/sh %+.4f (z %.1f)'%(len(r),r[:,2].mean(),r[:,1].mean(),r[:,1].mean()/(r[:,1].std()/np.sqrt(len(r))+1e-9)) if len(r)>3 else 'n=%d'%len(r)
            print(f'  {nm} edge>{x:.2f} same-snap',d(r),'| next-snap still there %d/%d'%(pers,tot),d(rn))
