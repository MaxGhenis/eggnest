import json, numpy as np
from eggnest.models_uk import UKSimulationInput as I
from eggnest.simulation_uk import run_uk_simulation as run, iterate_uk_year_flows as flows
from eggnest.tax_uk import UKYearResults
from eggnest.mortality import get_mortality_rates, _interpolate_mortality_rate as rate
def flat(x):
    inc=(x.state_pension+x.private_pension_income+x.employment_income+x.dividend_income).astype(float)
    t=inc*.2
    return UKYearResults(net_income=inc-t,total_tax=t,income_tax=t,employee_ni=np.zeros_like(t))
def show(name,i,calc=None):
    r=run(i,calc); f=list(flows(i,calc))
    T=np.array([y.total_tax for y in f]); A=np.array([y.alive for y in f])
    fail=np.array([y.unmet_spending>1 for y in f]); 
    ff=fail&A
    print(f"\n== {name}")
    print(" lifetime_tax_median",r.lifetime_tax_median,"indep",np.median((T*A).sum(0)),"to max_age",np.median(T.sum(0)))
    print(" sum p50 chart",sum(r.tax_percentile_paths['p50']),"alive last yr",A[-1].mean(),"dead path-years w/ tax",int(((T>0)&~A).sum()))
    print(" success",r.success_rate,1-ff.any(0).mean(),"strict",r.strict_horizon_success_rate,1-fail.any(0).mean(),"p10",r.prob_10_year_failure,ff[:10].any(0).mean())
    print(" final real",r.median_final_value_real,"paths len",len(r.percentile_paths['p50']),"finite",np.isfinite(T).all())
    alive_med=[float(np.median(T[k][A[k]])) if A[k].any() else None for k in range(len(f))]
    print(" tax p50 by year       ",[round(v) for v in r.tax_percentile_paths['p50']])
    print(" tax p95 by year       ",[round(v) for v in r.tax_percentile_paths['p95']])
    print(" living-only median tax",[None if v is None else round(v) for v in alive_med])
    pe=np.array([y.gia_end+y.isa_end+y.sipp_end+y.cash_end for y in f])
    print(" balance median last yr all/alive",np.median(pe[-1]),np.median(pe[-1][A[-1]]) if A[-1].any() else None)
    return r
page=dict(current_age=65,max_age=90,gender="male",region="London",isa_balance=150000,sipp_balance=300000,gia_balance=50000,annual_spending=30000,n_simulations=800,retirement_age=67)
show("page defaults",I(**page))
show("page defaults, mortality off",I(**page,include_mortality=False))
c2=dict(current_age=85,max_age=95,isa_balance=10,annual_spending=60000,state_pension_annual=30000,n_simulations=100)
show("reviewer case",I(**c2)); show("reviewer case off",I(**c2,include_mortality=False))
# hand: flat 20% on a 10,000 pension: 2,000 for each year alive
def K(a,m,g):
    r=get_mortality_rates(g); s=1; out=[]
    for age in range(a,m+1):
        out.append(s); s*=1-rate(age,r)
    # P(K>=k)=out[k-1]; median
    return max(k+1 for k,p in enumerate(out) if p>=.5), out
for a,m in((85,95),(85,85),(99,100),(70,100)):
    for g in("male","female"):
        k,o=K(a,m,g)
        i=I(current_age=a,max_age=m,gender=g,annual_spending=0.01,state_pension_annual=10000,n_simulations=50000)
        for mort in(True,False):
            r=run(i.model_copy(update=dict(include_mortality=mort)),flat)
            print("hand",a,m,g,"mort",mort,"api",r.lifetime_tax_median,"expected",2000*(k if mort else m-a+1),"P(alive) near median",[round(x,3) for x in o[k-1:k+1]])
show("one year",I(**{**page,"max_age":65}),flat)
show("runs out: 90-100 isa 1000",I(current_age=90,max_age=100,isa_balance=1000,annual_spending=20000,n_simulations=2000),flat)
w=dict(current_age=60,max_age=90,isa_balance=0,sipp_balance=50000,annual_spending=20000,employment_income=40000,retirement_age=67,n_simulations=1000)
for m in("flat","deterministic","stochastic"):
    r=show("earner "+m,I(**w,earnings_model=m))
    print(" earnings p50",[round(x) for x in r.earnings_percentile_paths['p50'][:9]],"breakdown ages",[y.age for y in r.year_breakdown][:9])
json.dump(dict(),open("/dev/null","w"))
