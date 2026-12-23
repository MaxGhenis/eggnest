nproc
cp -R "$RUN/old" "$RUNNER_TEMP/old"
(cd "$RUNNER_TEMP/old" && UV_PROJECT_ENVIRONMENT="$RUNNER_TEMP/vold" uv sync --frozen --all-extras --no-install-project --python 3.14 >/dev/null 2>&1) || exit 1
rc=0
for i in 1 2; do
  PYTHONPATH="$RUNNER_TEMP/old" timeout 780 "$RUNNER_TEMP/vold/bin/python" "$RUN/t.py" || { echo "old failed $?"; rc=1; }
  timeout 780 python "$RUN/t.py" || { echo "new failed $?"; rc=1; }
done; exit $rc
