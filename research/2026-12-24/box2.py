from base import *
M=np.load('M.npy');L=np.load('L.npy',mmap_mode='r');st,en,ca=official()
fee=lambda p:0.02*min(p,1-p)
def lad(B,side): # list of (px,size) to BUY side
    if side: x=B[0]
    else: x=B[1].copy();x[:,0]=1-x[:,0]
    return [(float(p),float(s)) for p,s in x if np.isfinite(p)]
def walk(a,b,maxsh=1e9,lim=1.0):
    i=j=0;ra=rb=0;sh=0;cost=0
    if not a or not b: return 0,0
    ra,rb=a[0][1],b[0][1]
    while i<len(a) and j<len(b) and sh<maxsh:
        c=a[i][0]+b[j][0]+fee(a[i][0])+fee(b[j][0])
        if c>=lim: break
        q=min(ra,rb,maxsh-sh);sh+=q;cost+=q*c;ra-=q;rb-=q
        if ra<=1e-9: i+=1;ra=a[i][1] if i<len(a) else 0
        if rb<=1e-9: j+=1;rb=b[j][1] if j<len(b) else 0
    return sh,cost
tot={}
for a,(k15,k5) in {'BTC':(3,0),'ETH':(4,1)}.items():
    q15=(M[:,1]==k15)&(M[:,0]>=M[:,2]+600)&(M[:,0]<M[:,2]+899);q5=(M[:,1]==k5)&(M[:,0]>=M[:,2])&(M[:,0]<M[:,2]+299)&(M[:,0]>=1797687240)
    i15=np.flatnonzero(q15);i5=np.flatnonzero(q5);i15=i15[np.argsort(M[i15,0])];i5=i5[np.argsort(M[i5,0])];t5=M[i5,0]
    j=np.searchsorted(t5,M[i15,0]);ev=[];secs={}
    for n,i in enumerate(i15):
        W=int(M[i,2]);t=M[i,0];c=[x for x in (j[n]-1,j[n]) if 0<=x<len(i5) and M[i5[x],2]==W+600 and abs(t5[x]-t)<1.5]
        if not c: continue
        x=min(c,key=lambda x:abs(t5[x]-t));secs.setdefault(W,set()).add(int(t))
        K15=st.get(f'{NAMES[k15]}-{W}');K5=st.get(f'{NAMES[k5]}-{W+600}');E=st.get(f'{NAMES[k5]}-{W+900}') or st.get(f'{NAMES[k15]}-{W+900}')
        if not(K15 and K5) or K15==K5: continue
        s15=K5>K15
        sh,cost=walk(lad(L[i],s15),lad(L[i5[x]],not s15))
        if sh<5: continue
        # next snapshots
        n2=n+1;sh2=c2=0
        if n2<len(i15) and M[i15[n2],2]==W and M[i15[n2],0]-t<4:
            y=np.searchsorted(t5,t5[x]+.3)
            if y<len(i5) and M[i5[y],2]==W+600 and t5[y]-t<4:
                sh2,c2=walk(lad(L[i15[n2]],s15),lad(L[i5[y]],not s15),maxsh=sh)
        up15,up5=E>K15 if E else None,E>K5 if E else None
        pay=((up15==s15)+(up5!=s15)) if E else np.nan
        ev.append((W,t-W-600,sh,sh-cost,sh2,sh2-c2,pay))
    ev=np.array(ev,float);nW=len(secs);obs=sum(len(v) for v in secs.values());med=np.mean([len(v) for v in secs.values()])
    print(a,'15m windows seen',nW,'synced secs',obs,'mean secs/window %.0f of 299'%med,'arb snaps',len(ev),'arb windows',len(np.unique(ev[:,0])))
    B1=B2=0
    for W in np.unique(ev[:,0]):
        e=ev[ev[:,0]==W];b=e[np.argmax(e[:,3])];b2=e[np.argmax(e[:,5])];B1+=b[3];B2+=b2[5]
        print('   ',int(W),'snaps',len(e),'sec in last5m %d-%d'%(e[0,1],e[-1,1]),'best locked $%.2f (%.0f sh)'%(b[3],b[2]),'| next-snap best locked $%.2f (%.0f sh)'%(b2[5],b2[4]),'payout',b[6])
    print('  sum best/window: same $%.2f next $%.2f'%(B1,B2))
