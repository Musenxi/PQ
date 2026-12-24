import numpy as np
from base import *
M=np.load('M.npy')
for k,off,name in ((3,range(30,871,30),'btc-15m'),(4,range(30,871,30),'eth-15m'),(2,range(15,286,15),'bnb-5m')):
    q=(M[:,1]==k)&(M[:,2]>=1797870937);r=M[q,0];w=M[q,2];W=np.unique(w);L=[];first={}
    for o in off:
        for x in W:
            t=r[(w==x)&(r>=x+o)]
            if len(t): L.append((o,x,t.min()-x-o,t.min()))
    L=np.array(L);n=len(L);print(name,'windows',len(W),'window*offset samples',n,'| within 5s of nominal %.0f%%'%(100*(L[:,2]<=5).mean()),'| median lateness %.0fs'%np.median(L[:,2]),'| distinct snapshots %d = %.0f%% of samples'%(len(np.unique(L[:,3])),100*len(np.unique(L[:,3]))/n))
# frozen 15m sample
for k in (3,4):
    q=(M[:,1]==k)&(M[:,2]>=1797687240);r=M[q,0];w=M[q,2];l=np.array([r[(w==x)&(r>=x+180)].min()-x-180 for x in np.unique(w) if ((w==x)&(r>=x+180)).any()]);print(NAMES[k],'T+180 samples',len(l),'within 5s %.0f%%'%(100*(l<=5).mean()),'later than 60s %.0f%%'%(100*(l>60).mean()))
