import pathlib, policyengine_us, inspect
from policyengine_us import Simulation
from policyengine_us.system import system
root = pathlib.Path(policyengine_us.__file__).parent
for n in ["dividend_income","ordinary_dividend_income","qualified_dividend_income","taxable_ira_distributions","taxable_401k_distributions","taxable_retirement_distributions"]:
    v = system.variables.get(n); print("==", n, None if v is None else (getattr(v,"adds",None), getattr(v,"formulas",None)))
print((root/"parameters/gov/irs/gross_income/sources.yaml").read_text())
Y=2026; FIPS={"TX":48,"IL":17,"PA":42,"MS":28,"NY":36,"GA":13,"CA":6,"MI":26,"IA":19,"NJ":34,"CO":8,"SC":45,"DE":10,"KY":21,"MD":24}
def tax(st, age=68, **inc):
    p={"age":{Y:age}}; p.update({k:{Y:v} for k,v in inc.items()})
    s=Simulation(situation=dict(people={"a":p},households={"h":{"members":["a"],"state_fips":{Y:FIPS[st]}}},tax_units={"t":{"members":["a"],"filing_status":{Y:"SINGLE"}}},families={"f":{"members":["a"]}},spm_units={"s":{"members":["a"]}},marital_units={"m":{"members":["a"]}}))
    return [round(float(s.calculate(x,Y)[0]),2) for x in ("income_tax","state_income_tax","adjusted_gross_income","earned_income")]
print("columns: federal, state, AGI, earned")
for st in FIPS:
    for k in ("employment_income","taxable_ira_distributions","taxable_401k_distributions","taxable_private_pension_income"):
        print(st, k, tax(st, **{k:60000.}))
for k in ("employment_income","taxable_ira_distributions"): print("low income CA 62", k, tax("CA", age=62, **{k:12000.}))
for k in ("dividend_income","qualified_dividend_income","long_term_capital_gains","ordinary_dividend_income"):
    try: print("TX dividends 30k + 60k wages", k, tax("TX", employment_income=60000., **{k:30000.}))
    except Exception as e: print(k, "error", str(e)[:200])
print("TX 60k wages only", tax("TX", employment_income=60000.))
