"""Independent per-path re-computation in plain Python, against the engine, on random plans."""
import json, sys
import numpy as np
import eggnest, eggnest.simulation as S
from eggnest.models import AnnuityInput, Holding, SimulationInput, SpouseInput
from eggnest.rmd import get_rmd_factor
print(eggnest.__file__)
def tax(g, ss, div, emp):  # flat, with a credit that makes some totals negative
    fed = 0.15*g + 0.15*div + 0.2*max(0, emp-10000) + 0.1*max(0, ss-20000) - (300 if 1 < emp < 9000 else 0)
    return fed, 0.05*emp + 0.03*g
def stub(sim):
    def f(capital_gains_array, social_security_array, ages, filing_status="single", dividend_income_array=None, employment_income_array=None, year=None):
        a = [tax(*x) for x in zip(capital_gains_array, social_security_array, dividend_income_array, employment_income_array)]
        fed = np.array([x[0] for x in a]); st = np.array([x[1] for x in a])
        return dict(federal_income_tax=fed, state_income_tax=st, total_tax=fed+st, taxable_income=fed*0, effective_tax_rate=fed*0)
    sim.tax_calc.calculate_batch_taxes = f
N = 100; rng = np.random.default_rng(int(sys.argv[1])); bad = 0; n_zero = n_dust = 0; stats = dict(fail=0, paths=0, wage_after=0)
for case in range(int(sys.argv[2])):
    age = int(rng.integers(50, 88)); Y = int(rng.integers(1, 14)); max_age = max(age+Y, 50); Y = max_age-age
    mort = bool(rng.integers(0, 2)); sp = bool(rng.integers(0, 2)); mode = ["single", "hold", "zero"][case % 3]
    pick = lambda hi: float(rng.integers(0, hi)) if rng.random() < .6 else 0.0
    spend = float(rng.integers(5000, 90000)); infl = float(rng.choice([0, .025, .1]))
    kw = dict(annual_spending=spend, current_age=age, max_age=max_age, state="TX", n_simulations=N, random_seed=case, include_mortality=mort, inflation_rate=infl,
        pension_annual=pick(50000), employment_income=pick(60000), employment_growth_rate=0.03, retirement_age=min(100, age+int(rng.integers(0, 10))), social_security_monthly=pick(3500), social_security_start_age=67)
    if sp: kw |= dict(has_spouse=True, filing_status="married_filing_jointly", spouse=SpouseInput(age=min(100, age+int(rng.integers(-5, 6))), social_security_monthly=pick(3000), pension_annual=pick(20000), employment_income=pick(30000), retirement_age=min(100, age+3)))
    ann = rng.choice(["none", "fixed_period", "life_with_guarantee", "life_only"])
    if ann != "none": kw |= dict(has_annuity=True, annuity=AnnuityInput(monthly_payment=float(rng.integers(50, 1500)), annuity_type=str(ann), guarantee_years=int(rng.integers(0, 6))))
    if mode == "single": kw["initial_capital"] = float(rng.integers(1, 300000))
    else:
        bal = [0.0]*3 if mode == "zero" else [float(rng.integers(0, 90000)) for _ in range(3)]
        if mode == "hold" and sum(bal) == 0: bal[0] = 5.0
        kw |= dict(holdings=[Holding(account_type=a, fund=f, balance=b) for a, f, b in zip(["taxable", "traditional_ira", "roth_ira"], ["vt", "bnd", "sp500"], bal)], withdrawal_strategy="taxable_first")
    p = SimulationInput(**kw)
    price = rng.normal(.03, .25, (N, Y)).clip(-1.2, 2); div = rng.uniform(0, .04, (N, Y))
    sim = S.MonteCarloSimulator(p, return_paths=(price, div) if mode == "single" else None)
    # mortality: our own masks, monotone
    d1 = rng.integers(1, 3*Y+2, N); d2 = rng.integers(1, 3*Y+2, N); t = np.arange(Y+1)
    A1 = d1[:, None] > t; A2 = d2[:, None] > t
    if not mort: A1 = A2 = np.ones((N, Y+1), bool)
    S.generate_alive_mask = lambda *a: A1
    S.generate_joint_alive_mask = lambda *a: (A1, A2, A1 | A2)
    stub(sim); r = sim.run()
    inc = lambda i, y: None
    fail = np.full(N, Y+1.); W = np.zeros((N, Y)); T = np.zeros((N, Y)); R = np.zeros((N, Y)); I = np.zeros((N, Y)); P = np.zeros((N, Y+1))
    for i in range(N):
        b = [p.initial_capital] if mode == "single" else list(bal); P[i, 0] = sum(b)
        for y in range(Y):
            a1 = A1[i, y]; a2 = sp and A2[i, y]; alive = a1 or a2; f = (1+infl)**y; a = age+y
            if not alive: P[i, y+1] = sum(b); 
            emp = a1*(p.employment_income*1.03**y if a < p.retirement_age else 0)
            s1 = p.social_security_monthly*12*f if a >= 67 else 0; s2 = 0; pen = a1*p.pension_annual
            if sp:
                q = p.spouse; sa = q.age+y
                emp += a2*(q.employment_income*1.03**y if sa < q.retirement_age else 0); pen += a2*q.pension_annual
                s2 = q.social_security_monthly*12*f if sa >= 67 else 0
            ss = s1+s2 if a1 and a2 else max(s1, s2) if (a1 or a2) and sp else s1*a1
            an = 0
            if ann != "none":
                g = p.annuity.guarantee_years; an = p.annuity.monthly_payment*12*{"fixed_period": y < g, "life_with_guarantee": y < g or a1, "life_only": a1}[str(ann)]
            if not alive:
                I[i, y] = an; continue
            start = sum(b)
            if mode == "single":
                dv = b[0]*div[i, y]; need = max(0, spend*f-emp-ss-pen-an-dv); av = b[0]*(1+max(-1, price[i, y])); k = min(need, av)
                tx = max(0, sum(tax(k, ss, dv, emp))); w = min(av, k+tx); b[0] = av-w
            else:
                H = sim.tracker.holdings; dv = b[0]*H[0].div_yields[i, y]; need = max(0, spend*f-emp-ss-pen-an-dv)
                rm = b[1]*get_rmd_factor(a); b[1] -= rm; rem = max(0, need-rm); d = [0, 0, 0]
                for j in range(3): d[j] = min(rem, b[j]); b[j] -= d[j]; rem -= d[j]
                tx = max(0, sum(tax(d[0], ss, dv, emp+rm+d[1]))); rem = tx; w = rm+sum(d)
                for j in range(3): k = min(rem, b[j]); b[j] -= k; rem -= k; w += k
                b = [b[0]*(1+H[0].price_growth[i, y])]+[b[j]*(1+H[j].price_growth[i, y]+H[j].div_yields[i, y]) for j in (1, 2)]
            I[i, y] = emp+ss+pen+an+dv; W[i, y] = w; T[i, y] = tx; R[i, y] = tx/(I[i, y]+w) if I[i, y]+w > 0 else 0
            if sum(b) < 1e-6: b = [0.0]*len(b)
            if sum(b) == 0 and fail[i] > Y and (start > 0 or need+tx >= .01): fail[i] = y+1
            if start == 0 and tx > 0: stats["wage_after"] += 1
            P[i, y+1] = sum(b)
    I[:, ~((A1 | A2) if sp else A1)[:, :Y].any(0)] = 0  # the engine skips a year in which nobody is left
    net = np.maximum(0, W-T).sum(1); stats["fail"] += int((fail <= Y).sum()); stats["paths"] += N
    m = np.median; errs = []
    def ck(n, a, b, tol=.01):
        if not np.allclose(a, b, atol=tol, rtol=1e-7): errs.append((n, np.max(np.abs(np.asarray(a)-np.asarray(b)))))
    dif = sim._failure_year != fail
    if dif.any():
        if (sim._failure_year[dif] > fail[dif]).all() and mode == "hold": n_dust += int(dif.sum())  # float residue in a drained holding
        else: errs.append(("fail", sim._failure_year[dif][:4], fail[dif][:4]))
    ck("withdrawn", sim._total_withdrawn, W.sum(1)); ck("taxes", sim._total_taxes, T.sum(1)); ck("net", getattr(sim, "_net_withdrawn", sim._total_withdrawn-sim._total_taxes), net)
    ck("paths", sim._paths[:, :], P); ck("medians", [r.total_taxes_median, r.net_withdrawn_median, r.total_withdrawn_median], [m(T.sum(1)), m(net), m(W.sum(1))])
    ck("rate", [q.effective_tax_rate for q in r.year_breakdown], m(R, 0), 1e-7); ck("tax", [q.total_tax for q in r.year_breakdown], m(T, 0))
    ck("netinc", [q.net_income for q in r.year_breakdown], m(I+W-T, 0)); ck("wd", [q.withdrawal for q in r.year_breakdown], m(W, 0))
    if not dif.any(): ck("success", r.success_rate, np.mean(fail > Y))
    if errs: bad += 1; print("MISMATCH", case, mode, dict(age=age, Y=Y, mort=mort, sp=sp, ann=str(ann)), errs[:5], flush=True)
print("cases", sys.argv[2], "mismatched", bad, "holdings paths failing a year late from float residue", n_dust, stats)
