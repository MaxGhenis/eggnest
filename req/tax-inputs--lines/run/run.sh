cd api
python -m pytest -q -n 4 tests/test_household_year.py tests/test_simulation_correctness.py tests/test_holdings_properties.py 2>&1 | tail -15
ruff check eggnest tests; black --check eggnest tests 2>&1 | tail -3
black --diff -q tests/test_household_year.py | head -30
