cd api
python - <<'P'
import re
p="eggnest/household.py"; s=open(p).read(); a="abs(a - b) <= 1"; assert s.count(a)==1
open(p,"w").write(s.replace(a,"a == b"))
P
python -m pytest -q -n 4 tests/test_household_net_income.py -k "PastMedicare" 2>&1 | tail -8
