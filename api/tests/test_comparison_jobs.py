"""Tests for background comparisons: one simulation job per option.

The simulator is replaced by a fast stand-in, and outside workers by functions
the test runs (or doesn't) when it likes, so a test can kill a worker or
deliver its result late.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st

import main
from eggnest import simulation_jobs
from eggnest.comparison_jobs import (
    OPTION_PREFIX,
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
from tests.job_doubles import Clock, StagedStore, at_every_step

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
        self._total_taxes = np.full(self.params.n_simulations, float(taxes))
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
    assert option_states(status) == {"CA": "queued", "FL": "queued", "TX": "queued"}
    assert status.result is None
    assert FakeSimulator.runs == []
    # One worker each, so they run side by side.
    assert [p.state for p in workers.spawned.values()] == ["CA", "FL", "TX"]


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
    assert [row.state for row in status.result.results] == ["CA", "FL", "TX"]


def test_one_failed_option_keeps_the_others(manager, workers):
    job_id = compare_states(manager, ["TX", "NV"]).job_id
    for worker_job in workers.spawned:
        workers.run(worker_job)

    status = manager.get(job_id)

    assert status.status == "partial"
    assert status.error is None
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
    again = compare_states(manager, ["TX", "FL"])
    assert again.job_id == first.job_id
    assert len(workers.spawned) == 3

    for worker_job in list(workers.spawned):
        workers.run(worker_job)
    finished = compare_states(manager, ["TX", "FL"])
    assert finished.job_id == first.job_id
    assert finished.status == "succeeded"
    assert len(workers.spawned) == 3

    assert compare_states(manager, ["TX"]).job_id != first.job_id


def test_visitors_do_not_share_a_comparison(manager, workers):
    first = compare_states(manager, ["TX", "FL"])
    other = compare_states(manager, ["TX", "FL"], caller="5.6.7.8")

    assert other.job_id != first.job_id
    assert len(workers.spawned) == 6
    assert compare_states(manager, ["TX", "FL"]).job_id == first.job_id


def test_a_comparison_that_lost_an_option_can_run_again(manager, workers):
    """But only once its other options have ended."""
    first = compare_states(manager, ["NV", "TX"])
    workers.run(workers.job_for("NV"))
    assert option_states(manager.get(first.job_id))["NV"] == "failed"
    assert compare_states(manager, ["NV", "TX"]).job_id == first.job_id
    assert len(workers.spawned) == 3

    for worker_job in list(workers.spawned):
        workers.run(worker_job)
    assert manager.get(first.job_id).status == "partial"

    second = compare_states(manager, ["NV", "TX"])
    assert second.job_id != first.job_id
    assert compare_states(manager, ["NV", "TX"]).job_id == second.job_id


def test_a_repeated_option_runs_once(manager, workers):
    compare_states(manager, ["TX", "CA", "TX"])
    assert [p.state for p in workers.spawned.values()] == ["CA", "TX"]


@pytest.mark.parametrize(
    ("comparison", "field", "orders", "rows"),
    [
        (
            STATE_COMPARISON,
            "compare_states",
            [["WA", "TX", "FL"], ["fl", "WA", "TX"], ["TX", "CA", "FL", "WA", "TX"]],
            ["CA", "FL", "TX", "WA"],
        ),
        (
            SS_TIMING_COMPARISON,
            "claiming_ages",
            [[70, 62, 67], [62, 67, 70], [67, 70, 62, 70]],
            [62, 67, 70],
        ),
        (
            ALLOCATION_COMPARISON,
            "allocations",
            [[1.0, 0.0, 0.6], [0.6, 1.0, 0.0], [0.0, 0.6, 1.0, 0.6]],
            [0.0, 0.6, 1.0],
        ),
    ],
    ids=["states", "ages", "mixes"],
)
def test_the_order_of_the_options_makes_no_difference(
    manager, workers, comparison, field, orders, rows
):
    """One comparison, one place of the four, and one order of rows."""
    extra = {}
    if comparison is SS_TIMING_COMPARISON:
        extra = {"birth_year": 1960, "pia_monthly": 2000}

    def submit(order):
        request = comparison.input_model.model_validate(
            {"base_input": base_input().model_dump(), field: order, **extra}
        )
        return manager.submit(comparison, request, "a")

    first = submit(orders[0])
    assert [option.option for option in first.options] == rows
    for order in orders[1:]:
        assert submit(order).job_id == first.job_id
    assert len(workers.spawned) == len(rows)
    # Another choice is still another comparison.
    assert submit(orders[0][:2]).job_id != first.job_id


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

    # Six different ones arrive together, and one place is free.
    together = Barrier(6)

    def submit(state):
        together.wait()
        try:
            return compare_states(manager, [state]).status
        except ComparisonLimitReached:
            return None

    with ThreadPoolExecutor(6) as pool:
        statuses = list(pool.map(submit, ["WA", "NH", "TN", "SD", "WY", "OR"]))
    assert sorted(filter(None, statuses)) == ["queued"]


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

    # Nor do jobs that are gone from the store.
    for worker_job in workers.spawned:
        workers.store.delete(f"{OPTION_PREFIX}{worker_job}")
    assert compare_states(manager, ["AK"]).status == "queued"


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


def test_the_store_keeps_no_paths_and_no_address(manager, workers):
    compare_states(manager, ["TX"], caller="203.0.113.7")
    for worker_job in workers.spawned:
        workers.run(worker_job)

    results = [v["result"] for _, v in workers.store.items() if v.get("result")]
    assert len(results) == 2
    assert all(r["percentile_paths"] == {} for r in results)
    assert "203.0.113.7" not in repr(workers.store.items())


# === Two containers, one of them stopped at any point ===


class Containers:
    """Two API containers over one store, and the workers they start."""

    def __init__(self, **limits):
        self.store = StagedStore()
        self.workers = Workers(self.store)
        self.a = make_manager(self.store, **limits)
        self.b = make_manager(self.store, **limits)
        self.a.set_external_runner(self.workers.spawn)
        self.b.set_external_runner(self.workers.spawn)

    def entries(self) -> list[dict]:
        return [v for k, v in self.store.data.items() if k.startswith("comparison:")]

    def option_jobs(self) -> set[str]:
        return {
            key.removeprefix(OPTION_PREFIX).removesuffix(":end")
            for key in self.store.data
            if key.startswith(OPTION_PREFIX)
        }


@pytest.mark.parametrize("earlier", [None, "failed"])
@pytest.mark.parametrize("hour_ends", [False, True])
def test_two_containers_start_a_repeat_once(monkeypatch, earlier, hour_ends):
    """Whatever the first container is doing when the second gets the same
    request, also when both replace a comparison that failed, and when the
    hour that names the claims ends between the two."""
    start = datetime(2026, 12, 24, 11, 59, 59, tzinfo=UTC)
    clock = Clock(monkeypatch, start)
    ids = {}

    def make():
        clock.time = start - timedelta(seconds=60)
        # A repeat is not one more comparison, so it is never one too many.
        containers = Containers(max_active_per_caller=1)
        if earlier:
            compare_states(containers.a, ["NV"])
            for worker_job in list(containers.workers.spawned):
                containers.workers.run(worker_job)
            containers.workers.spawned.clear()
        clock.time = start
        return containers

    def submit(name, containers):
        manager = getattr(containers, name)
        ids[name] = compare_states(manager, ["NV"]).job_id

    def meanwhile(containers):
        if hour_ends:
            clock.move(2)
        submit("b", containers)

    for containers in at_every_step(make, lambda c: submit("a", c), meanwhile):
        assert ids["a"] == ids["b"]
        assert len(containers.workers.spawned) == 2
        # The one that came second left nothing behind.
        started = [
            entry
            for entry in containers.entries()
            if {option["job_id"] for option in entry["options"]}
            == set(containers.workers.spawned)
        ]
        assert [entry["job_id"] for entry in started] == [ids["a"]]
        assert len(containers.entries()) == (2 if earlier else 1)
        assert containers.a._options._jobs == {}
        assert containers.option_jobs() == {
            option["job_id"]
            for entry in containers.entries()
            for option in entry["options"]
        }
        assert compare_states(containers.b, ["NV"]).job_id == ids["a"]
        assert len(containers.workers.spawned) == 2


def test_two_containers_lose_no_comparison():
    """Each takes a different comparison at the same time. Both can be read,
    both count toward the limits, and a repeat of either finds it."""
    ids = {}

    def submit(name, state, containers):
        ids[name] = compare_states(getattr(containers, name), [state]).job_id

    for containers in at_every_step(
        lambda: Containers(max_active_per_caller=2),
        lambda c: submit("a", "TX", c),
        lambda c: submit("b", "FL", c),
    ):
        for manager in (containers.a, containers.b):
            assert manager.get(ids["a"]).status == "queued"
            assert manager.get(ids["b"]).status == "queued"
            assert compare_states(manager, ["TX"]).job_id == ids["a"]
            assert compare_states(manager, ["FL"]).job_id == ids["b"]
            with pytest.raises(ComparisonLimitReached, match="already have 2"):
                compare_states(manager, ["AK"])
        assert len(containers.workers.spawned) == 4


def test_a_sweep_takes_only_what_is_old(monkeypatch):
    """One container is sweeping when the other takes a repeat of the
    comparison being swept."""
    clock = Clock(monkeypatch)
    new = []

    def make():
        containers = Containers()
        compare_states(containers.a, ["TX"])
        for worker_job in list(containers.workers.spawned):
            containers.workers.run(worker_job)
        containers.workers.spawned.clear()
        clock.move(3601)
        return containers

    def meanwhile(containers):
        new.append(compare_states(containers.b, ["TX"]).job_id)

    for containers in at_every_step(make, lambda c: c.a.sweep(), meanwhile):
        assert [entry["job_id"] for entry in containers.entries()] == new[-1:]
        assert containers.a.get(new[-1]).status == "queued"
        assert compare_states(containers.a, ["TX"]).job_id == new[-1]
        assert len(containers.workers.spawned) == 2


def test_a_retried_write_does_not_look_like_a_rival():
    """The store carried out the first try of a write, whose answer was lost,
    so the second try reports that the key was there."""

    class RetryingStore(StagedStore):
        retried = 0

        def put_if_absent(self, key, value):
            if super().put_if_absent(key, value):
                self.retried += 1
            return False

    workers = Workers(RetryingStore())
    manager = make_manager(workers.store)
    manager.set_external_runner(workers.spawn)

    job_id = compare_states(manager, ["TX"]).job_id
    for worker_job in list(workers.spawned):
        workers.run(worker_job)

    assert workers.store.retried > 0
    assert manager.get(job_id).status == "succeeded"
    assert compare_states(manager, ["TX"]).job_id == job_id
    assert len(workers.spawned) == 2


def test_a_submitter_that_dies_leaves_a_comparison_that_ends(monkeypatch):
    """The container stops after claiming the comparison and before starting
    its workers. A repeat waits with it, and starts a new one once it failed."""
    clock = Clock(monkeypatch)
    containers = Containers(max_active_per_caller=1)

    def die(job_id, params):
        raise KeyboardInterrupt

    containers.a.set_external_runner(die)
    with pytest.raises(KeyboardInterrupt):
        compare_states(containers.a, ["TX"])

    left = compare_states(containers.b, ["TX"])
    assert left.status == "queued"
    assert containers.workers.spawned == {}

    clock.move(901)
    ended = containers.b.get(left.job_id)
    assert ended.status == "failed"
    assert "waited too long" in ended.error
    assert compare_states(containers.b, ["TX"]).job_id != left.job_id
    assert len(containers.workers.spawned) == 2


# === A store that fails while a comparison starts ===


class StoreDown(Exception):
    pass


class FailingStore(StagedStore):
    """A store that fails for a while.

    ``landed`` says that the writes which fail were carried out, and only
    their answers were lost.
    """

    failures_left = 0
    landed = False
    # Writing an end or a claim with this prefix fails, as long as it is set.
    broken_prefix: str | None = None

    def _run(self, operation, key="", *value):
        self._step("put" if value else operation, key, *value)
        down = self.failures_left > 0 or (
            self.broken_prefix is not None
            and operation == "put_if_absent"
            and key.startswith(self.broken_prefix)
        )
        self.failures_left = max(self.failures_left - 1, 0)
        answer = None
        if not down or self.landed:
            plain = InMemorySnapshotStore()
            plain._data = self.data
            answer = getattr(plain, operation)(*([key] if key else []), *value)
        if down:
            raise StoreDown
        return answer

    def put(self, key, value):
        return self._run("put", key, value)

    def put_if_absent(self, key, value):
        return self._run("put_if_absent", key, value)

    def get(self, key):
        return self._run("get", key)

    def delete(self, key):
        return self._run("delete", key)

    def items(self):
        return self._run("items")


@pytest.fixture
def no_pauses(monkeypatch):
    monkeypatch.setattr(
        "eggnest.comparison_jobs.END_RETRY_PAUSES_SECONDS", (0, 0, 0), raising=False
    )


def failing_containers() -> Containers:
    containers = Containers(max_active_per_caller=1)
    containers.store = FailingStore()
    containers.workers.store = containers.store
    for manager in (containers.a, containers.b):
        manager.set_snapshot_store(containers.store)
    return containers


@pytest.mark.parametrize("landed", [False, True])
# Five in a row can be every try to record that one worker didn't start.
@pytest.mark.parametrize("failures", [1, 2, 4])
@pytest.mark.parametrize("spawns", [True, False])
def test_a_store_that_fails_leaves_no_comparison_that_nobody_runs(
    no_pauses, landed, failures, spawns
):
    """Wherever the store fails while a comparison starts, for one operation
    or for several, the next try gets a comparison whose workers run, and
    nothing that has no worker uses the caller's one place."""
    step = 0
    raised = 0
    while True:
        containers = failing_containers()
        store, workers = containers.store, containers.workers
        store.landed = landed

        def fail(store=store):
            store.failures_left = failures

        def cannot_spawn(job_id, params):
            raise RuntimeError("no capacity")

        if not spawns:
            containers.a.set_external_runner(cannot_spawn)
        store.stop_at_step(step, fail)
        try:
            compare_states(containers.a, ["TX"])
        except Exception:
            raised += 1
        reached = not store.stops_left
        store.failures_left = 0
        if not reached:
            break

        # Every option in the store has a worker or has ended, also one that no
        # comparison lists.
        for job_id in containers.option_jobs():
            ended = f"{OPTION_PREFIX}{job_id}:end" in store.data
            assert ended or job_id in workers.spawned
        # And so has every option of every comparison.
        for entry in containers.entries():
            for option in containers.b.get(entry["job_id"]).options:
                job_id = next(
                    o["job_id"]
                    for o in entry["options"]
                    if o["option"] == option.option
                )
                assert option.status == "failed" or job_id in workers.spawned

        again = compare_states(containers.b, ["TX"])
        for worker_job in list(workers.spawned):
            workers.run(worker_job)
        assert containers.b.get(again.job_id).status == "succeeded"
        assert containers.a._options._jobs == {}
        step += 1
    assert step > 10
    assert raised > 3


