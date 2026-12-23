# The runner's copy has no .github or .git, which two tests read.
mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/
git init -q . && git add -A
cd api
python -c "import eggnest, sys; print(eggnest.__file__, sys.version)"
ruff check .; r=$?
black --check --diff .; b=$?
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUNNER_TEMP/axiom.env" || exit 1
cat "$RUNNER_TEMP/axiom.env"
set -a; . "$RUNNER_TEMP/axiom.env"; EGGNEST_REQUIRE_AXIOM=1; set +a
python -m pytest tests -q -n 4 --dist worksteal --tb=short --durations=10 -rfExs --junitxml="$OUT/junit.xml"; t=$?
echo "ruff $r black $b pytest $t"
[ "$r$b$t" = 000 ]
