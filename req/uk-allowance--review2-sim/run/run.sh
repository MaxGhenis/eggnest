cd api
rc=0
python "$RUN/s.py" || rc=1
python "$RUN/m.py" || rc=1
exit $rc
