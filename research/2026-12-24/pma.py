import numpy as np,json,gzip,os,glob
from scipy.stats import norm
from base import DAY0
from ds import kfull
from eff_f import logit_fit
CUT=DAY0+10*86400
a=np.concatenate([np.load('tr0.npy'),kfull(0)]);t0=int(a[0,0]);c=a[:,2];cs=np.concatenate([[0],np.cumsum(c)])
lr=np.diff(np.log(c),prepend=np.log(c[0]))*1e4;v=np.concatenate([[0],np.cumsum(lr*lr)])
def fair(w,t,scale=1.):
    """w window start, t decision time (int s; uses closes strictly before t). TWAP-60 strike & settle"""
    w=np.asarray(w).astype(int)-t0;t=np.asarray(t).astype(int)-t0;S=c[t-1]
    sg=np.sqrt(.5*(v[t]-v[t-1800])/1800+.5*(v[t]-v[t-300])/300+1e-4)
    r=np.clip(w-t,0,60);kn=60-r;EK=np.where(t>=w,(cs[w]-cs[w-60])/60,(cs[np.minimum(t,w)]-cs[w-60]+S*r)/60)
    e=w+300;r2=np.clip(e-t,0,60);EE=((cs[np.minimum(t,e)]-cs[np.minimum(e-60,t)])+S*r2)/60
    tau=e-t;var=np.where(tau>60,tau-40.,np.maximum(tau,1)**3/10800.)
    return np.clip(norm.cdf(np.log(EE/EK)*1e4/(sg*np.sqrt(var))*scale),.002,.998)
def load():
    m={int(k):x for k,x in json.load(open('pm/meta.json')).items()};R=[]
    for f in glob.glob('pm/*.json.gz'):
        w=int(os.path.basename(f)[:10]);r=np.array(json.load(gzip.open(f)),float)
        if len(r)==0: continue
        op=json.loads(m[w]['op']);
        if sorted(op)!=['0','1']: continue
        up=float(op[0]);oi,sd,p=r[:,1],r[:,2],r[:,3]
        # normalize: bought side: up=1 if taker effectively long Up ; price paid for that side
        lu=((oi==0)&(sd>0))|((oi==1)&(sd<0));px=np.where(sd>0,p,1-p)
        R.append(np.column_stack([np.full(len(r),w),r[:,0],lu,px,r[:,4],np.where(lu,up,1-up)]))
    return np.concatenate(R),m
fee=lambda p:.05*p*(1-p)
