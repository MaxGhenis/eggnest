import json, os, pathlib, sys
p = pathlib.Path("eggnest/holdings.py"); s = p.read_text(); a = "unique_funds = {h.fund for h in holdings}"; assert a in s
# Same code, with the fund order fixed instead of left to Python's set.
import eggnest.holdings as H
src = s.replace(a, "unique_funds = sorted({h.fund for h in holdings}, reverse=%r)" % (os.environ["ORDER"] == "vt")); exec(compile(src, "holdings", "exec"), H.__dict__)
import eggnest.simulation as S; S.create_holdings_tracker = H.create_holdings_tracker
from eggnest.models import SimulationInput
b = json.load(open(os.environ["RUN"] + "/one.json")); b.pop("initial_capital"); b.update(annual_spending=40000, random_seed=42, holdings=[dict(account_type="traditional_ira", fund="vt", balance=800000), dict(account_type="traditional_ira", fund="bnd", balance=200000)])
for st in ("IL", "CA"):
    r = S.MonteCarloSimulator(SimulationInput(**dict(b, state=st))).run(); print(os.environ["ORDER"], "first", st, round(r.success_rate * 100, 1), round(r.median_final_value), round(r.total_taxes_median), flush=True)
