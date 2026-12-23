import sys, os, warnings, importlib.util, numpy as np
import eggnest.tax_uk as new
here=os.path.dirname(os.path.abspath(__file__))
spec=importlib.util.spec_from_file_location("eggnest.tax_old",os.path.join(here,"tax_old.py")); old=importlib.util.module_from_spec(spec); sys.modules["eggnest.tax_old"]=old; spec.loader.exec_module(old)
print(new.__file__)
def run(m,ns,s,d,e=None,year=2025,region="London",age=60):
    ns,s,d=[np.atleast_1d(np.asarray(x,float)) for x in (ns,s,d)]
    e=np.zeros(len(ns)) if e is None else np.atleast_1d(np.asarray(e,float))
    return m.calculate_uk_tax(m.UKYearInputs(age=age,year=year,state_pension=np.zeros(len(ns)),private_pension_income=ns,savings_interest=s,dividend_income=d,employment_income=e,region=region))
for y in range(2022,2034):
    try:
        p=new._income_tax_parameters(min(y,2029)); print(y,p["personal_allowance"],[b["threshold"] for b in p["uk_brackets"]],[(b["rate"],b["threshold"]) for b in p["scottish_brackets"]],p["dividend_allowance"],p["dividend_basic_rate"],p["savings_starter_rate_band"])
    except Exception as x: print(y,"ERR",x)
# my own charge, straight from the sections, one stretch of income at a time
INF=1e18
def P(year):
    p=new._income_tax_parameters(min(year,2029))
    b,h=[x["threshold"] for x in p["uk_brackets"]][1:]
    sc=[x["threshold"] for x in p["scottish_brackets"]]+[INF]; sr=[x["rate"] for x in p["scottish_brackets"]]
    return dict(PA=p["personal_allowance"],b=b,h=h,uk=[(0,b,.2),(b,h,.4),(h,INF,.45)],
      sc=list(zip(sc[:-1],sc[1:],sr)),dv=[(0,b,p["dividend_basic_rate"]),(b,h,p["dividend_higher_rate"]),(h,INF,p["dividend_additional_rate"])],dn=p["dividend_allowance"])
def stretch(lo,hi,bands):
    t=0.
    for a,z,r in bands: t=t+r*np.clip(np.minimum(hi,z)-np.maximum(lo,a),0,None)
    return t
def law(f,s2,T,q,scot):
    sa=0 if T>q["h"]+1e-6 else 500 if T>q["b"]+1e-6 else 1000
    t=stretch(0,f,q["sc"] if scot else q["uk"])
    # savings above 5,000: lowest sa of them free
    lo=np.maximum(f,5000.); lo=np.minimum(lo,np.maximum(s2,f)); t=t+stretch(np.minimum(lo+sa,s2),s2,q["uk"])
    return t+stretch(np.minimum(s2+q["dn"],T),T,q["dv"])
rng=np.random.default_rng(991)
def cases(n):
    out=[]
    for _ in range(n):
        T=10*round((rng.choice([12570,13570,17570,18570,23000,50270,52000,60000,100000,110000,125140,150000])+rng.normal(0,4000))/10)
        T=max(T,20); w=rng.dirichlet([.5]*3)
        a=10*round(T*w[0]/10); b=10*round((T-a)*rng.beta(.5,.5)/10); c=T-a-b
        out.append((a,b,c))
    return np.array(out,float)
worst=0; ties=0; tie_first=0
for year,scot in ((2025,0),(2025,1),(2026,1),(2027,0),(2028,1),(2029,0)):
    q=P(year); C=cases(400); reg="Scotland" if scot else "London"
    F,S,D=new.split_allowance(*C.T.copy(),year=year,scottish=bool(scot))
    tax=run(new,*C.T,year=year,region=reg).income_tax
    gaps=[];chg=[];nt=ntf=0
    for i,(n,s,d) in enumerate(C):
        tot=n+s+d; A=min(max(q["PA"]-max(tot-1e5,0)/2,0),tot); T=tot-A
        lo=max(T-s-d,0.);hi=min(n,T)
        if year>=2027: hi=lo
        ex=[x[0] for x in q["sc"]]+[q["b"],q["b"]-500,q["b"]-1000,q["b"]-s,q["h"],q["h"]-s,5000,T-q["dn"],T-q["dn"]-s,q["b"]-q["dn"]-s,lo,hi]
        f=np.unique(np.clip(np.concatenate([np.arange(np.ceil(lo/20)*20,hi+1,20) ,ex]),lo,hi))[:,None]
        l=np.maximum(f,T-d); u=np.minimum(f+s,T)
        g=np.concatenate([np.linspace(0,1,401)])[None,:]; g2=l+(u-l)*g
        kn=np.clip(np.array([5500,6000,q["b"],q["h"],q["b"]-q["dn"],q["h"]-q["dn"],T-q["dn"]])[None,:],l,u); kn2=np.clip(f+np.array([[500,1000]]),l,u); kn3=np.clip(np.maximum(f,5000)+np.array([[0,500,1000]]),l,u)
        G=np.hstack([g2,kn,kn2,kn3]); t=law(f,G,T,q,scot)
        m=t.min(); mine=float(law(F[i],F[i]+S[i],T,q,scot)); gaps.append(mine-m); chg.append(tax[i]-m)
        tie=t<=m+1e-6; ff=np.broadcast_to(f,G.shape)[tie]; gg=G[tie]
        if ff.min()<F[i]-1e-3: ntf+=1
        elif gg[ff<=F[i]+1e-3].min()<F[i]+S[i]-1e-2: 
            nt+=1
            if nt<3: print("   tie: savings not first",(n,s,d),"split",F[i],S[i],D[i],"equal-tax second",gg[ff<=F[i]+1e-3].min(),"vs",F[i]+S[i])
        assert abs(F[i]+S[i]+D[i]-T)<1e-6 and min(F[i],S[i],D[i])>-1e-9 and F[i]<=n+1e-6 and S[i]<=s+1e-6 and D[i]<=d+1e-6
    print(year,reg,"split above search max",max(gaps),"below",min(gaps),"| charge minus least",min(chg),max(chg),"| tie broken against docstring: non-savings",ntf,"savings",nt)
