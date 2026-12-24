import json, os, sys
sys.path.insert(0, os.environ["PYTHONPATH"])
from datetime import datetime, timedelta
from eggnest.job_store import InMemorySnapshotStore as _M
class Store(_M):
    pass
def shift(data, secs):
    """Age every stored time by secs, instead of moving the clock."""
    def f(v):
        if isinstance(v, dict):
            return {k: (iso(x, secs) if k in T and isinstance(x, str) else f(x)) for k, x in v.items()}
        return v
    return {k: f(v) for k, v in data.items()}
T = {"created_at", "updated_at", "completed_at", "deadline"}
def iso(x, s):
    return (datetime.fromisoformat(x.replace("Z", "+00:00")) - timedelta(seconds=s)).isoformat().replace("+00:00", "Z")
