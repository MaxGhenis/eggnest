import pathlib, subprocess, sys
sys.path.insert(0, ".")
from eggnest.tax_uk import _income_tax_parameters as P
for y in range(2025, 2030):
    p = P(y)
    print(y, p["personal_allowance"], p["pa_taper_threshold"], p["pa_taper_rate"],
          [(b["rate"], b["threshold"]) for b in p["uk_brackets"]],
          p["dividend_basic_rate"], p["dividend_higher_rate"], p["dividend_additional_rate"], flush=True)
p = pathlib.Path("eggnest/tax_uk.py"); src = p.read_text()
LAST = "_income_tax_parameters(min(inputs.year, LATEST_PARAMETER_YEAR))"
SPLIT = "_income_tax_parameters(min(year, LATEST_PARAMETER_YEAR))"
TIE = """ | (
            (tax < best_tax + _TAX_NOISE) & (first < best_first - _TAX_NOISE)
        )"""
M = {
    "none": ("", ""),
    "charge at 2025 limits (the review's)": (LAST, "_income_tax_parameters(2025)"),
    "charge at limits up to 2028": (LAST, "_income_tax_parameters(min(inputs.year, 2028))"),
    "charge at limits up to 2027": (LAST, "_income_tax_parameters(min(inputs.year, 2027))"),
    "charge at 2029 limits always": (LAST, "_income_tax_parameters(2029)"),
    "charge year not clipped": (LAST, "_income_tax_parameters(inputs.year)"),
    "split at 2025 limits": (SPLIT, "_income_tax_parameters(2025)"),
    "split at limits up to 2028": (SPLIT, "_income_tax_parameters(min(year, 2028))"),
    "engine at rates up to 2028": ("year=min(inputs.year, LATEST_PARAMETER_YEAR)", "year=min(inputs.year, 2028)"),
    "no tie rule": (TIE, ""),
    "tie rule reversed": ("(first < best_first - _TAX_NOISE)", "(first > best_first + _TAX_NOISE)"),
}
rc = 0
for k, (a, b) in M.items():
    assert not a or src.count(a) == 1, (k, src.count(a))
    p.write_text(src.replace(a, b) if a else src)
    r = subprocess.run("python -m pytest tests/test_uk_allowance_order.py -n 4 -q --tb=no -p no:cacheprovider".split(), capture_output=True, text=True)
    lines = r.stdout.strip().splitlines()
    print(k, "=>", lines[-1], flush=True)
    for line in lines:
        if line.startswith("FAILED") and k != "none":
            print("     ", line[:160], flush=True)
    rc |= (r.returncode != 0) == (k == "none")
p.write_text(src)
sys.exit(rc)
