"""Drawn households with $16.8m to $25m of income: bands too narrow to be real."""
import random, multiprocessing as mp
from eggnest.constants import STATE_FIPS
KINDS = ["social_security", "pension_income", "government_pension_income", "earnings", "other_traditional_withdrawals"]
def go(seed):
    from eggnest.drawdown_us import run_us_drawdown_year
    from eggnest.models_us_drawdown import USDrawdownYearInput
    r = random.Random(seed); joint = r.random() < .5; total = r.uniform(16.8e6, 24.8e6)
    src = r.choice(["traditional", "traditional", "roth", "taxable"]); draw = r.choice([5e4, 2e5, r.uniform(1e4, 5e6)])
    left = total - draw; big = r.choice(KINDS[1:4] + ["taxable_interest", "dividends"])
    you = dict(birth_year=r.randint(1935, 1960), social_security=r.choice([0., 3e4]), traditional_balance=9e7, roth_balance=5e7)
    d = dict(state=r.choice(sorted(STATE_FIPS)), you=you, draw_source=src, draw_amount=round(draw, 2), taxable_balance=5e7, taxable_gain_share=r.choice([.3, .5, 1.]), filing_status="married_filing_jointly" if joint else "single")
    if joint: d["spouse"] = dict(birth_year=r.randint(1935, 1960), pension_income=r.choice([0., 2e5]))
    left = round(left - 3e4 - 2e5, 2)
    (d if big in ("taxable_interest", "dividends") else you)[big] = left
    res = run_us_drawdown_year(USDrawdownYearInput.model_validate(d))
    b = res.bands
    return seed, d["state"], src, big, round(draw), joint, len(b), [(x.draw_from, round(x.draw_to - x.draw_from, 1), round(x.to_tax, 3)) for x in b if x.draw_to - x.draw_from < 1000 and not x.jump]
if __name__ == "__main__":
    n = narrow = 0; total = 0
    with mp.Pool(4) as pool:
        for r in pool.imap(go, range(400)):
            n += 1; total += r[6]; narrow += bool(r[7])
            if r[7] or r[6] > 15: print(*r[:7], len(r[7]), r[7][:8], flush=True)
    print("households", n, "with a narrow band", narrow, "bands in all", total)
