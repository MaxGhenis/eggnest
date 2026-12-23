cd app && bun install --frozen-lockfile || exit 1
F=src/components/simulator/ResultsPanel; cp $F.tsx /tmp/p.tsx
echo "=== clean"; bunx vitest run $F.test.tsx 2>&1 | tail -8
A='percentile_paths.p50\[0\] !== 0;'; grep -c "$A" $F.tsx
for r in true false 'result.initial_withdrawal_rate !== 0'; do cp /tmp/p.tsx $F.tsx
sed -i "s/const hasStartingPortfolio = .*/const hasStartingPortfolio: boolean = $r;/" $F.tsx; echo "=== $r"; bunx vitest run $F.test.tsx 2>&1 | grep -E "FAIL|Tests"; done
