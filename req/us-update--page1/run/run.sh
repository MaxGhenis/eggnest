cd app && bun install --frozen-lockfile >/dev/null 2>&1
bunx tsc --noEmit; t=$?; bun run lint; l=$?
bunx vitest run; v=$?; echo "tsc $t lint $l vitest $v"; exit $((t+l+v))
