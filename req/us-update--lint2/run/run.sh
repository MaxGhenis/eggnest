cd api; ruff check .; r=$?; black --check --diff .; b=$?; echo "ruff $r black $b"; exit $((r+b))
