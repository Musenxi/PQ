from pma import *
import sys,warnings;warnings.filterwarnings('ignore')
def run(SET,Ls=(1,2,3,5,8),buckets=((-30,0),(-30,-15),(-15,0),(0,30),(30,120),(120,240)),ths=(0,.03,.06),verbose=True):
    R,m=load();R=R[(R[:,0]<CUT) if SET=='disc' else (R[:,0]>=CUT)];w,T,lu,px,sz,win=R.T;d=T-w;out={}
    print(SET,'windows',len(np.unique(w)))
    for L in Ls:
        g0=d>=-58+L;pf=np.full(len(w),np.nan);pf[g0]=fair(w[g0],T[g0]-L);ps=np.where(lu>0,pf,1-pf)
        for lo,hi in buckets:
            s=''
            for th in ths:
                k=np.flatnonzero((d>=lo)&(d<hi)&(px>.03)&(px<.97)&(sz>=5)&(ps-px-fee(px)>th))
                if len(k)<15: continue
                k=k[np.argsort(T[k],kind='stable')];_,u=np.unique(w[k],return_index=True);k=k[u];e=win[k]-px[k]-fee(px[k])
                s+=f' th{th:.2f} n={len(k)} px {px[k].mean():.3f} win {win[k].mean():.3f} fair {ps[k].mean():.3f} EV {e.mean():+.4f} z {e.mean()/e.std()*np.sqrt(len(e)):.1f} |'
            print(f'L={L} [{lo},{hi})'+s)
if __name__=='__main__': run('disc')
