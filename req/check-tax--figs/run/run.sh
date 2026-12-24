mkdir -p "$RUNNER_TEMP/b"; tar xzf "$RUN/base.tar.gz" -C "$RUNNER_TEMP/b"
A=$PWD/api
(cd "$RUNNER_TEMP/b/api" && PYTHONPATH=$PWD python "$RUN/figs.py" "$OUT/old.json") & 
(cd "$A" && PYTHONPATH=$A python "$RUN/figs.py" "$OUT/new.json") & wait
python "$RUN/cmp.py" "$OUT/old.json" "$OUT/new.json"
