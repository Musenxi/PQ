# 5m direction predictability from Binance only: train Oct-Nov, test Dec 3-22; and PF pre-open mid
import numpy as np
from fair import pre
from base import *
from ds import kfull
from sklearn.ensemble import HistGradientBoostingClassifier as H
from sklearn.linear_model import LogisticRegression
lg=lambda p:np.log(p/(1-p))
Ps=[]
for s in range(3): Ps.append(pre(np.concatenate([np.load(f'tr{s}.npy'),kfull(s)])))
def F(s,t):
    o=[]
    for q in [s]+[x for x in range(3) if x!=s]:
        P=Ps[q];i=t-P['t0'];c=P['c'];lc=np.log(c)
        rv=np.sqrt((P['cs'][i]-P['cs'][i-1800])/1800+1e-4)
        for h in (2,5,15,30,60,300,900,3600): o.append((lc[i-1]-lc[i-1-h])*1e4/rv/np.sqrt(h))
        for h in (5,30,300):
            dv=P['cv'][i]-P['cv'][i-h];db=P['cb'][i]-P['cb'][i-h];o.append(np.where(dv>0,2*db/np.maximum(dv,1e-12)-1,0))
    o.append(np.log(rv));o.append((t%86400)/3600.);o.append((t%3600)/300)
    return np.column_stack(o)
st,en,ca=official();M=np.load('M.npy');L=np.load('L.npy',mmap_mode='r')
for s in (0,1):
    P=Ps[s];t0=P['t0'];w=np.arange((t0+14400)//300*300+300,DAY0+20*86400-300,300);c=P['c']
    y=np.where(c[w+299-t0]>c[w-1-t0],1,0);X=F(s,w-3)  # decide 3s before open
    tr=w<DAY0;te=~tr
    m=H(max_iter=60,learning_rate=.03,max_leaf_nodes=7,min_samples_leaf=400,l2_regularization=50).fit(X[tr],y[tr]);p=m.predict_proba(X)[:,1]
    sc=X[tr].std(0);l=LogisticRegression(C=1e-3,max_iter=500).fit(X[tr]/sc,y[tr]);pl=l.predict_proba(X/sc)[:,1]
    print(NAMES[s],'base',y[tr].mean().round(3),y[te].mean().round(3))
    for nm,pp in (('gbm',p),('lr',pl)):
        cf=np.abs(pp-.5);thr=np.quantile(cf[tr],[0,.5,.8,.9,.95]);hit=((pp>.5)==y)
        print('  ',nm,'OOS Dec acc by conf quantile:',' '.join('%.3f(n%d)'%(hit[te&(cf>=q)].mean(),(te&(cf>=q)).sum()) for q in thr))
    # PF pre-open: last snapshot of next window with content time in [w-8,w-1]
    i=np.flatnonzero((M[:,1]==s));tc=M[i,0]+.8;q=(tc>=M[i,2]-8)&(tc<M[i,2]-1);i=i[q];_,u=np.unique(M[i,2][::-1],return_index=True);i=i[::-1][u]
    W=M[i,2].astype(int);A,Bd=L[i,0,0,0].astype(float),L[i,1,0,0].astype(float);K=np.array([st.get(f'{NAMES[s]}-{x}',np.nan) for x in W]);E=np.array([st.get(f'{NAMES[s]}-{x+300}',np.nan) for x in W])
    ok=np.isfinite(A+Bd+K+E)&(E!=K)&(Bd>.3)&(A<.7);A,Bd,W=A[ok],Bd[ok],W[ok];yy=(E>K)[ok].astype(int);mid=(A+Bd)/2;j=np.searchsorted(w,W)
    print('   preopen n',len(W),'mid std %.4f'%mid.std(),'spread %.3f'%(A-Bd).mean(),'LL const %.4f mid %.4f gbm %.4f'%(-np.log(.5),-np.mean(np.where(yy,np.log(mid),np.log(1-mid))),-np.mean(np.where(yy,np.log(p[j]),np.log(1-p[j])))))
    from eff_f import logit_fit
    X2=np.column_stack([np.ones(len(W)),lg(mid),lg(p[j])]);b,se=logit_fit(X2,yy);print('   win~mid,gbm b',np.round(b,2),'z',np.round(b/se,1))
    fe=lambda p:.02*np.minimum(p,1-p)
    for th in (0,.01,.02):
        eu=p[j]-A-fe(A);ed=1-p[j]-(1-Bd)-fe(1-Bd);r=np.r_[(yy-A-fe(A))[eu>th],((1-yy)-(1-Bd)-fe(1-Bd))[ed>th]]
        if len(r)>10: print('   gbm taker th',th,'n',len(r),'ev %+.4f z %.2f'%(r.mean(),r.mean()/r.std()*np.sqrt(len(r))))
    ru=(yy-A-fe(A)).mean();rd=((1-yy)-(1-Bd)-fe(1-Bd)).mean();ch=np.where(A+0<1-Bd,yy-A-fe(A),(1-yy)-(1-Bd)-fe(1-Bd));print('   all up %+.4f down %+.4f cheaper side %+.4f'%(ru,rd,ch.mean()))
