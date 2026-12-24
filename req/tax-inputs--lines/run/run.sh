cd api
python -m pytest -q -n 4 tests/test_household_year.py tests/test_simulation_correctness.py tests/test_holdings_properties.py 2>&1 | tail -15
ruff check eggnest tests; black --check eggnest tests 2>&1 | tail -3
python - <<'P'
p="eggnest/simulation.py"; s=open(p).read(); a="np.where(estimated_taxes > 0, tax_results[name], 0.0)"; assert s.count(a)==1; open(p,"w").write(s.replace(a,"tax_results[name]"))
P
echo OLD CODE; python -m pytest -q -n 4 tests/test_household_year.py -k "lines" 2>&1 | tail -8