def test_an_option_whose_end_cannot_be_written_is_deleted(no_pauses):
    """The worker didn't start, and the store refuses to record it."""
    containers = failing_containers()

    def cannot_spawn(job_id, params):
        # Its end can't be written, but its record can be deleted.
        containers.store.broken_prefix = f"{OPTION_PREFIX}{job_id}:end"
        raise RuntimeError("no capacity")

    containers.a.set_external_runner(cannot_spawn)
    status = compare_states(containers.a, ["CA"])

    assert status.status == "failed"
    containers.store.broken_prefix = None
    assert compare_states(containers.b, ["CA"]).job_id != status.job_id


def test_a_worker_that_cannot_start_while_the_store_fails_gives_a_failed_comparison(
    monkeypatch, no_pauses
):
    """Not a 503: the store answered every read and write that the comparison
    needs, and only recording the missing worker failed."""
    path, _, request_model = REQUESTS[0]
    body = request_model.model_dump(mode="json")
    containers = failing_containers()

    def cannot_spawn(job_id, params):
        containers.store.broken_prefix = OPTION_PREFIX
        raise RuntimeError("no capacity")

    containers.a.set_external_runner(cannot_spawn)
    monkeypatch.setattr(main, "comparison_jobs", containers.a)
    api = TestClient(main.app, raise_server_exceptions=False)
    response = api.post(f"{path}/jobs", json=body)

    assert response.status_code == 202
    assert response.json()["status"] == "failed"
    assert {option["status"] for option in response.json()["options"]} == {"failed"}

    # A repeat starts a new one.
    containers.store.broken_prefix = None
    containers.a.set_external_runner(containers.workers.spawn)
    again = api.post(f"{path}/jobs", json=body).json()
    assert again["job_id"] != response.json()["job_id"]
    assert again["status"] == "queued"


