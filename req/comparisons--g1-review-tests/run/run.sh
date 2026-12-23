cd api; cp "$RUN/test_review1.py" tests/
python -m pytest tests/test_review1.py -q -s -p no:cacheprovider
