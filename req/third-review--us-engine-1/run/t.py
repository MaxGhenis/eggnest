import json, traceback, itertools, sys, time
from decimal import Decimal as D
from fractions import Fraction as F
import numpy as np
sys.path.insert(0, ".")
from fastapi.testclient import TestClient
import main
from eggnest import holdings as H
from eggnest.models import SimulationInput
from eggnest.simulation import MonteCarloSimulator, run_with_and_without_annuity, compare_to_annuity
from eggnest.core.us_retirement import run_us_retirement
from tests.stand_in_taxes import flat_tax, no_tax
def P(*a): print(*a, flush=True)
def sec(f):
    P("=====", f.__name__)
    t = time.time()
    try: f()
    except Exception: traceback.print_exc(file=sys.stdout)
    P("-- secs", round(time.time() - t, 1))
h = lambda f, b, a="taxable": dict(account_type=a, fund=f, balance=b)
FUNDS = ("vt", "sp500", "bnd", "treasury"); ACC = ("traditional_401k", "traditional_ira", "roth_401k", "roth_ira", "taxable")
MODELS = ("bootstrap", "block_bootstrap", "historical", "normal")
tax = lambda y: flat_tax(y, ordinary=.2, gains=.1, dividends=.1, payroll=.0765)
def sim(t=tax, **k):
    s = MonteCarloSimulator(SimulationInput(**{"state": "TX", "n_simulations": 100, "random_seed": 42, **k}))
    s.tax_calc.calculate_batch_taxes = t; return s

@sec
def below_a_cent():
    for parts in ([h("vt", .004)], [h("vt", .004), h("bnd", .004)]):
        try: SimulationInput(state="TX", current_age=80, annual_spending=1, holdings=parts); P("accepted")
        except Exception as e: P("refused", str(e).splitlines()[:3])
    P(main_client.post("/simulate", json=dict(current_age=80, annual_spending=1, holdings=[h("vt", .004)])).status_code) if False else None

SP = dict(has_spouse=True, spouse=dict(age=78, gender="female", social_security_monthly=900, pension_annual=3000, employment_income=9000, retirement_age=84))
CFG = dict(base={}, nomort=dict(include_mortality=False), spouse=SP, wages=dict(employment_income=30000, retirement_age=85), ss=dict(social_security_monthly=1500),
  life=dict(has_annuity=True, annuity=dict(monthly_payment=2500, annuity_type="life_with_guarantee", guarantee_years=5)),
  fixed=dict(has_annuity=True, annuity=dict(monthly_payment=2500, annuity_type="fixed_period", guarantee_years=5)),
  all=dict(**SP, employment_income=30000, retirement_age=85, has_annuity=True, annuity=dict(monthly_payment=1500, annuity_type="life_only")))
EMPTY = dict(vt=[h("vt", 0)], bnd=[h("bnd", 0)], ira=[h("vt", 0, "traditional_ira")], all20=[h(f, 0, a) for f in FUNDS for a in ACC])

@sec
def zeros():
    n = bad = 0
    for (cn, c), m, (en, e), strat in itertools.product(CFG.items(), MODELS, EMPTY.items(), ("taxable_first", "pro_rata")):
        base = dict(current_age=80, max_age=95, annual_spending=20000, return_model=m, withdrawal_strategy=strat, stock_allocation=.6, stock_index="sp500", bond_index="treasury", **c)
        a = sim(**base, initial_capital=0); b = sim(**base, holdings=e, initial_capital=500000)
        ra, rb = a.run().model_dump(), b.run().model_dump(); n += 1
        d = [k for k in ra if ra[k] != rb[k]] + [k for k in ("_paths", "_failure_year", "_total_taxes", "_total_withdrawn", "_net_withdrawn", "_annuity_paid") if not np.array_equal(getattr(a, k), getattr(b, k))]
        if d: bad += 1; P("DIFF", cn, m, en, d)
    P(n, "compared", bad, "differ")

