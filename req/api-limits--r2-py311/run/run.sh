mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/
git init -q . && git add -A
cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUN/ax.env" || exit 1
set -a; . "$RUN/ax.env"; set +a; export EGGNEST_REQUIRE_AXIOM=1 UV_PROJECT_ENVIRONMENT="$RUNNER_TEMP/v311"
uv sync --frozen --extra dev --python 3.11 || exit 1
P="$RUNNER_TEMP/v311/bin/python"; "$P" -V; "$P" -c "import main; print('app imports')" || exit 1
"$P" -m pytest -q --tb=short -n 4 --dist worksteal tests/test_api_input_limits.py tests/test_money.py tests/test_axiom_uk.py tests/test_axiom_uk_wiring.py tests/test_simulation_uk.py tests/test_simulation_uk_properties.py tests/test_core_uk_retirement.py tests/test_household_calculator.py tests/test_drawdown_bands.py tests/test_drawdown_us.py tests/test_drawdown_us_policyengine.py
