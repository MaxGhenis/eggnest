cd api; cp $RUN/test_review1.py tests/
python -m pytest tests/test_review1.py -q -s -p no:cacheprovider 2>&1 | tail -120; code=${PIPESTATUS[0]}
rm tests/test_review1.py
echo "== mutants against the repo's own tests"
T="tests/test_comparison_jobs.py tests/test_simulation_jobs.py tests/test_modal_app.py tests/test_ss_timing_api.py tests/test_allocation_api.py tests/test_state_comparison.py"
mut(){ cp $2 /tmp/o; python - "$2" "$3" "$4" <<'P'
import sys;f,a,b=sys.argv[1:];s=open(f).read();assert a in s,"CANNOT APPLY";open(f,"w").write(s.replace(a,b,1))
P
echo "$1: $(python -m pytest $T -n 4 -q --tb=no -p no:cacheprovider 2>&1 | tail -1)"; cp /tmp/o $2; }
mut "no submit lock" eggnest/comparison_jobs.py "        with self._submit_lock:" "        if True:"
mut "lost job not re-read" eggnest/simulation_jobs.py "    snapshot = store.get(key) or snapshot
    error" "    error"
mut "recent never ages" eggnest/comparison_jobs.py "            <= self._ttl_seconds" "            <= 10**9"
mut "options not validated" eggnest/comparison_jobs.py "SimulationInput.model_validate(params.model_dump())" "params"
exit $code
