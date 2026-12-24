import numpy as np,glob,pickle,json,zipfile,io,os
W=os.environ.get('PQ_WORK','./work').rstrip('/')+'/'
NAMES=['btc-updown-5m','eth-updown-5m','bnb-updown-5m','btc-updown-15m','eth-updown-15m']
DUR=[300,300,300,900,900];SYM=[0,1,2,0,1]
DAY0=1796256000 # 2026-12-03 00:00 UTC
def load_books():
    M=[];L=[];S=[]
    for p in sorted(glob.glob(W+'p_*.npz')):
        z=np.load(p);M.append(z['meta']);L.append(z['lv']);S.append(z['spot'])
    return np.concatenate(M),np.concatenate(L),np.concatenate(S)
def cats():
    C=[]
    for p in sorted(glob.glob(W+'c_*.pkl')): C+=pickle.load(open(p,'rb'))[0]
    return C
def kl():
    """1s kline: arrays [sym][sec] close, plus high/low; close at end of second s -> price known at s+1"""
    out={}
    for i,s in enumerate(['BTCUSDT','ETHUSDT','BNBUSDT']):
        c=[]
        for p in sorted(glob.glob(W+f'bn/{s}-1s-*.zip')):
            z=zipfile.ZipFile(p);a=np.loadtxt(io.BytesIO(z.read(z.namelist()[0])),delimiter=',',usecols=(0,1,2,3,4,5),dtype=float)
            c.append(a)
        a=np.concatenate(c);t=a[:,0]
        t=np.where(t>1e14,t/1e6,t/1e3).astype(np.int64)
        out[i]=(t,a[:,1:])
    return out
def official():
    """returns start,end dicts slug->price; end via cache or next window's startPrice"""
    st={};en={}
    for c in cats():
        if c[2]: st[c[1]]=float(c[2])
        if c[3]: en[c[1]]=float(c[3])
    cache=json.load(open(os.path.join(os.environ.get('PQ_REPO','.'),'pf-study/pf_official_cache.json')))
    return st,en,{k:v for k,v in cache.items() if v}
