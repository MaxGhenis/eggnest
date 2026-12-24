import sys, json, numpy as np
from decimal import Decimal
sys.path.insert(0, ".")
which = sys.argv[1]
from eggnest.models import SimulationInput
from eggnest.models_uk import UKSimulationInput
from eggnest.simulation import MonteCarloSimulator, START_YEAR
from eggnest import simulation_uk as S
from eggnest.rmd import get_rmd_factor, UNIFORM_LIFETIME_TABLE as U, rmd_start_age
from tests.stand_in_taxes import no_tax, flat_tax
def h(f, b, a="taxable"): return dict(account_type=a, fund=f, balance=b)
def sim(tax=no_tax, **k):
    s = MonteCarloSimulator(SimulationInput(**{"state":"TX","n_simulations":100,"random_seed":42, **k})); s.tax_calc.calculate_batch_taxes = tax; return s
def section(name, f):
    try: print("==", name, flush=True); f()
    except Exception as e: print("  EXC", type(e).__name__, str(e)[:300], flush=True)
def uk():
    u = dict(current_age=65, max_age=90, gender="male", region="London", isa_balance=150000, sipp_balance=300000, gia_balance=50000, annual_spending=30000, state_pension_annual=12547.6, state_pension_start_age=67, n_simulations=800, random_seed=42, equity_weight=0.6, return_source="historical_block_bootstrap", dividend_yield=0.025)
    i = UKSimulationInput(**u); r = S.run_uk_simulation(i)
    print("  lifetime", r.lifetime_tax_median, "real", r.median_final_value_real, "sum of yearly medians", sum(y.total_tax for y in r.year_breakdown))
    j = UKSimulationInput(**dict(u, include_mortality=False)); q = S.run_uk_simulation(j); print("  no mortality lifetime", q.lifetime_tax_median, "years", len(q.year_breakdown), "ages", q.year_breakdown[0].age, q.year_breakdown[-1].age)
    fl = list(S.iterate_uk_year_flows(i, S.calculate_uk_tax if hasattr(S, "calculate_uk_tax") else None))[-1]
    print("  final year: alive", int(fl.alive.sum()), "of 800; median tax all", np.median(fl.total_tax), "alive only", np.median(fl.total_tax[fl.alive]), "; chart p50 last", r.tax_percentile_paths["p50"][-1])
def rmd():
    print("  START_YEAR", START_YEAR)
    for a in range(73, 91): print("  age", a, "too small by %.2f%%" % (100*(1-U[a+1]/U[a])), end=";")
    print()
    for age0 in (60, 64, 65, 66, 67, 72, 73, 76):   # birthday still to come: born START-age0-1
        true = START_YEAR-age0-1
        first_true = max(START_YEAR, true + rmd_start_age(true)); by = START_YEAR-age0
        first_sim = next(START_YEAR+y for y in range(60) if get_rmd_factor(age0+y, by) > 0)
        print("  age now", age0, "true birth", true, "sim birth", by, "true first year", first_true, "sim first year", first_sim, "late", first_sim-first_true)
def zero():
    plan = dict(current_age=80, max_age=95, annual_spending=20000, inflation_rate=0)
    for m in ("normal", "historical", "bootstrap"):
        for name, kw in (("single0", dict(initial_capital=0)), ("list0", dict(holdings=[h("vt",0)])), ("dust", dict(holdings=[h("vt",.004), h("bnd",.004), h("vt",.004,"roth_ira")])), ("single.004", dict(initial_capital=.004))):
            r = sim(**plan, return_model=m, **kw).run(); print("  ", m, name, "ran", getattr(r, "return_model", "n/a"), "initial_rate", r.initial_withdrawal_rate, "success", r.success_rate)
    from eggnest.core import us_retirement as c
    i = SimulationInput(**plan, state="TX", return_model="normal", holdings=[h("vt",0)], n_simulations=100, random_seed=42)
    a = c._assumptions(i); print("   assumptions", a["return_model"], "holdings_based", a["holdings_based"], [x for x in c._caveats(i) if "return model" in x or "Legacy" in x])
    print("   INPUT TEXT:", SimulationInput.model_fields["return_model"].description)
    from eggnest.programs import PROGRAMS
    print("   PROGRAMS TEXT:", [x for p in PROGRAMS for x in p.caveats if "return_model" in x or "bootstrap" in x])
