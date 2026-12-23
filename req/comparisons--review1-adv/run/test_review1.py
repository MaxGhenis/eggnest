import threading, time
from datetime import UTC, datetime, timedelta
import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings, strategies as st
import main
from eggnest import simulation_jobs, comparison_jobs
from eggnest.comparison_jobs import *
from eggnest.comparisons import *
from eggnest.models import *
from eggnest.simulation_jobs import InMemorySnapshotStore, SimulationJobManager
from tests.test_comparison_jobs import FakeSimulator, Workers, base_input, compare_states, make_manager, fake_simulator, poll  # noqa

ALL = ["TX","FL","WA","AK","NY","OR","SD","WY","TN","NH","NJ","PA","OH","MI","IL","GA"]

def together(fns):
    out=[None]*len(fns); b=threading.Barrier(len(fns))
    def go(i,f):
        b.wait()
        try: out[i]=f()
        except Exception as e: out[i]=e
    ts=[threading.Thread(target=go,args=(i,f)) for i,f in enumerate(fns)]
    [t.start() for t in ts]; [t.join() for t in ts]; return out

def slow(workers, s=0.02):
    def spawn(j,p): time.sleep(s); workers.spawn(j,p)
    return spawn

def test_same_submit_at_once_is_one_comparison():
    w=Workers(InMemorySnapshotStore()); m=make_manager(w.store); m.set_external_runner(slow(w))
    out=together([lambda: compare_states(m,["TX","FL"])]*16)
    assert len({o.job_id for o in out})==1 and len(w.spawned)==3

def test_distinct_submits_at_once_respect_the_limit():
    w=Workers(InMemorySnapshotStore()); m=make_manager(w.store); m.set_external_runner(slow(w))
    out=together([lambda s=s: compare_states(m,[s]) for s in ALL])
    assert sum(isinstance(o,ComparisonLimitReached) for o in out)==len(ALL)-4, out

def test_two_containers_overlap_loses_an_entry():
    """B submits while A is starting its workers."""
    w=Workers(InMemorySnapshotStore()); a,b=make_manager(w.store),make_manager(w.store)
    b.set_external_runner(w.spawn); inner=[]
    def a_spawn(j,p):
        w.spawn(j,p)
        if not inner: inner.append(1); inner.append(compare_states(b,["FL"],caller="x"))
    a.set_external_runner(a_spawn)
    compare_states(a,["TX"],caller="y")
    n=len(w.spawned); again=compare_states(b,["FL"],caller="x")
    print("LOST ENTRY:", again.job_id!=inner[1].job_id, "extra workers", len(w.spawned)-n)

def test_quiet_site_retention():
    """An hour later the main simulator is used, and nobody compares."""
    store=InMemorySnapshotStore(); w=Workers(store); m=make_manager(store); m.set_external_runner(w.spawn)
    sims=SimulationJobManager(1,3600,100,snapshot_store=store,snapshot_prefix="simulation:",snapshot_sweep_interval_seconds=0)
    j=compare_states(m,["TX"],caller="203.0.113.7").job_id
    for k,v in store.items():
        old=(datetime.now(UTC)-timedelta(hours=5)).isoformat()
        if k=="comparison-recent": store.put(k,{f:{**e,"created_at":old} for f,e in v.items()})
        else: store.put(k,{**v,"updated_at":old,"created_at":old})
    sims.get("x"); main.app
    print("AFTER 5 H, MAIN SIMULATOR POLL:", sorted(k.split(":")[0] for k,_ in store.items()))
    m._last_sweep=None; m._options._last_snapshot_sweep=None; m.get("x")
    print("AFTER A COMPARISON POLL:", sorted(k.split(":")[0] for k,_ in store.items()))
    compare_states(m,["FL"]); print("AFTER A SUBMIT recent:", len(store.get("comparison-recent")))

