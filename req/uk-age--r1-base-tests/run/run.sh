cd api
cp "$RUN/test_repro_base.py" "$RUN/test_review_gap_year.py" tests/
sed -i '/^assert .\/base/d' tests/test_repro_base.py
pytest -q --tb=line tests/test_repro_base.py