def ret():
    # living paths with nothing invested: the API says median across living paths
    r = sim(tax=no_tax, current_age=60, max_age=62, annual_spending=10, initial_capital=100, pension_annual=0, return_model="normal", expected_return=0.05, return_volatility=0, dividend_yield=0, include_mortality=False, inflation_rate=0).run(); print("  ", r.year_breakdown[0].portfolio_return)
    r = sim(tax=no_tax, current_age=60, max_age=63, annual_spending=99.9, initial_capital=100, return_model="normal", expected_return=0.0, return_volatility=0.3, dividend_yield=0, include_mortality=False, inflation_rate=0)
    x = r.run(); p = r._paths; print("   year2: living 100, with savings", int((p[:,1]>0).sum()), "reported return", x.year_breakdown[1].portfolio_return, "median start", x.year_breakdown[1].portfolio_start)
    y = sim(tax=no_tax, current_age=60, max_age=62, annual_spending=10, pension_annual=10, initial_capital=0, include_mortality=False).run(); print("   nobody invested: reported return", y.year_breakdown[0].portfolio_return)
def billion():
    rng = np.random.default_rng(1)
    funds = ("vt","sp500","bnd","treasury"); accts = ("taxable","roth_ira","roth_401k","traditional_ira","traditional_401k")
    for top in (1e7, 1e8, 1e9, 1e10):
        for years in (1, 10, 30):
            for strat in ("taxable_first",):
                for n in (0, 1, 5, 13):
                    bad = worst = 0; N = 40
                    for _ in range(N):
                        spend = int(rng.integers(int(top/years*50), int(top/years*100)))  # cents
                        total = Decimal(spend*years)/100 + Decimal("0.005")
                        k = dict(current_age=40, max_age=40+years if years > 9 else 50, annual_spending=spend/100, include_mortality=False, inflation_rate=0)
                        if years == 1: k.update(current_age=60, max_age=61)
                        if n == 0: k.update(initial_capital=float(total), return_model="normal", expected_return=0, return_volatility=0, dividend_yield=0)
                        else:
                            ks = [(a, f) for a in ("taxable","traditional_ira","traditional_401k") for f in funds][:n-1] + [("roth_ira", "vt")]; part = (total/n).quantize(Decimal("0.01")); bs = [part]*(n-1); bs.append(total-sum(bs)); k.update(holdings=[h(f, float(b), a) for (a,f), b in zip(ks, bs)], withdrawal_strategy=strat)
                        s = sim(**k)
                        if n:
                            for q in s.tracker.holdings: q.price_growth = np.zeros_like(q.price_growth); q.div_yields = np.zeros_like(q.div_yields)
                        r = s.run()
                        bad += r.success_rate != 1; worst = max(worst, abs(r.median_final_value-.005))
                    if bad: print("   top %.0e years %d %s n=%d: %d of %d exact half cents failed" % (top, years, strat, n, bad, N), flush=True)
    # shortfall
    for top in (1e8, 1e9, 1e10, 1e11):
        bad = 0
        for _ in range(100):
            c = int(rng.integers(int(top*50), int(top*100)))
            # four incomes that add to spending less half a cent
            r = sim(current_age=60, max_age=61, annual_spending=c/100, pension_annual=float(Decimal(c)/100-Decimal("0.005")), initial_capital=0, include_mortality=False).run(); bad += r.success_rate != 1
        print("   shortfall top %.0e: %d of 100 failed" % (top, bad), flush=True)
def same():
    d = {}
    for m in ("bootstrap","block_bootstrap","historical","normal"):
        for name, kw in (("single", dict(initial_capital=5e5)), ("list", dict(holdings=[h("vt",8e5,"traditional_ira"), h("bnd",2e5,"traditional_ira")])), ("mix", dict(holdings=[h("vt",1e5), h("bnd",2e5,"roth_ira"), h("sp500",3e5,"traditional_401k")]))):
            r = sim(tax=flat_tax(0.2) if False else no_tax, current_age=65, max_age=95, annual_spending=40000, return_model=m, **kw).run().model_dump(); r.pop("return_model", None); d[m+name] = r
    import hashlib; print("   hash", hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16])
for n, f in (("uk", uk), ("zero", zero), ("ret", ret), ("same", same)) + ((("rmd", rmd), ("billion", billion)) if which == "head" else ()): section(n, f)
