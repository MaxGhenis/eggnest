export OUT
cd app && bun install --frozen-lockfile && cp "$RUN/dump.test.ts" src/lib/zz-dump.test.ts
TZ=Europe/London bunx vitest run src/lib/zz-dump.test.ts src/lib/uk-outcome.test.ts src/app/uk-simulator; a=$?
TZ=America/Los_Angeles bunx vitest run src/lib/uk-outcome.test.ts src/app/uk-simulator; b=$?
TZ=Pacific/Auckland bunx vitest run src/lib/uk-outcome.test.ts src/app/uk-simulator; c=$?
echo "$a $b $c"; exit $((a+b+c))
