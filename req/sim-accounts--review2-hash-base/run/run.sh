cd api; for s in 0 1 2 3; do PYTHONHASHSEED=$s python $RUN/dump.py; done; for i in 1 2 3; do python -c "print({\"sp500\",\"vt\",\"bnd\"})"; done
