import json, os
from pydantic import ValidationError
from eggnest.models import SimulationInput, SSTimingInput
d = json.load(open(os.environ["OUT"] + "/cases.json"))
for k, r in d.items():
    if "sent" in r:
        try:
            SimulationInput(**r["sent"]); r["api"] = "ok"
        except ValidationError as e:
            r["api"] = [(".".join(map(str, x["loc"])), x["msg"]) for x in e.errors()]
    if "enabled" in r:
        print(f"{k:60} {'RUN' if r['enabled'] else 'blocked':8} {r.get('api')}")
json.dump(d, open(os.environ["OUT"] + "/cases.json", "w"), indent=1)
print(d.get("claiming")); print(d.get("detailed"))
