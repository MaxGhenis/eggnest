cd api
python - <<'P'
p="eggnest/tax_uk.py"; s=open(p).read()
a="        *(limit for _, limit in non_savings_bands[1:]),\n"
assert s.count(a)==1
open(p,"w").write(s.replace(a,"        basic_limit,\n"))
P
python -m pytest -q -n 4 tests/test_uk_allowance_order.py 2>&1 | tail -5 | tee mut.txt
grep -q "1 failed" mut.txt && grep -q test_a_scottish_order_that_stops mut.txt
