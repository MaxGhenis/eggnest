# Independent: hard-coded 2025/26 figures, exact cumulative charge per pound-slice logic, random search + local refinement, pence incomes.
import numpy as np, eggnest.tax_uk as t, sys, threading
print(t.__file__)
UK=[(0,.2),(37700,.2),(125140,.05)]; UK=[(0,.20),(37700,.20),(125140,.05)]
DV=[(0,.0875),(37700,.25),(125140,.056)]
SC=[(0,.19),(2827,.01),(14921,.01),(31092,.21),(62430,.03),(125140,.03)]
c=lambda x,b: sum(r*np.maximum(x-l,0) for l,r in b)
def law(f,g,T,sc):
    sa=500*(T<=125140+1e-7)+500*(T<=37700+1e-7)
    free=np.minimum(np.maximum(np.maximum(f,5000)+sa,f),g)
    nil=np.minimum(g+500,T)
    return c(f,SC if sc else UK)+c(g,UK)-c(free,UK)+c(T,DV)-c(nil,DV)
rng=np.random.default_rng(20261223); n=6000
base=rng.choice([12570,17570,18070,18570,43662,50270,51270,75000,100000,112000,125140,126000,200000],n)+rng.normal(0,1500,n)
w=rng.dirichlet([.7]*3,n); H=np.round(np.maximum(base,1)[:,None]*w,2)
def tax(H,y=2025,reg="London",age=60,emp=None):
    z=np.zeros(len(H)); 
    return t.calculate_uk_tax(t.UKYearInputs(age=age,year=y,state_pension=z if emp is None else H[:,0]-emp,private_pension_income=H[:,0] if emp is None else z,savings_interest=H[:,1],dividend_income=H[:,2],employment_income=z if emp is None else emp,region=reg))
for sc,reg in ((0,"London"),(1,"Scotland")):
  for y in (2025,2027):
    got=tax(H,y,reg).income_tax; ex=[]
    for (N,S,D),g in zip(H,got):
        tot=N+S+D; A=min(tot,max(0,12570-max(0,tot-1e5)/2)); T=tot-A
        lo=max(0,T-S-D); hi=min(N,T) if y==2025 else lo
        best=1e18; cf=(lo+hi)/2; cs=.5; wf=(hi-lo)/2; ws=.5
        # coarse grid then six zooms round the best 1 point, from 3 starts by keeping whole-range random points too
        f=np.linspace(lo,hi,61)[:,None]; q=np.linspace(0,1,61)[None]
        for k in range(9):
            a=np.maximum(f,T-D); b=np.minimum(f+S,T); G=a+(b-a)*q; v=law(np.broadcast_to(f,G.shape),G,T,sc)
            i,j=np.unravel_index(v.argmin(),v.shape); best=min(best,v[i,j]); fb=f[i,0]; qb=q[0,j]
            wf/=6 ; ws/=6
            f=np.clip(np.linspace(fb-wf,fb+wf,41),lo,hi)[:,None]; q=np.clip(np.linspace(qb-ws,qb+ws,41),0,1)[None]
        ex.append(g-best)
    ex=np.array(ex); i=ex.argmax(); print(reg,y,"charged minus searched least: min",ex.min().round(4),"max",ex.max().round(4),"worst",H[i],"above 1p",(ex>.01).sum(),"below -1p",(ex<-.0101).sum())
# exact at the limits, one penny either side; components as employment + state pension
for T in (12570,17570,18570,50270,100000,125140):
    for e in (-.01,0,.01):
        h=np.array([[T-3000+e,1000,2000.],[1000,T-2000+e,1000],[1000,1000,T-2000+e],[T+e,0,0]]); r=tax(h); print(T+e,r.income_tax, tax(h,reg="Scotland",emp=h[:,0]*.4).income_tax)
# batch independence and row order; threads
r=tax(H[:500]).income_tax; assert np.array_equal(r,np.concatenate([tax(H[i:i+50]).income_tax for i in range(0,500,50)])); p=rng.permutation(500); assert np.array_equal(tax(H[p]).income_tax,r[p])
out=[None]*8
def f(k): out[k]=tax(H[:500],2025+k%5).income_tax
th=[threading.Thread(target=f,args=(k,)) for k in range(8)]; [x.start() for x in th]; [x.join() for x in th]
assert all(np.array_equal(out[k],tax(H[:500],2025+k%5).income_tax) for k in range(8)); print("batch, order, threads ok")
# scale: tax never falls as dividends or pension rise, no savings
x=np.arange(0,200000,7.)
for reg in ("London","Scotland"):
  for y in (2025,2026,2028,2030):
    for fix in (0,3000,20000,49000,90000,124000):
      for col in (0,2):
        h=np.zeros((len(x),3)); h[:,col]=x; h[:,2-col]=fix; d=np.diff(tax(h,y,reg).income_tax)
        if d.min()<-.011 or d.max()>7*.45*1.5+.011: print("JUMP",reg,y,fix,col,d.min(),d.max(),x[d.argmax()])
# what a rounded allowance is worth: brute force on law with integer allowance
for sc in (0,1):
    m=0
    for (N,S,D) in np.round(rng.dirichlet([.7]*3,3000)*rng.uniform(100001,125138,3000)[:,None],2):
        tot=N+S+D; A=12570-(tot-1e5)/2; k=np.ceil(A-1e-9)
        def least(A):
            T=tot-A; 
            a,b,cc=t.split_allowance(*[np.array([v]) for v in (N,S,D)],year=2025,scottish=bool(sc)) if 0 else (0,0,0)
            lo=max(0,T-S-D);hi=min(N,T); sa=500 if T>37700 else 1000
            F=np.unique(np.clip([lo,hi,5000,37700-sa,2827,14921,31092,62430,37700,T-500-S,37700-S,37700-500-S],lo,hi))[:,None]
            a=np.maximum(F,T-D); b=np.minimum(F+S,T); G=np.clip(np.hstack([a,b,F+sa,np.broadcast_to([[5000+sa,37700,37200,T-500]],(len(F),4))]),a,b)
            return law(np.broadcast_to(F,G.shape),G,T,sc).min()
        v=least(A)-least(k); m=max(m,v)
    print("rounding worth at most", sc, round(m,4))
