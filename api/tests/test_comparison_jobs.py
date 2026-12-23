"""Tests for background comparisons: one simulation job per option.

The simulator is replaced by a fast stand-in, and outside workers by functions
the test runs (or doesn't) when it likes, so a test can kill a worker or
deliver its result late.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, current_thread

import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

import main
from eggnest import simulation_jobs
from eggnest.comparison_jobs import (
    OPTION_PREFIX,
    RECENT_KEY,
    ComparisonJobManager,
    ComparisonLimitReached,
)
from eggnest.comparisons import (
    ALLOCATION_COMPARISON,
    SS_TIMING_COMPARISON,
    STATE_COMPARISON,
)
from eggnest.core.us_retirement import build_us_retirement_scenario
from eggnest.models import (
    AllocationInput,
    SimulationInput,
    SimulationResult,
    SSTimingInput,
    StateComparisonInput,
)
from eggnest.simulation_jobs import (
    QUEUE_LIMIT_SECONDS,
    WORKER_SILENCE_LIMIT_SECONDS,
    InMemorySnapshotStore,
    run_simulation_job_to_store,
)

STATE_TAXES = {"CA": 90_000, "TX": 55_000, "FL": 58_000}


def base_input(**updates) -> SimulationInput:
    return SimulationInput(
        **{
            "initial_capital": 500_000,
            "annual_spending": 40_000,
            "current_age": 62,
            "max_age": 90,
            "state": "CA",
            "n_simulations": 100,
            **updates,
        }
    )


class FakeSimulator:
    """Fast simulator whose taxes depend on the state; Nevada always fails."""

    runs: list[SimulationInput] = []

    def __init__(self, params):
        self.params = params

    def run(self) -> SimulationResult:
        FakeSimulator.runs.append(self.params)
        if self.params.state == "NV":
            raise RuntimeError("secret detail")
        taxes = STATE_TAXES.get(self.params.state, 70_000)
        return SimulationResult(
            success_rate=0.5 + self.params.stock_allocation / 4,
            median_final_value=1_200_000 - taxes,
            mean_final_value=1_300_000,
            percentiles={"p5": 1_000, "p95": 2_000_000},
            total_withdrawn_median=500_000,
            total_taxes_median=taxes,
            net_withdrawn_median=500_000 - taxes,
            percentile_paths={"p50": [500_000.0] * 29},
            initial_withdrawal_rate=8,
        )

    def run_with_progress(self):
        yield {"type": "progress", "year": 1, "total_years": 28, "progress": 0.25}
        yield {"type": "complete", "result": self.run().model_dump()}


@pytest.fixture(autouse=True)
def fake_simulator(monkeypatch):
    FakeSimulator.runs = []
    monkeypatch.setattr(simulation_jobs, "MonteCarloSimulator", FakeSimulator)
    monkeypatch.setattr(main, "MonteCarloSimulator", FakeSimulator)


class Workers:
    """Outside workers that run only when the test says so."""

    def __init__(self, store):
        self.store = store
        self.spawned: dict[str, SimulationInput] = {}

    def spawn(self, job_id, params):
        self.spawned[job_id] = params

    def job_for(self, state: str) -> str:
        return next(j for j, p in self.spawned.items() if p.state == state)

    def run(self, job_id: str) -> None:
        run_simulation_job_to_store(
            job_id,
            self.spawned[job_id],
            self.store,
            snapshot_prefix=OPTION_PREFIX,
            summary_only=True,
        )

    def age(self, job_id: str, seconds: float, **updates) -> None:
        """Make the job's last word ``seconds`` old."""
        key = f"{OPTION_PREFIX}{job_id}"
        then = (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()
        self.store.put(key, {**self.store.get(key), "updated_at": then, **updates})


def make_manager(store=None, **limits) -> ComparisonJobManager:
    return ComparisonJobManager(
        **{
            "max_workers": 2,
            "ttl_seconds": 3600,
            "max_option_records": 1000,
            "max_active_per_caller": 4,
            "max_active_options": 60,
            "snapshot_store": store,
            **limits,
        }
    )


@pytest.fixture
def workers():
    return Workers(InMemorySnapshotStore())


@pytest.fixture
def manager(workers):
    manager = make_manager(workers.store)
    manager.set_external_runner(workers.spawn)
    return manager


def compare_states(manager, states, caller="1.2.3.4", **base):
    request = StateComparisonInput(base_input=base_input(**base), compare_states=states)
    return manager.submit(STATE_COMPARISON, request, caller)


def option_states(status) -> dict:
    return {option.option: option.status for option in status.options}


# === The states of a comparison ===


def test_submit_returns_before_any_option_runs(manager, workers):
    status = compare_states(manager, ["TX", "FL"])

    assert status.status == "queued"
    assert option_states(status) == {"CA": "queued", "TX": "queued", "FL": "queued"}
    assert status.result is None
    assert FakeSimulator.runs == []
    # One worker each, so they run side by side.
    assert [p.state for p in workers.spawned.values()] == ["CA", "TX", "FL"]


def test_partial_results_arrive_as_options_finish(manager, workers):
    job_id = compare_states(manager, ["TX", "FL"]).job_id

    workers.run(workers.job_for("TX"))
    status = manager.get(job_id)
    assert status.status == "running"
    assert status.progress == pytest.approx(1 / 3)
    assert status.completed_at is None
    assert [row.state for row in status.result.results] == ["TX"]
    # Nothing to compare Texas with until California finishes.
    assert status.result.tax_savings_vs_base == {}

    workers.run(workers.job_for("CA"))
    assert manager.get(job_id).result.tax_savings_vs_base == {"CA": 0, "TX": 35_000}

    workers.run(workers.job_for("FL"))
    status = manager.get(job_id)
    assert status.status == "succeeded"
    assert status.progress == 1
    assert status.completed_at is not None
    assert [row.state for row in status.result.results] == ["CA", "TX", "FL"]


def test_one_failed_option_keeps_the_others(manager, workers):
    job_id = compare_states(manager, ["TX", "NV"]).job_id
    for worker_job in workers.spawned:
        workers.run(worker_job)

    status = manager.get(job_id)

    assert status.status == "partial"
    assert [row.state for row in status.result.results] == ["CA", "TX"]
    failed = next(option for option in status.options if option.option == "NV")
    assert failed.status == "failed"
    assert "RuntimeError" in failed.error
    assert "secret detail" not in failed.error


def test_a_failed_base_state_leaves_savings_out(manager, workers):
    job_id = compare_states(manager, ["TX"], state="NV").job_id
    for worker_job in workers.spawned:
        workers.run(worker_job)

    status = manager.get(job_id)

    assert status.status == "partial"
    assert [row.state for row in status.result.results] == ["TX"]
    assert status.result.tax_savings_vs_base == {}


def test_all_options_failing_fails_the_comparison(manager, workers):
    def cannot_spawn(job_id, params):
        raise RuntimeError("no capacity")

    manager.set_external_runner(cannot_spawn)
    status = compare_states(manager, ["TX"])

    assert status.status == "failed"
    assert status.result is None
    assert status.error


# === Dead workers and late results ===


def test_a_dead_worker_fails_its_option_and_a_late_result_changes_nothing(
    manager, workers
):
    job_id = compare_states(manager, ["TX"]).job_id
    workers.run(workers.job_for("CA"))
    dead = workers.job_for("TX")

    workers.age(dead, WORKER_SILENCE_LIMIT_SECONDS - 10, status="running")
    assert manager.get(job_id).status == "running"

    workers.age(dead, WORKER_SILENCE_LIMIT_SECONDS + 1, status="running")
    told = manager.get(job_id)
    assert told.status == "partial"
    assert option_states(told) == {"CA": "succeeded", "TX": "failed"}
    assert "stopped before it finished" in told.options[1].error

    # The worker was only slow, and delivers after the page was told.
    runs = len(FakeSimulator.runs)
    workers.run(dead)
    assert manager.get(job_id) == told
    assert len(FakeSimulator.runs) == runs


def test_an_option_no_worker_picks_up_fails(manager, workers):
    job_id = compare_states(manager, ["TX"]).job_id
    workers.run(workers.job_for("CA"))
    waiting = workers.job_for("TX")

    workers.age(waiting, QUEUE_LIMIT_SECONDS - 10)
    assert manager.get(job_id).status == "running"
    workers.age(waiting, QUEUE_LIMIT_SECONDS + 1)

    status = manager.get(job_id)
    assert status.status == "partial"
    assert "waited too long" in status.options[1].error


def test_options_queued_in_this_process_wait_as_long_as_they_need():
    """Without Modal two threads share every option, so a long queue is normal
    and nothing sends heartbeats."""
    store = InMemorySnapshotStore()
    manager = make_manager(store)
    manager._options._executor.submit(time.sleep, 0.5)
    manager._options._executor.submit(time.sleep, 0.5)
    job_id = compare_states(manager, ["TX"]).job_id
    for key, value in store.items():
        if key.startswith(OPTION_PREFIX):
            store.put(key, {**value, "updated_at": "2020-01-01T00:00:00Z"})

    assert manager.get(job_id).status == "queued"


# === Repeats and limits ===


def test_a_repeated_submit_starts_nothing_new(manager, workers):
    first = compare_states(manager, ["TX", "FL"])
    again = compare_states(manager, ["TX", "FL"], caller="5.6.7.8")
    assert again.job_id == first.job_id
    assert len(workers.spawned) == 3

    for worker_job in list(workers.spawned):
        workers.run(worker_job)
    finished = compare_states(manager, ["TX", "FL"])
    assert finished.job_id == first.job_id
    assert finished.status == "succeeded"
    assert len(workers.spawned) == 3

    assert compare_states(manager, ["TX"]).job_id != first.job_id


def test_a_comparison_that_lost_an_option_can_run_again(manager, workers):
    first = compare_states(manager, ["NV"])
    for worker_job in list(workers.spawned):
        workers.run(worker_job)
    assert manager.get(first.job_id).status == "partial"

    assert compare_states(manager, ["NV"]).job_id != first.job_id


def test_a_repeated_option_runs_once(manager, workers):
    compare_states(manager, ["TX", "CA", "TX"])
    assert [p.state for p in workers.spawned.values()] == ["CA", "TX"]


def test_a_caller_is_limited_until_one_finishes(workers):
    manager = make_manager(workers.store, max_active_per_caller=2)
    manager.set_external_runner(workers.spawn)
    compare_states(manager, ["TX"])
    first_jobs = list(workers.spawned)
    compare_states(manager, ["FL"])

    with pytest.raises(ComparisonLimitReached, match="already have 2"):
        compare_states(manager, ["AK"])
    # Repeats and other callers are not affected.
    compare_states(manager, ["TX"])
    compare_states(manager, ["AK"], caller="5.6.7.8")

    for worker_job in first_jobs:
        workers.run(worker_job)
    assert compare_states(manager, ["WA"]).status == "queued"


def test_all_callers_together_are_limited(workers):
    manager = make_manager(workers.store, max_active_options=5)
    manager.set_external_runner(workers.spawn)
    compare_states(manager, ["TX", "FL"], caller="a")

    with pytest.raises(ComparisonLimitReached, match="few minutes"):
        compare_states(manager, ["AK", "WA"], caller="b")
    assert len(workers.spawned) == 3
    compare_states(manager, ["AK"], caller="b")


def test_dead_workers_do_not_use_up_the_limit(workers):
    manager = make_manager(workers.store, max_active_per_caller=1)
    manager.set_external_runner(workers.spawn)
    compare_states(manager, ["TX"])
    for worker_job in list(workers.spawned):
        workers.age(worker_job, WORKER_SILENCE_LIMIT_SECONDS + 1, status="running")

    assert compare_states(manager, ["FL"]).status == "queued"


def test_containers_share_comparisons_repeats_and_limits(workers):
    a, b = (make_manager(workers.store, max_active_per_caller=1) for _ in range(2))
    a.set_external_runner(workers.spawn)
    b.set_external_runner(workers.spawn)

    job_id = compare_states(a, ["TX"]).job_id

    assert b.get(job_id).status == "queued"
    assert compare_states(b, ["TX"]).job_id == job_id
    with pytest.raises(ComparisonLimitReached):
        compare_states(b, ["FL"])


def test_repeats_sent_at_once_start_one_comparison(workers):
    """The repeats arrive while the first is still starting its workers."""
    manager = make_manager(workers.store)

    def slow_spawn(job_id, params):
        time.sleep(0.05)
        workers.spawn(job_id, params)

    manager.set_external_runner(slow_spawn)
    together = Barrier(6)

    def submit(_):
        together.wait()
        return compare_states(manager, ["TX", "FL"]).job_id

    with ThreadPoolExecutor(6) as pool:
        job_ids = set(pool.map(submit, range(6)))

    assert len(job_ids) == 1
    assert len(workers.spawned) == 3


def test_a_comparison_added_while_another_starts_is_kept(workers):
    """One container takes a submit while another is starting its workers."""
    a, b = (make_manager(workers.store, max_active_per_caller=1) for _ in range(2))
    b.set_external_runner(workers.spawn)
    meanwhile = []

    def spawn_while_b_submits(job_id, params):
        workers.spawn(job_id, params)
        if not meanwhile:
            meanwhile.append(compare_states(b, ["FL"], caller="b").job_id)

    a.set_external_runner(spawn_while_b_submits)
    first = compare_states(a, ["TX"], caller="a").job_id

    assert compare_states(b, ["FL"], caller="b").job_id == meanwhile[0]
    assert compare_states(b, ["TX"], caller="a").job_id == first
    assert len(workers.spawned) == 4
    for caller in ("a", "b"):
        with pytest.raises(ComparisonLimitReached):
            compare_states(b, ["AK"], caller=caller)


def test_a_comparison_added_while_limits_are_checked_is_kept(workers, monkeypatch):
    """Before refusing, a container asks which comparisons have ended, which
    takes a read per option. Another container takes a submit meanwhile."""
    a, b = (make_manager(workers.store, max_active_per_caller=1) for _ in range(2))
    a.set_external_runner(workers.spawn)
    b.set_external_runner(workers.spawn)
    compare_states(a, ["TX"], caller="a")
    is_finished = a._is_finished
    meanwhile = []

    def is_finished_while_b_submits(job_id):
        if not meanwhile:
            meanwhile.append(compare_states(b, ["FL"], caller="b").job_id)
        return is_finished(job_id)

    monkeypatch.setattr(a, "_is_finished", is_finished_while_b_submits)
    with pytest.raises(ComparisonLimitReached):
        compare_states(a, ["AK"], caller="a")

    assert compare_states(b, ["FL"], caller="b").job_id == meanwhile[0]


def test_the_store_keeps_no_paths_and_no_address(manager, workers):
    compare_states(manager, ["TX"], caller="203.0.113.7")
    for worker_job in workers.spawned:
        workers.run(worker_job)

    results = [v["result"] for _, v in workers.store.items() if v.get("result")]
    assert len(results) == 2
    assert all(r["percentile_paths"] == {} for r in results)
    assert "203.0.113.7" not in repr(workers.store.items())


def test_an_expired_comparison_is_gone(manager, workers):
    job_id = compare_states(manager, ["TX"]).job_id
    key = f"comparison:{job_id}"
    hour_ago = (datetime.now(UTC) - timedelta(seconds=3601)).isoformat()
    workers.store.put(key, {**workers.store.get(key), "updated_at": hour_ago})
    manager._last_sweep = None

    assert manager.get(job_id) is None
    assert workers.store.get(key) is None


def make_older(store, seconds: float) -> None:
    """Move every record in the store back in time."""

    def earlier(record: dict) -> dict:
        moved = {}
        for name, value in record.items():
            if name in {"created_at", "updated_at", "completed_at"} and value:
                then = datetime.fromisoformat(value.replace("Z", "+00:00"))
                value = (then - timedelta(seconds=seconds)).isoformat()
            moved[name] = value
        return moved

    for key, value in store.items():
        if key == RECENT_KEY:
            store.put(key, {name: earlier(entry) for name, entry in value.items()})
        else:
            store.put(key, earlier(value))


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/simulate/jobs/unknown", None),
        ("GET", "/core/jobs/unknown", None),
        ("GET", "/comparison-jobs/unknown", None),
        ("POST", "/simulate/jobs", base_input().model_dump(mode="json")),
        (
            "POST",
            "/core/jobs",
            build_us_retirement_scenario(base_input()).model_dump(mode="json"),
        ),
    ],
)
def test_any_job_request_deletes_comparisons_over_an_hour_old(
    monkeypatch, workers, method, path, body
):
    """Inputs, results and hashed addresses go after an hour even if nobody
    compares anything again."""
    store = workers.store
    manager = make_manager(store)
    manager.set_external_runner(workers.spawn)
    monkeypatch.setattr(main, "comparison_jobs", manager)
    for jobs in (main.simulation_jobs, main.core_jobs):
        monkeypatch.setattr(jobs, "_external_runner", lambda job_id, params: None)
    compare_states(manager, ["TX"])
    workers.run(workers.job_for("TX"))
    make_older(store, 1800)
    newer = compare_states(manager, ["FL"], caller="5.6.7.8").job_id
    parent = f"comparison:{newer}"
    options = {f"{OPTION_PREFIX}{o['job_id']}" for o in store.get(parent)["options"]}

    # 59 minutes and 29 minutes old: nothing goes.
    make_older(store, 1740)
    before = {key for key, _ in store.items()}
    _make_sweep_due(manager)
    assert TestClient(main.app).request(method, path, json=body).status_code < 500
    assert {key for key, _ in store.items()} == before
    assert len(store.get(RECENT_KEY)) == 2

    # 61 minutes and 31 minutes old: the older one goes.
    make_older(store, 120)
    _make_sweep_due(manager)
    assert TestClient(main.app).request(method, path, json=body).status_code < 500
    assert {key for key, _ in store.items()} == {parent, RECENT_KEY, *options}
    assert [entry["job_id"] for entry in store.get(RECENT_KEY).values()] == [newer]


