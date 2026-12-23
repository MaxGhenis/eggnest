"""Month by month, where the Californian IRA case's SNAP moves."""
import versions, numpy as np
from eggnest.models_us_drawdown import USDrawdownYearInput as U
from eggnest.us_year_engine import simulation
V="snap snap_max_allotment snap_expected_contribution snap_net_income snap_gross_income snap_unearned_income snap_deductions snap_standard_deduction snap_excess_medical_expense_deduction snap_excess_shelter_expense_deduction snap_utility_allowance snap_standard_utility_allowance snap_min_allotment snap_net_income_pre_shelter".split()
for b in (120000.,300000.):
    i=U.model_validate({"state":"CA","you":{"birth_year":1952,"traditional_balance":b,"other_traditional_withdrawals":12000.},"draw_amount":0.})
    s=simulation(i,np.zeros(1)); print("balance",b)
    for v in V:
        if v not in s.tax_benefit_system.variables: print("  ",v,"(absent)"); continue
        try: print("  ",v,[round(float(np.asarray(s.calculate(v,f"2026-{m:02d}"),float).sum()),2) for m in range(1,13)])
        except Exception as e: print("  ",v,repr(e)[:150])
