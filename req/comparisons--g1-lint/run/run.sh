cd api
black --diff -q .
ruff check . && black --check .