# regions, ages, extremes
z=np.zeros(3000)
N=np.concatenate([rng.uniform(0,2e5,2900),[0,.01,.005,12570,12570.01,1e6,1e7,1e8,3e-7,5000],rng.uniform(0,2e6,90)]); S=np.where(rng.random(3000)<.4,0,rng.uniform(0,2e5,3000)*rng.random(3000)**4); D=np.where(rng.random(3000)<.3,0,rng.uniform(0,3e5,3000)*rng.random(3000)**4)
em=rng.random(3000)<.5; E=np.where(em,N,0); NP=N-E
for reg in ("London","Wales","Northern Ireland","Scotland","North East"):
  for y in (2025,2026,2027,2028,2030,2060):
    for age in (18,40,58,67,95):
      try:
        a=run(old,NP,S*0,D*0,E,y,reg,age); b=run(new,NP,S*0,D*0,E,y,reg,age); c=run(new,NP,S,D,E,y,reg,age)
        dn=np.abs(a.employee_ni-c.employee_ni).max(); di=np.abs(a.income_tax-b.income_tax).max()
        if dn>0 or di>0.011: print("DIFF",reg,y,age,"NI",dn,"IT",di, N[np.argmax(np.abs(a.income_tax-b.income_tax))])
        assert np.isfinite(c.total_tax).all() and (c.income_tax>=0).all()
      except Exception as x: print("ERR",reg,y,age,repr(x)[:300])
print("sweep done")
for m in (old,new):
    try: r=run(m,[],[],[]); print("empty ok",r.income_tax.shape)
    except Exception as x: print("empty",type(x).__name__,str(x)[:150])
# doc claims about the engine and s.35(3)
for c in ((0,60000,0),(49000,1500,0),(45000,2000,5000),(12570,40000,0),(0,0,60000),(9360,3000,3210),(50000,0,5000),(11502,2000,5000)):
    print(c,"old",run(old,*c).income_tax,"new",run(new,*c).income_tax)
tot=np.arange(100000.01,125140,.37)
for scot in (0,1):
  q=P(2025)
  for lab,fr in (("pension",(1,0,0)),("div 30k",None),("sav 60k",None),("all div",(0,0,1))):
    n=tot-30000 if lab=="div 30k" else tot-60000 if lab=="sav 60k" else tot*fr[0]; dd=30000 if lab=="div 30k" else 0 if lab=="sav 60k" else tot*fr[2]; ss=60000 if lab=="sav 60k" else 0
    ss=np.broadcast_to(ss,tot.shape)*1.; dd=np.broadcast_to(dd,tot.shape)*1.
    A=12570-(tot-1e5)/2; up=np.ceil(A-1e-9)
    # raising the allowance by (up-A) lowers taxable non-savings (or the only income) by that much
    t1=run(new,n,ss,dd,region="Scotland" if scot else "London").income_tax
    k=up-A; F,S2,D2=new.split_allowance(n*1.,ss,dd,year=2025,scottish=bool(scot))
    t2=np.array([min(float(law(max(f-x,0),max(f-x,0)+s,f+s+dv-x,q,scot)) if f>=x else 1e9, float(law(f,f+s,f+s+dv-x,q,scot)) if dv>=x else 1e9) for f,s,dv,x in zip(F[::20],S2[::20],D2[::20],k[::20])])
    print("s.35(3) worth",scot,lab,(t1[::20]-t2).max().round(3))
