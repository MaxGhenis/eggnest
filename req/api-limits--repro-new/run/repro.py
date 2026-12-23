import json, sys, time
import eggnest; print(eggnest.__file__)
from fastapi.testclient import TestClient
from main import app
c = TestClient(app, raise_server_exceptions=False)
def post(path, body, raw=None):
    t=time.time()
    content = raw or json.dumps(body)
    r = c.post(path, content=content, headers={"content-type":"application/json"})
    txt = r.text
    bad=[]
    def pc(x): bad.append(x); return None
    try:
        for line in (txt.splitlines() if 'stream' in path and r.status_code==200 else [txt]):
            if line.startswith("data: "): line=line[6:]
            if line.strip(): json.loads(line, parse_constant=pc)
        js='json' if not bad else 'BAD '+bad[0]
    except Exception as e: js='notjson'
    return r.status_code, js, txt[:160].replace("\n"," "), round(time.time()-t,1)
S={"initial_capital":500000,"annual_spending":40000,"current_age":65,"max_age":67,"n_simulations":100,"random_seed":1,"state":"TX"}
def sim(**k): return {**S,**k}
print("# UK")
U={"current_age":65,"max_age":67,"annual_spending":20000,"isa_balance":100000,"n_simulations":100}
for name,body in {"ok":U,"neg isa":{**U,"isa_balance":-1},"no age":{k:v for k,v in U.items() if k!="current_age"},"region":{**U,"region":"Mars"},"seed":{**U,"random_seed":-1},"inf":{**U,"isa_balance":float("inf")},"nan ret":{**U,"return_source":"gaussian","expected_return":float("nan")},"1e200":{**U,"isa_balance":1e200},"1e12":{**U,"isa_balance":1e12},"1e-310":{**U,"isa_balance":1e-310}}.items():
    for p in ("/simulate-uk","/simulate-uk/stream"): print(name,p,post(p,body))
print("# US")
inf=float("inf"); nan=float("nan")
cases={"ok":sim(),"inf cap":sim(initial_capital=inf),"1e39":sim(initial_capital=1e39),"1e39pens":sim(pension_annual=1e39),"1e-310":sim(initial_capital=1e-310),"hold1e-310":{**{k:v for k,v in S.items() if k!="initial_capital"},"holdings":[{"account_type":"roth_ira","fund":"vt","balance":1e-310}]},"hold0":{**{k:v for k,v in S.items() if k!="initial_capital"},"holdings":[{"account_type":"roth_ira","fund":"vt","balance":0}]},"er nan":sim(return_model="normal",expected_return=nan),"er inf":sim(return_model="normal",expected_return=inf),"vol -1":sim(return_model="normal",return_volatility=-1),"infl nan":sim(inflation_rate=nan),"alloc nan":sim(stock_allocation=nan),"1e12":sim(initial_capital=1e12),"1e15":sim(initial_capital=1e15),"spend1e-310":sim(annual_spending=1e-310),"er -5":sim(return_model="normal",expected_return=-5),"er 10":sim(return_model="normal",expected_return=10)}
for name,body in cases.items():
    for p in ("/simulate","/simulate/stream"): print(name,p,post(p,body))
print("# compare")
for n,p,b in [("annuity inf","/compare-annuity",{"simulation_input":sim(),"annuity_monthly_payment":inf}),
 ("states inf","/compare-states",{"base_input":sim(initial_capital=inf),"compare_states":["CA"]}),
 ("ss tiny","/compare-ss-timing",{"base_input":sim(),"birth_year":1960,"pia_monthly":1e-320,"claiming_ages":[62,67]}),
 ("ss age 50","/compare-ss-timing",{"base_input":sim(),"birth_year":1960,"pia_monthly":2000,"claiming_ages":[50]}),
 ("alloc nan","/compare-allocations",{"base_input":sim(),"allocations":[nan]}),
 ("alloc 2","/compare-allocations",{"base_input":sim(),"allocations":[2]}),
 ("cohort inf","/compare-historical-cohorts",{"base_input":sim(annual_spending=inf),"start_years":[1990]}),
 ("cohort 1700","/compare-historical-cohorts",{"base_input":sim(),"start_years":[1700]}),
 ]: print(n,post(p,b))
