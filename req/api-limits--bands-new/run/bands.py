import time, sys
import numpy as np
import eggnest; print(eggnest.__file__, flush=True)
from eggnest import models_us_drawdown as m
from eggnest.drawdown_us import run_us_drawdown_year
def go(label, **k):
    t=time.time()
    try:
        r=run_us_drawdown_year(m.USDrawdownYearInput.model_validate(k))
        print(label,"bands",len(r.bands),"sweep",len(r.sweep),"next",r.next_1000 and round(r.next_1000.to_tax,4),[(b.draw_from,b.draw_to,round(b.to_tax,4)) for b in r.bands[:8]],round(time.time()-t,1),flush=True)
    except Exception as e: print(label,repr(e)[:300],flush=True)
def tx(p, d=100000., bal=1_000_000., **k): return dict(state=k.pop("state","TX"),you=dict(birth_year=1955,pension_income=p,traditional_balance=bal),draw_amount=d,**k)
for a in sys.argv[1:]:
    p,d,b,st=a.split(","); go(a,**tx(float(p),float(d),float(b),state=st))
