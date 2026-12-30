import itertools
from eggnest.household import HouseholdCalculator
from eggnest.models import HouseholdInput, household_year
import policyengine_us
from importlib.metadata import version
from policyengine_us.system import system
print("policyengine-us", version("policyengine-us"), "year", household_year())
for e in system.parameters.gov.irs.deductions.standard.amount.SINGLE.values_list: print(e.instant_str, e.value)
import subprocess, pathlib
p = pathlib.Path(policyengine_us.__file__).parent/"parameters/gov/irs/deductions/standard/amount.yaml"
print(p.read_text()[:2500] if p.exists() else "no yaml")
c = HouseholdCalculator()
H = lambda age, pay: dict(age=age, employment_income=pay, is_tax_unit_head=True)
S = lambda age, pay: dict(age=age, employment_income=pay, is_tax_unit_spouse=True)
K = lambda age: dict(age=age, is_tax_unit_dependent=True)
def run(name, status, *people, state="CA"):
    r = c.calculate(HouseholdInput(state=state, year=2026, filing_status=status, people=list(people)))
    print(f"{name:52} inc {r.total_income:.0f} fed {r.federal_income_tax:.2f} st {r.state_income_tax:.2f} tax {r.total_taxes:.2f} ben {r.total_benefits:.2f} net {r.net_income:.2f} mtr {r.marginal_tax_rate:.4f}", {k: round(v) for k, v in r.benefits.items() if v}, flush=True)
    return r
h, s, j = "head_of_household", "single", "married_filing_jointly"
for st in ("CA", "TX"):
    print("==", st)
    for pay, ppay in ((28000, 30000), (20000, 35000), (75000, 60000)):
        a = run(f"HoH {pay} as page (no child)", h, H(32, pay), state=st); b = run("  + newborn (page)", h, H(32, pay), K(0), state=st)
        a1 = run("  with a child of 4", h, H(32, pay), K(4), state=st); b1 = run("  child of 4 + newborn", h, H(32, pay), K(4), K(0), state=st)
        print("  NEWBORN page change", round(b.net_income-a.net_income, 2), "real change", round(b1.net_income-a1.net_income, 2))
        p = run(f"  partner {ppay}", s, H(34, ppay), state=st); m = run("  joint, page", j, H(32, pay), S(34, ppay), state=st); m1 = run("  joint with child of 4", j, H(32, pay), S(34, ppay), K(4), state=st)
        print("  MARRY page change", round(m.net_income-a.net_income-p.net_income, 2), "with the child", round(m1.net_income-a1.net_income-p.net_income, 2))
    x = run("joint 90k+40k as page", j, H(40, 90000), S(38, 40000), state=st); y = run("joint 90k+40k, children 8 and 5", j, H(40, 90000), S(38, 40000), K(8), K(5), state=st)
print("== single newborn, ticked or not")
for pay in (30000, 75000):
    run(f"single {pay}", s, H(35, pay)); run("  newborn single", s, H(35, pay), K(0)); run("  newborn hoh", h, H(35, pay), K(0))
print("== marriage changes near zero, TX")
def fmt(v):
    a = abs(v); q = "-" if v < 0 else ""
    return q + (f"${a/1e6:.1f}M" if a >= 1e6 else f"${a/1e3:.0f}K" if a >= 1e3 else f"${a:.0f}")
pays = [40000, 45000, 50000, 60000, 65000, 72500, 80000]
one = {p: c.calculate(HouseholdInput(state="TX", year=2026, people=[H(35, p)])) for p in pays}
for a, b in itertools.combinations_with_replacement(pays, 2):
    r = c.calculate(HouseholdInput(state="TX", year=2026, filing_status=j, people=[H(35, a), S(35, b)]))
    d = r.net_income - (one[a].net_income + one[b].net_income); t = r.total_taxes - (one[a].total_taxes + one[b].total_taxes)
    print(a, b, "net change", repr(d), "banner:", ("+" if d >= 0 else "") + fmt(d), "change" if d == 0 else "more" if d > 0 else "less", "| tax", repr(t))
