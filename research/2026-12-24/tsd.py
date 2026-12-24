from pma import *
import warnings;warnings.filterwarnings('ignore')
Tt=[];Pp=[]
for d in range(3,23):
    z=np.load(f'ag/BTCUSDT-{d:02d}.npz');Tt.append(z['t']);Pp.append(z['p'])
Tt=np.concatenate(Tt);Pp=np.concatenate(Pp)
R,m=load();w,T,lu,px,sz,win=R.T;q=(T>=w+20)&(T<w+230)&(px>.1)&(px<.9);R=R[q];w,T,lu,px,sz,win=R.T;pu=np.where(lu>0,px,1-px)
# consecutive trades in same window 1-3s apart: change in price vs change in spot at sub-second lags
o=np.lexsort((T,w));w,T,pu=w[o],T[o],pu[o]
key=w*1000+(T-w);u,inv=np.unique(key,return_inverse=True);pm=np.bincount(inv,pu)/np.bincount(inv);uw=(u//1000).astype(int);ut=(uw+u%1000)
i=np.flatnonzero((uw[1:]==uw[:-1])&(np.diff(ut)<=2));dp=pm[i+1]-pm[i]
sp=lambda t:np.log(Pp[np.searchsorted(Tt,t,side='right')-1])*1e4
G=np.arange(-2,4.01,.2);sens=1/np.sqrt(np.maximum(uw[i]+300-ut[i],30))
c_=[np.corrcoef(dp,(sp(ut[i+1]+.5-L)-sp(ut[i]+.5-L))*sens)[0,1] for L in G]
print('n',len(i));print(' '.join('%.1f:%.3f'%x for x in zip(G,c_)),'\npeak: price time = ts_mid - %.1f s'%G[np.argmax(c_)])
