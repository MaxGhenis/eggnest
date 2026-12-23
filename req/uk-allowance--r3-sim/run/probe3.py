import sys,time,os,importlib.util,numpy as np
import eggnest.tax_uk as new
spec=importlib.util.spec_from_file_location("eggnest.tax_old",os.path.join(os.path.dirname(os.path.abspath(__file__)),"tax_old.py")); old=importlib.util.module_from_spec(spec); sys.modules["eggnest.tax_old"]=old; spec.loader.exec_module(old)
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import run_uk_simulation
def show(lab,**k):
    i=UKSimulationInput(random_seed=7,**k); out=[]
    for m in (old,new,old,new,old,new):
        t=time.perf_counter(); r=run_uk_simulation(i,tax_calculator=m.calculate_uk_tax); out.append((r,time.perf_counter()-t))
    a,b=out[0][0],out[1][0]
    ch=[(p.age,round(q.total_tax-p.total_tax,2)) for p,q in zip(a.year_breakdown,b.year_breakdown,strict=True) if abs(q.total_tax-p.total_tax)>.011]
    print(lab,"n",i.n_simulations,"years",len(a.year_breakdown),"success",a.success_rate,b.success_rate,"median tax first year",a.year_breakdown[0].total_tax,b.year_breakdown[0].total_tax,"changed median years",ch[:4],"s old",round(min(out[0][1],out[2][1],out[4][1]),2),"new",round(min(out[1][1],out[3][1],out[5][1]),2))
req=dict(current_age=65,max_age=95,annual_spending=30000,isa_balance=100000,sipp_balance=300000,gia_balance=100000,state_pension_annual=11973,state_pension_start_age=67)
page=dict(current_age=65,max_age=90,gender="male",region="London",isa_balance=150000,sipp_balance=300000,gia_balance=50000,annual_spending=30000,state_pension_annual=12547.6,state_pension_start_age=67,retirement_age=67,n_simulations=800)
show("page defaults",**page)
show("page defaults 5000",**page|{"n_simulations":5000})
show("page, 10000 sims, big GIA",**page|{"n_simulations":10000,"gia_balance":400000,"annual_spending":60000})
req=dict(current_age=65,max_age=95,annual_spending=30000,isa_balance=100000,sipp_balance=300000,gia_balance=100000,state_pension_annual=11973,state_pension_start_age=67)
show("typical 1000",**req,n_simulations=1000)
show("typical 10000",**req|{"max_age":67},n_simulations=10000)
show("GIA high",current_age=67,max_age=72,annual_spending=60000,isa_balance=0,sipp_balance=900000,gia_balance=30000,state_pension_annual=11973,state_pension_start_age=67,n_simulations=1000)
show("Scotland GIA high",region="Scotland",current_age=67,max_age=72,annual_spending=60000,isa_balance=0,sipp_balance=900000,gia_balance=200000,state_pension_annual=11973,state_pension_start_age=67,n_simulations=1000)
show("pay 49,800 + dividends",current_age=50,max_age=55,annual_spending=20000,isa_balance=0,sipp_balance=0,gia_balance=50000,state_pension_annual=0,state_pension_start_age=67,employment_income=49800,retirement_age=60,earnings_model="flat",n_simulations=1000)
# tax against a rising pension draw: slope stays inside (0,1), no steps down beyond the engine's own
P=np.arange(0,160000,10.)
for reg in ("London","Scotland"):
  for d in (0.,400.,1000.,5000.,30000.):
    z=np.zeros(len(P)); v=[]
    for m in (old,new):
        t=m.calculate_uk_tax(m.UKYearInputs(age=67,year=2026,state_pension=z,private_pension_income=P,savings_interest=z,dividend_income=z+d,employment_income=z,region=reg)).income_tax
        s=np.diff(t)/10; v+= [s.min().round(3),s.max().round(3)]
    print(reg,d,"slope old/new min max",v)
sys.path.insert(0,"."); import tests.test_axiom_uk as ta
N,S,D=ta._random_households(7,20000); z=np.zeros(20000); law=ta._least_tax_by_hand(N,z,D,ta.RATES_2025)
for nm,m in (("old",old),("new",new)):
    t=m.calculate_uk_tax(m.UKYearInputs(age=60,year=2025,state_pension=z,private_pension_income=N,savings_interest=z,dividend_income=D,employment_income=z)).income_tax; e=(t-law)
    print("dividends only vs law",nm,"mean|e|",np.abs(e).mean().round(4),"over",e.max().round(2),"under",e.min().round(2),"share>£1",np.mean(np.abs(e)>1).round(4))
    if nm=="new":
        k=np.argsort(e)[:3]; print([(N[i],D[i],t[i],law[i].round(2)) for i in k])
for hh in ((9360,3000,3210),(49570,1000,5000),(0,6793.66,37610.85),(50000,0,5000),(49770,0,1000)):
    a=[]
    for m in (old,new): a.append(m.calculate_uk_tax(m.UKYearInputs(age=67,year=2025,state_pension=np.zeros(1),private_pension_income=np.array([hh[0]*1.]),savings_interest=np.array([hh[1]*1.]),dividend_income=np.array([hh[2]*1.]),employment_income=np.zeros(1))).income_tax[0])
    print(hh,a)

# how much, and for whom, dividends-only tax moves, by year
for y in (2026,2027,2030):
  for reg in ("London","Scotland"):
    P=np.repeat(np.arange(0,160000,50.),4); D=np.tile([500.,2000.,5000.,20000.],len(P)//4); z=np.zeros(len(P)); r=[]
    for m in (old,new): r.append(m.calculate_uk_tax(m.UKYearInputs(age=67,year=y,state_pension=z,private_pension_income=P,savings_interest=z,dividend_income=D,employment_income=z,region=reg)).income_tax)
    x=r[1]-r[0]; T=(P+D)[np.abs(x)>.02]
    print(y,reg,"min",x.min().round(2),"max",x.max().round(2),"share moved",np.mean(np.abs(x)>.02).round(3),"total income of those moved",np.percentile(T,[0,50,100]) if len(T) else None)
