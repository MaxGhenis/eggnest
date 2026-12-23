"""Every state's bands at high incomes: how many the cap still leaves."""
import sys, multiprocessing as mp
from eggnest.constants import STATE_FIPS
def go(a):
    from eggnest.drawdown_us import run_us_drawdown_year
    from eggnest.models_us_drawdown import USDrawdownYearInput
    st, pension, draw = a
    r = run_us_drawdown_year(USDrawdownYearInput.model_validate(dict(state=st, you=dict(birth_year=1955, pension_income=pension, traditional_balance=2 * draw + 1e6), draw_amount=draw)))
    return a, [(b.draw_from, b.draw_to, round(b.to_tax, 4), bool(b.jump)) for b in r.bands]
if __name__ == "__main__":
    cases = [(s, p, d) for p, d in ((24.9e6, 1e5), (10e6, 1e5), (5e6, 20e6), (1e6, 1e5)) for s in sorted(STATE_FIPS)]
    with mp.Pool(4) as pool:
        for (s, p, d), bands in pool.imap(go, cases):
            print(s, int(p), int(d), len(bands), "jumps", sum(b[3] for b in bands), bands if 1 < len(bands) and p > 2e6 else "", flush=True)
