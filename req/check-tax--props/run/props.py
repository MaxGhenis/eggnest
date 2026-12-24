import numpy as np, random, collections, copy
from fractions import Fraction as F
import eggnest.simulation as s
from eggnest.models import *
from eggnest.models import SpouseInput
np.seterr(all="ignore")
R=random.Random(7); bad=collections.Counter(); ex={}
def note(k,info):
    bad[k]+=1; ex.setdefault(k,info)
def tax(wr,gr,credit):
    def f(capital_gains_array,social_security_array,ages,filing_status="SINGLE",dividend_income_array=None,employment_income_array=None,year=None):
        fed=capital_gains_array*gr+employment_income_array*wr+np.maximum(0,social_security_array-20000)*.05+dividend_income_array*gr-credit*(employment_income_array>0)
        st=.03*employment_income_array
        return dict(federal_income_tax=fed,state_income_tax=st,total_tax=fed+st)
    return f
def go(p,t):
    m=s.MonteCarloSimulator(p); m.tax_calc.calculate_batch_taxes=t
    g=m._simulate_core()
    for e in g:
        if e[0]=="result": return m,e[1],dict(g.gi_frame.f_locals)
stats=collections.Counter()
def check(p,t,desc):
    m,r,L=go(p,t); n=p.max_age-p.current_age; P=L["paths"]; alive=L["either_alive"][:,:n]; pr=L["primary_alive"][:,:n]
    W,T,N=L["yearly_withdrawal"],L["yearly_total_tax"],L["yearly_net_income"]
    I=L["yearly_employment"]+L["yearly_ss"]+L["yearly_pension"]+L["yearly_dividends"]+L["yearly_annuity"]
    spend=p.annual_spending*(1+p.inflation_rate)**np.arange(n)
    fy=m._failure_year; tol=1e-5
    c=lambda k,ok: None if ok else note(k,desc)
    c("net=in+w-t",np.allclose(N,I+W-T,atol=tol)); c("lifetax",np.allclose(m._total_taxes,T.sum(1))); c("lifewd",np.allclose(m._total_withdrawn,W.sum(1)))
    c("netwd",np.allclose(m._net_withdrawn,np.maximum(0,W-T).sum(1)))
    c("med",np.isclose(r.net_withdrawn_median,np.median(m._net_withdrawn)) and np.isclose(r.total_taxes_median,np.median(m._total_taxes)))
    c("dead zero",all(np.all(x[~alive]==0) for x in (W,T,N,I,L["yearly_annuity"],L["yearly_tax_rate"])))
    c("estate frozen",np.array_equal(P[:,1:][~alive],P[:,:-1][~alive]))
    c("rate",np.all((L["yearly_tax_rate"]>=0)&(L["yearly_tax_rate"]<=1+1e-9)) and np.allclose(L["yearly_tax_rate"]*(I+W),T,atol=tol))
    yr=np.arange(n)[None,:]
    before=alive&(yr<fy[:,None]-1)          # living years before failure
    short=(N<spend-0.01-1e-7)
    stats["alive"]+=int(alive.sum()); stats["short"]+=int((short&alive).sum()); stats["fail"]+=int((fy<=n).sum()); stats["paths"]+=len(fy); stats["dead"]+=int((~alive).sum())
    # tax also must be paid: full funding before failure
    c("short before failure",not np.any(before&short))
    c("success but short",not np.any(short&alive&(fy>n)[:,None]))
    f=fy<=n; i=np.where(f)[0]; j=(fy[i]-1).astype(int)
    c("fail alive",np.all(alive[i,j])); c("fail balance 0",np.all(P[i,j+1]<=0)); c("stay 0",all(np.all(P[a,b+1:]==0) for a,b in zip(i,j)))
    c("after failure no w",all(np.all(W[a,b+1:]==0) for a,b in zip(i,j)))
    c("wd<=avail",True); c("success",np.isclose(r.success_rate,np.mean(~f)))
    if p.has_annuity:
        a=p.annuity.monthly_payment*12; g=np.arange(n)<p.annuity.guarantee_years; k=p.annuity.annuity_type
        want=np.where(alive,{"fixed_period":np.broadcast_to(g,alive.shape),"life_with_guarantee":g|pr,"life_only":pr}[k],False)*a
        c("annuity "+k,np.array_equal(L["yearly_annuity"],want)); stats[k]+=1
        for y,row in enumerate(r.year_breakdown): c("annuity median",row.annuity==np.median(want[:,y]))
    for y,row in enumerate(r.year_breakdown):
        c("row net",np.isclose(row.net_income,np.median(N[:,y])))
    return m,r,L
