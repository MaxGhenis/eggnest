import gc,json,os,time
from fastapi.testclient import TestClient
from main import app
c=TestClient(app,raise_server_exceptions=False); US=json.load(open(os.environ["RUN"]+"/us.json"))
spent=[0.0]; mark=[0.0]
def cb(phase,info):
    if phase=="start": mark[0]=time.perf_counter()
    else: spent[0]+=time.perf_counter()-mark[0]
gc.callbacks.append(cb)
def run(name):
    spent[0]=0; t=time.time(); r=c.post("/simulate",json=US); print(f"{name:34s} {time.time()-t:6.1f}s, of which clean-up {spent[0]:6.1f}s, {len(gc.get_objects()):,} objects, success {r.json().get('success_rate')}",flush=True)
run("fresh process")
F=json.load(open("../app/src/test/fixtures/us-drawdown-recorded.json"))
for n,v in F.items(): c.post("/core/simulate",json={"engine":"us_drawdown_year","country":"USA","inputs":v["inputs"]})
run("after the drawdown examples")
gc.collect(); gc.freeze(); run("the same, long-lived objects frozen")
gc.disable(); run("the same, clean-up off")
