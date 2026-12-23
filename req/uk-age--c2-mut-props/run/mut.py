"""One deliberate fault at a time in simulation_uk.py; which tests notice?"""
import os, pathlib, shutil, subprocess, sys
S = pathlib.Path("eggnest/simulation_uk.py")
SIZING = {
 "isa-saving-ignored": (" - ahead.contribution_isa, 0.0", ", 0.0"),
 "sipp-saving-counted": (" - ahead.contribution_isa, 0.0", " - ahead.contributions, 0.0"),
 "isa-no-growth": ("next_isa = state.isa * wrapper_growth", "next_isa = state.isa"),
 "gia-no-growth": ("next_gia = state.gia * gia_growth + np.minimum(", "next_gia = state.gia + np.minimum("),
 "gia-no-dividends": ("next_gia = state.gia * gia_growth + np.minimum(\n                np.maximum(-budget.cash_gap, 0.0), gia_dividends\n            )", "next_gia = state.gia * gia_growth"),
 "gia-all-surplus": ("np.minimum(\n                np.maximum(-budget.cash_gap, 0.0), gia_dividends\n            )", "np.maximum(-budget.cash_gap, 0.0)"),
}
TOTALS = {
 "end-no-cash": ("self.gia_end + self.isa_end + self.sipp_end + self.cash_end", "self.gia_end + self.isa_end + self.sipp_end"),
 "start-no-cash": ("self.gia_start + self.isa_start + self.sipp_start + self.cash_start", "self.gia_start + self.isa_start + self.sipp_start"),
 "income-no-cash-terms": ("total_income=float(np.median(available))", "total_income=float(np.median(net_income + withdrawals))"),
 "final-no-cash (changes nothing)": ("final_state.gia + final_state.isa + final_state.sipp + final_state.cash", "final_state.gia + final_state.isa + final_state.sipp"),
}
mode, *files = sys.argv[1:]
seeds = ["ci", 1, 2] if mode == "props" else ["ci"]  # "ci" is the fixed set of examples CI runs
faults = SIZING if mode == "props" else SIZING | TOTALS
def run(name):
    for seed in seeds:
        shutil.rmtree(".hypothesis", ignore_errors=True)
        r = subprocess.run(["pytest", "-q", "-n", "4", "-p", "no:cacheprovider", "--tb=no", *([] if seed == "ci" else [f"--hypothesis-seed={seed}"]), *files], env=dict(os.environ, HYPOTHESIS_PROFILE="ci" if seed == "ci" else "thorough"), capture_output=True, text=True)
        lines = [l[:150] for l in r.stdout.split("\n") if l.startswith("FAILED") or " passed" in l or " failed" in l]
        print("FAULT", name, "| examples", seed, "|", "CAUGHT" if r.returncode == 1 else f"exit {r.returncode}", "|", " ; ".join(lines), flush=True)
run("none")
for name, (old, new) in faults.items():
    src = S.read_text(); assert src.count(old) == 1, (name, src.count(old))
    S.write_text(src.replace(old, new)); run(name); S.write_text(src)
