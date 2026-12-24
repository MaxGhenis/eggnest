import json,sys,time,numpy as np,eggnest.simulation as s
from eggnest.models import *
print(s.__file__)
D=dict(initial_capital=500000,annual_spending=60000,current_age=65,max_age=95,gender="male",social_security_monthly=2000,social_security_start_age=67,retirement_age=65,state="CA",filing_status="single",n_simulations=1000,include_mortality=True,stock_allocation=0.8,random_seed=42)
ira=lambda b,a="traditional_ira":[Holding(account_type=a,fund="vt",balance=b)]
C={"default":D,
"ira":{**D,"holdings":ira(500000),"initial_capital":None},
"pension100k":{**D,"initial_capital":100000,"annual_spending":90000,"pension_annual":60000,"social_security_monthly":0},
"pension100k_ss":{**D,"initial_capital":100000,"annual_spending":90000,"pension_annual":60000},
"ss_ira":{**D,"holdings":ira(1000000),"initial_capital":None,"annual_spending":100000,"social_security_monthly":2500,"social_security_start_age":65,"max_age":67},
"zero":{**D,"holdings":ira(0,"taxable"),"initial_capital":None,"annual_spending":40000,"pension_annual":30000,"social_security_monthly":0},
}
out={}
for k,v in C.items():
    t=time.time(); m=s.MonteCarloSimulator(SimulationInput(**v)); r=m.run(); d=r.model_dump(); d["secs"]=time.time()-t; out[k]=d; print(sys.argv[1][-8:],k,round(d["secs"],1),flush=True)
# 24s v 10s case with no mortality left aside
json.dump(out,open(sys.argv[1],"w"))
