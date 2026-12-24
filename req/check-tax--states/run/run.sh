mkdir -p "$RUNNER_TEMP/b"; tar xzf "$RUN/base.tar.gz" -C "$RUNNER_TEMP/b"
A=$PWD/api
cd "$RUNNER_TEMP/b/api"; echo BASE; PYTHONPATH=$PWD python "$RUN/st.py" 
cd "$A"; echo HEAD; PYTHONPATH=$A python "$RUN/st.py" sweep
