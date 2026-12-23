cd api
ruff check .
black --diff . > $OUT/black.diff
black . 
cp tests/test_simulation_correctness.py $OUT/
python -m pytest tests/test_simulation_correctness.py --tb=short -q
