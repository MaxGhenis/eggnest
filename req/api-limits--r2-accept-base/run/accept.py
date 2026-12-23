"""The status of every number field at values around and past the limits, one field at a time."""
import json, os, main
from fastapi.testclient import TestClient
from eggnest.models import SimulationInput
from eggnest.models_uk import UKSimulationInput
c = TestClient(main.app, raise_server_exceptions=False)
S = {"initial_capital": 5e5, "annual_spending": 4e4, "current_age": 65, "max_age": 67, "n_simulations": 100, "random_seed": 1, "state": "TX"}
P = {"age": 65}; A = {"monthly_payment": 500}; H = {"account_type": "roth_ira", "fund": "vt", "balance": 1e5}
U = {"current_age": 65, "max_age": 67, "annual_spending": 2e4, "isa_balance": 1e5, "n_simulations": 100}
V = [float("nan"), float("inf"), float("-inf"), -2, -1.5, -.1, -1e-6, 0, 1e-310, 1e-6, .004, .005, .01, .3, .55, .6, 1.2, 7, 5e11, 2e12, 1e30, 1e39, 1e200]
def numbers(schema, part):
    for n, f in part["properties"].items():
        kinds = {t.get("type") for t in [f, *f.get("anyOf", [])]}
        if kinds & {"number", "integer"}: yield n
us, uk = SimulationInput.model_json_schema(), UKSimulationInput.model_json_schema()
D = us["$defs"]; out = {}
def run(label, path, body):
    r = c.post(path, content=json.dumps(body), headers={"content-type": "application/json"})
    text = r.text; empty = path.endswith("stream") and not text.strip()
    out[label] = "empty" if empty else r.status_code
wheres = [("us", us, lambda n, v: {**S, n: v}), ("us normal", us, lambda n, v: {**S, "return_model": "normal", n: v}),
  ("spouse", D["SpouseInput"], lambda n, v: {**S, "has_spouse": True, "spouse": {**P, n: v}}), ("spouse unused", D["SpouseInput"], lambda n, v: {**S, "spouse": {**P, n: v}}),
  ("annuity", D["AnnuityInput"], lambda n, v: {**S, "has_annuity": True, "annuity": {**A, n: v}}), ("annuity unused", D["AnnuityInput"], lambda n, v: {**S, "annuity": {**A, n: v}}),
  ("holding", D["Holding"], lambda n, v: {**{k: x for k, x in S.items() if k != "initial_capital"}, "holdings": [{**H, n: v}]})]
for w, part, make in wheres:
    for n in numbers(us, part):
        if n in ("n_simulations", "max_age"): continue
        for v in V: run(f"{w} | {n} | {v}", "/simulate", make(n, v))
for n in numbers(uk, uk):
    if n in ("n_simulations", "max_age"): continue
    for v in V:
        for p in ("/simulate-uk", "/simulate-uk/stream"): run(f"{p} | {n} | {v}", p, {**U, n: v})
json.dump(out, open(os.environ["OUT"] + "/accept.json", "w"), indent=0)
import collections; print(len(out), collections.Counter(map(str, out.values())))
