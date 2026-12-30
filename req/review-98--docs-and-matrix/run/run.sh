set +e
ROOT=$PWD
echo "### holdings draws"; (cd api; python $RUN/t.py)
echo "### PR's own tests"; (cd api; python -m pytest -q -p no:cacheprovider tests/test_docs_results.py 2>&1 | tail -5)
echo "### matrix"
(cd app; bun install --frozen-lockfile >/dev/null 2>&1; cp $RUN/matrix.test.tsx "src/app/(marketing)/thesis/matrix.test.tsx"; bunx vitest run matrix 2>&1 | grep -v '^$' | tail -60)
echo "### docs build"
unset PYTHONPATH
uv venv -q /tmp/d --python 3.12; uv pip install -q --python /tmp/d/bin/python mystmd jupyter ipykernel matplotlib numpy
export PATH=/tmp/d/bin:$PATH; node --version; myst --version
one(){ cd $ROOT/docs; rm -rf _build; timeout 900 myst build --execute $2 > $OUT/myst-$1.txt 2>&1; echo "$1 [$2] exit=$?"; grep -i -E 'error|exception|⛔|warn|halt' $OUT/myst-$1.txt | head -12
python - <<'P'
import glob
for f in glob.glob('_build/site/content/*.json'):
    s=open(f).read(); print(f, len(s), 'rmd figure' , '12,195' in s, 'ImportError/ModuleNotFound' , 'ModuleNotFoundError' in s or 'ImportError' in s)
P
}
one good "--site"
mv $ROOT/api/eggnest/rmd.py $ROOT/api/eggnest/rmd_gone.py
(cd $ROOT/docs; python eggnest_results.py; echo "script alone, module missing: exit=$?")
one broken "--site"
one broken-ci "--site --ci"
one broken-strict "--site --strict"
one broken-html "--html"
mv $ROOT/api/eggnest/rmd_gone.py $ROOT/api/eggnest/rmd.py
one good-strict "--site --strict"