def test_when_the_store_stays_down_the_comparison_ends_after_15_minutes(
    monkeypatch, no_pauses
):
    """Nothing can be written, not even that the workers didn't start. What is
    left is a comparison that waits, as after a crash."""
    clock = Clock(monkeypatch)
    containers = failing_containers()
    store = containers.store

    def claimed(operation, key, value):
        return operation == "get" and any(
            k.startswith("comparison-claim:") and v["job_id"]
            for k, v in store.data.items()
        )

    def go_down():
        store.failures_left = 10_000

    store.stop(claimed, go_down)
    with pytest.raises(Exception, match="couldn't start"):
        compare_states(containers.a, ["TX"])
    store.failures_left = 0

    left = compare_states(containers.b, ["TX"])
    assert left.status == "queued"
    assert containers.workers.spawned == {}
    clock.move(901)
    assert containers.b.get(left.job_id).status == "failed"
    assert compare_states(containers.b, ["TX"]).job_id != left.job_id
    assert len(containers.workers.spawned) == 2


def test_a_comparison_that_could_not_start_says_so(monkeypatch, no_pauses):
    containers = failing_containers()
    store = containers.store
    monkeypatch.setattr(main, "comparison_jobs", containers.a)
    body = REQUESTS[0][2].model_dump(mode="json")

    def go_down():
        store.failures_left = 1

    # The write of the comparison itself.
    store.stop(lambda _, key, __: key.startswith("comparison:"), go_down)
    api = TestClient(main.app, raise_server_exceptions=False)
    response = api.post("/compare-states/jobs", json=body)

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert response.json()["detail"] == (
        "The calculation couldn't start. Please try again."
    )
    assert api.post("/compare-states/jobs", json=body).status_code == 202


