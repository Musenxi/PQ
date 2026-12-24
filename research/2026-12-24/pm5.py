# P1 replication: rule frozen in frozen.txt
import pma,sys,warnings;warnings.filterwarnings('ignore')
from pma import *
D=sys.argv[1]
def load2(D):
    m={int(k):x for k,x in json.load(open(f'{D}/meta.json')).items()};R=[]
    for f in glob.glob(f'{D}/*.json.gz'):
        w=int(os.path.basename(f)[:10]);r=json.load(gzip.open(f));r=np.array([x for x in r if w-60<=x[0]<w+30],float)
        op=json.loads(m[w]['op'])
        if len(r)==0 or sorted(op)!=['0','1']: continue
        up=float(op[0]);oi,sd,p=r[:,1],r[:,2],r[:,3];lu=((oi==0)&(sd>0))|((oi==1)&(sd<0));px=np.where(sd>0,p,1-p)
        R.append(np.column_stack([np.full(len(r),w),r[:,0],lu,px,r[:,4],np.where(lu,up,1-up)]))
    return np.concatenate(R),len(m)
R,nm=load2(D);w,T,lu,px,sz,win=R.T;d=T-w;print('windows with prints',len(np.unique(w)),'of',nm)
def ev(L,lo,hi,th,slip=0.,verbose=True):
    q=(d>=lo)&(d<hi)&(d-L>=-59);pf=np.full(len(w),np.nan);pf[q]=fair(w[q],T[q]-L);ps=np.where(lu>0,pf,1-pf);k=np.flatnonzero(q&(px>.03)&(px<.97)&(sz>=5)&(ps-px-fee(px)>th))
    k=k[np.argsort(T[k],kind='stable')];_,u=np.unique(w[k],return_index=True);a=k;k=k[u];p=px[k]+slip;e=win[k]-p-fee(p);return k,e,ps,a
def s(e): return 'n=%d EV %+.4f z %.2f'%(len(e),e.mean(),e.mean()/e.std()*np.sqrt(len(e)))
k,e,ps,a=ev(2,-30,0,.03);h=w[k]<np.median(w[k])
print('PRIMARY L=2',s(e),'px %.3f win %.3f fair %.3f'%(px[k].mean(),win[k].mean(),ps[k].mean()),'| H1',s(e[h]),'| H2',s(e[~h]))
print('context: L=1',s(ev(1,-30,0,.03)[1]),'| L=3',s(ev(3,-30,0,.03)[1]),'| L=5',s(ev(5,-30,0,.03)[1]),'| L=2 +1c slip',s(ev(2,-30,0,.03,.01)[1]))
for a0,b0 in ((-.5,.0),(.0,.03),(.03,.5)):
    g=(ps[k]-.5>=a0)&(ps[k]-.5<b0)
    if g.sum()>20: print('   fair-0.5 in [%.2f,%.2f):'%(a0,b0),s(e[g]),'px %.3f'%px[k][g].mean())
us=np.bincount(np.searchsorted(np.unique(w[a]),w[a]),(px*sz)[a]);print('capacity: qualifying taker notional per window median $%.0f mean $%.0f; first-print notional median $%.0f'%(np.median(us),us.mean(),np.median(px[k]*sz[k])))
