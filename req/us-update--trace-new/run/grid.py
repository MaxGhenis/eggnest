"""State tax for the same retirement incomes in every state, through Eggnest's own US-drawdown inputs."""
import sys, time, json, os; sys.path.insert(0, __file__.rsplit("/",1)[0]); import versions
import numpy as np
from eggnest.constants import STATE_FIPS
from eggnest.models_us_drawdown import USDrawdownYearInput
from eggnest.us_year_engine import build_situation, tax_benefit_system
from policyengine_us import Simulation
W=__file__.rsplit("/",1)[0]; t=time.time()
def case(state, kind, amount, ss, couple, born=1959):
    you={"birth_year":born,"social_security":ss,"traditional_balance":0.0}; d={"state":state,"you":you,"draw_source":"cash","draw_amount":0.0}
    if kind=="private": you["pension_income"]=amount
    if kind=="government": you["government_pension_income"]=amount
    if kind in("ira","plan"): you.update(traditional_balance=1e6,other_traditional_withdrawals=amount,other_withdrawals_account="ira" if kind=="ira" else "workplace_plan")
    if kind=="conversion": you.update(traditional_balance=1e6,roth_conversion=amount)
    if kind=="none": pass
    if couple: d["filing_status"]="married_filing_jointly"; d["spouse"]={"birth_year":1961,"social_security":ss/2,"traditional_balance":0.0}
    return d
keys=[];sit=None
shapes=[(15e3,24e3,0),(50e3,0.0,0),(50e3,24e3,0),(120e3,30e3,0),(80e3,30e3,1)]
def merge(a,b,p):
    for g,items in b.items():
        for k,v in items.items():
            a[g][p+k]=v if g=="people" else {**v,"members":[p+m for m in v["members"]]}
    return a
sit={g:{} for g in ("people","households","tax_units","spm_units","families","marital_units")}
for state in sorted(STATE_FIPS):
    for kind in ("private","government","ira","plan","conversion","none"):
        for (amt,ss,couple) in shapes:
            if kind=="none" and amt!=80e3 and amt!=15e3: continue
            i=USDrawdownYearInput.model_validate(case(state,kind,amt,ss,couple))
            merge(sit, build_situation(i,np.zeros(1)), f"c{len(keys)}_"); keys.append([state,kind,amt,ss,couple])
print(len(keys),"cases",round(time.time()-t),"s",flush=True)
sim=Simulation(situation=sit,tax_benefit_system=tax_benefit_system(2026))
out={"keys":np.array(json.dumps(keys))}
for v in ("state_income_tax_before_refundable_credits","household_refundable_state_tax_credits","local_income_tax_before_refundable_credits","income_tax_before_refundable_credits","state_use_tax","medicare_part_b_premium","adjusted_gross_income"):
    try: out[v]=np.asarray(sim.calculate(v,2026,map_to="household"),float)
    except Exception as e: print(v,repr(e)[:200])
    np.savez_compressed(f"{os.environ['OUT']}/grid.npz",**out)
    print(v,round(time.time()-t),"s",flush=True)
