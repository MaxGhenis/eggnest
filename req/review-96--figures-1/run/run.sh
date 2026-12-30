cd api
python $RUN/t.py
echo ==== pytest with clock at 2027-01-01
cp $RUN/clock27.py . 
PYTHONPATH=$PWD timeout 1500 pytest -q -p clock27 tests/test_agent_household_surfaces.py tests/test_household_calculator.py tests/test_household_net_income.py tests/test_earnings_grid.py tests/test_life_events.py tests/test_core_us_household_resources.py tests/test_api_input_limits.py -x --maxfail=30 2>&1 | tail -80
true
