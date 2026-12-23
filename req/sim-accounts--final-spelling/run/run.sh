git init -q . && git add api app docs   # the spelling test skips outside a git checkout
cd api && python -m pytest tests/test_brand_spelling.py --tb=short -q -rs
