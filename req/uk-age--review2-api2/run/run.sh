export OUT RUN
cd api && python "$RUN/compare.py" | tail -9 | tee "$OUT/compare.txt"
cp "$RUN/test_r3.py" tests/test_zz_r3.py; cp "$RUN/test_zz_kill.py" tests/
pytest -q --tb=short -s tests/test_zz_r3.py tests/test_zz_kill.py
