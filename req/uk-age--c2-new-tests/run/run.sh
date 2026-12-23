cd api; f=0
for s in 11 12 13 14 15; do HYPOTHESIS_PROFILE=thorough pytest -q -n 4 --dist worksteal --tb=short --hypothesis-seed=$s tests/test_simulation_uk_properties.py || f=1; done
pytest -q -n 4 --tb=short tests/test_simulation_uk_properties.py tests/test_simulation_uk.py tests/test_core_uk_retirement.py || f=1
exit $f