def _make_sweep_due(manager) -> None:
    manager._last_sweep = None
    manager._options._last_snapshot_sweep = None


def test_a_sweep_does_not_undo_a_submit():
    """The sweep has read the list and is about to write it when a submit
    arrives; the submit waits its turn instead of being overwritten."""
    about_to_write, submitted = Event(), Event()

    class PausingStore(InMemorySnapshotStore):
        def put(self, key, value):
            if key == RECENT_KEY and current_thread().name.startswith("sweep"):
                about_to_write.set()
                submitted.wait(0.5)
            super().put(key, value)

    workers = Workers(PausingStore())
    manager = make_manager(workers.store)
    manager.set_external_runner(workers.spawn)
    compare_states(manager, ["TX"])
    make_older(workers.store, 3601)
    _make_sweep_due(manager)

    with ThreadPoolExecutor(1, thread_name_prefix="sweep") as pool:
        sweep = pool.submit(manager.sweep)
        assert about_to_write.wait(10)
        job_id = compare_states(manager, ["FL"]).job_id
        submitted.set()
        sweep.result()

    recent = workers.store.get(RECENT_KEY)
    assert [entry["job_id"] for entry in recent.values()] == [job_id]


# === Any mix of option outcomes ===

OUTCOMES = ("queued", "running", "succeeded", "failed", "dead", "missing")


