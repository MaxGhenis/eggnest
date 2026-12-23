cd api
rc=0; nproc
echo "== probe3"; python "$RUN/probe3.py" || rc=1
echo "== probe2"; python "$RUN/probe2.py" || rc=1
exit $rc
