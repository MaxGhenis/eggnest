cd api
cp "$RUN/test_simulation_jobs.py" tests/test_simulation_jobs.py
python -m pytest -q --tb=line tests/test_simulation_jobs.py
echo "exit $? (failures expected: base has no heartbeat and never ends a dead worker's job)"