@pytest.mark.parametrize("landed", [False, True])
def test_every_store_fault_while_submitting_gives_the_same_503(
    monkeypatch, no_pauses, landed
):
    """Whichever read or write fails, from the first look for a repeat to the
    last look at the new comparison. A repeat then succeeds, and finds the one
    whose workers did start."""
    path, _, request_model = REQUESTS[0]
    body = request_model.model_dump(mode="json")
    refused = refused_but_running = step = 0
    while True:
        containers = failing_containers()
        store, workers = containers.store, containers.workers
        store.landed = landed
        monkeypatch.setattr(main, "comparison_jobs", containers.a)
        api = TestClient(main.app, raise_server_exceptions=False)
        store.stop_at_step(step, lambda store=store: setattr(store, "failures_left", 1))

        response = api.post(f"{path}/jobs", json=body)
        if store.stops_left:
            break
        assert response.status_code in {202, 503}, step
        started = set(workers.spawned)
        if response.status_code == 503:
            refused += 1
            assert response.headers["Retry-After"] == "5"
            assert response.json()["detail"].endswith("Please try again.")

        again = api.post(f"{path}/jobs", json=body)
        assert again.status_code == 202
        assert again.json()["status"] == "queued"
        assert len(workers.spawned) == 3
        if started:
            assert set(workers.spawned) == started
            refused_but_running += response.status_code == 503
        step += 1
    # The first claim read, the closure of the hour before and its two reads,
    # the listing, and the last read are among them.
    assert refused > 10
    assert refused_but_running >= 5


