mkdir -p .github/workflows && cp $RUN/ci.yml .github/workflows/ci.yml   # main's file, which the runner's copy of src lacks
find . -type f \( -path './api/eggnest/*' -o -path './api/tests/*' -o -path './api/main.py' \) -name '*.py' | sort | xargs sha256sum > $OUT/src.sha256
cd api
python -m pytest tests/test_modal_image.py --tb=short -q -rs
python -m pytest tests -q --collect-only 2>/dev/null | tail -1
