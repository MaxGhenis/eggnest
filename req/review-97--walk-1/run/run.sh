(cd api; python $RUN/t.py 2>&1)
(cd api; timeout 900 pytest -q tests/test_uk_drawdown_warnings.py tests/test_drawdown_uk.py tests/test_axiom_uk.py tests/test_drawdown_uk_axiom.py 2>&1 | tail -15)
cd app; bun install --frozen-lockfile > $OUT/bun.txt 2>&1; echo "bun $?"
cp $RUN/walk.test.tsx src/app/uk-drawdown/walk.test.tsx
RUNS=$OUT/runs.json bunx vitest run src/app/uk-drawdown/walk.test.tsx 2>&1 | tail -40
rm src/app/uk-drawdown/walk.test.tsx
bunx vitest run src/app/uk-drawdown src/lib/uk-drawdown.test.ts 2>&1 | tail -15
cat $OUT/page.txt
