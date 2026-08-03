"""Small dependency-free statistical core used when statsmodels is unavailable."""
from __future__ import annotations

import math


def _solve(a, b):
    n = len(b); a = [list(r) + [float(v)] for r, v in zip(a, b)]
    for i in range(n):
        p = max(range(i, n), key=lambda j: abs(a[j][i]))
        a[i], a[p] = a[p], a[i]
        if abs(a[i][i]) < 1e-12: raise ValueError("singular design matrix")
        q = a[i][i]; a[i] = [v / q for v in a[i]]
        for j in range(n):
            if j != i:
                q = a[j][i]; a[j] = [x-q*y for x, y in zip(a[j], a[i])]
    return [r[-1] for r in a]


def _inverse(a):
    return [_solve(a, [float(i == j) for i in range(len(a))]) for j in range(len(a))]


def _normal_p(z): return math.erfc(abs(z) / math.sqrt(2))


def regress(x, y, logistic=False):
    """OLS or binomial-logit IRLS; returns coefficient, SE, p-value tuples."""
    n, p = len(x), len(x[0])
    if n <= p: raise ValueError(f"insufficient observations ({n}) for {p} model parameters")
    beta = [0.0] * p
    for _ in range(60 if logistic else 1):
        eta = [sum(a*b for a, b in zip(r, beta)) for r in x]
        mu = [min(.999999, max(.000001, 1/(1+math.exp(-max(-35, min(35, e)))))) for e in eta] if logistic else [0.0]*n
        w = [m*(1-m) for m in mu] if logistic else [1.0]*n
        z = [e+(v-m)/q for e,v,m,q in zip(eta,y,mu,w)] if logistic else y
        xtwx = [[sum(w[k]*x[k][i]*x[k][j] for k in range(n)) for j in range(p)] for i in range(p)]
        xtwz = [sum(w[k]*x[k][i]*z[k] for k in range(n)) for i in range(p)]
        new = _solve(xtwx, xtwz)
        if max(abs(a-b) for a,b in zip(new,beta)) < 1e-9: beta = new; break
        beta = new
    inv = _inverse(xtwx)
    scale = 1.0 if logistic else sum((v-sum(a*b for a,b in zip(r,beta)))**2 for r,v in zip(x,y))/(n-p)
    se = [math.sqrt(max(0, inv[i][i]*scale)) for i in range(p)]
    return [(b,s,_normal_p(b/s) if s else 0.0) for b,s in zip(beta,se)]


def holm(pvalues):
    order=sorted(range(len(pvalues)), key=lambda i:pvalues[i]); out=[0.0]*len(order); running=0.0; m=len(order)
    for rank,i in enumerate(order): running=max(running,min(1.0,(m-rank)*pvalues[i])); out[i]=running
    return out
