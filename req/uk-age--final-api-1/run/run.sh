cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUNNER_TEMP/axiom.env" && set -a && . "$RUNNER_TEMP/axiom.env" && set +a
export EGGNEST_REQUIRE_AXIOM=1
HEAVY=( tests/test_simulation.py tests/test_simulation_correctness.py tests/test_simulation_holdings.py )
FILES=( $(ls tests/test_*.py | sort | grep -vxF -f <(printf "%s
" "${HEAVY[@]}")) )
HALF=$(( (${#FILES[@]} + 1) / 2 ))
ruff check .; r=$?; black --check .; b=$?; echo "ruff $r black $b"
pytest "${FILES[@]:0:HALF}" -n 2 --dist loadfile --tb=short -q -rs; p=$?; exit $((r+b+p))
