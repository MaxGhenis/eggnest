cd api
SRC="$PWD"; H="$(mktemp -d)"; cp "$RUN"/*.py "$H"/
PYTHONPATH="$SRC" python "$H/new.py" || exit 1
cd "$RUN/old/api"
PYTHONPATH="$RUN/old/api" "$SRC/.venv/bin/python" "$H/old.py" || exit 1
cd "$SRC"
python -m venv "$H/v" && "$H/v/bin/pip" -q install modal==1.3.0.post1 && "$H/v/bin/python" "$H/modalcheck.py"
