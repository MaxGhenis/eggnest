import json, sys
from collections import Counter
a, b = (json.load(open(p)) for p in sys.argv[1:])
assert len(a) == len(b)
C = Counter()
shown = 0
for x, y in zip(a, b):
    assert x[:2] == y[:2]
    same = x[2:] == y[2:]
    hold = bool(x[1]["base_input"].get("holdings"))
    C[(x[0], x[2], y[2], "same" if same else "DIFF", "holdings" if hold else "")] += 1
    if not same and not (hold and y[2] == 422) and shown < 6:
        shown += 1
        print(x, y, sep="\n", end="\n\n")
for k, v in sorted(C.items(), key=str):
    print(v, k)
