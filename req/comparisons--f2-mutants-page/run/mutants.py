import pathlib, subprocess, sys
A, H, P = "src/lib/api.ts", "src/hooks/useComparisonRun.ts", "src/components/simulator/ComparisonPanel.tsx"
T = "src/lib/api-comparisons.test.ts src/hooks/useComparisons.test.tsx src/components/simulator/ComparisonPanel.test.tsx"
MUT = [
    ("none", None, "", ""),
    ("partial treated as an error", A, "  if (status.result) return status.result;", '  if (status.result && status.status === "succeeded") return status.result;'),
    ("older API's 404 passed on", A, '      throw new ApiError(\n        "Comparisons aren\'t available', '      throw error; throw new ApiError(\n        "Comparisons aren\'t available'),
    ("rows not passed on while running", A, "    onUpdate?.(status);\n  }\n", "  }\n"),
    ("never gives up", A, "const COMPARISON_MAX_WAIT_MS = 35 * 60_000", "const COMPARISON_MAX_WAIT_MS = 1e12"),
    ("gives up after 5 minutes", A, "const COMPARISON_MAX_WAIT_MS = 35 * 60_000", "const COMPARISON_MAX_WAIT_MS = 5 * 60_000"),
    ("cancelled run writes over its successor", H, "      if (!signal.aborted) {", "      if (true) {"),
    ("inputs change, polling goes on", H, "  useEffect(() => () => controllerRef.current?.abort(), [fingerprint]);", "  useEffect(() => () => {}, [fingerprint]);"),
    ("stale rows shown", H, "run?.fingerprint === fingerprint ? run : null", "run"),
    ("cancelled run stays 'running'", H, "previous.isRunning ? null : previous", "previous.isRunning ? previous : previous"),
    ("highest shown while running", P, "const hasEnded = !isComparingAllocations && !error;", "const hasEnded = true;"),
    ("failed options not named", P, "{!error && failed.length > 0 && (", "{false && ("),
    ("internal error names shown", P, 'reason.startsWith("Internal error")', "false"),
    ("error not shown", P, "      {error && (", "      {false && ("),
]
MUT = [m for m in MUT if m[0].startswith(('none', 'cancelled run writes'))]
rc = 0
for name, f, a, b in MUT:
    if f:
        src = pathlib.Path(f).read_text()
        if src.count(a) != 1: print("CANNOT APPLY", name, src.count(a)); rc = 1; continue
        pathlib.Path(f).write_text(src.replace(a, b))
    r = subprocess.run(["bunx", "vitest", "run", *T.split()], capture_output=True, text=True)
    survived = (r.returncode == 0) == bool(f); rc |= survived
    print("SURVIVED" if survived and f else "ok      ", name, "=>", " ".join(x.strip() for x in r.stdout.splitlines() if "passed" in x or "failed" in x), flush=True)
    if f: pathlib.Path(f).write_text(src)
sys.exit(rc)
