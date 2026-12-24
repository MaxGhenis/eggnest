cd api
PYTHONPATH="$RUN/old/api" python "$RUN/dump.py" "$OUT/old.json" || exit 1
PYTHONPATH="$PWD" python "$RUN/dump.py" "$OUT/new.json" || exit 1
python "$RUN/compare.py" "$OUT/old.json" "$OUT/new.json"
