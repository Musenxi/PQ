import zipfile,io,numpy as np,sys,glob
from multiprocessing import Pool
def f(p):
    z=zipfile.ZipFile(p)
    import pandas as pd
    a=pd.read_csv(io.BytesIO(z.read(z.namelist()[0])),header=None,usecols=[1,2,5,6])
    t=a[5].to_numpy().astype(float);t=t/1e6 if t[0]>1e14 else t/1e3
    np.savez(p[:-4]+'.npz',t=t,p=a[1].to_numpy(),q=a[2].to_numpy(),m=a[6].to_numpy());return p,len(t)
if __name__=='__main__':
    with Pool(4) as P:
        r=list(P.imap_unordered(f,sorted(glob.glob('ag/*.zip'))));print(len(r),sum(x[1] for x in r))
