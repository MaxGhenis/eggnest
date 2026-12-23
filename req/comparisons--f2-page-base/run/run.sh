cd app && bun install --frozen-lockfile && bun run build || exit 1
cp "$RUN/base.spec.ts" e2e/
CI= bunx playwright test e2e/base.spec.ts --project chromium --reporter line
