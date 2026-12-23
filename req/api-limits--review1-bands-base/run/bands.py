"""Bands of retirees living on large draws, and how far a band's line strays from the engine's tax."""
import json, os, random, multiprocessing as mp
from eggnest.constants import STATE_FIPS
def go(a):
    import numpy as np
    from eggnest.drawdown_us import default_engine, run_us_drawdown_year
    from eggnest.models_us_drawdown import USDrawdownYearInput
    st, src, draw, ss, other = a
    i = USDrawdownYearInput.model_validate(dict(state=st, you=dict(birth_year=1955, social_security=ss, pension_income=other, traditional_balance=1e8, roth_balance=1e8), taxable_balance=1e8, taxable_gain_share=1.0, draw_source=src, draw_amount=draw))
    r = run_us_drawdown_year(i); B = r.bands
    edges = sorted({b.draw_from for b in B} | {b.draw_to for b in B}); g = random.Random(1); top = edges[-1]
    pts = [round(g.uniform(0, top), 2) for _ in range(60)] + [round(b.draw_from + f * (b.draw_to - b.draw_from), 2) for b in B[:80] for f in (.25, .5, .75)]
    d = np.unique(np.array(edges + pts)); x = default_engine().evaluate(i, d); tax = dict(zip(d.tolist(), np.asarray(x.taxes, float).tolist()))
    worst = (0, None)
    for p in d.tolist():
        for b in B:
            if b.draw_from < p < b.draw_to and not b.jump:
                m = tax[p] - tax[b.draw_from] - b.to_tax * (p - b.draw_from)
                if abs(m) > abs(worst[0]): worst = (round(m, 2), p)
                break
    return a, worst, [(b.draw_from, b.draw_to, round(b.to_tax, 4), round(b.to_benefits, 4), round(b.social_security_taxed, 4), bool(b.jump)) for b in B]
if __name__ == "__main__":
    S = sorted(STATE_FIPS); C = [(s, "traditional", d, 3e4, 0.) for d in (7e6, 19.9e6) for s in S] + [(s, "taxable", 9e6, 3e4, 0.) for s in S[::3]] + [(s, "traditional", 1e5, 3e4, o) for o in (8.5e6, 17e6) for s in S[::3]]
    out = []
    with mp.Pool(4) as pool:
        for r in pool.imap(go, C):
            out.append(r); print(r[0], "bands", len(r[2]), "worst miss", r[1], flush=True)
    json.dump(out, open(os.environ["OUT"] + "/bands.json", "w"))
