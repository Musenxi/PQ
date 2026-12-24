from base import *
import sys
from multiprocessing import Pool
st,en,ca=official()
def load(sym):
    T=[];P=[];MK=[]
    for d in range(3,23):
        z=np.load(f'ag/{["BTCUSDT","ETHUSDT","BNBUSDT"][sym]}-{d:02d}.npz');T.append(z['t']);P.append(z['p']);MK.append(z['m'])
    return np.concatenate(T),np.concatenate(P),np.concatenate(MK)
def go(a):
    k,sym,n,tick=a
    T,P,m=load(sym)
    # mid estimate: last buyer-maker trade = bid, last non-maker = ask
    ib=np.flatnonzero(m);ia=np.flatnonzero(~m)
    ws=np.array(sorted(int(s.rsplit('-',1)[1]) for s in st if s.startswith(n+'-')));v=np.array([st[f'{n}-{w}'] for w in ws])
    out=[]
    lags=np.arange(-0.5,4.01,0.1)
    def mid(t):
        b=P[ib[np.searchsorted(T[ib],t,side='right')-1]];a=P[ia[np.searchsorted(T[ia],t,side='right')-1]]
        return (a+b)/2
    TB=T[ib];TA=T[ia];PB=P[ib];PA=P[ia]
    res=[]
    for L in lags:
        t=ws-L
        md=(PB[np.searchsorted(TB,t,side='right')-1]+PA[np.searchsorted(TA,t,side='right')-1])/2
        res.append(abs(md-v)<=tick*0.76)
    R=np.array(res);h=R.mean(1)
    s=f'{n} n={len(ws)}\n'+' '.join(f'{l:.1f}:{x:.2f}' for l,x in zip(lags,h))
    # restrict to windows where price moved in last 3 s a lot
    t=ws;mv=np.array([np.ptp(P[np.searchsorted(T,w-3.5):np.searchsorted(T,w+0.5)+1]) for w in ws]);big=mv>np.quantile(mv,.7)
    s+='\n movers: '+' '.join(f'{l:.1f}:{x:.2f}' for l,x in zip(lags,R[:,big].mean(1)))
    # by period
    for lo,hi in ((1796256000,1797206400),(1797206400,1798070400)):
        q=big&(ws>=lo)&(ws<hi)
        if q.sum()>50: s+=f'\n   movers {lo} n={q.sum()}: '+' '.join(f'{l:.1f}:{x:.2f}' for l,x in zip(lags,R[:,q].mean(1)))
    return s
if __name__=='__main__':
    with Pool(3) as p:
        for s in p.imap(go,[(0,0,NAMES[0],.01),(1,1,NAMES[1],.01),(2,2,NAMES[2],.1)]): print(s)