def job_managers(store) -> dict:
    """A manager of each kind over one store, whose workers never start."""
    managers = {
        "simulation_jobs": simulation_jobs.SimulationJobManager(
            max_workers=1, ttl_seconds=3600, max_records=100, snapshot_store=store
        ),
        "core_jobs": simulation_jobs.CoreJobManager(
            max_workers=1, ttl_seconds=3600, max_records=100, snapshot_store=store
        ),
        "comparison_jobs": make_manager(store),
    }
    for jobs in managers.values():
        jobs.set_external_runner(lambda job_id, work: None)
    return managers


@pytest.mark.parametrize(
    ("path", "submit_to", "body"),
    [
        ("/simulate/jobs", "/simulate/jobs", base_input()),
        ("/core/jobs", "/core/jobs", build_us_retirement_scenario(base_input())),
        (
            "/comparison-jobs",
            "/compare-states/jobs",
            StateComparisonInput(base_input=base_input(), compare_states=["TX"]),
        ),
    ],
    ids=["simulation", "core", "comparison"],
)
def test_a_store_that_is_down_never_looks_like_a_job_that_is_gone(
    monkeypatch, no_pauses, path, submit_to, body
):
    store = FailingStore()
    for name, jobs in job_managers(store).items():
        monkeypatch.setattr(main, name, jobs)
    api = TestClient(main.app, raise_server_exceptions=False)
    body = body.model_dump(mode="json")

    def down(step, request):
        store.failures_left = 0
        store.stop_at_step(step, lambda: setattr(store, "failures_left", 10_000))
        response = request()
        reached = not store.stops_left
        store.failures_left = 0
        store._stops.clear()
        return response if reached else None

    job_id = api.post(submit_to, json=body).json()["job_id"]
    step = 0
    while response := down(step, lambda: api.get(f"{path}/{job_id}")):
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        assert "may still be running" in response.json()["detail"]
        assert api.get(f"{path}/{job_id}").json()["status"] == "queued"
        step += 1
    assert step >= 2

    step = 0
    while response := down(step, lambda: api.post(submit_to, json=body)):
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        step += 1
    assert step >= 1


def test_a_fault_in_our_own_code_is_not_blamed_on_the_store(monkeypatch):
    jobs = job_managers(InMemorySnapshotStore())["simulation_jobs"]
    job_id = jobs.submit(base_input()).job_id
    monkeypatch.setattr(jobs, "_read", lambda job_id: {}["missing"])
    monkeypatch.setattr(main, "simulation_jobs", jobs)
    api = TestClient(main.app, raise_server_exceptions=False)
    assert api.get(f"/simulate/jobs/{job_id}").status_code == 500


# === The ids that an address accepts ===