@settings(max_examples=150, deadline=None)
@given(outcomes=st.lists(st.sampled_from(OUTCOMES), min_size=2, max_size=5))
def test_every_mix_of_options_gives_one_consistent_status(outcomes):
    """The comparison ends exactly when every option has, keeps exactly the
    succeeded rows, and once ended stays as it is even if workers turn up."""
    states = ["CA", "TX", "FL", "WA", "AK"][: len(outcomes)]
    workers = Workers(InMemorySnapshotStore())
    manager = make_manager(workers.store)
    manager.set_external_runner(workers.spawn)
    job_id = compare_states(manager, states[1:]).job_id
    for state, outcome in zip(states, outcomes, strict=True):
        option_job = workers.job_for(state)
        if outcome == "running":
            workers.age(option_job, 1, status="running")
        elif outcome == "dead":
            workers.age(option_job, WORKER_SILENCE_LIMIT_SECONDS + 1, status="running")
        elif outcome == "succeeded":
            workers.run(option_job)
        elif outcome == "failed":
            workers.age(option_job, 0, status="failed", error="Broken")
        elif outcome == "missing":
            workers.store.delete(f"{OPTION_PREFIX}{option_job}")

    status = manager.get(job_id)

    unfinished = {"queued", "running"} & set(outcomes)
    n_succeeded = outcomes.count("succeeded")
    if set(outcomes) == {"queued"}:
        expected = "queued"
    elif unfinished:
        expected = "running"
    elif n_succeeded == len(outcomes):
        expected = "succeeded"
    else:
        expected = "partial" if n_succeeded else "failed"
    assert status.status == expected
    assert (status.completed_at is not None) == (not unfinished)
    assert (status.progress == 1) == (not unfinished)
    rows = status.result.results if status.result else []
    assert [row.state for row in rows] == [
        state
        for state, outcome in zip(states, outcomes, strict=True)
        if outcome == "succeeded"
    ]
    if not unfinished and "missing" not in outcomes:
        for option_job in workers.spawned:
            workers.run(option_job)
        assert manager.get(job_id) == status


