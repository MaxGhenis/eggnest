cd app && bun install --frozen-lockfile >/dev/null 2>&1; cp $RUN/review1.test.tsx src/hooks/
bunx vitest run src/hooks/review1.test.tsx
