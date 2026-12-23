"""Real engine, cold: the longest gap between a worker's writes, and the size of what it stores."""
import json, time
from eggnest.models import SimulationInput
from eggnest import simulation_jobs as sj
puts=[]
class S(sj.InMemorySnapshotStore):
    def put(self,k,v): puts.append((time.time(),v["status"],v["progress"],len(json.dumps(v)))); super().put(k,v)
s=S(); t=time.time()
sj.run_simulation_job_to_store("a",SimulationInput(initial_capital=500000,annual_spending=60000,current_age=65,max_age=95,social_security_monthly=2000,n_simulations=5000,state="CA",random_seed=1),s,"o:",True)
g=[(round(b[0]-a[0],1),b[2]) for a,b in zip(puts,puts[1:])]
print("status",s.get("o:a")["status"],"total",round(time.time()-t),"s; writes",len(puts),"first at",round(puts[0][0]-t,1),"longest gaps",sorted(g,reverse=True)[:5],"stored bytes",puts[-1][3])
