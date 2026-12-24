cd api && cp "$RUN/test_probe.py" tests/ && python -m pytest tests/test_probe.py -s -q -p no:cacheprovider 2>&1 | grep -v Warning
