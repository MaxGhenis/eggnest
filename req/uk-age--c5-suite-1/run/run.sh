# Two tests need a git checkout and .github: rebuild both around this copy.
mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/ci.yml
git init -q . && git add -A .
cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUNNER_TEMP/axiom.env" && set -a && . "$RUNNER_TEMP/axiom.env" && set +a
export EGGNEST_REQUIRE_AXIOM=1
HEAVY=( tests/test_simulation.py tests/test_simulation_correctness.py tests/test_simulation_holdings.py )
FILES=( $(ls tests/test_*.py | sort | grep -vxF -f <(printf "%s
" "${HEAVY[@]}")) )
HALF=$(( (${#FILES[@]} + 1) / 2 ))
pytest "${FILES[@]:0:HALF}" -n 2 --dist loadfile --tb=short -q -rs
