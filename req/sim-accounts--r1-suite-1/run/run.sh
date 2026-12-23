# A git checkout with main's ci.yml, as the spelling and image tests expect.
mkdir -p .github/workflows && cp $RUN/ci.yml .github/workflows/ci.yml && git init -q . && git add api app docs .github
find . -type f \( -path './api/eggnest/*' -o -path './api/tests/*' -o -path './api/main.py' \) -name '*.py' | sort | xargs sha256sum > $OUT/src.sha256
cd api; code=0
echo "== ruff"; ruff check . || code=1
echo "== black"; black --check . || code=1
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > $OUT/axiom.env || code=1
set -a; . $OUT/axiom.env; EGGNEST_REQUIRE_AXIOM=1; set +a
FILES=( $(ls tests/test_*.py | sort | grep -vE 'test_simulation(_correctness|_holdings)?\.py') )
N=${#FILES[@]}; HALF=$(( (N + 1) / 2 ))
if [ 1 = 1 ]; then SET=("${FILES[@]:0:HALF}"); else SET=("${FILES[@]:HALF}"); fi
echo "${#SET[@]} of $N files: ${SET[*]}"
python -m pytest tests -q --collect-only 2>/dev/null | tail -1
python -m pytest "${SET[@]}" -n 2 --dist loadfile --tb=short -q -rs || code=1
exit $code
