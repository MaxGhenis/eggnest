# The new tests against the three files as the reviewed patch had them. They should fail.
cp "$RUN"/drawdown_us.py "$RUN"/drawdown_bands.py api/eggnest/ && cp "$RUN"/main.py api/
cd api
python -m pytest tests/test_drawdown_us.py tests/test_drawdown_bands.py tests/test_drawdown_us_policyengine.py tests/test_api_input_limits.py -q -n 4 --dist worksteal --tb=line -rf -k "band_tolerances or one_tolerance or coarse_tolerance or large_draw or first_bands or saved_simulation"
