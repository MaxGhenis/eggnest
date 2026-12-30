import numpy as np
from eggnest.holdings import HoldingsTracker
from eggnest.models import Holding
from eggnest.returns import *
from eggnest.mortality import calculate_survival_curve
h=[Holding(account_type="taxable",fund="vt",balance=5e5),Holding(account_type="taxable",fund="bnd",balance=5e5)]
t=HoldingsTracker(h,1000,30,rng=np.random.default_rng(1))
def years(fund,arr):
    p=t._fund_returns[fund][0]; return np.array([[int(np.argmin(abs(arr-x))) for x in r] for r in p])
v=years("vt",VT_PRICE_ARRAY); b=years("bnd",BND_PRICE_ARRAY)
print("holdings: share of simulated years where VT and BND come from the same calendar year", (v==b).mean(), "(1/17=%.3f)"%(1/17))
rng=np.random.default_rng(1)
# single savings figure: recover both parts from a 50/50 blend's yields
p,s,bd=generate_blended_returns(1000,30,stock_allocation=.5,rng=rng)
pair={(round(a*.5,9),round(c*.5,9)) for a,c in zip(VT_DIVIDEND_ARRAY,BND_DIVIDEND_ARRAY)}
print("single figure: all yields paired to one year", all((round(a,9),round(c,9)) in pair for a,c in zip(s.ravel(),bd.ravel())))
t=HoldingsTracker([Holding(account_type="taxable",fund="sp500",balance=5e5)],1000,30,rng=np.random.default_rng(1))
print("sp500 holding: distinct years drawn", len(np.unique(t._fund_returns["sp500"][0])), "of", len(SP500_PRICE_ARRAY))
for g in ("male","female"):
    c=calculate_survival_curve(65,119,g); print(g,"LE",round(sum(c[1:]),2),{a:round(c[a-65],3) for a in (75,85,95)})
