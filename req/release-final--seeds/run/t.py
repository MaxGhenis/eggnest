import json,os,sys
from fastapi.testclient import TestClient
from main import app
from eggnest.holdings import HoldingsTracker
b=json.load(open(os.environ["RUN"]+"/cases.json"))["us IRA couple NY"][1]
r=TestClient(app).post("/simulate",json=b).json(); print("hash seed",sys.argv[1],"fund order",list({h["fund"] for h in b["holdings"]}),"median",r["median_final_value"],"mean",r["mean_final_value"],"p25[1]",r["percentile_paths"]["p25"][1])
