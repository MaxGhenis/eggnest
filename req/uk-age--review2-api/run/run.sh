cd api && python "$RUN/dump.py" | grep -E "^[0-9]" > "$OUT/dump.txt"; wc -l "$OUT/dump.txt"
export OUT; cp "$RUN/test_r2.py" tests/test_zz_r2.py && pytest -q --tb=short -s tests/test_zz_r2.py
