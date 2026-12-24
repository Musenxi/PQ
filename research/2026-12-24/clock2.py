import numpy as np,json
S=np.load('S.npy');out={}
G=np.arange(-0.5,3.51,.05)
for d in range(3,23):
    o=[]
    for sym in (0,1):
        s=S[S[:,1]==sym];z=np.load(f'ag/{["BTCUSDT","ETHUSDT"][sym]}-{d:02d}.npz');T,P=z['t'],z['p']
        x=s[(s[:,0]>=T[0]+20)&(s[:,0]<T[-1]-20)]
        if len(x)<200: o.append((np.nan,np.nan,0));continue
        mv=x[np.abs(P[np.searchsorted(T,x[:,0]+3)-1]-P[np.searchsorted(T,x[:,0]-1)-1])>x[:,2]*1e-4]
        r=np.array([(np.abs(P[np.searchsorted(T,mv[:,0]+L,side='right')-1]-mv[:,2])<1e-6).mean() for L in G])
        top=G[r>=r.max()-.01];o.append((top.mean(),r.max(),len(mv)))
        if sym==0:
            # intraday drift: per 4h
            dr=[]
            for h in range(6):
                q=(mv[:,0]%86400>=h*14400)&(mv[:,0]%86400<(h+1)*14400);y=mv[q]
                if len(y)<150: dr.append(np.nan);continue
                rr=np.array([(np.abs(P[np.searchsorted(T,y[:,0]+L,side='right')-1]-y[:,2])<1e-6).mean() for L in G]);dr.append(G[rr>=rr.max()-.01].mean())
    rtt=o[1][0]-o[0][0];sk=o[0][0]-(rtt/2 if np.isfinite(rtt) else .25)
    out[d]=float(sk);print(d,'BTC off %.2f (match %.2f)  ETH off %.2f -> btc rtt %.2f skew %.2f'%(o[0][0],o[0][1],o[1][0],rtt,sk),'by4h',np.round(dr,2))
json.dump(out,open('skew.json','w'))
