import json,gzip,os,time,threading,urllib.request,urllib.error
from concurrent.futures import ThreadPoolExecutor
import sys
D=sys.argv[1] if len(sys.argv)>1 else 'pm'   # pm = first sample (every 5th window), pm2 = the rest
R=float(sys.argv[2]) if len(sys.argv)>2 else 7.0;lk=threading.Lock();nx=[0.];n429=[0]
def get(u):
    for k in range(7):
        with lk:
            t=max(time.time(),nx[0]);nx[0]=t+1/R
        time.sleep(max(0,t-time.time()))
        try:
            with urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'research-client/1.0'}),timeout=30) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code==429: n429[0]+=1
            time.sleep(min(30,2**k))
        except Exception: time.sleep(min(30,2**k))
    raise RuntimeError(u[:90])
WS=[w for w in range(1796256000+3600,1798070400-3600,300) if ((w-1796259600)%1500==0)==(D=='pm')]
import random;random.Random(1).shuffle(WS)
def meta():
    out={}
    for i in range(0,len(WS),20):
        for e in get('https://gamma-api.polymarket.com/events?'+'&'.join(f'slug=btc-updown-5m-{w}' for w in WS[i:i+20])):
            m=e['markets'][0];md=e.get('eventMetadata') or {};out[int(e['slug'].rsplit('-',1)[1])]=dict(c=m['conditionId'],op=m['outcomePrices'],K=md.get('priceToBeat'),E=md.get('finalPrice'),fee=(m.get('feeSchedule') or {}).get('rate'))
    json.dump(out,open(f'{D}/meta.json','w'));return out
def tr(a):
    w,m=a;f=f'{D}/{w}.json.gz'
    if os.path.exists(f): return
    rows=[];cur=None
    for _ in range(25):
        d=get(f"https://data-api.polymarket.com/v2/trades?condition={m['c']}&taker_only=true&limit=1000"+(f'&cursor={cur}' if cur else ''))
        rows+=[(t['timestamp'],t['outcome_index'],1 if t['side']=='BUY' else -1,t['price'],t['size']) for t in d['data']]
        p=d.get('pagination') or {};cur=p.get('next_cursor')
        if not p.get('has_more') or not cur: break
    with gzip.open(f+'.tmp','wt') as g: json.dump(rows,g)
    os.replace(f+'.tmp',f)
if __name__=='__main__':
    m={int(k):v for k,v in json.load(open(f'{D}/meta.json')).items()} if os.path.exists(f'{D}/meta.json') else meta();print('meta',len(m),flush=True);c=0
    with ThreadPoolExecutor(8) as ex:
        for _ in ex.map(tr,[(w,m[w]) for w in WS if w in m]):
            c+=1
            if c%100==0: print(c,'429s',n429[0],time.strftime('%X'),flush=True)
