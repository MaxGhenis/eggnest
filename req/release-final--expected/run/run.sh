cd api; bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUNNER_TEMP/env.txt" 2>"$OUT/axiom.txt" || tail -5 "$OUT/axiom.txt"
cat "$RUNNER_TEMP/env.txt"; set -a; . "$RUNNER_TEMP/env.txt"; set +a
python $RUN/t.py
