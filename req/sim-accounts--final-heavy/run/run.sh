cd api; code=0
for f in tests/test_simulation.py tests/test_simulation_correctness.py tests/test_simulation_holdings.py; do
  echo "== $f"; python -m pytest $f --tb=short -q || code=1
done
exit $code
