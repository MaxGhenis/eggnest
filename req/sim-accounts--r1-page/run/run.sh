find app/src app/e2e -type f | sort | xargs sha256sum > $OUT/src.sha256
cd app && bun install --frozen-lockfile || exit 1
code=0
echo "== tsc"; bunx tsc --noEmit || code=1
echo "== lint"; bun run lint || code=1
echo "== vitest"; bunx vitest run || code=1
exit $code
