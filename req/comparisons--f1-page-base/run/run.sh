cd app && bun install --frozen-lockfile && bun run build || exit 1
cp "$RUN/base.spec.ts" e2e/ && bunx playwright install --with-deps chromium > /dev/null 2>&1
CI= bunx playwright test e2e/base.spec.ts --project chromium --reporter line
