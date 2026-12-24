import zipfile,io,numpy as np,glob,pandas as pd
from multiprocessing import Pool
def f(p):
    z=zipfile.ZipFile(p);a=pd.read_csv(io.BytesIO(z.read(z.namelist()[0])),header=None,usecols=[0,1,4,5,9]).to_numpy(float)
    t=a[:,0];t=t/1e6 if t[0]>1e14 else t/1e3
    return p,np.column_stack([np.round(t),a[:,1:]])
if __name__=='__main__':
    with Pool(4) as P:
        for i,s in enumerate(['BTCUSDT','ETHUSDT','BNBUSDT']):
            r=P.map(f,sorted(glob.glob(f'tr/{s}-*.zip')))
            a=np.concatenate([x[1] for x in r]);a=a[np.argsort(a[:,0])]
            np.save(f'tr{i}.npy',a);print(s,a.shape,np.unique(np.diff(a[:,0]),return_counts=True))
