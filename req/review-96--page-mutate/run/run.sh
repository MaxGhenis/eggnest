cd app; bun install --frozen-lockfile > $OUT/bun.txt 2>&1
cp -r src /tmp/src
python $RUN/m.py
