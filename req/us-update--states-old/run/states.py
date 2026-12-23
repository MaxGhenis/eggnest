"""What moved inside each state's tax and SNAP, for one case each."""
import versions, sys, os, numpy as np
sys.path.insert(0, os.environ["RUN"])
from eggnest.models_us_drawdown import USDrawdownYearInput as U
from eggnest.us_year_engine import build_situation, tax_benefit_system
from policyengine_us import Simulation
def case(state,kind,amount,ss,couple,born=1959):
    you={"birth_year":born,"social_security":ss,"traditional_balance":0.0}; d={"state":state,"you":you,"draw_source":"cash","draw_amount":0.0}
    if kind=="private": you["pension_income"]=amount
    if kind=="government": you["government_pension_income"]=amount
    if kind in("ira","plan"): you.update(traditional_balance=1e6,other_traditional_withdrawals=amount,other_withdrawals_account="ira" if kind=="ira" else "workplace_plan")
    if couple: d["filing_status"]="married_filing_jointly"; d["spouse"]={"birth_year":1961,"social_security":ss/2,"traditional_balance":0.0}
    return U.model_validate(d)
B="medicare_part_b_premium state_income_tax_before_refundable_credits".split()
L=[("ID","private",120e3,30e3,0,"id_deductions id_itemizes itemized_medical_expenses id_agi id_taxable_income id_retirement_benefits_deduction"),
("ID","government",120e3,30e3,0,"id_deductions id_agi id_taxable_income id_retirement_benefits_deduction id_income_tax_before_refundable_credits"),
("NJ","private",120e3,30e3,0,"nj_medical_expense_deduction nj_total_deductions nj_agi nj_taxable_income nj_other_retirement_income_exclusion nj_pension_retirement_exclusion"),
("MO","private",50e3,0,0,"mo_adjusted_gross_income mo_federal_income_tax_deduction mo_qualified_health_insurance_premiums mo_pension_and_ss_or_ssd_deduction mo_taxable_income"),
("MO","private",80e3,30e3,1,"mo_adjusted_gross_income mo_federal_income_tax_deduction mo_qualified_health_insurance_premiums mo_pension_and_ss_or_ssd_deduction mo_taxable_income mo_income_tax_before_credits"),
("MO","government",50e3,24e3,0,"mo_adjusted_gross_income mo_federal_income_tax_deduction mo_qualified_health_insurance_premiums mo_pension_and_ss_or_ssd_deduction mo_taxable_income"),
("MO","government",120e3,30e3,0,"mo_adjusted_gross_income mo_federal_income_tax_deduction mo_qualified_health_insurance_premiums mo_pension_and_ss_or_ssd_deduction mo_taxable_income"),
("MO","government",80e3,30e3,1,"mo_adjusted_gross_income mo_federal_income_tax_deduction mo_qualified_health_insurance_premiums mo_pension_and_ss_or_ssd_deduction mo_taxable_income"),
("MT","ira",50e3,0,0,"mt_old_age_subtraction mt_agi mt_taxable_income_joint"),
("MI","ira",50e3,0,0,"mi_household_resources mi_homestead_property_tax_credit mi_home_heating_credit mi_refundable_credits"),
("OK","ira",50e3,24e3,0,"ok_gross_income ok_stc ok_ptc"),
("ME","none",80e3,30e3,1,"me_sales_tax_fairness_credit me_property_tax_fairness_credit"),
("MD","ira",50e3,24e3,0,"md_taxable_income md_flat_rate_county_tax"),
("WI","ira",80e3,30e3,1,"wi_medical_care_insurance_subtraction wi_agi wi_standard_deduction wi_taxable_income wi_retirement_income_exclusion_tax wi_income_tax_before_credits"),
("WI","private",50e3,24e3,0,"wi_medical_care_insurance_subtraction wi_agi wi_standard_deduction wi_taxable_income wi_retirement_income_exclusion_tax wi_income_tax_before_credits"),
]
def show(s,v,m="household",y=2026):
    if v not in s.tax_benefit_system.variables: return "(absent)"
    try: return np.round(np.asarray(s.calculate(v,y,map_to=m),float),2).tolist()
    except Exception as e: return repr(e)[:90]
