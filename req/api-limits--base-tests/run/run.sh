cd api
python -c "import eggnest; print(eggnest.__file__)"
cp "$RUN"/test_*.py tests/
# The base has no SimulatedAmount to import, so give that test file a plain float.
sed -i 's/^from eggnest.money import MAX.*/MAX_SIMULATED_AMOUNT = 10**12; SimulatedAmount = float/' tests/test_api_input_limits.py
python -m pytest tests/test_api_input_limits.py tests/test_axiom_uk_wiring.py tests/test_household_calculator.py tests/test_drawdown_us.py tests/test_drawdown_us_policyengine.py -q -n 4 --dist worksteal --tb=line -rfp -k "input_limits or wrong_shape or null_from or two_roles or order_people or tied_dependents or 25_million or false_bands"
