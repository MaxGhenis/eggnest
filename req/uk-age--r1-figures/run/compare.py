"""Success rates for named people; run once on base and once on the fix."""
import sys, eggnest
from datetime import date
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation_uk import run_uk_simulation
print(eggnest.__file__, "run date", date.today())
page = dict(current_age=65, max_age=90, gender="male", region="London", isa_balance=150000,
    sipp_balance=300000, gia_balance=50000, annual_spending=30000, state_pension_annual=12547.6,
    state_pension_start_age=67, employment_income=0, retirement_age=67, savings_rate=0.08,
    sipp_contribution_share=1.0, n_simulations=800)  # rest are the API's defaults, as on the page
work = dict(current_age=45, retirement_age=55, employment_income=50000)
cases = {
  "page default (65)": {},
  "45, stops at 55, page accounts": work,
  "45, stops at 55, all £500k in SIPP": work | dict(isa_balance=0, gia_balance=0, sipp_balance=500000),
  "45, stops at 55, £50k ISA + £450k SIPP": work | dict(isa_balance=50000, gia_balance=0, sipp_balance=450000),
  "45, stops at 57, all £500k in SIPP": work | dict(retirement_age=57, isa_balance=0, gia_balance=0, sipp_balance=500000),
  "54, stops at 55, all £500k in SIPP": dict(current_age=54, retirement_age=55, employment_income=50000, isa_balance=0, gia_balance=0, sipp_balance=500000),
  "55, stopped, all £500k in SIPP": dict(current_age=55, isa_balance=0, gia_balance=0, sipp_balance=500000),
}
for name, delta in cases.items():
    r = run_uk_simulation(UKSimulationInput(**(page | delta)))
    locked = [b.age for b in r.year_breakdown if b.sipp_locked_shortfall_share > 0]
    print(f"{name:42s} success {r.success_rate:.4f} strict {r.strict_horizon_success_rate:.4f} locked {r.sipp_locked_shortfall_rate:.4f} locked ages {locked} median end real {r.median_final_value_real:.2f}", flush=True)
