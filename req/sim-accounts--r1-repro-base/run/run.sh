cd api
cp $RUN/new_tests.py tests/test_simulation_correctness.py
python -m pytest tests/test_simulation_correctness.py --tb=line -q -rfE
