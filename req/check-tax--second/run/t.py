import inspect, numpy as np, eggnest.simulation as s
from eggnest.models import *
print("module", s.__file__)
# keep a handle on the simulator's local arrays when the generator returns
import sys
B=dict(current_age=65,max_age=95,gender="male",social_security_monthly=2000,retirement_age=65,n_simulations=200,stock_allocation=0.8,random_seed=7,annual_spending=60000)
cases={
 "NM 5k":dict(B,state="NM",initial_capital=5000),
 "NM holdings 5k ira":dict(B,state="NM",holdings=[Holding(account_type="traditional_ira",fund="vt",balance=5000)]),
 "CO 500k":dict(B,state="CO",initial_capital=500000),
 "CA 5k":dict(B,state="CA",initial_capital=5000),
 "CA wages":dict(B,state="CA",current_age=55,max_age=62,initial_capital=20000,annual_spending=30000,employment_income=14000,employment_growth_rate=0,social_security_monthly=0),
}
for nm,k in cases.items():
    cap={}
    def tr(fr,ev,arg):
        if fr.f_code.co_name=="_simulate_core":
            def lt(f,e,a):
                if e=="return" and "year_breakdown" in f.f_locals: cap.update(f.f_locals)
                return lt
            fr.f_trace_lines=False
            return lt
    sys.settrace(tr); r=s.MonteCarloSimulator(SimulationInput(**k)).run(); sys.settrace(None)
    F,S,T,L=(cap[x] for x in("yearly_federal_tax","yearly_state_tax","yearly_total_tax","either_alive"))
    L=L[:,:F.shape[1]]
    print("==",nm,"success",r.success_rate,"taxes",round(r.total_taxes_median,2),
      "| dead cells with nonzero line",int(((abs(F)+abs(S)>.5)&~L).sum()),"of",int((~L).sum()),
      "| living cells |fed+state-total|>1:",int(((abs(F+S-T)>1)&L).sum()),"of",int(L.sum()),
      "| of those with fed+state>=0:",int(((abs(F+S-T)>1)&L&(F+S>=0)).sum()))
    for i,y in enumerate(r.year_breakdown):
        if y.federal_tax<-.5 or y.state_tax<-.5:
            print("  ",y.age,"dead%",round(100*(~L[:,i]).mean()),"inc",round(y.total_income),"fed",round(y.federal_tax),"st",round(y.state_tax),"tot",round(y.total_tax))
