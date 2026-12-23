(cd api && uvicorn main:app --port 8000 > "$OUT/api.log" 2>&1 &)
cd app && bun install --frozen-lockfile && bun run build || exit 1
cp "$RUN/look.spec.ts" e2e/
until curl -sf localhost:8000/health; do sleep 1; done
CI= bunx playwright test e2e/look.spec.ts --project chromium --reporter line --workers 2
