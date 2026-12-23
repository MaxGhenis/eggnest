"""Bands of drawn households by income range, with a tax tolerance of K times
the float spacing and an income tolerance of half that (K = 0: $2 and $1)."""
import sys, random, multiprocessing as mp
import numpy as np
K = float(sys.argv[1])
KINDS = ["social_security", "pension_income", "government_pension_income", "earnings", "other_traditional_withdrawals"]
BINS = [(1e6, 4.1e6), (4.2e6, 8.3e6), (8.4e6, 16.7e6), (16.8e6, 24.8e6)]
def go(a):
    k, seed = a
    from eggnest import drawdown_us as du
    from eggnest.constants import STATE_FIPS
    from eggnest.models_us_drawdown import USDrawdownYearInput
    def series(e, real=du._band_series):
        if K < 0: return real(e)
        g = float(np.spacing(np.float32(e.medicare_income.max())))
        t, i = max(2.0, K * g), max(1.0, K / 2 * g)
        return [(e.taxes, t), (e.benefits, 15.0), (e.taxable_social_security, i), (e.medicare_income, i)]
    du._band_series = series
    r = random.Random(1000 * k + seed); joint = r.random() < .5; total = r.uniform(*BINS[k])
    src = r.choice(["traditional", "traditional", "roth", "taxable"]); draw = r.choice([5e4, 2e5, r.uniform(1e4, total / 4)])
    big = r.choice(KINDS[1:4] + ["taxable_interest", "dividends"])
    you = dict(birth_year=r.randint(1935, 1960), social_security=r.choice([0., 3e4]), traditional_balance=9e7, roth_balance=5e7)
    d = dict(state=r.choice(sorted(STATE_FIPS)), you=you, draw_source=src, draw_amount=round(draw, 2), taxable_balance=5e7, taxable_gain_share=r.choice([.3, .5, 1.]), filing_status="married_filing_jointly" if joint else "single")
    if joint: d["spouse"] = dict(birth_year=r.randint(1935, 1960), pension_income=r.choice([0., 2e5]))
    (d if big in ("taxable_interest", "dividends") else you)[big] = round(total - draw - 2.3e5, 2)
    b = du.run_us_drawdown_year(USDrawdownYearInput.model_validate(d)).bands
    return k, seed, d["state"], src, big, round(draw), len(b), [(x.draw_from, round(x.draw_to - x.draw_from, 1), round(x.to_tax, 3)) for x in b if x.draw_to - x.draw_from < 1000 and not x.jump]
if __name__ == "__main__":
    n = [[0, 0, 0] for _ in BINS]
    with mp.Pool(4) as pool:
        for r in pool.imap(go, [(k, s) for k in range(4) for s in range(120)]):
            c = n[r[0]]; c[0] += 1; c[1] += bool(r[7]); c[2] += r[6]
            if r[7]: print(*r[:7], len(r[7]), r[7][:6], flush=True)
    for (lo, hi), c in zip(BINS, n): print(f"K={K} income {lo:.3g}-{hi:.3g}: households {c[0]}, with a narrow band {c[1]}, bands {c[2]}")
