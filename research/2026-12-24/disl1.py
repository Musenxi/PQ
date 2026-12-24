import numpy as np
from base import NAMES,DUR,DAY0
from disl_f import vwap,fee
CUT=DAY0+10*86400
for k in (0,1):
    z=np.load(f'ds_{k}.npz');W,E,K,B=z['W'],z['E'],z['K'],z['B'];y=np.where(E>K,1.,0.);ok=np.isfinite(E)&(E!=K)
    dn=B[:,1].copy();dn[:,:,0]=1-dn[:,:,0];au,ad=vwap(B[:,0],20),vwap(dn,20)
    for L,f in (('0s',z['fair']),('1s',z['f1']),('2s',z['f2'])):
        for x in (.12,.2):
            o=''
            for nm,q0 in (('disc',W<CUT),('hold',W>=CUT)):
                r=[]
                for a,ff,yy in ((au,f,y),(ad,1-f,1-y)):
                    i=np.flatnonzero(q0&ok&(ff-a-fee(a)>x));_,u=np.unique(W[i],return_index=True);i=i[u];r.append(np.c_[W[i],yy[i]-a[i]-fee(a[i])])
                r=np.concatenate(r)[:,1];o+=' %s n=%d EV %+.4f z %.1f |'%(nm,len(r),r.mean(),r.mean()/r.std()*np.sqrt(len(r)))
            print(NAMES[k],'signal lag',L,'edge>%.2f'%x,o)
