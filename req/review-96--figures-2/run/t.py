import os, sys, datetime
from fastapi.testclient import TestClient
from main import app
import policyengine_us
from eggnest import models
c=TestClient(app)
k=dict(age=8,is_tax_unit_dependent=True); b=dict(age=0,is_tax_unit_dependent=True)
def h(w,age=35): return dict(age=age,employment_income=w,is_tax_unit_head=True)
def calc(**d):
    r=c.post("/calculate-household",json=d).json(); return r
def line(n,r): print(n,"| fed",round(r["federal_income_tax"],2),"tax",round(r["total_taxes"],2),"ben",round(r["total_benefits"],2),"net",round(r["net_income"],2),"mtr",round(r["marginal_tax_rate"],3),{a:round(v) for a,v in r["benefits"].items()},flush=True)
print("== HoH: what the page sends, against a parent of one 8-year-old")
for w in (0,20000,30000,45000,75000):
    B=dict(state="CA",year=2026,filing_status="head_of_household")
    p0=calc(**B,people=[h(w)]); p1=calc(**B,people=[h(w),b]); t0=calc(**B,people=[h(w),k]); t1=calc(**B,people=[h(w),k,b])
    for n,r in (("page now",p0),("page newborn",p1),("true now",t0),("true newborn",t1)): line(f"{w} {n}",r)
    print("   change page",round(p1["net_income"]-p0["net_income"],2),"true",round(t1["net_income"]-t0["net_income"],2))
print("== safe defaults")
P={"state":"TX","people":[{"age":35,"employment_income":75000},{"age":4,"employment_income":0}]}
v=c.post("/household/validate",json=P).json(); print(v)
line("omit",calc(**P)); line("echo safe defaults",calc(**{**P,**v["safe_defaults_used"]}))
line("explicit single 2025",calc(**P,filing_status="single",year=2025))
print("== raw parameter file (published years only)")
from policyengine_core.parameters import load_parameter_file
f=os.path.join(os.path.dirname(policyengine_us.__file__),"parameters/gov/irs/deductions/standard/amount.yaml")
n=load_parameter_file(f,"x"); print([ (e.instant_str,e.value) for e in n.SINGLE.values_list][:4])
from policyengine_us.system import system
print("system 2028", system.parameters("2028-01-01").gov.irs.deductions.standard.amount.SINGLE)
class C(datetime.date):
    @classmethod
    def today(cls): return cls(2028,1,1)
models.date=C
r=c.post("/household/validate",json={}).json(); print("on 2028-01-01 API says",r["safe_defaults_used"])
models.date=datetime.date
print("== marriage, low pay, 2026, two separate returns")
def two(a,bb,st="CA"):
    x=calc(state=st,year=2026,filing_status="single",people=[h(a)]); y=calc(state=st,year=2026,filing_status="single",people=[h(bb,33)])
    j=calc(state=st,year=2026,filing_status="married_filing_jointly",people=[h(a),dict(age=33,employment_income=bb,is_tax_unit_spouse=True)])
    line(f"{st} {a}",x); line(f"{st} {bb}",y); line(f"{st} joint",j); print("  net change",round(j["net_income"]-x["net_income"]-y["net_income"],2),"before mtr higher",round((y if bb>a else x)["marginal_tax_rate"],3))
for a,bb in ((20000,20000),(20000,0),(0,75000),(30000,60000)): two(a,bb)
print("== schema"); print(c.get("/openapi.json").json()["components"]["schemas"]["HouseholdInput"]["properties"]["year"])
