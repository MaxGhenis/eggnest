cp $RUN/zz.txt app/src/app/simulator/zz.test.tsx
cd app; bun install --frozen-lockfile >/dev/null 2>&1; OUT=$OUT bunx vitest run src/app/simulator/zz.test.tsx 2>&1 | tail -150
cd ../api; python $RUN/t.py
