mkdir -p "$RUNNER_TEMP/b" "$RUNNER_TEMP/m"; tar xzf "$RUN/base.tar.gz" -C "$RUNNER_TEMP/b"
A=$PWD/api; cp -r "$A/eggnest" "$RUNNER_TEMP/m/"
python - "$RUNNER_TEMP/m/eggnest/simulation.py" <<'P'
import sys
f=sys.argv[1]; t=open(f).read()
a='''            yearly_total_tax[:, year] = estimated_taxes
'''
assert t.count(a)==1
t=t.replace(a,a+'''            yearly_federal_tax[~alive, year] = 0.0
            yearly_state_tax[~alive, year] = 0.0
''')
open(f,"w").write(t)
P
for d in "$RUNNER_TEMP/b/api" "$A" "$RUNNER_TEMP/m"; do echo "##### $d"; (cd "$d"; PYTHONPATH=$d python -W ignore "$RUN/t.py"); done
