mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/ci.yml   # one test reads it
cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUN/ax.env"
set -a; . "$RUN/ax.env"; set +a; export EGGNEST_REQUIRE_AXIOM=1
python -c "import eggnest; print(eggnest.__file__)"
HEAVY=( tests/test_simulation.py tests/test_simulation_correctness.py tests/test_simulation_holdings.py )
FILES=( $(ls tests/test_*.py | sort | grep -vxF -f <(printf "%s\n" "${HEAVY[@]}")) )
HALF=$(( (${#FILES[@]} + 1) / 2 ))
python -m pytest "${FILES[@]:0:HALF}" -n 2 --dist loadfile --tb=short -q -rs
