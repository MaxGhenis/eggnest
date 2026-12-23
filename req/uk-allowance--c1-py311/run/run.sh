cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUN/ax.env"
set -a; . "$RUN/ax.env"; set +a; export EGGNEST_REQUIRE_AXIOM=1 UV_PROJECT_ENVIRONMENT="$RUNNER_TEMP/v311"
uv sync --frozen --extra dev --python 3.11
"$RUNNER_TEMP/v311/bin/python" -V
"$RUNNER_TEMP/v311/bin/python" -m pytest -q --tb=short -n 2 --dist loadfile tests/test_uk_allowance_order.py tests/test_axiom_uk.py tests/test_axiom_uk_wiring.py tests/test_drawdown_uk_axiom.py tests/test_simulation_uk.py tests/test_simulation_uk_properties.py tests/test_core_uk_retirement.py
