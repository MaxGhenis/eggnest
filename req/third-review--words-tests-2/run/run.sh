set +e
cd api; ruff check . | tail -3; python -m black --check . 2>&1 | tail -3
P(){ echo "##### $1"; python -m pytest -q -p no:cacheprovider --no-header $2 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-260 | tail -30; }
P "head surplus+zero" "-n 4 tests/test_surplus_income.py tests/test_zero_savings.py"
cp -r eggnest /tmp/new; for f in $RUN/old/api/eggnest/*.py; do cp $f eggnest/; done
P "old source surplus+zero+halfcent" "-n 4 tests/test_surplus_income.py tests/test_zero_savings.py tests/test_second_review.py::TestHalfACent"
rm -rf eggnest; cp -r /tmp/new eggnest
P "head heavy correctness+holdings" "-n 2 --dist loadfile tests/test_simulation_correctness.py tests/test_simulation_holdings.py"
P "head heavy simulation" "tests/test_simulation.py"
exit 0
