find . -type f \( -path './api/eggnest/*' -o -path './api/tests/*' -o -path './api/main.py' \) -name '*.py' | sort | xargs sha256sum > $OUT/src.sha256
cd api; code=0
for f in tests/test_simulation.py tests/test_simulation_correctness.py tests/test_simulation_holdings.py; do
  echo "== $f"; python -m pytest $f --tb=short -q || code=1
done
exit $code
