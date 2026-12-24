import gzip,json,sys,glob,os,numpy as np,pickle
from multiprocessing import Pool
dec=json.JSONDecoder()
def objs(l):
    try:
        yield json.loads(l); return
    except Exception: pass
    s=0
    while True:
        i=l.find('{"_recv"',s)
        if i<0: return
        try:
            o,_=dec.raw_decode(l[i:]); yield o
        except Exception: pass
        s=i+1
KEYS={'btc-updown-5m':0,'eth-updown-5m':1,'bnb-updown-5m':2,'btc-updown-15m':3,'eth-updown-15m':4}
SY={None:0,'BTCUSDT':0,'ETHUSDT':1,'BNBUSDT':2}
def run(p):
    d=os.path.basename(p)[7:17]
    meta=[];lv=[];spot=[];cat=[];hb=[];bad=0
    with gzip.open(p,'rt',errors='replace') as f:
        for l in f:
            for r in objs(l):
                if not isinstance(r,dict): continue
                t=r.get('type')
                if t=='book':
                  try:
                    pre,w=r['slug'].rsplit('-',1)
                    a=np.full((2,15,2),np.nan,np.float32)
                    for j,k in enumerate(('asks','bids')):
                        x=(r.get(k) or [])[:15]
                        if x:
                            b=np.array([[float(u),float(v)] for u,v in x],np.float32)
                            q=np.diff(b[:,0])*(1 if j==0 else -1)
                            if (q<=0).any() or b[:,0].min()<=0 or b[:,0].max()>=1: raise ValueError('mono')
                            a[j,:len(x)]=b
                    meta.append((float(r['_recv']),KEYS[pre],int(w)));lv.append(a)
                  except Exception: bad+=1
                elif t=='spot': spot.append((r['_recv'],SY[r.get('sym')],r['p']))
                elif t=='cat':
                    m=r['markets'][0];vd=m.get('variantData') or {}
                    cat.append((r['_recv'],m['categorySlug'],vd.get('startPrice'),vd.get('endPrice'),m.get('feeRateBps'),m.get('makerFeeBps'),json.dumps(m.get('rewards')),json.dumps(m.get('speedBump')),m.get('spreadThreshold'),m.get('shareThreshold'),json.dumps(r.get('polymarketConditionIds') or m.get('polymarketConditionIds'))))
                elif t=='hb': hb.append((r['_recv'],r.get('event'),str(r.get('error',''))[:100]))
    np.savez(f'p_{d}.npz',meta=np.array(meta),lv=np.array(lv,np.float32),spot=np.array(spot,float))
    pickle.dump((cat,hb),open(f'c_{d}.pkl','wb'))
    return d,bad,len(meta),len(spot),len(cat),len(hb)
if __name__=='__main__':
    with Pool(4) as P:
        for x in P.imap_unordered(run,sorted(x for x in glob.glob(os.path.join(os.environ.get('PQ_REPO','.'),'data/pf-recorder/*.gz')) if len(sys.argv)<2 or os.path.basename(x)[7:17]>=sys.argv[1])): print(*x,flush=True)
