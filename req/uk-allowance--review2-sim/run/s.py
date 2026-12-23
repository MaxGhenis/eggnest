import sys,os,importlib.util,numpy as np, eggnest.tax_uk as new
sp=importlib.util.spec_from_file_location("eggnest.tax_old",os.path.join(os.path.dirname(os.path.abspath(__file__)),"tax_old.py")); old=importlib.util.module_from_spec(sp); sys.modules["eggnest.tax_old"]=old; sp.loader.exec_module(old)
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import run_uk_simulation
import eggnest.simulation_uk as s
# SIPP draws near the limits with dividends: does the draw cover its target?
orig=s._solve_sipp_draw; worst=[0,0]; calls=[0]
import inspect; print(inspect.signature(orig))
def wrap(*a,**k):
    out=orig(*a,**k); b=inspect.signature(orig).bind(*a,**k).arguments; bt=b["base_tax"]
    tn=np.asarray(b.get("target_net")); draw,it,ni=out
    bal=b.get("sipp_balance",b.get("balance",b.get("max_draw",b.get("sipp"))))
    gap=(draw-(it+ni-bt.total_tax))-tn; calls[0]+=1
    lim=np.asarray(bal) if bal is not None else np.full(len(draw),np.inf)
    ok=(draw<lim-1)&(tn>0)
    if ok.any(): worst[0]=min(worst[0],gap[ok].min()); worst[1]=max(worst[1],gap[ok].max())
    return out
s._solve_sipp_draw=wrap
b=dict(current_age=67,max_age=80,isa_balance=0,sipp_balance=1500000,state_pension_annual=11973,state_pension_start_age=67,n_simulations=1000,random_seed=3)
for reg in ("London","Scotland"):
  for sp_,g in ((45000,400000),(60000,150000),(90000,900000),(110000,300000)):
    r=[]
    for m in (old,new):
        worst[:]=[0,0]; calls[0]=0
        x=run_uk_simulation(UKSimulationInput(**b,region=reg,annual_spending=sp_,gia_balance=g),tax_calculator=m.calculate_uk_tax); r.append((round(x.success_rate,4),[round(y.total_tax,2) for y in x.year_breakdown][:14:3],np.round(worst,3).tolist(),calls[0]))
    print(reg,sp_,g,"\n  old",r[0],"\n  new",r[1],flush=True)
