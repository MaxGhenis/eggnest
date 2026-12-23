cd api
T="python -m pytest tests/test_simulation_correctness.py -n 4 --dist worksteal -q --tb=no -rf -k"
K="TestLifetimeTax or TestEffectiveTaxRate or TestRepeatedRuns or TestEmptyPortfolio or income_continues"
S=eggnest/simulation.py; cp $S /tmp/s.py
m() { cp /tmp/s.py $S; echo "=== $1"; python - "$2" "$3" <<'P'
import sys
f="eggnest/simulation.py"; a,b=sys.argv[1:]; s=open(f).read(); assert s.count(a)==1,(s.count(a),a); open(f,"w").write(s.replace(a,b))
P
$T "$K" | grep -E "^FAILED|passed|failed" | cut -c1-160; }
m "tax floored over the lifetime, not each year" "net_withdrawn = np.maximum(0.0, yearly_withdrawal - yearly_total_tax).sum(
            axis=1
        )" "net_withdrawn = np.maximum(0.0, total_withdrawn - total_taxes)"
m "lifetime tax only with a balance" "total_taxes = yearly_total_tax.sum(axis=1)" "total_taxes = np.where(paths[:, :-1] > 0, yearly_total_tax, 0).sum(axis=1)"
m "rate without dividends" "                cash_received,
" "                cash_received - yearly_dividends[:, year],
"
m "rate without annuity" "                cash_received,
" "                cash_received - yearly_annuity[:, year],
"
m "rate left at zero for wages only" "where=cash_received > 0," "where=(cash_received > 0) & (gross_withdrawal > 0),"
