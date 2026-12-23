cd api
black --diff -q . ; ruff check .
T="python -m pytest tests/test_simulation_correctness.py -n 4 --dist worksteal -q --tb=line -k"
K="TestLifetimeTax or TestEffectiveTaxRate or TestRepeatedRuns or TestEmptyPortfolio or income_continues"
S=eggnest/simulation.py; cp $S /tmp/s.py
m() { cp /tmp/s.py $S; echo "=== $1"; python - "$2" "$3" <<'P'
import sys
f="eggnest/simulation.py"; a,b=sys.argv[1:]; s=open(f).read(); assert s.count(a)==1,(s.count(a),a); open(f,"w").write(s.replace(a,b))
P
$T "$K" | grep -E "^FAILED|^E |Error|passed|failed" ; }
echo "=== clean"; $T "$K" | tail -1
N="needed = net_need + estimated_taxes >= 0.01"
m "need above zero, as reviewed" "$N" "needed = net_need + estimated_taxes > 0"
m "need from one dollar" "$N" "needed = net_need + estimated_taxes >= 1"
m "need ignores tax" "$N" "needed = net_need >= 0.01"
m "rate is ratio of medians" "float(np.median(yearly_tax_rate[:, year]))" "total_tax / (total_income + withdrawal) if total_income + withdrawal else 0"
