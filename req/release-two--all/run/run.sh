cd api
ruff check eggnest tests; black --check eggnest tests 2>&1 | tail -4
python -m pytest -q -n 4 --maxfail=60 tests 2>&1 | tail -90
cd ../app && bun install --frozen-lockfile >/dev/null 2>&1; bunx tsc --noEmit | tail -20; bunx vitest run 2>&1 | tail -40