def test_only_ids_the_server_makes_reach_the_store(monkeypatch):
    """An id becomes part of a key, so ``<id>:end`` would read a job's end as
    a job, and store another copy of it."""
    store = StagedStore()
    runs = {"/simulate/jobs/{job_id}": None, "/core/jobs/{job_id}": None}
    for name, manager_class, path, work in (
        (
            "simulation_jobs",
            simulation_jobs.SimulationJobManager,
            "/simulate/jobs/{job_id}",
            base_input(),
        ),
        (
            "core_jobs",
            simulation_jobs.CoreJobManager,
            "/core/jobs/{job_id}",
            build_us_retirement_scenario(base_input()),
        ),
    ):
        jobs = manager_class(
            max_workers=1, ttl_seconds=3600, max_records=100, snapshot_store=store
        )
        monkeypatch.setattr(main, name, jobs)
        runs[path] = jobs.submit(work).job_id
        jobs._executor.shutdown(wait=True)
    comparisons = make_manager(store)
    monkeypatch.setattr(main, "comparison_jobs", comparisons)
    runs["/comparison-jobs/{job_id}"] = compare_states(comparisons, ["TX"]).job_id
    comparisons._options._executor.shutdown(wait=True)

    # Every address that takes a job id, a new one included.
    paths = {path for path in main.app.openapi()["paths"] if "{job_id}" in path}
    assert paths == set(runs)

    client = TestClient(main.app)
    for path, job_id in runs.items():
        assert client.get(path.format(job_id=job_id)).status_code == 200
        before = dict(store.data)
        store.steps.clear()
        for wrong in (
            f"{job_id}:end",
            f"{job_id}%0A",
            f"{job_id}0",
            job_id[:-1],
            job_id.upper(),
            # Not a version 4 id.
            f"{job_id[:12]}1{job_id[13:]}",
            f"{job_id[:16]}7{job_id[17:]}",
            "unknown",
        ):
            response = client.get(path.format(job_id=wrong))
            assert response.status_code == 404, wrong
            assert "not found" in response.json()["detail"]
        assert store.steps == []
        assert store.data == before


# === The deadline and the sweep ===


def test_a_comparison_and_its_options_go_together(monkeypatch, workers):
    """An hour after it was submitted, however late its options finished."""
    clock = Clock(monkeypatch)
    manager = make_manager(workers.store)
    manager.set_external_runner(workers.spawn)
    job_id = compare_states(manager, ["TX"]).job_id
    clock.move(600)
    for worker_job in list(workers.spawned):
        workers.run(worker_job)

    clock.move(2999)
    status = manager.get(job_id)
    assert status.status == "succeeded"
    assert len(status.result.results) == 2
    submitted, completed = map(
        datetime.fromisoformat, (status.created_at, status.completed_at)
    )
    assert (completed - submitted).total_seconds() == 600

    clock.move(2)
    assert manager.get(job_id) is None
    # Out of sight at once, and deleted by the next sweep, a minute later.
    clock.move(60)
    assert manager.get(job_id) is None
    assert not [k for k, _ in workers.store.items() if k.startswith(OPTION_PREFIX)]

    # Without Modal, this process forgets them too.
    local = make_manager()
    compare_states(local, ["TX"])
    local._options._executor.shutdown(wait=True)
    clock.move(3661)
    local.sweep()
    assert local._options._jobs == {}


def test_a_comparison_without_a_deadline_is_deleted(manager, workers):
    """As an earlier version of this code stored them on staging."""
    job_id = compare_states(manager, ["TX"]).job_id
    key = f"comparison:{job_id}"
    entry = dict(workers.store.get(key))
    entry.pop("deadline", None)
    workers.store.put(key, {**entry, "updated_at": entry["created_at"]})
    # The last release's simulations have none either, and are not ours.
    other = {"status": "running", "updated_at": entry["created_at"]}
    workers.store.put("simulation:other", other)

    assert manager.get(job_id) is None
    make_manager(workers.store).sweep()
    assert workers.store.get(key) is None
    assert workers.store.get("simulation:other") == other


def test_a_read_that_meets_the_deadline_reports_no_failure(monkeypatch):
    """Whatever the read is doing when the hour ends and another container
    deletes the comparison, it answers as before or says it is gone."""
    clock = Clock(monkeypatch)
    seen = []

    def make():
        containers = Containers()
        containers.job_id = compare_states(containers.a, ["TX"]).job_id
        for worker_job in containers.workers.spawned:
            containers.workers.run(worker_job)
        clock.move(3599)
        containers.a.sweep()
        return containers

    def meanwhile(containers):
        clock.move(2)
        containers.b.sweep()

    def read(containers):
        seen.append(containers.a.get(containers.job_id))

    for _ in at_every_step(make, read, meanwhile):
        assert seen[-1] is None or seen[-1].status == "succeeded"
    assert None in seen


def test_results_are_not_removed_to_make_room(monkeypatch, workers):
    """Losing one option would change a comparison that has ended, so a new
    one is refused instead, until the old ones are past their hour."""
    clock = Clock(monkeypatch)
    manager = make_manager(workers.store, max_option_records=5)
    manager.set_external_runner(workers.spawn)
    first = compare_states(manager, ["TX"]).job_id
    second = compare_states(manager, ["FL", "AK"]).job_id
    for worker_job in list(workers.spawned):
        workers.run(worker_job)

    with pytest.raises(ComparisonLimitReached, match="in the past hour"):
        compare_states(manager, ["WA"])

    clock.move(3599)
    assert manager.get(first).status == "succeeded"
    assert manager.get(second).status == "succeeded"
    # Before the next sweep.
    clock.move(2)
    assert compare_states(manager, ["WA"]).status == "queued"


