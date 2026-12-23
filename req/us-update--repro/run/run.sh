cd api
echo "== the unfixed eggnest package on the new PolicyEngine"
mkdir /tmp/b && cp -r "$RUN/base-eggnest" /tmp/b/eggnest && cp -r tests /tmp/b/tests && cp pyproject.toml main.py modal_app.py /tmp/b/
cp -r ../app /tmp/app 2>/dev/null
cd /tmp/b; export PYTHONPATH="$RUN:/tmp/b"
python -c "import eggnest; print(eggnest.__file__); assert eggnest.__file__.startswith(\"/tmp/b\")" || exit 1
python "$RUN/t1.py"
python -m pytest -q --tb=line -n 4 tests/test_household_calculator.py tests/test_drawdown_us_policyengine.py -k "calworks or rule_changes or sole_income or louisiana or medicare_premium_alone or pension_box or published_year"; echo "pytest $? (failures expected: this is the unfixed code)"; exit 0
