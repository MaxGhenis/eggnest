import os,sys,numpy as np
sys.path.insert(0,"."); import tests.test_axiom_uk as t
from eggnest import axiom_uk; from eggnest.tax_uk import split_allowance
i=t._random_households(45,1500); s=split_allowance(*i,year=2025,scottish=False); T=sum(s)
sa=axiom_uk._savings_allowance(2025,T)
c=sum(axiom_uk._income_tax_by_kind(2025,*s,sa)); a=t.TestAllowanceOrder.tax(*i,year=2025).income_tax; h=t._least_tax_by_hand(*i,t.RATES_2025)
k=np.argsort(-np.abs(c-a))[:6]
for j in k: print([round(float(x[j]),2) for x in i],"split",[round(float(x[j]),4) for x in s],"T",T[j],"psa",sa[j],"ours",c[j],"axiom",a[j],"hand",h[j])