def test_options_whose_comparison_was_never_written_count_toward_the_limit(
    monkeypatch, no_pauses
):
    """Every start fails at the write of the comparison itself, which leaves
    its two options, ended, and nothing that lists them."""
    clock = Clock(monkeypatch)
    containers = failing_containers()
    containers.a._max_option_records = 5
    store = containers.store

    def fail_to_start(state):
        store.stop(
            lambda _, key, __: key.startswith("comparison:"),
            lambda: setattr(store, "failures_left", 1),
        )
        with pytest.raises(Exception, match="couldn't start"):
            compare_states(containers.a, [state])

    fail_to_start("TX")
    fail_to_start("FL")
    assert containers.entries() == []
    assert len(containers.option_jobs()) == 4

    # Two more would make six. One more, the base state alone, makes five.
    with pytest.raises(ComparisonLimitReached, match="in the past hour"):
        compare_states(containers.a, ["WA"])
    assert len(containers.option_jobs()) == 4
    assert compare_states(containers.a, ["CA"]).status == "queued"

    # They stop counting at their deadline, swept or not.
    clock.move(3601)
    assert compare_states(containers.a, ["WA"]).status == "queued"


@pytest.mark.parametrize(
    ("method", "path", "body", "code"),
    [
        ("GET", "/simulate/jobs/unknown", None, 404),
        ("GET", "/core/jobs/unknown", None, 404),
        ("GET", "/comparison-jobs/unknown", None, 404),
        ("POST", "/simulate/jobs", base_input().model_dump_json(), 202),
        (
            "POST",
            "/core/jobs",
            build_us_retirement_scenario(base_input()).model_dump_json(),
            202,
        ),
        # Refused requests count as well.
        ("POST", "/simulate/jobs", "{}", 422),
        ("POST", "/simulate/jobs", "not JSON", 422),
        (
            "POST",
            "/simulate/jobs",
            base_input(n_simulations=100_000)
            .model_copy(update={"n_simulations": 100_001})
            .model_dump_json(),
            None,
        ),
        ("POST", "/core/jobs", "{}", 422),
        ("POST", "/compare-states/jobs", "{}", 422),
        ("POST", "/compare-ss-timing/jobs", "{}", 422),
        ("POST", "/compare-allocations/jobs", "{}", 422),
    ],
)
def test_any_job_request_deletes_what_is_over_an_hour_old(
    monkeypatch, workers, method, path, body, code
):
    """Inputs, results and hashed addresses go after an hour even if nobody
    compares anything again. The one thing left is the claim, which holds only
    a hash and an id, and it goes within the next hour."""
    clock = Clock(monkeypatch, datetime(2026, 12, 24, 12, 30, tzinfo=UTC))
    store = workers.store
    manager = make_manager(store)
    manager.set_external_runner(workers.spawn)
    monkeypatch.setattr(main, "comparison_jobs", manager)
    for name, manager_class in (
        ("simulation_jobs", simulation_jobs.SimulationJobManager),
        ("core_jobs", simulation_jobs.CoreJobManager),
    ):
        jobs = manager_class(
            max_workers=1, ttl_seconds=3600, max_records=100, snapshot_store=store
        )
        jobs.set_external_runner(lambda job_id, work: None)
        monkeypatch.setattr(main, name, jobs)

    def request():
        response = TestClient(main.app).request(method, path, content=body)
        assert response.status_code < 500
        assert code in {None, response.status_code}

    def stored(prefix=""):
        return {
            key
            for key, _ in store.items()
            if key.startswith(prefix) and not key.startswith("comparison-claim:")
        }

    # One job of each kind.
    main.simulation_jobs.submit(base_input())
    main.core_jobs.submit(build_us_retirement_scenario(base_input()))
    compare_states(manager, ["TX"])
    clock.move(600)
    for worker_job in list(workers.spawned):
        workers.run(worker_job)
    old = stored()
    clock.move(1200)
    newer = compare_states(manager, ["FL"], caller="5.6.7.8").job_id
    both = stored()

    # 59 and 29 minutes old: nothing goes.
    clock.move(1740)
    request()
    assert both <= stored()

    # 61 and 31 minutes old: the older ones go, whole.
    clock.move(120)
    request()
    assert not old & stored()
    assert both - old <= stored()
    assert f"comparison:{newer}" in stored()

    # An hour later nothing is left but a job this request itself submitted.
    clock.move(3601)
    request()
    assert len(stored()) == (code == 202)
    claims = [v for k, v in store.items() if k.startswith("comparison-claim:")]
    assert all(set(claim) == {"job_id", "created_at", "deadline"} for claim in claims)
    clock.move(3601)
    request()
    assert len(store.items()) == (code == 202)


