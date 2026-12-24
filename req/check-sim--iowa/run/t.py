import importlib.metadata as m, pathlib, policyengine_us
from policyengine_us import Simulation
from policyengine_us.system import system
print(m.version("policyengine-us"))
Y=2026
s=Simulation(situation=dict(people={"a":{"age":{Y:68},"employment_income":{Y:60000.}}},households={"h":{"members":["a"],"state_fips":{Y:19}}},tax_units={"t":{"members":["a"],"filing_status":{Y:"SINGLE"}}},families={"f":{"members":["a"]}},spm_units={"s":{"members":["a"]}},marital_units={"m":{"members":["a"]}}))
for n in sorted(system.variables):
    if n.startswith("ia_") and system.variables[n].definition_period=="year" and "tanf" not in n and "fip" not in n:
        try:
            v=s.calculate(n,Y); v=v[0] if len(v) else None
            if v is not None and str(v) not in("0.0","False","0"): print(n, v)
        except Exception as e: pass
r=pathlib.Path(policyengine_us.__file__).parent
for f in sorted((r/"variables/gov/states/ia/tax").rglob("*.py")):
    if any(w in f.name for w in ("alternate","taxable_income","net_income","income_tax","qbi","deduction","reduced")): print("=====",f.relative_to(r)); print(f.read_text())
