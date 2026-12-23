cd api && cp "$RUN"/test_*.py tests/ && python -m pytest -q --tb=line -rfp tests/test_drawdown_us_policyengine.py -k "false_bands or adds_no_bands"
