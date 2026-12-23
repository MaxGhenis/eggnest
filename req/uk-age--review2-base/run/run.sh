cd api && python "$RUN/dump.py" | grep -E "^[0-9]" > "$OUT/dump.txt"; wc -l "$OUT/dump.txt"