# === The jobs and the synchronous endpoints agree ===

REQUESTS = [
    (
        "/compare-states",
        STATE_COMPARISON,
        StateComparisonInput(base_input=base_input(), compare_states=["TX", "FL"]),
    ),
    (
        "/compare-ss-timing",
        SS_TIMING_COMPARISON,
        SSTimingInput(base_input=base_input(), birth_year=1960, pia_monthly=2000),
    ),
    (
        "/compare-allocations",
        ALLOCATION_COMPARISON,
        AllocationInput(base_input=base_input(), allocations=[1.0, 0.0, 0.6]),
    ),
]


@pytest.fixture
def client(monkeypatch):
    """The API as it runs locally: no Modal, no shared store."""
    monkeypatch.setattr(main, "comparison_jobs", make_manager())
    return TestClient(main.app)


def poll(client, job_id: str) -> dict:
    deadline = time.monotonic() + 30
    while True:
        response = client.get(f"/comparison-jobs/{job_id}")
        assert response.status_code == 200
        data = response.json()
        if data["completed_at"] or time.monotonic() > deadline:
            return data
        time.sleep(0.02)


@pytest.mark.parametrize(
    ("path", "comparison", "request_model"), REQUESTS, ids=lambda v: str(v)[:20]
)
def test_job_matches_the_synchronous_endpoint_without_modal(
    client, path, comparison, request_model
):
    body = request_model.model_dump(mode="json")

    created = client.post(f"{path}/jobs", json=body)
    assert created.status_code == 202
    assert created.json()["kind"] == comparison.kind
    finished = poll(client, created.json()["job_id"])

    assert finished["status"] == "succeeded"
    assert finished["result"] == client.post(path, json=body).json()


