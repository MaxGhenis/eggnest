import json, os, time
from fastapi.testclient import TestClient
from main import app
c = TestClient(app, raise_server_exceptions=False); out = {}
for x in json.load(open(os.environ["RUN"]+"/cases.json")):
    t = time.time(); r = c.request("GET" if x["path"].startswith("/mortality") else "POST", x["path"], json=x["body"])
    try: b = r.json()
    except Exception: b = r.text[:500]
    out[x["id"]] = dict(name=x["name"], status=r.status_code, answer=b); print(x["id"], r.status_code, round(time.time()-t, 1), "" if r.status_code == 200 else str(b)[:300], flush=True)
    json.dump(out, open(os.environ["OUT"]+"/answers.json", "w"))
