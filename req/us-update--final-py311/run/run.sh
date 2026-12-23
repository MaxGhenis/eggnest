mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/
git init -q . && git add -A
cd api
bash scripts/install_axiom.sh "$RUNNER_TEMP/axiom" > "$RUNNER_TEMP/axiom.env" || exit 1
set -a; . "$RUNNER_TEMP/axiom.env"; set +a; export EGGNEST_REQUIRE_AXIOM=1 UV_PROJECT_ENVIRONMENT="$RUNNER_TEMP/v311"
uv sync --frozen --extra dev --python 3.11 || exit 1
P="$RUNNER_TEMP/v311/bin/python"; "$P" -V; "$P" -c "import main; print('app imports')" || exit 1
"$P" -m pytest tests -q -n 4 --dist worksteal --tb=short -rfExs
