from base import *
from fair import *
import pickle,sys
from multiprocessing import Pool
def go(k):
    M=np.load('M.npy');L=np.load('L.npy',mmap_mode='r');st,en,ca=official();s=SYM[k];D=DUR[k];n=NAMES[k]
    idx=np.flatnonzero((M[:,1]==k)&(M[:,0]>=M[:,2]+1)&(M[:,0]<M[:,2]+D))
    o=np.argsort(M[idx,0],kind='stable');idx=idx[o]
    rt=M[idx,0];W=M[idx,2].astype(int)
    K=np.array([st.get(f'{n}-{w}',np.nan) for w in W]);n5=NAMES[[0,1,2,0,1][k]]
    E=np.array([st.get(f'{n}-{w+D}') or st.get(f'{n5}-{w+D}') or (ca.get(f'{n}-{w}') or [np.nan,np.nan])[1] for w in W],float)
    rust=rt>=DAY0+7*86400+8*3600;rt=rt+np.where(rust,.80,.60)
    q=np.isfinite(K)&(rt<W+D-.3);idx,rt,W,K,E=idx[q],rt[q],W[q],K[q],E[q]
    # exact mid from aggtrades
    T=[];P=[];MM=[]
    for d in range(3,23):
        z=np.load(f'ag/{["BTCUSDT","ETHUSDT","BNBUSDT"][s]}-{d:02d}.npz');T.append(z['t']);P.append(z['p']);MM.append(z['m'])
    T=np.concatenate(T);P=np.concatenate(P);MM=np.concatenate(MM);tb,pb,ta,pa=T[MM],P[MM],T[~MM],P[~MM]
    mid=lambda t:(pb[np.maximum(np.searchsorted(tb,t,side='right')-1,0)]+pa[np.maximum(np.searchsorted(ta,t,side='right')-1,0)])/2
    a=np.concatenate([np.load(f'tr{s}.npy')[-86400:],np.load(f'k{s}.npy')[:,[0,1,4,5]] if False else kfull(s)])
    Pp=pre(a);S=mid(rt);tsec=np.floor(rt).astype(int)
    X=feats(Pp,tsec,S,K,W+D-rt)
    f,m=pickle.load(open(f'fm_{s}_{D}.pkl','rb'));fair=f.p(X)
    lags={l:f.p(np.column_stack([X[:,0],np.log(mid(rt-l)/K)*1e4,X[:,2:]])) for l in (1,2,3,5)}
    B=np.array(L[idx])
    np.savez(f'ds_{k}.npz',rt=rt,W=W,K=K,E=E,S=S,X=X,fair=fair,f1=lags[1],f2=lags[2],f3=lags[3],f5=lags[5],B=B)
    return n,len(rt),len(np.unique(W)),np.isfinite(E).mean()
def kfull(s):
    import pandas as pd
    c=[]
    for p in sorted(glob.glob(W_+f'bn/{["BTCUSDT","ETHUSDT","BNBUSDT"][s]}-1s-*.zip')):
        z=zipfile.ZipFile(p);a=pd.read_csv(io.BytesIO(z.read(z.namelist()[0])),header=None,usecols=[0,1,4,5,9]).to_numpy(float)
        t=a[:,0];t=t/1e6 if t[0]>1e14 else t/1e3;c.append(np.column_stack([np.round(t),a[:,1:]]))
    return np.concatenate(c)
from base import W as W_
if __name__=='__main__':
    with Pool(3) as p:
        for r in p.imap_unordered(go,range(5)): print(*r,flush=True)
