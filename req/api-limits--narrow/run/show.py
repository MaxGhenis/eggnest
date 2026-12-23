"""Every band of the households that keep a narrow one, for reading by hand.
Capture the input and result of tol.py's and mix.py's own draws."""
import sys, multiprocessing as mp
sys.argv = ["tol.py", "4"]
def go(a):
    kind, args = a
    import tol, mix
    from eggnest import drawdown_us as du
    kept = {}
    real, series = du.run_us_drawdown_year, du._band_series
    def run(inputs):
        kept["inputs"], kept["result"] = inputs, real(inputs)
        return kept["result"]
    du.run_us_drawdown_year = run
    try:
        (tol if kind == "tol" else mix).go(args)
    finally:
        du.run_us_drawdown_year, du._band_series = real, series
    i, r = kept["inputs"], kept["result"]
    return a, i.model_dump_json(exclude_defaults=True), [(b.draw_from, b.draw_to, round(b.draw_to - b.draw_from, 1), round(b.to_tax, 4), bool(b.jump)) for b in r.bands]
CASES = [("tol", (2, 81)), ("tol", (3, 103)), ("tol", (3, 109))] + [("mix", s) for s in (102, 168, 213, 271, 299, 302, 326)]
if __name__ == "__main__":
    with mp.Pool(4) as pool:
        for a, i, bands in pool.imap(go, CASES):
            print("CASE", a, i)
            for b in bands: print("   ", *b)
