ROOT=$PWD
cp -r api /tmp/oldapi; cp $RUN/old/*.py /tmp/oldapi/eggnest/
(cd api; python -m uvicorn main:app --port 8000 > $OUT/api.log 2>&1 &)
(cd /tmp/oldapi; PYTHONPATH=/tmp/oldapi python -m uvicorn main:app --port 8001 > $OUT/oldapi.log 2>&1 &)
cd app; bun install --frozen-lockfile > $OUT/bun.txt 2>&1; echo "bun $?"
which google-chrome chromium; PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64 bunx playwright install chromium > $OUT/pw.txt 2>&1; echo "pw $?"
CI=1 bun run build > $OUT/build.txt 2>&1; echo "build $?"
(bun run start --port 5174 > $OUT/web.log 2>&1 &)
for i in $(seq 90); do curl -sf localhost:8000/health >/dev/null && curl -sf localhost:8001/health >/dev/null && curl -sf localhost:5174/life-event >/dev/null && break; sleep 2; done
cp $RUN/walk.mjs ./walk.mjs; timeout 1500 node walk.mjs > $OUT/walk.txt 2>&1; echo "walk $?"
