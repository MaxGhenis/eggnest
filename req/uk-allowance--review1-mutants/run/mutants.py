import subprocess, pathlib
p=pathlib.Path("eggnest/tax_uk.py"); src=p.read_text()
M={
 "none":("",""),
 "labour supply on":("LabourSupplyParams(enabled=False)","LabourSupplyParams()"),
 "s25(3A) from 2028":("_NON_SAVINGS_FIRST_FROM = 2027","_NON_SAVINGS_FIRST_FROM = 2028"),
 "s25(3A) from 2026":("_NON_SAVINGS_FIRST_FROM = 2027","_NON_SAVINGS_FIRST_FROM = 2026"),
 "scottish bands dropped in choice":('params["scottish_brackets"] if scottish else params["uk_brackets"]','params["uk_brackets"]'),
 "no savings gap":("gaps = [0.0, savings, savings_allowance]","gaps = [0.0, savings_allowance]"),
 "no allowance gap":("gaps = [0.0, savings, savings_allowance]","gaps = [0.0, savings]"),
 "no zero gap":("gaps = [0.0, savings, savings_allowance]","gaps = [savings, savings_allowance]"),
 "no nil-rate second":("        taxable - dividend_nil,\n",""),
 "no basic-nil second":("        basic_limit - dividend_nil,\n",""),
 "no higher-nil second":("        higher_limit - dividend_nil,\n",""),
 "no basic-SA first":("        basic_limit - savings_allowance,\n",""),
 "no higher-SA first":("        higher_limit - savings_allowance,\n",""),
 "SA ignores nil-rated income":("taxable > basic_limit + _TAX_NOISE","taxable > basic_limit + 1500"),
 "nil rate on top slice":("free_dividends = np.minimum(second + params[\"dividend_allowance\"], taxable)","free_dividends = np.minimum(second + 0*params[\"dividend_allowance\"], taxable)"),
 "engine told London":("region=np.full(n, inputs.region)","region=np.full(n, 'London')"),
 "latest year unclipped rest":("_income_tax_parameters(min(inputs.year, LATEST_PARAMETER_YEAR))","_income_tax_parameters(2025)"),
}
for k,(a,b) in M.items():
    assert not a or src.count(a)==1,(k,src.count(a))
    p.write_text(src.replace(a,b) if a else src)
    r=subprocess.run("python -m pytest tests/test_uk_allowance_order.py -n 4 -q --tb=no -p no:cacheprovider".split(),capture_output=True,text=True)
    print(k,"=>",r.stdout.strip().splitlines()[-1],flush=True)
p.write_text(src)