@sec
def zero_envelope():
    for m in MODELS:
        base = dict(state="TX", current_age=80, max_age=83, annual_spending=20000, pension_annual=9000, n_simulations=100, random_seed=1, return_model=m)
        a, b = (run_us_retirement(SimulationInput(**base, **k)).model_dump() for k in (dict(initial_capital=0), dict(holdings=EMPTY["all20"])))
        P(m, "outputs same", a["outputs"] == b["outputs"], {k: (a["assumptions"].get(k), b["assumptions"].get(k)) for k in {*a["assumptions"], *b["assumptions"]} if a["assumptions"].get(k) != b["assumptions"].get(k)}, "caveats only single", [c for c in a["caveats"] if c not in b["caveats"]], "only empty", [c for c in b["caveats"] if c not in a["caveats"]])

@sec
def one_dollar_plus_empties():
    n = bad = 0
    for (cn, c), m, strat, (f, a, bal) in itertools.product(CFG.items(), MODELS, ("taxable_first", "traditional_first", "roth_first", "pro_rata"), (("vt", "taxable", 1), ("bnd", "traditional_ira", 1), ("treasury", "roth_ira", 1), ("vt", "traditional_401k", 90000), ("sp500", "taxable", 90000))):
        base = dict(current_age=80, max_age=95, annual_spending=20000, return_model=m, withdrawal_strategy=strat, **c)
        x = sim(**base, holdings=[h(f, bal, a)]); y = sim(**base, holdings=[*EMPTY["all20"], h(f, bal, a)])
        rx, ry = x.run().model_dump(), y.run().model_dump(); n += 1
        d = [k for k in rx if rx[k] != ry[k]]
        if d or not np.array_equal(x._failure_year, y._failure_year): bad += 1; (bad < 8) and P("DIFF", cn, m, strat, f, a, bal, d)
    P(n, "compared", bad, "differ")

@sec
def surfaces():
    c = TestClient(main.app)
    base = dict(state="TX", current_age=70, max_age=74, annual_spending=20000, n_simulations=100, random_seed=42, include_mortality=False)
    hs = [h("vt", 50000)]
    def job(path, body):
        j = c.post(path, json=body).json()
        i = j.get("job_id") or j.get("id")
        for _ in range(200):
            s = c.get(f"{path}/{i}").json()
            if s.get("status") in ("completed", "complete", "failed", "error", "succeeded"): return s
            time.sleep(.5)
        return s
    for m in MODELS:
        for nm, p in (("money", dict(holdings=hs)), ("empty", dict(holdings=EMPTY["all20"])), ("single", dict(initial_capital=50000))):
            b = dict(base, return_model=m, **p)
            r = c.post("/simulate", json=b).json()["return_model"]
            ev = [json.loads(l[6:]) for l in c.post("/simulate/stream", json=b).text.splitlines() if l.startswith("data: ")][-1]["result"]["return_model"]
            s = job("/simulate/jobs", b); jr = (s.get("result") or {}).get("return_model", s.get("status"))
            sc = dict(engine="us_retirement", country="USA", inputs=b)
            q = c.post("/core/simulate", json=sc); k = q.json()
            kr = (k.get("outputs", {}).get("us_simulation_result", {}).get("return_model"), k.get("assumptions", {}).get("return_model")) if q.status_code == 200 else (q.status_code, str(k)[:200])
            cj = job("/core/jobs", sc); cr = ((cj.get("result") or {}).get("outputs", {}).get("us_simulation_result", {}).get("return_model"), cj.get("status"))
            P(m, nm, r, ev, jr, kr, cr)
    for path, extra in (("/compare-withdrawal-strategies", {}), ("/compare-states", dict(compare_states=["CA"])), ("/compare-allocations", dict(allocations=[.2, .8])), ("/compare-ss-timing", dict(birth_year=1960, pia_monthly=2000, claiming_ages=[67, 70]))):
        out = {m: c.post(path, json=dict(base_input=dict(base, max_age=80, return_model=m, holdings=hs), **extra)) for m in MODELS}
        P(path, {m: r.status_code for m, r in out.items()}, "same as bootstrap:", {m: out[m].json() == out["bootstrap"].json() for m in MODELS}, "says bootstrap:", "bootstrap" in out["normal"].text, "return_model" in out["normal"].text, out["normal"].text[:400])
    an = dict(base, return_model="normal", has_annuity=True, annuity=dict(monthly_payment=500, annuity_type="life_only"))
    x, y = (c.post("/compare-annuity", json=dict(simulation_input=dict(an, **p))).json() for p in (dict(initial_capital=0), dict(holdings=EMPTY["all20"])))
    P("annuity comparison zero same", x == y, y["simulation_result"]["return_model"], y["comparison_summary"])
    z = c.post("/compare-withdrawal-strategies", json=dict(base_input=dict(base, holdings=EMPTY["all20"]))); P("strategies empty", z.status_code, z.text[:900])
    z = c.post("/compare-historical-cohorts", json=dict(base_input=dict(base, holdings=EMPTY["all20"]))); P("cohort empty", z.status_code, z.text[:300])
    z = c.post("/compare-historical-cohorts", json=dict(base_input=dict(base, initial_capital=0), start_years=[1929, 2000])); P("cohort zero", z.status_code, z.text[:300])
    z = c.post("/simulate", json=dict(base, holdings=[h("vt", .004), h("bnd", .004)])); P("0.004 holding", z.status_code, z.text[:300])

