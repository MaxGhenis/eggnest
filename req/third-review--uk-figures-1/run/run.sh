set +e
(cd api; python $RUN/t.py) 2>&1 | tee $OUT/t.txt
(cd api; python -m pytest -q tests/test_simulation_uk.py tests/test_simulation_uk_properties.py tests/test_core_uk_retirement.py 2>&1 | tail -15)
cp $RUN/chart.test.tsx.txt app/src/app/uk-simulator/zz-chart.test.tsx
(cd app; bun install --frozen-lockfile >/dev/null 2>&1; bunx vitest run src/app/uk-simulator src/lib/uk-outcome.test.ts src/lib/api-uk.test.ts 2>&1 | tail -150)
exit 0
