cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUN/ax.env"
set -a; . "$RUN/ax.env"; set +a; export EGGNEST_REQUIRE_AXIOM=1
python -c "import eggnest; print(eggnest.__file__)"
rc=0
echo "== lint"; ruff check . || rc=1; black --check --diff . 2>&1 | tee "$OUT/black.diff" | head -80; black -q --check . || rc=1
echo "== repro"; cp "$RUN/test_repro.py" /tmp/test_repro_45.py; python -m pytest -q -s --tb=short -p no:cacheprovider /tmp/test_repro_45.py || rc=1
echo "== new tests"; python -m pytest -q --tb=short --durations=5 tests/test_uk_allowance_order.py || rc=1
echo "== parity"; python scripts/uk_engine_parity.py --output "$OUT/parity.md" | grep -v "| match |" ; [ ${PIPESTATUS[0]} = 0 ] || rc=1
echo "== axiom tests"; python -m pytest -q --tb=short -n 4 --dist worksteal tests/test_axiom_uk.py tests/test_axiom_uk_wiring.py tests/test_drawdown_uk_axiom.py tests/test_simulation_uk.py tests/test_core_uk_retirement.py || rc=1
exit $rc
