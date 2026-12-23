cd api
python -c "import eggnest; print(eggnest.__file__)"
ruff check . ; echo "ruff $?"
black --check --diff . ; echo "black $?"
cp "$RUN/test_review_gap_year.py" tests/test_zz_review_gap_year.py
pytest -q -n 4 --dist worksteal --tb=short tests/test_simulation_uk.py tests/test_simulation_uk_properties.py tests/test_core_uk_retirement.py tests/test_drawdown_uk.py tests/test_state_pension_age.py tests/test_citations.py tests/test_brand_spelling.py tests/test_zz_review_gap_year.py
