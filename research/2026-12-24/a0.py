from base import *
import collections
M,L,S=load_books()
np.save('M.npy',M);np.save('L.npy',L);np.save('S.npy',S)
import datetime
day=((M[:,0]-DAY0)//86400).astype(int)
# coverage: unique seconds with a current-window book
print('day  '+' '.join(n.replace('-updown','') for n in NAMES))
for d in range(20):
    r=[]
    for k in range(5):
        m=(day==d)&(M[:,1]==k)&(M[:,0]>=M[:,2])&(M[:,0]<M[:,2]+DUR[k])
        r.append('%5.1f%% (%d w)'%(100*len(np.unique(M[m,0].astype(int)))/86400,len(np.unique(M[m,2]))))
    print(3+d,r)
K=kl()
for i in K:
    t=K[i][0];print(i,len(t),t[0],t[-1],np.unique(np.diff(t))[:5])
    np.save(f'k{i}.npy',np.column_stack([t,K[i][1]]))
st,en,ca=official()
print(len(st),len(en),len(ca))
C=cats();print(collections.Counter((c[1].rsplit('-',1)[0],c[4],c[5],c[6] and json.loads(c[6]) and (json.loads(c[6]).get('current') or {}).get('hourlyRate'),c[7],c[8],c[9]) for c in C).most_common(30))
# chain test: end(w)==start(w+dur)
for k,n in enumerate(NAMES):
    a=[];b=[]
    for s,(s0,e0) in ca.items():
        p,w=s.rsplit('-',1)
        if p!=n: continue
        x=st.get(f'{p}-{int(w)+DUR[k]}')
        if x: a.append(abs(e0-x)/x*1e4)
        y=st.get(s)
        if y: b.append(abs(s0-y)/y*1e4)
    if a: print(n,'end vs next start bps: n',len(a),'max',max(a),'nonzero',sum(np.array(a)>1e-9),'| start vs cat',len(b),max(b) if b else None)
# start vs binance 1s close
for k,n in enumerate(NAMES):
    kk=np.load(f'k{SYM[k]}.npy');idx={int(t):i for i,t in enumerate(kk[:,0])}
    X=[(float(v),kk[idx[int(s.rsplit("-",1)[1])+o],4]) if False else None for s,v in st.items() for o in (0,) if s.startswith(n+'-')]
    ws=np.array([int(s.rsplit('-',1)[1]) for s in st if s.startswith(n+'-')]);v=np.array([st[f'{n}-{w}'] for w in ws])
    for o in (-3,-2,-1,0,1,2):
        q=np.array([kk[idx[w+o],4] if w+o in idx else np.nan for w in ws])
        dd=(q/v-1)*1e4
        print(n,'offset',o,'n',np.isfinite(dd).sum(),'med %.3f mad %.3f p95abs %.3f'%(np.nanmedian(dd),np.nanmedian(abs(dd-np.nanmedian(dd))),np.nanpercentile(abs(dd),95)))
