(cd api && python -m pytest -q -s "$RUN/test_order.py" 2>&1 | grep -E "PROBE|passed|failed|Error")
cd app && bun install --frozen-lockfile > /dev/null 2>&1 || exit 1
mkdir -p src/probe; cp "$RUN/probe.test.tsx" src/probe/
bunx vitest run src/probe --disable-console-intercept 2>&1 | grep -v "^$"
