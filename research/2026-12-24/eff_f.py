import numpy as np
def logit_fit(X,y):
    b=np.zeros(X.shape[1])
    for _ in range(30):
        p=1/(1+np.exp(-X@b));H=(X*(p*(1-p))[:,None]).T@X;b+=np.linalg.solve(H+1e-9*np.eye(len(b)),X.T@(y-p))
    return b,np.sqrt(np.diag(np.linalg.inv(H)))