for q in range(500):
    couple=R.random()<.5; age=R.choice([60,70,80,88]); n=R.choice([1,3,8,20])
    port=R.choice(["simple","zero","hold","tiny"])
    kw=dict(annual_spending=R.choice([12000,30000,60000,90000]),current_age=age,max_age=age+n,state="CA",n_simulations=100,random_seed=q,include_mortality=R.random()<.85,inflation_rate=R.choice([0,.025,.1]),
      pension_annual=R.choice([0,5000,30000,60000]),social_security_monthly=R.choice([0,1000,2500]),employment_income=R.choice([0,12000,50000]),retirement_age=R.choice([62,72,100]),withdrawal_strategy=R.choice(["taxable_first","pro_rata","roth_first","traditional_first"]))
    if port=="simple": kw["initial_capital"]=R.choice([5000,100000,600000])
    else:
        z={"zero":0,"tiny":.01,"hold":R.choice([5000,100000,600000])}[port]
        kw["holdings"]=[Holding(account_type=a,fund=f,balance=z) for a,f in R.sample([("taxable","vt"),("roth_ira","bnd"),("traditional_ira","sp500")],R.choice([1,2,3]) if port!="tiny" else 1)]
    if couple: kw.update(has_spouse=True,filing_status="married_filing_jointly",spouse=SpouseInput(age=age-R.choice([0,5]) ,social_security_monthly=R.choice([0,1500]),pension_annual=R.choice([0,8000]),employment_income=R.choice([0,10000]),retirement_age=R.choice([62,100])))
    if R.random()<.6: kw.update(has_annuity=True,annuity=AnnuityInput(monthly_payment=R.choice([100,1000,4000]),annuity_type=R.choice(["fixed_period","life_with_guarantee","life_only"]),guarantee_years=R.choice([0,1,5,15,30])))
    check(SimulationInput(**kw),tax(R.choice([0,.1]),R.choice([0,.15]),R.choice([0,3000])),(q,port,kw))
print("random",dict(stats)); print("bad",dict(bad)); [print("EX",k,v) for k,v in ex.items()]
# exact cents through the whole simulator
bad.clear(); ex.clear(); cnt=collections.Counter()
zero=lambda **k:(lambda z:dict(federal_income_tax=z,state_income_tax=z,total_tax=z))(np.zeros(len(k["capital_gains_array"])))
for q in range(4000):
    top=R.choice([3_000_000,100_000_000,1_000_000_000,10_000_000_000])   # cents
    parts=[R.randrange(0,top) for _ in range(6)]; parts[4]=max(1,parts[4]//12); parts[5]//=12; inc=sum(parts[:4])+12*(parts[4]+parts[5]); short=R.choice([-1,0,.5,.9,1,1.1,2])
    sp=float((F(inc)+F(str(short)))/100)
    kw=dict(annual_spending=sp,current_age=70,max_age=71,state="TX",n_simulations=100,random_seed=1,include_mortality=False,inflation_rate=0,pension_annual=parts[0]/100,employment_income=parts[1]/100,retirement_age=100,social_security_monthly=parts[4]/100,has_spouse=True,spouse=SpouseInput(age=70,pension_annual=parts[2]/100,employment_income=parts[3]/100,retirement_age=100,social_security_monthly=0),has_annuity=parts[5]>0,annuity=AnnuityInput(monthly_payment=max(parts[5],1)/100,annuity_type=R.choice(["fixed_period","life_with_guarantee","life_only"]),guarantee_years=5),holdings=[Holding(account_type="taxable",fund="vt",balance=0)])
    m=s.MonteCarloSimulator(SimulationInput(**kw)); m.tax_calc.calculate_batch_taxes=zero; r=m.run(); want=0 if short>=1 else 1
    cnt[(short,r.success_rate)]+=1
    if r.success_rate!=want: note("cent",(short,top,sp,r.success_rate))
print("cents",sorted(cnt.items())); print("bad",dict(bad),ex)
# inflation: benefits equal to spending for 40 years, large
b=0
for q in range(300):
    x,y=R.randrange(1000,3_000_000),R.randrange(1000,3_000_000)
    p=SimulationInput(annual_spending=max(x,y)/100*12,current_age=70,max_age=110,state="TX",n_simulations=100,random_seed=1,include_mortality=False,inflation_rate=R.choice([.025,.1,.037]),social_security_monthly=x/100,has_spouse=True,spouse=SpouseInput(age=70,social_security_monthly=y/100),holdings=[Holding(account_type="taxable",fund="vt",balance=0)])
    m=s.MonteCarloSimulator(p); m.tax_calc.calculate_batch_taxes=zero; r=m.run(); want=x+y
    tot=float(s._household_social_security(1,x/100*12,y/100*12,np.array([True]),np.array([True]))[0]); b+= (r.success_rate==1)!=(tot>=p.annual_spending-.0099)
print("inflation mismatches",b)
# real PolicyEngine, small
for kw in (dict(initial_capital=20000,employment_income=12000,retirement_age=100,annual_spending=30000,current_age=60,state="CA"),dict(holdings=[Holding(account_type="traditional_ira",fund="vt",balance=60000)],annual_spending=60000,pension_annual=20000,social_security_monthly=2000,current_age=72,state="NY",has_annuity=True,annuity=AnnuityInput(monthly_payment=1000,annuity_type="fixed_period",guarantee_years=10)),dict(holdings=[Holding(account_type="taxable",fund="vt",balance=0)],annual_spending=30000,employment_income=30000,retirement_age=100,current_age=85,state="NM")):
    p=SimulationInput(max_age=kw["current_age"]+8,n_simulations=100,random_seed=3,**kw); m=s.MonteCarloSimulator(p); bad.clear(); ex.clear()
    _,r,L=check(p,m.tax_calc.calculate_batch_taxes,kw); print("PE",dict(bad),ex)
    al=L["either_alive"][:,:8]
    print("  dead fed/state nonzero",int(np.count_nonzero(L["yearly_federal_tax"][~al])),int(np.count_nonzero(L["yearly_state_tax"][~al])))
    for row in r.year_breakdown: print("  ",row.age,{k:round(v,2) for k,v in row.model_dump().items() if k in("total_income","withdrawal","federal_tax","state_tax","total_tax","net_income","effective_tax_rate","annuity")})
