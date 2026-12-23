import numpy as np, policyengine_us, importlib.metadata as m
from eggnest import us_year_engine as e, drawdown_us as d
from eggnest.models_us_drawdown import USDrawdownYearInput
print("PE-US", m.version("policyengine-us"), "core", m.version("policyengine-core"))
def inp(draw, state="HI"): return USDrawdownYearInput.model_validate({"state": state, "you": {"birth_year": 1955, "social_security": 30000.0, "traditional_balance": 1e8}, "draw_amount": draw})
for draw in (100_000.0,):
    for b in d.run_us_drawdown_year(inp(draw)).bands[:7]:
        print({k: (round(v, 5) if isinstance(v, float) else v) for k, v in b.model_dump().items() if isinstance(v, (int, float))})
draws = np.array(sorted({*np.arange(0, 12001, 500.), 5900, 5970, 5975, 5979, 5980, 5985, 5990, 6100, 9990, 10010}))
i = inp(5000.0); a = e.PolicyEngineUSYear().evaluate(i, draws)
rows = {"federal": a.federal_income_tax, "state": a.state_income_tax, "other": a.other_taxes, "benefits": a.benefits, "ss_taxed": a.taxable_social_security, **{"P " + k: v for k, v in a.programs.items()}}
sim = e.simulation(i, draws)
for v in sorted(sim.tax_benefit_system.variables):
    if v.startswith("hi_") or v in ("adjusted_gross_income", "taxable_income", "ssi", "snap", "household_net_income"):
        try: x = np.asarray(sim.calculate(v, 2026, map_to="household"), dtype=float)
        except Exception as ex: continue
        if np.ptp(x) > .005: rows[v] = x
print("draw", [float(x) for x in draws])
for k, x in rows.items():
    if np.ptp(x) > .005: print(k, np.round(x, 2).tolist())
