import sys,time,os,numpy as np
import importlib.util
import eggnest.tax_uk as new
spec=importlib.util.spec_from_file_location("eggnest.tax_old",os.path.join(os.path.dirname(os.path.abspath(__file__)),"tax_old.py")); old=importlib.util.module_from_spec(spec); sys.modules["eggnest.tax_old"]=old; spec.loader.exec_module(old)
print(new.__file__)
def inp(m,n,s,d,e,year,region):
    z=np.zeros(len(n)); return m.UKYearInputs(age=60,year=year,state_pension=z,private_pension_income=n,savings_interest=s,dividend_income=d,employment_income=e,region=region)
sys.path.insert(0,".")
import tests.test_axiom_uk as ta
N,S,D=ta._random_households(7,20000); E=np.where(np.random.default_rng(1).random(20000)<.3,N,0.); P=N-E
for year in (2025,2026,2027,2029):
  for reg in ("London","Scotland"):
    a=old.calculate_uk_tax(inp(old,P,S,D,E,year,reg)); b=new.calculate_uk_tax(inp(new,P,S,D,E,year,reg))
    x=b.income_tax-a.income_tax
    print(year,reg,"NI same",np.array_equal(a.employee_ni,b.employee_ni),"cut>1p",np.mean(x<-.011).round(3),"rise>1p",np.mean(x>.011).round(3),"max cut",x.min().round(2),"max rise",x.max().round(2))
    i=np.argmin(x);j=np.argmax(x); print("   ",N[i],S[i],D[i],a.income_tax[i],b.income_tax[i],"|",N[j],S[j],D[j],a.income_tax[j],b.income_tax[j])
    if reg=="London" and year==2025:
        ni=[(a,b)]
        law=ta._least_tax_by_hand(N,S,D,ta.RATES_2025)
        for nm,t in (("old",a),("new",b)):
            e=t.income_tax-law; print("  vs law",nm,"mean|err|",np.abs(e).mean().round(3),"max over",e.max().round(2),"max under",e.min().round(2),"share>£1",np.mean(np.abs(e)>1).round(4), "over £1",np.mean(e>1).round(4))
    # only non-savings, or no choice
    z=np.zeros_like(N); a=old.calculate_uk_tax(inp(old,P,z,z,E,year,reg)); b=new.calculate_uk_tax(inp(new,P,z,z,E,year,reg)); print("   one kind: max diff",np.abs(a.income_tax-b.income_tax).max(), "n diff",(a.income_tax!=b.income_tax).sum())
    a=old.calculate_uk_tax(inp(old,P,z,D,E,year,reg)); b=new.calculate_uk_tax(inp(new,P,z,D,E,year,reg)); x=b.income_tax-a.income_tax; print("   no savings: cut",np.mean(x<-.011).round(4),"rise",np.mean(x>.011).round(4),x.min().round(2),x.max().round(2))
for n in (1000,10000):
  z=np.zeros(n); rng=np.random.default_rng(3)
  for lab,s,y in (("dividends only 2026",z,2026),("dividends only 2030",z,2030),("savings+div 2026",rng.uniform(0,9000,n),2026)):
    P2=rng.uniform(0,60000,n);D2=rng.uniform(0,9000,n); r=[]
    for m in (old,new):
        ts=[]
        for _ in range(3):
            t=time.perf_counter(); m.calculate_uk_tax(inp(m,P2,s,D2,z,y,"London")); ts.append(time.perf_counter()-t)
        r.append(min(ts)*1000)
    print(n,lab,"ms old/new",np.round(r,1))
i=new.calculate_uk_tax(inp(new,np.array([9360.,0]),np.array([3000.,0]),np.array([3210.,0]),np.zeros(2),2025,"London")); print(i.income_tax)
