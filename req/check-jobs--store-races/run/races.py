"""Random interleavings of several containers, one store operation at a time,
each container with its own clock, over the real managers and workers."""
import collections
import logging
import random
import threading
import time
import traceback
from datetime import UTC, datetime

from eggnest import comparison_jobs as cj
from eggnest import job_store
from eggnest import old_simulation_jobs as old
from eggnest import simulation_jobs as new
from eggnest.comparisons import STATE_COMPARISON
from eggnest.models import SimulationInput, SimulationResult, StateComparisonInput

logging.disable(logging.CRITICAL)
ME = threading.local()
T0 = 1_800_000_000.0


class W:
    t = T0


class DT(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime.fromtimestamp(W.t + getattr(ME, "skew", 0), UTC)


for m in (job_store, new, cj, old):
    m.datetime = DT
cj.SNAPSHOT_SWEEP_INTERVAL_SECONDS = 0


class Lost(ConnectionError):
    pass


class Sched:
    """Runs actors one store operation at a time in a random order."""

    def __init__(s, rng, jumps=(0,), pjump=0, fault=0):
        s.r, s.jumps, s.pjump, s.fault = rng, jumps, pjump, fault
        s.data = {}
        s.cv = threading.Condition()
        s.state = {}
        s.go = None
        s.late = []
        s.n = 0
        s.errors = []
        s.log = []

    def actor(s, name, skew, fn):
        def run():
            ME.name, ME.skew = name, skew
            s.park()
            try:
                fn()
            except BaseException as e:
                if not isinstance(e, Lost):
                    s.errors.append((name, traceback.format_exc()))
            with s.cv:
                s.state[name] = "done"
                s.cv.notify_all()

        s.state[name] = "new"
        threading.Thread(target=run, daemon=True).start()

    def park(s):
        with s.cv:
            s.state[ME.name] = "parked"
            s.cv.notify_all()
            while s.go != ME.name:
                s.cv.wait()
            s.go = None
            s.state[ME.name] = "running"

    def run(s):
        with s.cv:
            while True:
                while s.go or any(v in ("new", "running") for v in s.state.values()):
                    if not s.cv.wait(20):
                        raise RuntimeError(f"stuck {s.state}")
                ready = [k for k, v in s.state.items() if v == "parked"]
                if not ready:
                    break
                if s.r.random() < s.pjump:
                    W.t += s.r.choice(s.jumps)
                if s.late and s.r.random() < 0.2:
                    s.late.pop(s.r.randrange(len(s.late)))()
                s.n += 1
                s.go = s.r.choice(ready)
                s.cv.notify_all()
        while s.late:
            s.late.pop()()

    def op(s, what, key, f):
        if getattr(ME, "name", None) is None or threading.current_thread() is threading.main_thread():
            return f()
        s.park()
        s.log.append((s.n, ME.name, what, key))
        if s.r.random() < s.fault:
            # 0: never happens. 1: happens, the answer is lost. 2: happens later.
            k = s.r.randrange(3)
            s.log.append((s.n, ME.name, "FAULT", k))
            if k == 1:
                f()
            if k == 2:
                s.late.append(f)
            raise Lost
        return f()

    def put(s, k, v):
        s.op("put", k, lambda: s.data.__setitem__(k, dict(v)))

    def put_if_absent(s, k, v):
        def f():
            if k in s.data:
                return False
            s.data[k] = dict(v)
            return True

        return s.op("pia", k, f)

    def get(s, k):
        return s.op("get", k, lambda: dict(s.data[k]) if k in s.data else None)

    def delete(s, k):
        s.op("del", k, lambda: s.data.pop(k, None))

    def items(s):
        return s.op("items", "", lambda: list(s.data.items()))


P = SimulationInput(current_age=65, max_age=68, initial_capital=1e5, annual_spending=1e4, n_simulations=100)
RES = SimulationResult(success_rate=0.75, median_final_value=1, mean_final_value=1, percentiles={"p5": 1, "p95": 1},
                       total_withdrawn_median=1, total_taxes_median=1, net_withdrawn_median=0,
                       percentile_paths={"p50": [1.0]}, initial_withdrawal_rate=10)


class Sim:
    def __init__(s, p):
        s.p = p

    def run_with_progress(s):
        for y in (1, 2, 3):
            yield {"type": "progress", "year": y, "total_years": 3, "progress": y / 4}
        if s.p.state == "NV":
            raise RuntimeError("x")
        yield {"type": "complete", "result": RES.model_dump()}


new.MonteCarloSimulator = Sim
old.MonteCarloSimulator = Sim
END = ("succeeded", "failed")
bad = collections.Counter()
stats = collections.Counter()


def mgr(mod, store, max_records=100):
    m = mod.SimulationJobManager(max_workers=1, ttl_seconds=3600, max_records=max_records, snapshot_store=store,
                                 snapshot_prefix="simulation:", snapshot_sweep_interval_seconds=0)
    m.set_external_runner(lambda j, p: None)
    return m


def report(kind, seed, s, detail):
    bad[kind] += 1
    if bad[kind] <= 2:
        print("BAD", kind, "seed", seed, detail)
        print("   ", *s.log[-45:], sep="\n    ")


def jobs_round(seed, legacy=None, fault=0, remove=False):
    r = random.Random(seed)
    W.t = T0 + r.randrange(3600)
    s = Sched(r, (1, 10, 60, 121, 600, 901, 1800), r.choice([0, 0.03, 0.1, 0.3]), fault)
    ME.name, ME.skew = None, 0
    born = W.t
    job = mgr(old if legacy == "old-submit" else new, s).submit(P).job_id
    if legacy == "old-both":
        s.data["simulation:" + job].pop("deadline")
    obs = []

    def reader(name, m):
        def f():
            for _ in range(r.choice([3, 5, 8])):
                a = s.n
                try:
                    v = m.get(job)
                except Lost:
                    continue
                obs.append((a, s.n, name, None if v is None else v.model_dump(), W.t))

        return f

    def add(n, fn):
        s.actor(n, r.choice([0, 0, -50, 50, 95, -95]), fn)

    worker = (old if legacy in ("old-worker", "old-both") else new).run_simulation_job_to_store
    add("w1", lambda: worker(job, P, s))
    if r.random() < 0.5:
        add("w2", lambda: worker(job, P, s))
    add("r1", reader("r1", mgr(new, s)))
    add("r2", reader("r2", mgr(new, s)))
    if remove:
        add("rm", reader("rm", mgr(new, s, 0)))
    s.run()
    for n, e in s.errors:
        report("exception in " + n[0], seed, s, e)
    ends = [o for o in obs if o[3] and o[3]["status"] in END]
    tag = f" [{legacy}]" if legacy else ""
    if any(o[3] != ends[0][3] for o in ends):
        report("two different ends" + tag, seed, s, [(o[0], o[1], o[2], o[3]["status"], o[3]["error"], o[3]["completed_at"]) for o in ends])
    for e in ends:
        for o in obs:
            if o[0] > e[1] and o[3] and o[3]["status"] not in END:
                report("end undone" + tag, seed, s, (e, o))
    for g in obs:
        if g[3] is not None:
            continue
        early = g[4] + 95 < born + 3600
        if early and not remove and not legacy:
            report("vanished early", seed, s, g)
        for o in obs:
            if o[0] > g[1] and o[3] is not None and (o[2] == g[2] or early):
                report("came back" + tag, seed, s, (g[:3], o[:3]))
    stats[("job", legacy, bool(fault), remove, ends[0][3]["status"] if ends else "no end seen")] += 1
    ME.skew = 0
    W.t += 3 * 3600
    mgr(new, s).sweep()
    if s.data:
        report("left after sweep" + tag, seed, s, s.data)


def cmgr(s, spawn):
    m = cj.ComparisonJobManager(1, 3600, 1000, 4, 60, s)
    m.set_external_runner(spawn)
    return m


def req(st="NV"):
    return StateComparisonInput(base_input=P, compare_states=[st])


def run_option(j, p, s):
    new.run_simulation_job_to_store(j, p, s, snapshot_prefix=cj.OPTION_PREFIX, summary_only=True)


def comp_round(seed, fault=0):
    r = random.Random(seed)
    hour = T0 // 3600 * 3600 + 3600
    now = hour - r.choice([1, 30, 90, 1800, 3590])
    s = Sched(r, (1, 5, 40, 100), r.choice([0, 0.05, 0.15]), fault)
    ME.name, ME.skew = None, 0
    spawned, owner = {}, {}

    def spawn(j, p):
        spawned[j] = p

    k = r.randrange(4)
    gap = r.choice([5, 1100])
    for i in range(k):
        W.t = now - (k - i) * gap
        cmgr(s, spawn).submit(STATE_COMPARISON, req(), "a")
        for j, p in list(spawned.items()):
            run_option(j, p, s)
        spawned.clear()
    W.t = now
    before = {x for x in s.data if x.startswith("comparison:")}
    ids, refused = {}, []
    failfast = r.random() < 0.4

    def submitter(n):
        def sp(j, p):
            spawn(j, p)
            # As a worker starts, no other comparison of these inputs may still run.
            parents = {x: v for x, v in s.data.items() if x.startswith("comparison:")}
            own = next(v["job_id"] for v in parents.values() if any(o["job_id"] == j for o in v["options"]))
            for v in parents.values():
                js = [o["job_id"] for o in v["options"]]
                if v["job_id"] != own and any(q in spawned and f"{cj.OPTION_PREFIX}{q}:end" not in s.data for q in js):
                    report("two run at once" + (" [store errors]" if fault else ""), seed, s, (own, v["job_id"]))

        m = cmgr(s, sp)

        def f():
            for _ in range(r.choice([1, 2])):
                try:
                    ids.setdefault(n, []).append(m.submit(STATE_COMPARISON, req(), "a").job_id)
                except cj.ComparisonLimitReached as e:
                    refused.append(str(e))

        s.actor(n, r.choice([0, 0, 3, -3, 60, -60]), f)

    for n in "ABC"[: r.choice([2, 3])]:
        submitter(n)

    def sweeper():
        m = cmgr(s, spawn)
        for _ in range(3):
            m.sweep()

    s.actor("S", r.choice([0, 60, 100]), sweeper)
    if failfast:
        def runner():
            m = cmgr(s, spawn)
            for _ in range(12):
                m.sweep()
                for j, p in list(spawned.items()):
                    if j not in owner:
                        owner[j] = True
                        run_option(j, p, s)

        s.actor("F", 0, runner)
    s.run()
    for _, e in s.errors:
        report("exception in a comparison", seed, s, e)
    if refused:
        report("a repeat refused", seed, s, refused)
    every = {i for v in ids.values() for i in v}
    fresh = [x for x in s.data if x.startswith("comparison:") and x not in before]
    if not failfast and not fault:
        if len(every) != 1:
            report("different ids", seed, s, ids)
        if len(spawned) != 2:
            report(f"started {len(spawned)} workers, not 2", seed, s, ids)
        if len(fresh) != 1:
            report("orphan comparisons", seed, s, fresh)
    listed = {o["job_id"] for x, v in s.data.items() if x.startswith("comparison:") for o in v["options"]}
    have = {x.removeprefix(cj.OPTION_PREFIX).removesuffix(":end") for x in s.data if x.startswith(cj.OPTION_PREFIX)}
    if not fault and not have <= listed:
        report("orphan options", seed, s, have - listed)
    stats[("comparison", "store errors" if fault else "", "options fail fast" if failfast else "", f"{len(every)} ids")] += 1
    ME.skew = 0
    W.t += 3 * 3600
    cmgr(s, spawn).sweep()
    if s.data:
        report("comparison left after sweep", seed, s, s.data)


def timed(name, secs, f):
    t, i = time.time(), 0
    while time.time() - t < secs:
        f(i)
        i += 1
    print(f"== {name}: {i} schedules, faults so far {dict(bad)}", flush=True)


timed("jobs", 120, lambda i: jobs_round(i))
timed("jobs, one container removing to make room", 120, lambda i: jobs_round(i, remove=True))
timed("jobs, store errors", 120, lambda i: jobs_round(i, fault=0.05, remove=i % 2 == 0))
for l in ("old-submit", "old-worker", "old-both"):
    timed("versions mixed: " + l, 60, lambda i: jobs_round(i, legacy=l))
timed("comparisons", 200, comp_round)
timed("comparisons, store errors", 100, lambda i: comp_round(i, 0.02))
print("outcomes")
for k, v in sorted(stats.items(), key=str):
    print("  ", v, k)


def solo():
    ME.name, ME.skew, W.t = None, 0, T0 + 100
    return Sched(random.Random(0))


print("\n### one store error just after the claim is stored; the container lives on")
for where in ("the claim is written but its answer is an error", "the read-back of the claim fails"):
    s = solo()
    started = []
    m, m2 = (cmgr(s, lambda j, p: started.append(j)) for _ in range(2))
    real_put, real_get = s.put_if_absent, s.get
    claimed = []

    def bad_put(k, v):
        x = real_put(k, v)
        if v.get("job_id") and k.startswith(cj.CLAIM_PREFIX):
            claimed.append(k)
            if where.startswith("the claim"):
                raise Lost("claim")
        return x

    def bad_get(k):
        if claimed and where.startswith("the read"):
            raise Lost("get")
        return real_get(k)

    s.put_if_absent, s.get = bad_put, bad_get
    try:
        m.submit(STATE_COMPARISON, req("TX"), "a")
        print("no error?")
    except Lost as e:
        print(where, "-> submit raises", repr(e))
    s.put_if_absent, s.get = real_put, real_get
    a = m2.submit(STATE_COMPARISON, req("TX"), "a")
    print("   the visitor tries again:", a.status, "| workers started:", len(started))
    W.t += 890
    b = m2.submit(STATE_COMPARISON, req("TX"), "a")
    print("   890 s later, again:", b.status, "| same id:", b.job_id == a.job_id, "| workers started:", len(started))
    W.t += 20
    print("   at 910 s:", m2.get(a.job_id).status)

print("\n### rollback: the last release runs over this one's store")
s = solo()
opts = {}
c = cmgr(s, opts.__setitem__)
cid = c.submit(STATE_COMPARISON, req("TX"), "a").job_id
for j, p in opts.items():
    run_option(j, p, s)
n = mgr(new, s)
done = n.submit(P).job_id
new.run_simulation_job_to_store(done, P, s)
mid = n.submit(P).job_id
o = mgr(old, s)
print("old reads a job this one finished:", o.get(done).status, "| a queued one:", o.get(mid).status)
old.run_simulation_job_to_store(mid, P, s)
print("an old worker finishes a job this one submitted:", o.get(mid).status, "| this one reads it as:", n.get(mid).status)
for h in (1.1, 3, 24, 24 * 6):
    W.t = T0 + 100 + h * 3600
    o.get("x")
    print(f"   {h} h later, after an old sweep, left:", dict(collections.Counter(k.split(":")[0] + (":end" if k.endswith(":end") else "") for k in s.data)))

print("\n### ids that end in :end")
s = solo()
n = mgr(new, s)
j = n.submit(P).job_id
new.run_simulation_job_to_store(j, P, s)
x = j
for i in range(4):
    x += ":end"
    v = n.get(x)
    print("   GET <id>" + x[32:], "->", v and v.status, "| entries now", len(s.data))
s = solo()
n = mgr(new, s)
j = n.submit(P).job_id
new.run_simulation_job_to_store(j, P, s)
mgr(new, s, 0).get("zz")
try:
    print("   after removal for room, GET <id>:end ->", n.get(j + ":end"))
except Exception as e:
    print("   after removal for room, GET <id>:end raises", type(e).__name__)
