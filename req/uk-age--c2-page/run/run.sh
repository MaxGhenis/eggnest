cd app && bun install --frozen-lockfile
bunx vitest run; v=$?
bunx tsc --noEmit; t=$?
bun run lint; l=$?
echo "vitest $v tsc $t lint $l"; exit $((v+t+l))
