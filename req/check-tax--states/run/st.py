import sys,numpy as np,eggnest.simulation as s
from eggnest.models import *
from eggnest.constants import STATE_FIPS
D=dict(current_age=65,max_age=95,gender="male",social_security_monthly=2000,retirement_age=65,state="NM",n_simulations=200,stock_allocation=0.8,random_seed=42)
for nm,k in {"NM page defaults":dict(D,initial_capital=500000,annual_spending=60000),"NM $5,000, runs out at once":dict(D,initial_capital=5000,annual_spending=60000),"CA wages 14000 $20,000":dict(D,state="CA",current_age=55,max_age=62,initial_capital=20000,annual_spending=30000,employment_income=14000,employment_growth_rate=0,social_security_monthly=0),"SS+IRA TX":dict(D,state="TX",max_age=66,holdings=[Holding(account_type="traditional_ira",fund="vt",balance=1e6)],annual_spending=100000,social_security_monthly=2500,social_security_start_age=65)}.items():
    r=s.MonteCarloSimulator(SimulationInput(**k)).run(); print(nm)
    for y in r.year_breakdown: print("  ",y.age,"inc",round(y.total_income),"wd",round(y.withdrawal),"fed",round(y.federal_tax,1),"st",round(y.state_tax,1),"tot",round(y.total_tax,1),"rate",round(y.effective_tax_rate,4),"net",round(y.net_income))
if len(sys.argv)>1:
    z=np.zeros(1)
    for st in sorted(STATE_FIPS):
        t=s.TaxCalculator(state=st).calculate_batch_taxes(z,z,np.array([85]),"single",z,z,2045)
        f,g=float(t["federal_income_tax"][0]),float(t["state_income_tax"][0])
        if f or g: print("zero income, 85, 2045",st,f,g)
