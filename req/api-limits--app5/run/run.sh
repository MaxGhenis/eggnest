cd app && bun install --frozen-lockfile || exit 1
bunx vitest run; a=$?; bunx tsc --noEmit; b=$?; bun run lint; c=$?
echo "vitest $a tsc $b lint $c"
[ "$a$b$c" = 000 ]
