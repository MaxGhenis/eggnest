import json, os, time
from fastapi.testclient import TestClient
from main import app
c = TestClient(app, raise_server_exceptions=False); out = {}
for name, (path, body) in json.load(open(os.environ["RUN"]+"/cases.json")).items():
    t = time.time(); r = c.post(path, json=body); out[name] = [r.status_code, r.json()]
    b = r.json(); print(name, r.status_code, round(time.time()-t,1), {k: b.get(k) for k in ("success_rate","median_final_value","median_final_value_real","total_taxes_median","state_income_tax","net_income")} if r.status_code==200 else str(b)[:300], flush=True)
json.dump(out, open(os.environ["OUT"]+"/expected.json","w"))
