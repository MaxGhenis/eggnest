import subprocess, pathlib
S = pathlib.Path("eggnest/simulation_uk.py"); M = pathlib.Path("eggnest/models_uk_drawdown.py")
MUT = [
 ("le", M, "    if day < MINIMUM_PENSION_AGE_RISES:\n        return MINIMUM", "    if day <= MINIMUM_PENSION_AGE_RISES:\n        return MINIMUM"),
 ("no-isa-contrib", S, " - ahead.contribution_isa, 0.0", ", 0.0"),
 ("isa-no-growth", S, "next_isa = state.isa * wrapper_growth", "next_isa = state.isa"),
 ("gia-no-dividends", S, "next_gia = state.gia * gia_growth + np.minimum(\n                np.maximum(-budget.cash_gap, 0.0), gia_dividends\n            )", "next_gia = state.gia * gia_growth"),
 ("end-no-cash", S, "self.gia_end + self.isa_end + self.sipp_end + self.cash_end", "self.gia_end + self.isa_end + self.sipp_end"),
 ("start-no-cash", S, "self.gia_start + self.isa_start + self.sipp_start + self.cash_start", "self.gia_start + self.isa_start + self.sipp_start"),
 ("final-no-cash", S, "final_state.gia + final_state.isa + final_state.sipp + final_state.cash", "final_state.gia + final_state.isa + final_state.sipp"),
 ("income-old", S, "total_income=float(np.median(available))", "total_income=float(np.median(net_income + withdrawals))"),
 ("locked-55", S, "failed & (not sipp_open) &", "failed & (age < 55) &"),
 ("no-aside", S, "sipp_target = still_short + for_next_year", "sipp_target = still_short"),
]
for name, path, old, new in MUT:
    src = path.read_text(); n = src.count(old)
    assert n == 1, (name, n)
    path.write_text(src.replace(old, new))
    r = subprocess.run("pytest -q -n 4 -p no:cacheprovider --tb=no tests/test_simulation_uk.py tests/test_simulation_uk_properties.py tests/test_core_uk_retirement.py | tail -4", shell=True, capture_output=True, text=True)
    path.write_text(src)
    print("MUT", name, "|", " ".join(r.stdout.split("\n")[-4:])[:400], flush=True)
