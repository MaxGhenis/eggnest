cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUN/ax.env"
set -a; . "$RUN/ax.env"; set +a; export EGGNEST_REQUIRE_AXIOM=1
python -c "import eggnest; print(eggnest.__file__)"
HEAVY=( tests/test_simulation.py tests/test_simulation_correctness.py tests/test_simulation_holdings.py )
FILES=( $(ls tests/test_*.py | sort | grep -vxF -f <(printf "%s\n" "${HEAVY[@]}")) )
HALF=$(( (${#FILES[@]} + 1) / 2 ))
rc=0; for f in "${HEAVY[@]}"; do python -m pytest "$f" --tb=short -q -rs || rc=1; done; exit $rc
