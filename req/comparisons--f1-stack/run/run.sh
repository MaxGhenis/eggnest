(cd api && uvicorn main:app --port 8000 > "$OUT/api.log" 2>&1 &)
cd app && bun install --frozen-lockfile && bun run build || exit 1
cp "$RUN/stack.spec.ts" e2e/ && bunx playwright install --with-deps chromium > /dev/null 2>&1
until curl -sf localhost:8000/health; do sleep 1; done
CI= bunx playwright test e2e/stack.spec.ts --project chromium --reporter line
