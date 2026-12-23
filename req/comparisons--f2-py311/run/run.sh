mkdir -p .github/workflows && cp "$RUN/ci.yml" .github/workflows/ci.yml
cd api
export UV_PROJECT_ENVIRONMENT="$RUNNER_TEMP/v311"
uv sync --frozen --python 3.11 && "$UV_PROJECT_ENVIRONMENT/bin/python" -c "import sys, main, eggnest.comparison_jobs; print(sys.version)" || exit 1
uv sync --frozen --extra dev --python 3.11
"$UV_PROJECT_ENVIRONMENT/bin/python" -m pytest -q --tb=short -n 2 --dist loadfile tests/test_comparison_jobs.py tests/test_simulation_jobs.py tests/test_modal_app.py tests/test_modal_image.py tests/test_state_comparison.py tests/test_ss_timing_api.py tests/test_allocation_api.py
