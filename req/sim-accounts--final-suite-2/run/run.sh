set -e
find . -type f \( -path './api/eggnest/*' -o -path './api/tests/*' -o -path './api/main.py' \) -name '*.py' | sort | xargs sha256sum > $OUT/src.sha256
cd api
ruff check .
black --check .
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > $OUT/axiom.env
set -a; . $OUT/axiom.env; EGGNEST_REQUIRE_AXIOM=1; set +a
FILES=( $(ls tests/test_*.py | sort | grep -vE 'test_simulation(_correctness|_holdings)?\.py') )
N=${#FILES[@]}; HALF=$(( (N + 1) / 2 ))
if [ 2 = 1 ]; then SET=("${FILES[@]:0:HALF}"); else SET=("${FILES[@]:HALF}"); fi
echo "${#SET[@]} of $N files: ${SET[*]}"
python -m pytest "${SET[@]}" -n 2 --dist loadfile --tb=short -q
