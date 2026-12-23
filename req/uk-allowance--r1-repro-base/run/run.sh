cd api
cp "$RUN/test_repro.py" tests/test_repro_45.py
python -m pytest -q -s --tb=short tests/test_repro_45.py
