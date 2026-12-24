# how much of Polymarket's outcome is known before/at open thanks to TWAP strike? pure Binance BTC, 62d train + Dec
import numpy as np
from base import DAY0
from ds import kfull
a=np.concatenate([np.load('tr0.npy'),kfull(0)]);t0=int(a[0,0]);c=a[:,2];cs=np.concatenate([[0],np.cumsum(c)])
lr=np.diff(np.log(c),prepend=np.log(c[0]))*1e4;v=np.concatenate([[0],np.cumsum(lr*lr)])
w=np.arange((t0+7200)//300*300,t0+len(c)-600,300)-t0
tw=lambda e:(cs[e]-cs[e-60])/60
K=tw(w);E=tw(w+300);y=E>=K
for off in (-45,-30,-20,-10,-5,0,5,15):
    t=w+off;S=c[t-1];kn=np.clip(60+off,0,60)
    # expected strike given info at t : known part + remaining at S
    if off<=0: EK=((cs[t]-cs[w-60])+S*(-off))/60
    else: EK=K
    sg=np.sqrt((v[t]-v[t-1800])/1800);x=np.log(S/EK)*1e4;z=x/(sg*np.sqrt(300-off-40))
    from scipy.stats import norm
    p=norm.cdf(z);te=w+t0>=DAY0;cf=abs(p-.5);h=((p>.5)==y)
    print('t=w%+d  std(p) %.3f  share |p-.5|>.05: %.2f  >.10: %.2f | Dec hit: all %.3f, >.05 %.3f (pred %.3f), >.10 %.3f (pred %.3f)'%(off,p.std(),(cf>.05).mean(),(cf>.1).mean(),h[te].mean(),h[te&(cf>.05)].mean(),(cf[te&(cf>.05)]+.5).mean(),h[te&(cf>.1)].mean(),(cf[te&(cf>.1)]+.5).mean()))
