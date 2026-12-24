cd app && bun install --frozen-lockfile >/dev/null && bunx vitest run src/lib src/app/us-drawdown 2>&1 | tail -25 && bunx tsc --noEmit && bun run lint
