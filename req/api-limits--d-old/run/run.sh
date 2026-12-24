cp "$RUN/main.py" api/main.py; cd api && python -m pytest -q -n 4 tests/test_api_input_limits.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-170
