import re,json,sys
from fastapi.testclient import TestClient
import main
src=open("../app/src/app/uk-simulator/page.tsx").read()
b=re.search(r"const DEFAULT_INPUT: UKSimulationInput = \{(.*?)\n\};",src,re.S).group(1)
b=re.sub(r"//.*","",b); b=re.sub(r"(\w+):",r'"\1":',b).rstrip().rstrip(",")
d=json.loads("{"+b+"}"); d["random_seed"]=42
r=TestClient(main.app).post("/simulate-uk",json=d); print(r.status_code); j=r.json()
for k,v in j.items():
    if isinstance(v,(int,float,str)) or v is None: print(k,v)
    elif isinstance(v,dict) and len(json.dumps(v))<600: print(k,v)
