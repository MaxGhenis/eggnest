cd api && python -c "import eggnest,sys,os;print(eggnest.__file__,sys.version,os.cpu_count())" && python -m pytest -q tests/test_core_uk_retirement.py && echo hi > $OUT/x.txt
