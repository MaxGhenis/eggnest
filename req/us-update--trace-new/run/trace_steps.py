"""Wisconsin and Missouri 2027, the simulator's tax step; and a draw past Medicare lines."""
import sys, time, os; sys.path.insert(0, __file__.rsplit("/",1)[0]); import versions
import numpy as np
from eggnest.tax import TaxCalculator
import eggnest.tax as T
seen=[]
class Sim(T.Simulation):
    def __init__(s,*a,**k): super().__init__(*a,**k); seen.append(s)
REAL=T.Simulation; T.Simulation=Sim
rows=np.array([(0,0,5e3,60e3),(0,28e3,5e3,60e3),(0,0,20e3,250e3),(150e3,0,20e3,250e3)],float)
def show(sim,names,y,m="household"):
    for v in names:
        if v in sim.tax_benefit_system.variables: print("   ",v,np.round(np.asarray(sim.calculate(v,y,map_to=m),float),2).tolist())
        else: print("   ",v,"(absent)")
for st,names in (("WI",["wi_agi","wi_medical_care_insurance_subtraction","wi_income_subtractions","wi_standard_deduction","wi_exemption","wi_taxable_income","wi_non_refundable_credits","wi_retirement_income_exclusion_elected"]),("MO",["mo_adjusted_gross_income","mo_qualified_health_insurance_premiums","mo_federal_income_tax_deduction","mo_taxable_income"]),("IA",["ia_health_insurance_deduction","ia_taxable_income"])):
    for y in (2026,2027):
        r=TaxCalculator(state=st).calculate_batch_taxes(capital_gains_array=rows[:,0],social_security_array=rows[:,1],ages=np.full(4,70),filing_status="single",dividend_income_array=rows[:,2],employment_income_array=rows[:,3],year=y)
        print(st,y,"state tax",np.round(r["state_income_tax"],2).tolist()); show(seen[-1],["medicare_part_b_premium",*names],y)
from eggnest.models_us_drawdown import USDrawdownYearInput
from eggnest.us_year_engine import PolicyEngineUSYear, simulation
for st in ("WI","MO","NC"):
    i=USDrawdownYearInput.model_validate({"state":st,"you":{"birth_year":1959,"social_security":24000.0,"traditional_balance":500000.0},"draw_amount":0.0})
    d=np.array([0,85e3,88e3,88.61e3,89e3,115e3,120e3,200e3])
    from policyengine_us import Simulation as PS
    from eggnest.us_year_engine import build_situation, tax_benefit_system
    sit=build_situation(i,d)
    for tu in sit["tax_units"].values(): tu.pop("medicare_irmaa_magi_two_years_prior",None)
    for name,s in (("PE's stand-in income",PS(situation=sit,tax_benefit_system=tax_benefit_system(2026))),("Eggnest now",simulation(i,d))):
        print(st,name); show(s,["medicare_irmaa_magi_two_years_prior","medicare_part_b_premium","state_income_tax_before_refundable_credits","wi_medical_care_insurance_subtraction" if st=="WI" else "mo_qualified_health_insurance_premiums"],2026)
T.Simulation=REAL
