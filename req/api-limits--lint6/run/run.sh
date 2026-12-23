cd api
ruff check --diff . ; ruff check .; r=$?
black --check .; b=$?
echo "ruff $r black $b"; [ "$r$b" = 00 ]