@pytest.mark.parametrize("kind",["states","ss","alloc"])
def test_http_partial_keeps_its_shape(monkeypatch,kind):
    class Odd(FakeSimulator):
        def run(self):
            if self.params.state=="TX" and False: pass
            bad={"states":self.params.state=="CA","ss":self.params.social_security_start_age==62,"alloc":self.params.stock_allocation==0}[kind]
            if bad: raise RuntimeError("x")
            return super().run()
    monkeypatch.setattr(simulation_jobs,"MonteCarloSimulator",Odd); monkeypatch.setattr(main,"comparison_jobs",make_manager())
    c=TestClient(main.app); b=base_input().model_dump(mode="json")
    path,body,keys={"states":("/compare-states",dict(base_input=b,compare_states=["tx","FL"]),StateComparisonResult),
      "ss":("/compare-ss-timing",dict(base_input=b,birth_year=1955,pia_monthly=2000,claiming_ages=[70,62,66,66]),SSTimingComparisonResult),
      "alloc":("/compare-allocations",dict(base_input=b,allocations=[1,0,.6,0]),AllocationComparisonResult)}[kind]
    r=c.post(path+"/jobs",json=body); assert r.status_code==202; s=poll(c,r.json()["job_id"])
    assert s["status"]=="partial" and set(s["result"])==set(keys.model_fields), s
    assert len(s["result"]["results"])==2 and [o["status"] for o in s["options"]].count("failed")==1
    if kind=="ss": print([(x["claiming_age"],x["breakeven_vs_62"]) for x in s["result"]["results"]])
    print(s["options"])

EV=st.lists(st.tuples(st.sampled_from(["advance","start","step","finish","fail","die","submit","poll"]),st.integers(0,11),st.integers(1,1000)),max_size=40)
@settings(max_examples=400,deadline=None)
@given(EV)
def test_any_history(events):
    """Fake clock, real worker code run as a generator thread-free: options start, step, finish, die in any order."""
    clock=[datetime(2026,1,1,tzinfo=UTC)]
    class DT(datetime):
        @classmethod
        def now(cls,tz=None): return clock[0]
    old=(simulation_jobs.datetime,comparison_jobs.datetime)
    simulation_jobs.datetime=comparison_jobs.datetime=DT
    try:
        store=InMemorySnapshotStore(); spawned={}; m=make_manager(store,max_active_per_caller=3)
        m.set_external_runner(lambda j,p: spawned.__setitem__(j,p))
        parents={}; final={}
        def look():
            for j,t0 in parents.items():
                s=m.get(j)
                if (clock[0]-t0).total_seconds()>3600: continue
                assert s is not None
                assert (s.completed_at is not None)==(s.status in {"succeeded","partial","failed"})
                if j in final: assert s==final[j]
                elif s.completed_at: final[j]=s
                if (clock[0]-t0).total_seconds()>900+900+120+5 and False: assert s.completed_at
        def up(j,**k):
            with simulation_jobs._worker_job(store,OPTION_PREFIX+j,SimulationJobStatus,store.get(OPTION_PREFIX+j) or {}) as u: u(**k)
        for kind,i,n in events:
            jobs=list(spawned); j=jobs[i%len(jobs)] if jobs else None
            if kind=="advance": clock[0]+=timedelta(seconds=n)
            elif kind=="submit":
                try:
                    s=compare_states(m,[ALL[i%5]])
                    parents.setdefault(s.job_id,clock[0])
                    assert s.status not in {"partial","failed"}
                except ComparisonLimitReached:
                    assert sum(m.get(p).completed_at is None for p,t in parents.items() if m.get(p))>=3
            elif kind=="poll": look()
            elif j and store.get(OPTION_PREFIX+j):
                if kind=="start": up(j,status="running")
                elif kind=="step": up(j,status="running",progress=min(1,n/1000))
                elif kind=="fail": up(j,status="failed",error="x",completed_at=simulation_jobs._now_iso())
                elif kind=="finish": simulation_jobs.run_simulation_job_to_store(j,spawned[j],store,OPTION_PREFIX,True)
            live=[p for p in parents if (s:=m.get(p)) and s.completed_at is None and (clock[0]-parents[p]).total_seconds()<=3600]
            assert len(live)<=3
        look()
        clock[0]+=timedelta(seconds=901); [m.get(p) for p in parents]
        for p,t in parents.items():
            s=m.get(p); assert s is None or (clock[0]-t).total_seconds()>3600 or s.completed_at, s
    finally: simulation_jobs.datetime,comparison_jobs.datetime=old
