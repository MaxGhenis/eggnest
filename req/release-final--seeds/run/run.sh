cd api; for h in 0 1 2 3 4 5; do PYTHONHASHSEED=$h python $RUN/t.py $h 2>/dev/null | tail -1; done
