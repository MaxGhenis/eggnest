cd api; ruff check .; r=$?; ruff format --diff tests/test_simulation_uk.py | head -40; black --check --diff .; b=$?; echo "ruff $r black $b"; exit $((r+b))
