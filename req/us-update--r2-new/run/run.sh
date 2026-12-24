cd api && python -m pytest -q -n 4 tests/test_household_net_income.py -k "PastMedicare" 2>&1 | tail -15
