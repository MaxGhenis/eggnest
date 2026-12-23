cd app && bun install --frozen-lockfile > /dev/null || exit 1
python "$RUN/mutants.py"
