import sys, time; sys.path.insert(0, __file__.rsplit("/",1)[0]); import versions
t=time.time()
from eggnest.us_year_engine import rule_changes
try: print("rule_changes", rule_changes(2026))
except Exception as e: print("RAISED", type(e).__name__, e)
print("t", time.time()-t, flush=True)
from policyengine_us import Simulation
def sim(rows, year=2025):
    P={};S={}
    for i,people in enumerate(rows):
        ids=[]
        for j,(age,vals) in enumerate(people):
            ids.append(f"p{i}_{j}"); P[ids[-1]]={"age":{year:age},**{k:{year:v} for k,v in vals.items()}}
        S[f"s{i}"]={"members":ids}
    g=lambda c:{k.replace("s",c):v for k,v in S.items()}
    return Simulation(situation={"people":P,"spm_units":S,"tax_units":g("t"),"families":g("f"),"marital_units":{},"households":{k.replace("s","h"):{**v,"state_fips":{year:6}} for k,v in S.items()}})
rows=[[(40,{"employment_income":18333.33}),(38,{"employment_income":w}),(6,{}),(7,{}),(8,{})] for w in (15000,16000,17000,18000)]
rows+=[[(40,{"employment_income":20000}),(38,{"employment_income":w}),(8,{})] for w in (7000,8000,9000,10000,11000,12000)]
rows+=[[(70,{"social_security_retirement":3000}),(40,{"employment_income":21500}),(8,{})]]
s=sim(rows)
print("applicant", s.calculate("ca_tanf_countable_income_applicant",2025))
pp=s.calculate("ca_tanf_earned_income_after_disregard_person",2025,map_to="spm_unit")
print("per person", pp)
print("ca_tanf", s.calculate("ca_tanf",2025))
from eggnest.household import HouseholdCalculator
from eggnest.models import HouseholdInput
for year in (2025,2026):
    h=HouseholdInput(state="CA",year=year,people=[{"age":70,"social_security":3000},{"age":40,"employment_income":21500},{"age":8}])
    print([ (p.age,p.is_tax_unit_head,p.is_tax_unit_dependent) for p in h.people], h.filing_status)
    raw=Simulation(situation=HouseholdCalculator()._build_situation(h))
    print(year,"raw PE tanf",raw.calculate("ca_tanf",year), "ssi", raw.calculate("ssi",year), "app", raw.calculate("ca_tanf_countable_income_applicant",year), "lim", raw.calculate("ca_tanf_income_limit",year))
    r2=Simulation(situation=HouseholdCalculator()._build_situation(h))
    m=r2.calculate("ca_tanf_is_assistance_unit_member",year) if "ca_tanf_is_assistance_unit_member" in r2.tax_benefit_system.variables else None
    print("members",m,"cached tanf periods", {v:[str(p) for p in r2.get_holder(v).get_known_periods()] for v in ("ca_tanf","ca_tanf_countable_income_applicant","ca_tanf_applicant_financial_test","ca_tanf_eligible","tanf")})
    r=HouseholdCalculator().calculate(h); print("eggnest benefits", r.benefits, "net", r.net_income, flush=True)
print("t", time.time()-t)
