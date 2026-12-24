# apparent lag between PF mid and Binance-fair, in recorder time, via fast moves
import numpy as np,pickle
from fair import Fair
from base import DAY0,NAMES
for k,s in ((0,0),(1,1)):
    z=np.load(f'ds_{k}.npz');T=[];P=[];MM=[]
    for d in range(3,23):
        a=np.load(f'ag/{["BTCUSDT","ETHUSDT"][s]}-{d:02d}.npz');T.append(a['t']);P.append(a['p'])
    T=np.concatenate(T);P=np.concatenate(P)
    f,_=pickle.load(open(f'fm_{s}_300.pkl','rb'));X=z['X'];sc=f.scale(X)*f.s
    from scipy.stats import t as td
    rt,W,K=z['rt'],z['W'],z['K'];m=(z['B'][:,0,0,0]+z['B'][:,1,0,0])/2
    px=lambda t:P[np.searchsorted(T,t,side='right')-1]
    for lab,lo,hi in (('12-04..09',4,10),('12-10..17',10,18),('12-18..22',18,23)):
        q=np.isfinite(m)&(rt>=DAY0+(lo-3)*86400)&(rt<DAY0+(hi-3)*86400)&(X[:,0]>30)
        # successive snapshots same window
        i=np.flatnonzero(q[1:]&q[:-1]&(W[1:]==W[:-1])&(np.diff(rt)<5))
        dm=m[i+1]-m[i]
        r=[]
        G=np.arange(-3,3.01,.25)
        dens=td.pdf(X[i,1]/sc[i],f.nu)/sc[i]
        for L in G:
            ds=(np.log(px(rt[i+1]+L))-np.log(px(rt[i]+L)))*1e4*dens
            r.append(np.corrcoef(dm,ds)[0,1])
        r=np.array(r);print(NAMES[k],lab,'n',len(i),'corr by L:',' '.join('%.2f:%.2f'%x for x in zip(G,r)),' peak L=%.2f'%G[np.argmax(r)])