def test_a_failing_sweep_fails_no_request(monkeypatch):
    class BrokenStore(StagedStore):
        def items(self):
            raise ConnectionError

    manager = make_manager(BrokenStore())
    monkeypatch.setattr(main, "comparison_jobs", manager)

    assert TestClient(main.app).get("/comparison-jobs/unknown").status_code == 404


# === Any mix of option outcomes ===

OUTCOMES = ("queued", "running", "succeeded", "failed", "dead", "missing")


@settings(max_examples=150, deadline=None)
@given(outcomes=st.lists(st.sampled_from(OUTCOMES), min_size=2, max_size=5))
def test_every_mix_of_options_gives_one_consistent_status(outcomes):
    """The comparison ends exactly when every option has, keeps exactly the
    succeeded rows, and once ended stays as it is even if workers turn up."""
    states = ["CA", "AK", "FL", "TX", "WA"][: len(outcomes)]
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


@pytest.mark.parametrize(("path", "comparison", "request_model"), REQUESTS)
def test_every_status_names_the_same_kind_and_options(
    monkeypatch, workers, path, comparison, request_model
):
    """The page takes a status only with the kind it asked for, an overall
    progress from 0 to 1, and the options of the first answer in their order.
    """
    manager = make_manager(workers.store)
    manager.set_external_runner(workers.spawn)
    monkeypatch.setattr(main, "comparison_jobs", manager)
    api = TestClient(main.app)
    answer = api.post(f"{path}/jobs", json=request_model.model_dump(mode="json"))
    first = answer.json()
    options = [option["option"] for option in first["options"]]

    done, dead, gone, *others = workers.spawned
    states = [first]
    for change in (
        lambda: workers.age(done, 0, status="running", progress=0.1),
        lambda: [workers.run(job_id) for job_id in (done, *others)],
        lambda: workers.age(dead, WORKER_SILENCE_LIMIT_SECONDS + 1, status="running"),
        lambda: workers.store.delete(f"{OPTION_PREFIX}{gone}"),
    ):
        change()
        states.append(api.get(f"/comparison-jobs/{first['job_id']}").json())

    assert [state["status"] for state in states] == [
        "queued",
        "running",
        "running",
        "running",
        "partial",
    ]
    for state in states:
        assert state["kind"] == comparison.kind
        assert [option["option"] for option in state["options"]] == options
        assert 0 <= state["progress"] <= 1
        assert all(0 <= option["progress"] <= 1 for option in state["options"])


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


@pytest.mark.parametrize("path", ["/compare-allocations", "/compare-allocations/jobs"])
def test_mixes_are_refused_for_a_list_of_accounts(client, path):
    """Each account has its own fund, so the simulator ignores the mix and
    every row would be the same portfolio."""
    accounts = [{"account_type": "taxable", "fund": "vt", "balance": 100_000}]
    body = AllocationInput(base_input=base_input(holdings=accounts)).model_dump(
        mode="json"
    )

    response = client.post(path, json=body)

    assert response.status_code == 422
    assert "each account already has its own fund" in response.json()["detail"]
    assert FakeSimulator.runs == []

    # An empty list means one portfolio.
    body["base_input"]["holdings"] = []
    assert client.post(path, json=body).status_code < 300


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


def test_states_pair_stored_paths(manager, workers, monkeypatch):
    original = FakeSimulator.run

    def run(simulator):
        result = original(simulator)
        # Both medians are 20. Paired savings are -20, 10 and 10.
        values = [0, 20, 30] if simulator.params.state == "CA" else [20, 10, 20]
        simulator._total_taxes = np.repeat(values, [30, 30, 40])
        return result.model_copy(update={"total_taxes_median": 20})

    monkeypatch.setattr(FakeSimulator, "run", run)
    job = compare_states(manager, ["TX"])
    for worker in workers.spawned:
        workers.run(worker)
    status = manager.get(job.job_id)
    assert status.result.tax_savings_vs_base == {"CA": 0, "TX": 10.0000}
    assert "path_taxes" not in status.model_dump_json()


@pytest.mark.parametrize("path,comparison,request_model", REQUESTS)
def test_workers_share_draws(manager, workers, path, comparison, request_model):
    first = manager.submit(comparison, request_model, "caller")
    assert manager.submit(comparison, request_model, "caller").job_id == first.job_id
    seeds = {params.random_seed for params in workers.spawned.values()}
    assert len(seeds) == 1 and None not in seeds
    assert request_model.base_input.random_seed is None
