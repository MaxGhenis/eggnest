"""Drawn households living on their draw: do the bands at low draws match, and
are there narrow bands of rounding at high ones? Writes every band."""
import json, os, random, multiprocessing as mp
from eggnest.constants import STATE_FIPS
def go(seed):
    from eggnest.drawdown_us import run_us_drawdown_year
    from eggnest.models_us_drawdown import USDrawdownYearInput
    r = random.Random(seed); joint = r.random() < .5
    src = r.choice(["traditional", "traditional", "taxable"]); draw = round(r.uniform(6.8e6, 24.5e6), 2)
    you = dict(birth_year=r.randint(1935, 1960), social_security=r.choice([0., 2e4, 3e4, 4.5e4]), pension_income=r.choice([0., 0., 12e3, 6e4]), traditional_balance=1e8)
    d = dict(state=r.choice(sorted(STATE_FIPS)), you=you, draw_source=src, draw_amount=draw, taxable_balance=1e8, taxable_gain_share=r.choice([.5, 1.]), filing_status="married_filing_jointly" if joint else "single")
    if joint: d["spouse"] = dict(birth_year=r.randint(1935, 1960), social_security=r.choice([0., 15e3]))
    b = run_us_drawdown_year(USDrawdownYearInput.model_validate(d)).bands
    return seed, d, [(x.draw_from, x.draw_to, round(x.to_tax, 4), round(x.to_benefits, 4), round(x.social_security_taxed, 4), bool(x.jump)) for x in b]
if __name__ == "__main__":
    out = []
    with mp.Pool(4) as pool:
        for r in pool.imap(go, range(300)): out.append(r)
    json.dump(out, open(os.environ["OUT"] + "/living.json", "w"))
    print(len(out), sum(len(r[2]) for r in out))
