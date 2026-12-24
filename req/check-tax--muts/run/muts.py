import os, shutil, subprocess, re
from concurrent.futures import ThreadPoolExecutor
RUN=os.environ["RUN"]; src=os.getcwd(); W=os.environ.get("RUNNER_TEMP","/tmp")+"/m"
os.makedirs(W,exist_ok=True)
S="eggnest/simulation.py"
M={
"none":[],
"lit_cent":[(S,"estimated_taxes >= ONE_CENT","estimated_taxes >= 0.01")],
"const_cent":[(S,"ONE_CENT = 0.01 - 1e-6","ONE_CENT = 0.01")],
"cent_1p9":[(S,"ONE_CENT = 0.01 - 1e-6","ONE_CENT = 0.019")],
"any_need":[(S,"estimated_taxes >= ONE_CENT","estimated_taxes > 0")],
"annuity_dead":[(S,"            annuity_income = np.where(alive, annuity_income, 0.0)\n","            annuity_income = np.where(True, annuity_income, np.zeros(n_sims))\n")],
"annuity_primary":[(S,"annuity_income = np.where(alive, annuity_income, 0.0)","annuity_income = np.where(primary_alive_col, annuity_income, 0.0)")],
"endpoint":[("main.py","        net_withdrawn=simulator._net_withdrawn,\n","")],
"tax_active_only":[(S,"yearly_total_tax[:, year] = estimated_taxes","yearly_total_tax[:, year] = np.where(active, estimated_taxes, 0.0)")],
"net_simple":[(S,"np.maximum(0.0, yearly_withdrawal - yearly_total_tax).sum(\n            axis=1\n        )","total_withdrawn - total_taxes")],
"no_reset":[(S,"            self.tracker.reset()\n","")],
"no_rng":[(S,"        self._rng.bit_generator.state = self._rng_state\n","")],
"skip_empty":[(S,"            if not np.any(alive):\n","            if not np.any(alive & (current_value > 0)):\n")],
"no_needed":[(S,"((current_value > 0) | needed)","(current_value > 0)")],
"rate_income":[(S,"                cash_received,\n                out","                (cash_received - yearly_withdrawal[:, year]),\n                out"),(S,"where=cash_received > 0","where=(cash_received - yearly_withdrawal[:, year]) > 0")],
}
def one(n):
    d=f"{W}/{n}"; shutil.copytree(src,d,ignore=shutil.ignore_patterns(".venv","__pycache__",".hypothesis"))
    for f,a,b in M[n]:
        t=open(f"{d}/{f}").read(); assert t.count(a)==1,(n,f,t.count(a)); open(f"{d}/{f}","w").write(t.replace(a,b))
    return n,test(d,"tests/test_simulation_correctness.py")
def test(d,t):
    r=subprocess.run(["python","-m","pytest","-q","-p","no:cacheprovider",t],cwd=d,env=dict(os.environ,PYTHONPATH=d),capture_output=True,text=True)
    o=r.stdout; return sorted(set(re.findall(r"^(?:FAILED|ERROR) .*",o,re.M))), o.strip().splitlines()[-1:], r.stderr[-300:]
def base(tf):
    d=f"{W}/base_{tf}"; os.makedirs(d); subprocess.run(["tar","xzf",f"{RUN}/base.tar.gz","-C",d],check=True); d+="/api"
    if tf=="old": shutil.copy(f"{RUN}/test_old_correctness.py",f"{d}/tests/test_simulation_correctness.py")
    else:
        t=open(f"{src}/tests/test_simulation_correctness.py").read().replace("    ONE_CENT,\n","",1).replace("\nclass ","\nONE_CENT = 0.01 - 1e-6\n\nclass ",1)
        open(f"{d}/tests/test_simulation_correctness.py","w").write(t)
    return "BASE_with_"+tf+"_tests",test(d,"tests/test_simulation_correctness.py")
with ThreadPoolExecutor(4) as ex:
    for f in [ex.submit(one,n) for n in M]+[ex.submit(base,x) for x in("old","new")]:
        try: n,(fails,last,err)=f.result()
        except Exception as e: print("EXC",repr(e)); continue
        print(f"\n== {n}: {last} {err}"); [print("  ",x[:260]) for x in fails]
