# The reviewed code, before these fixes, with the new tests: the new tests must fail on it.
cp -R "$RUN/old/." api/
cd api
python -m pytest tests/test_comparison_jobs.py tests/test_simulation_jobs.py -n 4 -q --tb=short -p no:cacheprovider
