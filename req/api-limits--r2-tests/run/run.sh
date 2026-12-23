cd api
python -m pytest tests/test_drawdown_us.py tests/test_drawdown_bands.py tests/test_drawdown_us_policyengine.py tests/test_api_input_limits.py tests/test_drawdown_uk.py -q -n 4 --dist worksteal --tb=short --durations=8 -rfExs
