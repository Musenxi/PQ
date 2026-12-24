import numpy as np,sys,pickle
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from scipy.stats import t as tdist, norm
HZ=[10,30,60,300,900,3600,14400]
def pre(a):
    t0=int(a[0,0]);c=a[:,2];r=np.diff(np.log(c),prepend=np.log(c[0]))*1e4
    cs=np.concatenate([[0],np.cumsum(r*r)])
    v=a[:,3];tb=a[:,4];cv=np.concatenate([[0],np.cumsum(v)]);cb=np.concatenate([[0],np.cumsum(tb)])
    return dict(t0=t0,c=c,cs=cs,cv=cv,cb=cb)
def feats(P,t,S,K,tau):
    """t = integer sec boundary: uses closes of seconds < t. S,K arrays"""
    i=(t-P['t0']).astype(int);cs=P['cs'];c=P['c']
    F=[tau,np.log(S/K)*1e4]
    for h in HZ: F.append(0.5*np.log((cs[i]-cs[i-h])/h+1e-4))
    for h in (2,5,15,60): F.append(np.log(S/c[i-1-h])*1e4)
    for h in (5,30,300):
        dv=P['cv'][i]-P['cv'][i-h];db=P['cb'][i]-P['cb'][i-h];F.append(np.where(dv>0,2*db/np.maximum(dv,1e-12)-1,0))
    F.append((t%86400)/3600.);F.append((t%3600)/60.)
    return np.column_stack(F)
class Fair:
    def fit(s,X,y):
        # X feats, y = future log-return bps from S to end
        tau=X[:,0];D=s.dsg(X)
        b=np.zeros(D.shape[1]);b[0]=np.log(np.mean(y*y))
        for _ in range(12): # gamma glm log link y^2 ; irls
            mu=np.exp(np.clip(D@b,-20,20));z=(y*y-mu)/mu;b=b+np.linalg.lstsq(D,np.clip(z,-1,20),rcond=None)[0]
        s.b=b;sc=np.exp(D@b/2);u=y/sc
        s.nu,_,s.s=tdist.fit(u[np.random.default_rng(0).integers(0,len(u),100000)],floc=0)
        return s
    def dsg(s,X):
        tau=X[:,0];h=X[:,-2]
        C=[np.ones(len(X)),np.log(tau),np.log(tau)**2/10]+[X[:,2+j] for j in range(len(HZ))]
        for k in (1,2,3): C+=[np.sin(2*np.pi*k*h/24),np.cos(2*np.pi*k*h/24)]
        return np.column_stack(C)
    def scale(s,X): return np.exp(s.dsg(X)@s.b/2)
    def p(s,X): return np.clip(tdist.cdf(X[:,1]/s.scale(X)/s.s,s.nu),1e-4,1-1e-4)
def ll(p,y): return -np.mean(np.where(y,np.log(p),np.log(1-p)))
def build(P,dur,step,lo,hi):
    ws=np.arange((lo+dur-1)//dur*dur,hi-dur,dur);X=[];Y=[];R=[];W=[]
    c=P['c'];t0=P['t0']
    K=c[ws-1-t0];E=c[ws+dur-1-t0]
    for off in range(5,dur,step):
        t=ws+off;S=c[t-1-t0]
        X.append(feats(P,t,S,K,np.full(len(ws),float(dur-off))));Y.append(np.where(E==K,.5,E>K));R.append(np.log(E/S)*1e4);W.append(ws)
    return np.concatenate(X),np.concatenate(Y),np.concatenate(R),np.concatenate(W)
if __name__=='__main__':
    sym=int(sys.argv[1]);dur=int(sys.argv[2])
    P=pre(np.load(f'tr{sym}.npy'));t0=P['t0'];n=len(P['c'])
    X,Y,R,W=build(P,dur,10 if dur==300 else 25,t0+14400,t0+n)
    cut=t0+int(n*.75);tr=W<cut;te=~tr;ok=Y!=.5
    f=Fair().fit(X[tr],R[tr]);p=f.p(X)
    b=(Y>.5)
    # gbm on top: features + logit fair
    lo=np.log(p/(1-p));XX=np.column_stack([X,lo])
    m=HistGradientBoostingClassifier(max_iter=120,learning_rate=.08,max_leaf_nodes=31,min_samples_leaf=2000,l2_regularization=10,early_stopping=False)
    m.fit(XX[tr&ok],b[tr&ok]);g=m.predict_proba(XX)[:,1]
    cal=LogisticRegression(C=1e6).fit(lo[te&ok][:,None],b[te&ok])
    out=f'sym{sym} dur{dur} n={len(Y)} nu={f.nu:.2f} logloss te fair={ll(p[te&ok],b[te&ok]):.5f} gbm={ll(np.clip(g,1e-4,1-1e-4)[te&ok],b[te&ok]):.5f} calib slope={cal.coef_[0][0]:.3f} int={cal.intercept_[0]:.3f}\n'
    for a,bb in ((5,30),(30,60),(60,120),(120,200),(200,dur)):
        q=te&ok&(X[:,0]>=a)&(X[:,0]<bb);out+=f'  tau[{a},{bb}) fair={ll(p[q],b[q]):.4f} gbm={ll(np.clip(g[q],1e-4,1-1e-4),b[q]):.4f} slope={LogisticRegression(C=1e6).fit(lo[q][:,None],b[q]).coef_[0][0]:.3f}\n'
    # refit all
    f=Fair().fit(X,R);p=f.p(X);XX=np.column_stack([X,np.log(p/(1-p))]);m.fit(XX[ok],b[ok])
    pickle.dump((f,m),open(f'fm_{sym}_{dur}.pkl','wb'));print(out)
