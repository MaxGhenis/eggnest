(cd api; bash scripts/install_axiom.sh "$HOME/axiomr2" 2>/dev/null) > /tmp/axenv || exit 5
set -a; . /tmp/axenv; set +a; export EGGNEST_REQUIRE_AXIOM=1
cd api; ruff check .; black --check . && echo black-ok
date -u; cp $RUN/t.py ./_t.py; python _t.py; rm _t.py
pytest -q -n 4 tests/test_axiom_uk.py tests/test_axiom_uk_wiring.py tests/test_core_uk_retirement.py tests/test_drawdown_uk.py tests/test_drawdown_uk_axiom.py tests/test_simulation_uk.py tests/test_simulation_uk_properties.py tests/test_state_pension_age.py tests/test_uk_allowance_order.py tests/test_uk_state_pension.py tests/test_uk_tax_years.py 2>&1 | tail -12
