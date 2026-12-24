cd api
python $RUN/t.py
python -m pytest -q --no-header -x --co tests/test_second_review.py 2>&1 | tail -3
python -m pytest -q --no-header tests/test_second_review.py tests/test_simulation_jobs.py tests/test_leftover_balances.py tests/test_holdings_order.py tests/test_core_us_retirement.py tests/test_simulation_correctness.py 2>&1 | tail -60
