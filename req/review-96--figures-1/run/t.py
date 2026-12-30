import os, json, datetime, shutil, traceback, glob
import policyengine_us
from importlib.metadata import version
OUT=os.environ["OUT"]; print("PE", version("policyengine-us"))
from eggnest import models
from eggnest.models import HouseholdInput, household_year
from eggnest.household import HouseholdCalculator, validate_household_payload
from policyengine_us.system import system
a=system.parameters.gov.irs.deductions.standard.amount.SINGLE
print("std", [(v.instant_str,v.value) for v in a.values_list][:20])
root=os.path.dirname(policyengine_us.__file__)
def cp(p):
    for f in glob.glob(root+"/"+p, recursive=True):
        if os.path.isfile(f):
            d=OUT+"/pe/"+os.path.relpath(f,root); os.makedirs(os.path.dirname(d),exist_ok=True); shutil.copy(f,d)
for p in ["parameters/gov/irs/deductions/standard/amount.yaml","parameters/gov/usda/snap/work_requirements/**/*.yaml","variables/gov/usda/snap/**/*.py","parameters/gov/usda/snap/max_allotment*","parameters/gov/usda/snap/min_allotment/**","variables/gov/usda/wic/**/*.py"]: cp(p)
def clock(y,m,d):
    class C(datetime.date):
        @classmethod
        def today(cls): return cls(y,m,d)
    models.date=C
for c in [(2026,12,31),(2027,1,1),(2035,1,1),(2036,1,1),(2019,1,1)]:
    clock(*c); 
    try: print("clock",c,household_year())
    except Exception as e: print("clock",c,repr(e))
models.date=datetime.date
calc=HouseholdCalculator()
keys=["total_income","federal_income_tax","state_income_tax","other_taxes","payroll_tax","total_taxes","total_benefits","net_income","effective_tax_rate","marginal_tax_rate"]
def show(name,h):
    try:
        r=calc.calculate(h)
        print(name,h.year,h.filing_status,{k:round(getattr(r,k),4) for k in keys},"BEN",{k:round(v,2) for k,v in r.benefits.items()},"NRC",{k:round(v,2) for k,v in r.non_refundable_credit_breakdown.items()},flush=True); return r
    except Exception as e: print(name,"ERR",repr(e)[:300],flush=True)
def H(y,fs,*p,state="CA"): return HouseholdInput(state=state,year=y,filing_status=fs,people=list(p))
h=lambda w,age=35,**k: dict(age=age,employment_income=w,is_tax_unit_head=True,**k)
s=lambda w,age=33: dict(age=age,employment_income=w,is_tax_unit_spouse=True)
baby=dict(age=0,is_tax_unit_dependent=True)
J="married_filing_jointly";HH="head_of_household";S="single"
for y in (2025,2026,2027):
    print("=====",y)
    for w in (75000,0,20000,30000):
        show(f"single {w}",H(y,S,h(w)))
        show(f"single {w} baby stays single",H(y,S,h(w),baby))
        show(f"single {w} baby hoh",H(y,HH,h(w),baby))
        if y<2027:
            show(f"hoh nokid {w}",H(y,HH,h(w)))
            show(f"joint {w}+0",H(y,J,h(w),s(0)))
            show(f"joint {w}+0 baby",H(y,J,h(w),s(0),baby))
    show("partner 60000",H(y,S,h(60000,33))); show("joint 75+60",H(y,J,h(75000),s(60000)))
    show("joint 60+75",H(y,J,h(60000),s(75000)))
    show("joint 20+20",H(y,J,h(20000),s(20000)))
    show("raise",H(y,S,h(93750)))
    for age in (35,60,67):
        for st in ("CA","NY","IL","TX"):
            show(f"retire {st} {age}",H(y,S,h(0,age,social_security=30000,pension_income=24000),state=st))
        show(f"retire CA {age} ss12000",H(y,S,h(0,age,social_security=12000)))
print("===== SNAP by month")
from policyengine_us import Simulation
for y in (2025,2026,2027):
    for st in ("CA","TX","NY"):
      for age in (35,55,64,66):
        for kid in (False,True):
            hh=H(y,HH if kid else S,h(0,age),*([baby] if kid else []),state=st)
            sim=calc._simulation(hh)
            row=[]
            for m in range(1,13): row.append(round(float(sim.calculate("snap",f"{y}-{m:02d}").sum())))
            ex={}
            for v in ("meets_snap_abawd_work_requirements","meets_snap_work_requirements","meets_snap_general_work_requirements","meets_snap_work_requirements_person","is_snap_eligible","meets_snap_asset_test","takes_up_snap_if_eligible"):
                try: ex[v]=[bool(sim.calculate(v,f"{y}-{m:02d}").all()) for m in (1,2,6,12)]
                except Exception as e:
                    try: ex[v]=str(sim.calculate(v,y))
                    except Exception as e2: ex[v]=repr(e2)[:60]
            print(y,st,age,"baby" if kid else "alone",row,ex,flush=True)
print("===== validate defaults")
p={"state":"TX","people":[{"age":28,"employment_income":20000},{"age":4,"employment_income":0}]}
v=validate_household_payload(p); print(v)
show("omits filing status",HouseholdInput(**p)); show("echoes safe defaults",HouseholdInput(**{**p,**v.safe_defaults_used}))
sch=HouseholdInput.model_json_schema()["properties"]["year"]; print(sch)
print(validate_household_payload({}))
