cp "$RUN/main.py" api/main.py; cp "$RUN/us-drawdown.ts" app/src/lib/
(cd api && python -m pytest -q -n 4 tests/test_api_input_limits.py -k text_in_place 2>&1 | tail -8)
cd app && bun install --frozen-lockfile >/dev/null && bunx vitest run src/lib/us-drawdown.test.ts 2>&1 | tail -20
