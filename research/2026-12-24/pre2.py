import numpy as np
exec(open('pre.py').read().split("st,en,ca=official()")[0])
from eff_f import logit_fit
st,en,ca=official();M=np.load('M.npy');L=np.load('L.npy',mmap_mode='r');fe=lambda p:.02*np.minimum(p,1-p)
nmF=[f'{q}_{x}' for q in ('own','x1','x2') for x in ['r2','r5','r15','r30','r60','r300','r900','r3600','f5','f30','f300']]+['rv','hr','m5']
for s in (0,1):
    P=Ps[s];t0=P['t0'];w=np.arange((t0+14400)//300*300+300,DAY0+20*86400-300,300);c=P['c'];y=np.where(c[w+299-t0]>c[w-1-t0],1,0);X=F(s,w-3);tr=w<DAY0;te=~tr;sc=X[tr].std(0)
    l=LogisticRegression(C=1e-3,max_iter=500).fit(X[tr]/sc,y[tr]);p=l.predict_proba(X/sc)[:,1]
    o=np.argsort(-abs(l.coef_[0]));print('==',NAMES[s],'top coef',[(nmF[i],round(l.coef_[0][i],3)) for i in o[:9]])
    # target decomposition: return from w-3 to w (pre strike) irrelevant; check label for strike second effect
    hit=((p>.5)==y);cf=abs(p-.5)
    # walk-forward stability inside train: 5 blocks
    r=[]
    for b in range(5):
        a=np.flatnonzero(tr);blk=a[b*len(a)//5:(b+1)*len(a)//5];rest=np.setdiff1d(a,np.arange(blk[0]-12,blk[-1]+12));q=LogisticRegression(C=1e-3,max_iter=500).fit(X[rest]/sc,y[rest]).predict_proba(X[blk]/sc)[:,1];cc=abs(q-.5);t=np.quantile(cc,.8);r.append('%.3f/%.3f'%(((q>.5)==y[blk]).mean(),((q>.5)==y[blk])[cc>=t].mean()))
    print('  CV train acc all/top20%:',r)
    d=(w-DAY0)//86400
    print('  Dec by 5d top20%% of conf:',['%.3f(%d)'%(hit[te&(d>=a)&(d<a+5)&(cf>=np.quantile(cf[tr],.8))].mean(),(te&(d>=a)&(d<a+5)&(cf>=np.quantile(cf[tr],.8))).sum()) for a in (0,5,10,15)])
    i=np.flatnonzero(M[:,1]==s);tc=M[i,0]+.8;q=(tc>=M[i,2]-8)&(tc<M[i,2]-.5);i=i[q];_,u=np.unique(M[i,2][::-1],return_index=True);i=i[::-1][u]
    W=M[i,2].astype(int);A,Bd=L[i,0,0,0].astype(float),L[i,1,0,0].astype(float);K=np.array([st.get(f'{NAMES[s]}-{x}',np.nan) for x in W]);E=np.array([st.get(f'{NAMES[s]}-{x+300}',np.nan) for x in W])
    ok=np.isfinite(A+Bd+K+E)&(E!=K)&(Bd>.3)&(A<.7);A,Bd,W=A[ok],Bd[ok],W[ok];yy=(E>K)[ok].astype(int);mid=(A+Bd)/2;j=np.searchsorted(w,W);pj=p[j]
    print('  corr(mid,p) %.3f'%np.corrcoef(mid,pj)[0,1],'label agreement',(yy==y[j]).mean().round(3))
    b,se=logit_fit(np.column_stack([np.ones(len(W)),lg(mid),lg(pj)]),yy);print('  win~mid,lr b',np.round(b,2),'z',np.round(b/se,1))
    for t in (.5,.8,.9,.95):
        th=np.quantile(cf[tr],t);q=abs(pj-.5)>=th;up=pj>.5;px=np.where(up,A,1-Bd);wn=np.where(up,yy,1-yy);ev=wn-px-fe(px)
        print('   conf>q%.2f n=%d hit %.3f avg ask %.3f mid(side) %.3f EV/share %+.4f z %.2f'%(t,q.sum(),wn[q].mean(),px[q].mean(),np.where(up,mid,1-mid)[q].mean(),ev[q].mean(),ev[q].mean()/ev[q].std()*np.sqrt(q.sum())))
