set -o pipefail
cd api; export PYTHONPATH="$RUN:$PWD"
python $RUN/figs.py
