"""The figures the test comments and docs quote, on the version in use."""
import sys, os, copy; sys.path.insert(0, __file__.rsplit("/",1)[0]); import versions
sys.path.insert(0, os.getcwd()+"/tests")
import numpy as np
import test_drawdown_us_policyengine as E, test_household_net_income as H
from eggnest.us_year_engine import simulation
from policyengine_us import Simulation
from policyengine_us.system import system
S=system.parameters.gov.hhs.medicare
for part in ("part_b","part_d"):
    for st in ("single","joint"):
        b=getattr(getattr(S,part).irmaa,st)("2028-01-01"); print(part,st,list(b.thresholds),list(b.amounts))
def show(sim,y,*vs):
    for v in vs:
        if v not in sim.tax_benefit_system.variables: print("   ",v,"(absent)"); continue
        try: print("   ",v,np.round(np.asarray(sim.calculate(v,y,map_to="household"),float),2).tolist())
        except Exception as e: print("   ",v,repr(e)[:120])
i=E.IDENTITY_CASES["wisconsin_exclusion_roth"]; print("WI roth"); show(simulation(i,np.array([0,1000.,20000.])),2026,"wi_income_tax_before_credits","wi_non_refundable_credits","state_income_tax_before_refundable_credits","wi_medical_care_insurance_subtraction")
print("WI couple"); show(simulation(E._wisconsin_switch_couple(8000.0),np.array([0.,2000,4000,6000,8000,10000,12000,14000])),2026,"wi_income_tax_before_credits","wi_non_refundable_credits","wi_retirement_income_exclusion_tax","wi_medical_care_insurance_subtraction")
from eggnest.household import HouseholdCalculator as C
from eggnest.models import HouseholdInput as HI, PersonInput as PI
W=["wi_agi","wi_income_tax_before_credits","wi_non_refundable_credits","wi_retirement_income_exclusion_elected","wi_retirement_income_exclusion_tax","state_income_tax_before_refundable_credits","household_refundable_state_tax_credits","wi_medical_care_insurance_subtraction","wi_earned_income_credit"]
import inspect
src=inspect.getsource(H)
for ppl in ([PI(age=68,pension_income=40_000,is_tax_unit_head=True)],[PI(age=68,employment_income=5_000,pension_income=30_000,social_security=20_000,is_tax_unit_head=True),PI(age=10)]):
    h=HI(state="WI",year=2026,people=ppl); c=C(); print("WI hh"); show(Simulation(situation=c._build_situation(h)),2026,*W); r=c.calculate(h); print("    eggnest",r.state_income_tax,r.benefits)
h,s=H._ohio_single_parent(); sim=Simulation(situation=s); print("OH mtr var",sim.calculate("marginal_tax_rate",2026)); show(sim,2026,"oh_tanf","household_net_income")
s2=copy.deepcopy(s); s2["people"]["parent"]["employment_income"]={2026:29000}; show(Simulation(situation=s2),2026,"oh_tanf","household_net_income")
h=HI(state="TX",year=2026,people=[PI(age=40,employment_income=40_000,is_tax_unit_head=True)]); show(Simulation(situation=C()._build_situation(h)),2026,"premium_tax_credit","premium_tax_credit_in_force","household_net_income")
for y in (2025,2026): print("CA family",y,C().calculate(HI(state="CA",year=y,people=[PI(age=70,social_security=3000),PI(age=40,employment_income=21500,is_tax_unit_head=True),PI(age=8)])).benefits)

# More figures the test comments quote.
from eggnest.models_us_drawdown import USDrawdownYearInput as U
from eggnest.us_year_engine import PolicyEngineUSYear
from eggnest.drawdown_us import default_engine
G=default_engine()
def ev(label,d,draws):
    a=G.evaluate(U.model_validate(d),np.array(draws,float)); print(label,"state",np.round(a.state_income_tax,2).tolist(),"other",{k:np.round(v,2).tolist() for k,v in a.other_tax_parts.items() if np.any(v)},"programs",{k:np.round(v,2).tolist() for k,v in a.programs.items() if np.any(v)},"cover",{k:np.asarray(v).tolist() for k,v in a.coverage.items()})
print("WI hh 70, pension 40k, SS 24k"); h=HI(state="WI",year=2026,people=[PI(age=70,pension_income=40_000,social_security=24_000,is_tax_unit_head=True)]); c=C(); show(Simulation(situation=c._build_situation(h)),2026,*W,"medicare_part_b_premium","wi_taxable_income","wi_standard_deduction","wi_exemption"); r=c.calculate(h); print("    eggnest",r.state_income_tax,r.net_income)
for age in (66,70): h=HI(state="WI",year=2026,people=[PI(age=age,pension_income=60_000,social_security=24_000,is_tax_unit_head=True)]); r=C().calculate(h); print("WI hh 60k pension age",age,r.state_income_tax)
for st in ("MD","RI"):
    for acct in ("ira","workplace_plan"): ev(f"{st} {acct}",{"state":st,"you":{"birth_year":1956,"social_security":24000.,"traditional_balance":300000.},"draw_account":acct,"draw_amount":20000.},[0,20000])
for acct in ("ira","workplace_plan"): ev(f"NY {acct}",{"state":"NY","you":{"birth_year":1959,"traditional_balance":100000.},"draw_account":acct,"draw_amount":50000.},[20000,50000])
for cash in (120000.,200000.): ev(f"CA cash {cash}",E._californian(cash).model_dump(),[0])
for b in (120000.,300000.): ev(f"CA ira {b}",{"state":"CA","you":{"birth_year":1952,"traditional_balance":b,"other_traditional_withdrawals":12000.},"draw_amount":0.},[0])
for box in ("pension_income","government_pension_income"): ev(f"AL {box}",{"state":"AL","you":{"birth_year":1959,box:50000.,"traditional_balance":1000.},"draw_amount":0.},[0])
for box in ("pension_income","government_pension_income"): ev(f"NY other state's pension {box}",{"state":"NY","you":{"birth_year":1959,box:50000.},"draw_amount":0.},[0])
ev("CO single",{"state":"CO","you":{"birth_year":1956,"social_security":6000.,"traditional_balance":1500.},"draw_amount":0.},[0,400,600])
ev("CO couple",{"state":"CO","filing_status":"married_filing_jointly","you":{"birth_year":1956,"social_security":12000.,"traditional_balance":200000.},"spouse":{"birth_year":1956,"social_security":6000.},"draw_amount":0.},[0,6000,12000])
