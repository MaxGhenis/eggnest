(cd api; bash scripts/install_axiom.sh "$HOME/axiom97" 2>/dev/null) > /tmp/axenv || exit 5
(cd api; ruff check tests/test_uk_drawdown_warnings.py; black --check tests/test_uk_drawdown_warnings.py; pytest -q tests/test_uk_drawdown_warnings.py 2>&1 | tail -4)
(set -a; . /tmp/axenv; set +a; export EGGNEST_REQUIRE_AXIOM=1; cd api; pytest -q tests/test_uk_drawdown_warnings.py 2>&1 | tail -4)
cd app; bun install --frozen-lockfile > $OUT/bun.txt 2>&1; bunx tsc --noEmit; echo "tsc $?"; bunx eslint src/app/uk-drawdown; echo "eslint $?"
bunx vitest run src/app/uk-drawdown 2>&1 | tail -60
