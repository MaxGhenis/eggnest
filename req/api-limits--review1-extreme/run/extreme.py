"""The largest accepted amounts through the real tax engines, start to finish."""
import json, math, sys, multiprocessing as mp, time
T = 1e12
def us(a):
    import numpy as np
    from eggnest.models import SimulationInput
    from eggnest.simulation import MonteCarloSimulator
    st, kind, er, vol, dy, model, fs = a; t = time.time()
    b = dict(annual_spending=T, pension_annual=T, social_security_monthly=T, employment_income=T, employment_growth_rate=.1, retirement_age=100, inflation_rate=.1, current_age=18, max_age=120,
             return_model=model, expected_return=er, return_volatility=vol, dividend_yield=dy, n_simulations=300, random_seed=3, include_mortality=False, state=st, filing_status=fs,
             has_annuity=True, annuity=dict(monthly_payment=T, guarantee_years=30))
    if kind == "low": b.update(pension_annual=0, social_security_monthly=0, employment_income=0, annual_spending=.01, has_annuity=False, initial_capital=T)
    elif kind == "hold": b.update(holdings=[dict(account_type=x, fund="sp500", balance=T) for x in ("taxable", "traditional_ira", "roth_ira")])
    else: b.update(initial_capital=T)
    if fs == "married_filing_jointly": b.update(has_spouse=True, spouse=dict(age=18, employment_income=T, pension_annual=T, social_security_monthly=T, employment_growth_rate=.1, retirement_age=100))
    s = MonteCarloSimulator(SimulationInput(**b)); bad = None
    try:
        ev = [json.dumps(e, allow_nan=False) for e in s.run_with_progress()]
    except Exception as e: bad = repr(e)[:200]
    return a, bad or "finite", "max path %.2g" % np.nanmax(s._paths) if hasattr(s, "_paths") else "", "taxes finite", bool(hasattr(s, "_total_taxes") and np.isfinite(s._total_taxes).all()), round(time.time() - t)
def uk(a):
    from eggnest.models_uk import UKSimulationInput
    from eggnest.simulation_uk import run_uk_simulation_with_progress
    src, em, scale = a
    p = UKSimulationInput(current_age=18, max_age=120, annual_spending=scale, isa_balance=scale, sipp_balance=scale, gia_balance=scale, state_pension_annual=scale, employment_income=scale, retirement_age=80, earnings_model=em,
        earnings_persistent_sigma=.5, earnings_transitory_sigma=.5, earnings_persistence=1, earnings_profile_peak_growth=1.5, savings_rate=1, return_source=src, expected_return=.2, return_volatility=.5, dividend_yield=.15, inflation_rate=.15, n_simulations=1000)
    try: [json.dumps(e, allow_nan=False) for e in run_uk_simulation_with_progress(p)]; return a, "finite"
    except Exception as e: return a, repr(e)[:200]
if __name__ == "__main__":
    C = [("CA", "cap", .5, 1., 0., "normal", "single"), ("NY", "low", .5, 1., .1, "normal", "single"), ("TX", "low", .5, 0., .1, "normal", "single"), ("NY", "hold", .5, 1., .1, "bootstrap", "married_filing_jointly"),
         ("HI", "low", .5, .5, .1, "normal", "head_of_household"), ("OR", "low", .5, 1., .05, "normal", "single"), ("CT", "cap", .5, .3, .1, "normal", "married_filing_jointly"), ("AL", "low", .5, 1., .1, "normal", "single")]
    for s in ("gaussian", "historical_bootstrap", "historical_block_bootstrap", "historical_sequential"):
        for e in ("flat", "stochastic"):
            for k in (T, .01): print(uk((s, e, k)), flush=True)
    with mp.Pool(4) as pool:
        for r in pool.imap_unordered(us, C): print(*r, flush=True)
