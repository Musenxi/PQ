import numpy as np
fee=lambda p:.02*np.minimum(p,1-p)
def vwap(lad,usd):
    p=lad[:,:,0].astype(float);s=np.nan_to_num(lad[:,:,1]).astype(float);pp=np.nan_to_num(p,nan=1.);n=pp*s
    c=np.cumsum(n,1);prev=np.concatenate([np.zeros((len(c),1)),c[:,:-1]],1);tk=np.clip(usd-prev,0,n);sh=(tk/pp).sum(1);sp=tk.sum(1)
    return np.where(sp>=usd-1e-6,sp/np.maximum(sh,1e-12),np.nan)