@sec
def half_cent():
    flat = lambda fund, n_simulations, n_years, method="bootstrap", rng=None, **k: (np.zeros((n_simulations, n_years)),) * 2
    real = H.generate_fund_returns
    rnd = np.random.default_rng(0)
    base = dict(current_age=40, max_age=100, inflation_rate=0, include_mortality=False, return_model="normal", return_volatility=0, expected_return=0, dividend_yield=0)
    def both(B, s, n=60, two=False):
        k = dict(base, current_age=100 - n, annual_spending=s)
        a = sim(no_tax, **k, initial_capital=B); a.return_paths = (np.zeros((100, n)),) * 3
        H.generate_fund_returns = flat
        hs = [h("vt", B, "roth_ira")]
        b = sim(no_tax, **k, holdings=hs)
        H.generate_fund_returns = real
        return [(r.success_rate, x._final_values[0], x._paths[0, -2]) for x in (a, b) for r in [x.run()]]
    for B, s in ((992412799.205, 16540213.32), (992412799.20, 16540213.32), (992412799.21, 16540213.32)): P(B, s, both(B, s))
    for total in (1e6, 1e7, 1e8, 3e8, 5e8, 6e8, 7e8, 8e8, 9e8, 1e9):
        fails = [0, 0]; ex = None; N = 40
        for _ in range(N):
            s = round(total / 60 * rnd.uniform(.9, .999), 2); B = float(D(str(s)) * 60 + D("0.005"))
            r = both(B, s)
            for i in (0, 1):
                if r[i][0] == 0: fails[i] += 1; ex = ex or (B, s, r)
        P("total", total, "fails single, holdings of", N, fails, ex)

@sec
def half_cent_growth():
    # 10% price growth, spending constant, exact end within 1e-7 of half a cent
    rnd = np.random.default_rng(1); g = .1; n = 60
    for X in (1e6, 3e6, 1e7, 3e7, 1e8, 1e9):
        worst = 0; fails = 0; ex = None; N = 60; used = 0
        for _ in range(N):
            s = round(X * .1 * rnd.uniform(.95, 1.02), 2)
            def exact(B):
                b = F(B)
                for _ in range(n): b = b * (1 + F(g)) - F(s)
                return b
            B0 = float(sum(F(s) / (1 + F(g)) ** t for t in range(1, n + 1)) + F(5, 1000) / (1 + F(g)) ** n)
            e = float(exact(B0))
            a = sim(no_tax, current_age=40, max_age=100, inflation_rate=0, include_mortality=False, annual_spending=s, initial_capital=B0)
            a.return_paths = (np.full((100, n), g), np.zeros((100, n)), np.zeros((100, n)))
            r = a.run(); end = a._final_values[0]
            if e >= .005 - 1e-9:
                used += 1
                if r.success_rate == 0: fails += 1; ex = ex or (B0, s, "exact end", e, "engine", end)
                else: worst = max(worst, abs(end - e))
        P("start about", X, "exact end at least half a cent:", used, "fail", fails, "worst error among passes", worst, ex)
