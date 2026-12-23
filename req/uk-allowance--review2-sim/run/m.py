import pathlib,subprocess,sys
p=pathlib.Path("eggnest/tax_uk.py"); src=p.read_text()
M={"none":("",""),
"labour supply on":("    labour_supply=LabourSupplyParams(enabled=False),\n",""),
"PSA on non-savings only":("_savings_allowance(taxable, basic_limit, higher_limit),\n        second","_savings_allowance(first, basic_limit, higher_limit),\n        second"),
"no dividend nil":('second + params["dividend_allowance"], taxable','second, taxable'),
"employment net":("employment_income=employment,","employment_income=employment * 0.999,"),
"gap savings dropped":("gaps = [0.0, savings, savings_allowance]","gaps = [0.0, savings_allowance]"),
"gap SA dropped":("gaps = [0.0, savings, savings_allowance]","gaps = [0.0, savings]"),
"nil line dropped":("        taxable - dividend_nil,\n",""),
"basic-nil dropped":("        basic_limit - dividend_nil,\n",""),
"scottish lines dropped":("*(limit for _, limit in non_savings_bands[1:]),","basic_limit,"),
"start 2028":("_NON_SAVINGS_FIRST_FROM = 2027","_NON_SAVINGS_FIRST_FROM = 2028"),
"scottish flag lost":('scottish=inputs.region == "Scotland"','scottish=False'),
"higher PSA 0":("_SAVINGS_ALLOWANCE_HIGHER_RATE = 500.0","_SAVINGS_ALLOWANCE_HIGHER_RATE = 0.0"),
"no income guard on taxable":("reform_taxable_income\")","reform_total_income\")")}
rc=0
for k,(a,b) in M.items():
    if a and src.count(a)!=1: print(k,"COUNT",src.count(a)); rc=1; continue
    p.write_text(src.replace(a,b) if a else src)
    r=subprocess.run("python -m pytest tests/test_uk_allowance_order.py -n 4 -q --tb=no -p no:cacheprovider".split(),capture_output=True,text=True); print(k,"=>",r.stdout.strip().splitlines()[-1],flush=True)
p.write_text(src); sys.exit(rc)
