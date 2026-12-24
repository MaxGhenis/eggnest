cd app && bun install --frozen-lockfile > /dev/null 2>&1 || exit 1
mkdir -p src/probe; cp "$RUN/probe.test.tsx" src/probe/
bunx vitest run src/probe --disable-console-intercept 2>&1 | grep -v "^$"
rm -r src/probe
echo "=== merged with 53"
cd .. && patch -p1 < "$RUN/merge53.patch" && cd app
bunx vitest run 2>&1 | tail -60
bunx tsc --noEmit; echo "tsc $?"
bun run lint; echo "lint $?"
sed -i 's/selectedCompareStates: \[\], birthYear/stateComparisonOptions: [], ssTimingOptions: [], allocationOptions: [], selectedCompareStates: [], birthYear/' src/components/simulator/ResultsPanel.test.tsx
echo "=== merged, stand-in completed"; bunx vitest run 2>&1 | tail -8; bunx tsc --noEmit; echo "tsc $?"
