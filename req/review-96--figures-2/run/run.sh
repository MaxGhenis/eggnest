cd api
python $RUN/t.py
cp $RUN/clockx.py .
for y in 2028 2030 2035; do echo "== tests with clock $y"; CLOCKY=$y PYTHONPATH=$PWD timeout 900 pytest -q -p clockx tests/test_agent_household_surfaces.py tests/test_life_events.py tests/test_api_input_limits.py 2>&1 | grep -E "^FAILED|^E  |passed|failed" | cut -c1-300 | head -40; done
true
