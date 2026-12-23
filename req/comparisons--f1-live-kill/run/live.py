"""Real engine in outside worker processes that share a store of files, as Modal's workers share a Dict.
One worker is killed with SIGKILL while it runs."""
import os, pathlib, pickle, signal, subprocess, sys, tempfile, time
D = pathlib.Path(os.environ.setdefault("STORE_DIR", tempfile.mkdtemp()))
class FileStore:
    def _p(self, k): return D / k.encode().hex()
    def put(self, k, v):
        t = tempfile.mktemp(dir=D, suffix=".tmp"); pathlib.Path(t).write_bytes(pickle.dumps(v)); os.replace(t, self._p(k))
    def get(self, k):
        try: return pickle.loads(self._p(k).read_bytes())
        except FileNotFoundError: return None
    def delete(self, k): self._p(k).unlink(missing_ok=True)
    def items(self): return [(k, v) for p in D.iterdir() if p.suffix != ".tmp" for k in [bytes.fromhex(p.name).decode()] if (v := self.get(k)) is not None]
if len(sys.argv) > 1:
    from eggnest.comparison_jobs import OPTION_PREFIX
    from eggnest.models import SimulationInput
    from eggnest.simulation_jobs import run_simulation_job_to_store
    run_simulation_job_to_store(sys.argv[1], SimulationInput.model_validate_json(sys.argv[2]), FileStore(), snapshot_prefix=OPTION_PREFIX, summary_only=True)
    sys.exit()
from fastapi.testclient import TestClient
import main
procs, args = {}, {}
def spawn(job_id, params):
    args[job_id] = (params.state, params.model_dump_json()); procs[job_id] = subprocess.Popen([sys.executable, __file__, job_id, args[job_id][1]])
main.configure_job_snapshot_store(FileStore()); main.configure_job_external_runners(comparison_runner=spawn)
c = TestClient(main.app)
body = dict(base_input=dict(initial_capital=300_000, annual_spending=40_000, current_age=70, max_age=90, state="CA", n_simulations=100, random_seed=7), compare_states=["TX"])
t0 = time.time(); r = c.post("/compare-states/jobs", json=body).json(); jid = r["job_id"]; print("submitted", r["status"], f"{time.time()-t0:.2f} s", flush=True)
again = c.post("/compare-states/jobs", json=body).json()["job_id"]; print("a repeat returns the same id:", again == jid, "workers:", len(procs), flush=True)
ok = again == jid and len(procs) == 2
tx = next(j for j, (s, _) in args.items() if s == "TX"); killed = None; seen = None
while time.time() - t0 < 1500:
    s = c.get("/comparison-jobs/" + jid).json(); now = (s["status"], {o["option"]: o["status"] for o in s["options"]})
    if now != seen: print(f"{time.time()-t0:6.1f} s", *now, flush=True); seen = now
    if killed is None and now[1]["TX"] == "running":
        time.sleep(15); procs[tx].send_signal(signal.SIGKILL); killed = time.time(); print(f"{killed-t0:6.1f} s killed the Texas worker", flush=True)
    if now[1]["TX"] == "failed" and killed and ok is not None and "told" not in globals(): told = time.time() - killed; print(f"       told {told:.0f} s after the kill", flush=True)
    if s["completed_at"]: break
    time.sleep(1)
print(s["options"], [x["state"] for x in s["result"]["results"]] if s["result"] else None)
ok &= s["status"] == "partial" and 90 < told < 130 and [x["state"] for x in s["result"]["results"]] == ["CA"]
t = time.time(); subprocess.run([sys.executable, __file__, tx, args[tx][1]]); late = c.get("/comparison-jobs/" + jid).json()
print(f"a late Texas worker ends in {time.time()-t:.0f} s and changes nothing:", late == s); ok &= late == s
retry = c.post("/compare-states/jobs", json=body).json(); print("trying again starts a new comparison:", retry["job_id"] != jid); ok &= retry["job_id"] != jid
for p in procs.values(): p.kill()
print("OK" if ok else "FAILED"); sys.exit(not ok)