def test_break_even_age_is_known_before_age_62_finishes(manager, workers):
    """Born 1960, $2,000 at 67: $1,400 from 62 or $2,480 from 70. Waiting costs
    eight years of $1,400 and gains $1,080 a month: 70 + 8 * 1400 / 1080 =
    80.4."""
    request = SSTimingInput(
        base_input=base_input(),
        birth_year=1960,
        pia_monthly=2000,
        claiming_ages=[62, 70],
    )
    job_id = manager.submit(SS_TIMING_COMPARISON, request, "a").job_id
    at_70 = next(
        j for j, p in workers.spawned.items() if p.social_security_start_age == 70
    )
    workers.run(at_70)

    (row,) = manager.get(job_id).result.results
    assert row.monthly_benefit == 2480
    assert row.breakeven_vs_62 == 80


def test_break_even_age_needs_age_62_in_the_comparison(client):
    body = SSTimingInput(
        base_input=base_input(),
        birth_year=1960,
        pia_monthly=2000,
        claiming_ages=[67, 70],
    ).model_dump(mode="json")

    rows = client.post("/compare-ss-timing", json=body).json()["results"]

    assert [row["breakeven_vs_62"] for row in rows] == [None, None]


def test_paths_are_capped_as_in_the_synchronous_endpoint(client):
    body = StateComparisonInput(
        base_input=base_input(n_simulations=100_000), compare_states=["TX"]
    ).model_dump(mode="json")

    poll(client, client.post("/compare-states/jobs", json=body).json()["job_id"])

    assert [run.n_simulations for run in FakeSimulator.runs] == [5_000, 5_000]


def test_refusals_explain_themselves(client, monkeypatch):
    too_early = SSTimingInput(
        base_input=base_input(),
        birth_year=1960,
        pia_monthly=2000,
        claiming_ages=[61, 70],
    ).model_dump(mode="json")
    response = client.post("/compare-ss-timing/jobs", json=too_early)
    assert response.status_code == 400
    assert "before age 62" in response.json()["detail"]

    # The benefit formula accepts 71; the simulator doesn't.
    too_late = {**too_early, "claiming_ages": [62, 71]}
    response = client.post("/compare-ss-timing/jobs", json=too_late)
    assert response.status_code == 400
    assert "less than or equal to 70" in response.json()["detail"]

    monkeypatch.setattr(main, "comparison_jobs", make_manager(max_active_per_caller=0))
    body = REQUESTS[0][2].model_dump(mode="json")
    response = client.post("/compare-states/jobs", json=body)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    assert "Please wait" in response.json()["detail"]

    assert client.get("/comparison-jobs/unknown").status_code == 404
    assert FakeSimulator.runs == []