for st,k,a,ss,c,vs in L:
    sit=build_situation(case(st,k,a,ss,c),np.zeros(1))
    for name in ("as Eggnest runs it","without the premium hold"):
        if name[0]=="w":
            if not any("medicare_irmaa_magi_two_years_prior" in t for t in sit["tax_units"].values()): continue
            for t in sit["tax_units"].values(): t.pop("medicare_irmaa_magi_two_years_prior",None)
        s=Simulation(situation=sit,tax_benefit_system=tax_benefit_system(2026))
        print(st,k,a,ss,"couple" if c else "single","|",name); [print("    ",v,show(s,v)) for v in B+vs.split()]
V="snap snap_net_income snap_gross_income snap_deductions snap_standard_deduction snap_excess_medical_expense_deduction snap_excess_shelter_expense_deduction snap_utility_allowance meets_snap_gross_income_test meets_snap_categorical_eligibility is_snap_eligible".split()
for st in ("MD","RI"):
    i=U.model_validate({"state":st,"you":{"birth_year":1956,"social_security":24000.,"traditional_balance":300000.},"draw_amount":0.}); s=Simulation(situation=build_situation(i,np.zeros(1)),tax_benefit_system=tax_benefit_system(2026)); print("SNAP",st)
    for v in V:
        if v in s.tax_benefit_system.variables: print("    ",v,[round(float(np.asarray(s.calculate(v,f"2026-{m:02d}"),float).sum()),2) for m in (1,6,9,10,12)])
from eggnest.household import HouseholdCalculator as C
from eggnest.models import HouseholdInput as HI
h=HI(state="CA",year=2025,people=[{"age":70,"social_security":3000},{"age":40,"employment_income":21500},{"age":8}]); s=Simulation(situation=C()._build_situation(h)); print("CA family, PolicyEngine alone")
for v in "ca_tanf ca_tanf_maximum_payment ca_tanf_countable_income_applicant ca_tanf_countable_income_recipient ca_tanf_countable_earned_income ca_tanf_db_unearned_income ca_tanf_other_unearned_income ca_tanf_region1 ca_tanf_exempt ca_tanf_income_limit ca_tanf_assistance_unit_size spm_unit_size".split(): print("    ",v,show(s,v,y=2025))
# a Wisconsin pensioner whose exclusion tax can be worked by hand
from policyengine_us.system import system
P=system.parameters.gov.states.wi.tax.income
for pension in (43_000,44_000,46_000):
    h=HI(state="WI",year=2026,people=[{"age":70,"pension_income":pension,"social_security":24000,"is_tax_unit_head":True}]); s=Simulation(situation=C()._build_situation(h)); print("WI pension",pension,{v:show(s,v) for v in ("state_income_tax_before_refundable_credits","wi_retirement_income_exclusion_tax","wi_income_tax_before_credits","wi_medical_care_insurance_subtraction")})
# Simulator and household pages: how far a jump at a Medicare line cuts state tax
from eggnest.tax import TaxCalculator
g=np.arange(100e3,240e3,1e3)
for st in ("WI","MO","ID","NJ","IA"):
    t=TaxCalculator(state=st).calculate_batch_taxes(capital_gains_array=np.zeros(len(g)),social_security_array=np.full(len(g),24e3),ages=np.full(len(g),70),filing_status="single",dividend_income_array=np.zeros(len(g)),employment_income_array=g,year=2027)["state_income_tax"]
    d=np.diff(np.asarray(t,float)); print("simulator",st,"largest fall for $1,000 more income",round(float(d.min()),2),"at",g[int(d.argmin())])
