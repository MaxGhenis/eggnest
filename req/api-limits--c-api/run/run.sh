cd api && python -m pytest -q -n 4 tests/test_api_input_limits.py tests/test_drawdown_us.py 2>&1 | tail -6
