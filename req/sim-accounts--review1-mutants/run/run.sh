cd api
T="python -m pytest tests/test_simulation_correctness.py -n 4 --dist worksteal -q --tb=no -k"
K="TestLifetimeTax or TestEffectiveTaxRate or TestRepeatedRuns or TestEmptyPortfolio or income_continues"
cp eggnest/simulation.py /tmp/s.py; cp eggnest/holdings.py /tmp/h.py
m() { cp /tmp/s.py eggnest/simulation.py; cp /tmp/h.py eggnest/holdings.py; echo "=== $1"; python - "$2" "$3" "$4" <<'P'
import sys
f,a,b=sys.argv[1:]; s=open(f).read(); assert s.count(a)==1,(s.count(a),a); open(f,"w").write(s.replace(a,b))
P
$T "$K" | grep -E "FAILED|passed|failed|error" ; }
S=eggnest/simulation.py
echo "=== clean"; $T "$K" | tail -1
m "no floor on net" $S "np.maximum(0.0, yearly_withdrawal - yearly_total_tax).sum(" "(yearly_withdrawal - yearly_total_tax).sum("
m "no rng reset" $S "        self._rng.bit_generator.state = self._rng_state
" ""
m "no tracker reset" $S "            self.tracker.reset()
" ""
m "need ignores tax" $S "needed = net_need + estimated_taxes > 0" "needed = net_need > 0"
m "zero never fails" $S "((current_value > 0) | needed)" "(current_value > 0)"
m "zero always fails" $S "((current_value > 0) | needed)" "True"
m "rate denominator drops withdrawals" $S "                cash_received,
" "                cash_received - gross_withdrawal,
"
m "rate is ratio of medians" $S "float(np.median(yearly_tax_rate[:, year]))" "total_tax / (total_income + withdrawal) if total_income + withdrawal else 0"
m "skip when nobody has a balance" $S "if not np.any(alive):" "if not np.any(alive & (current_value > 0)):"
