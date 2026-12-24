import numpy as np
from base import NAMES,DUR,DAY0
CUT=DAY0+10*86400 # 12-13 00:00
lg=lambda p:np.log(p/(1-p))
def logit_fit(X,y):
    b=np.zeros(X.shape[1])
    for _ in range(30):
        p=1/(1+np.exp(-X@b));H=(X*(p*(1-p))[:,None]).T@X;b+=np.linalg.solve(H+1e-9*np.eye(len(b)),X.T@(y-p))
    return b,np.sqrt(np.diag(np.linalg.inv(H)))
ll=lambda p,y:-np.mean(np.where(y>0.5,np.log(np.clip(p,1e-3,1)),np.log(np.clip(1-p,1e-3,1))))
for k in range(5):
    z=np.load(f'ds_{k}.npz');A,Bd=z['B'][:,0,0,0],z['B'][:,1,0,0];tau=z['W']+DUR[k]-z['rt'];ok=np.isfinite(A+Bd)&np.isfinite(z['E'])&(z['E']!=z['K'])
    y=(z['E']>z['K']).astype(float);mid=np.clip((A+Bd)/2,.005,.995)
    print(NAMES[k],'spread quantiles',np.round(np.quantile((A-Bd)[ok],[.1,.5,.9]),3),'one-sided book',(~np.isfinite(A+Bd)).mean().round(3))
    B=[(1,10),(10,30),(30,60),(60,120),(120,200),(200,299)] if DUR[k]==300 else [(1,30),(30,60),(60,120),(120,300),(300,600),(600,899)]
    for (lo,hi) in B:
        r=''
        for nm,q0 in (('disc',z['W']<CUT),('hold',z['W']>=CUT)) if k<2 else (('all',z['W']>0),):
            if nm=='hold': continue
            q=np.flatnonzero(ok&q0&(tau>=lo)&(tau<hi))
            _,i=np.unique(z['W'][q],return_index=True);i=q[i]
            X=np.column_stack([np.ones(len(i)),lg(mid[i]),lg(z['fair'][i])]);b,s=logit_fit(X,y[i])
            r+=f' {nm} n={len(i)} LL mid={ll(mid[i],y[i]):.4f} fair={ll(z["fair"][i],y[i]):.4f} | b_mid={b[1]:.2f}(z{b[1]/s[1]:.1f}) b_fair={b[2]:.2f}(z{b[2]/s[2]:.1f})'
        print(f'  tau[{lo},{hi})',r)
