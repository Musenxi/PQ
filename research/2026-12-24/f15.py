import numpy as np
from base import *
from disl_f import vwap,fee
lg=lambda p:np.log(p/(1-p))
for k in (3,4,2,0,1):
    z=np.load(f'ds_{k}.npz');W,rt,f,K,E,S,X=z['W'],z['rt'],z['fair'],z['K'],z['E'],z['S'],z['X'];B=z['B'];D=DUR[k]
    fz=1797687240
    q=W>=fz;t=rt-W
    # frozen rule: first snapshot recv>=w+180 => content t>=180.8
    i=np.flatnonzero(q&(t>=180.8));_,u=np.unique(W[i],return_index=True);i=i[u];late=t[i]-180.8
    dist=np.log(S[i]/K[i])*1e4;g=abs(dist)>=2.1;i=i[g];late=late[g];up=dist[g]>0
    au=vwap(B[i,0],5);dn=B[i,1].copy();dn[:,:,0]=1-dn[:,:,0];ad=vwap(dn,5);a=np.where(up,au,ad);ok=(a>=.1)&(a<=.85)
    win=np.where(up,E[i]>K[i],E[i]<K[i]).astype(float);ff=np.where(up,f[i],1-f[i])
    e=win-a-fee(a);ef=ff-a-fee(a)
    print('==',NAMES[k],'n',ok.sum(),'lateness sec quantiles',np.round(np.quantile(late[ok],[.1,.25,.5,.75,.9])),'| EV realised %+.4f z %.2f | EV by calibrated fair %+.4f (se %.4f)'%(e[ok].mean(),e[ok].mean()/e[ok].std()*np.sqrt(ok.sum()),ef[ok].mean(),ef[ok].std()/np.sqrt(ok.sum())))
    for lo,hi in ((-1,10),(10,120),(120,900)):
        h=ok&(late>=lo)&(late<hi)
        if h.sum()>8: print('    late[%d,%d) n=%d win %.3f ask %.3f fair %.3f EV %+.3f'%(lo,hi,h.sum(),win[h].mean(),a[h].mean(),ff[h].mean(),e[h].mean()))
    # shrinkage of mid vs fair (window-clustered: one obs per window per 60s bucket)
    A,Bd=B[:,0,0,0].astype(float),B[:,1,0,0].astype(float);mid=(A+Bd)/2;ok2=np.isfinite(mid)&(f>.03)&(f<.97)&(mid>.03)&(mid<.97)&(t>20)&(t<D-20)
    j=np.flatnonzero(ok2);key=W[j]*100+(t[j]//60);_,u=np.unique(key,return_index=True);j=j[u]
    b=np.polyfit(lg(f[j]),lg(mid[j]),1);hi=f[j]>.5;fv=np.where(hi,f[j],1-f[j]);mv=np.where(hi,mid[j],1-mid[j]);yv=np.where(hi,E[j]>K[j],E[j]<K[j])
    print('   logit(mid)~logit(fair) slope %.3f; on fair-favourite side: fair %.3f mid %.3f win %.3f (n=%d, win=%d)'%(b[0],fv.mean(),mv.mean(),yv[np.isfinite(E[j])].mean(),len(j),len(np.unique(W[j]))))
