# The two tests that need a git checkout and .github: rebuild both around this copy.
mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/ci.yml
git init -q . && git add -A . 
cd api && pytest -q -rs --tb=short tests/test_modal_image.py tests/test_brand_spelling.py
