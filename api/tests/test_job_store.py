"""Races between the containers and workers that share the job store.

Every test runs for the three kinds of job: the main simulator's, the core
engine's and a comparison's options.
"""

from datetime import datetime

import pytest

from eggnest import simulation_jobs
from eggnest.comparison_jobs import OPTION_PREFIX
from eggnest.core.us_retirement import build_us_retirement_scenario
from eggnest.models import SimulationInput, SimulationResult
from eggnest.simulation_jobs import (
    CoreJobManager,
    SimulationJobManager,
    run_core_job_to_store,
    run_simulation_job_to_store,
)
from tests.job_doubles import Clock, StagedStore, at_every_step

HOUR = 3600
PARAMS = SimulationInput(
    current_age=65,
    max_age=68,
    initial_capital=100_000,
    annual_spending=10_000,
    n_simulations=100,
)


class FakeSimulator:
    """Three quick years. ``during`` runs in the second one."""

    years: list[int] = []
    during = staticmethod(lambda: None)
    error: Exception | None = None

    def __init__(self, params):
        pass

    def run_with_progress(self):
        for year in (1, 2, 3):
            FakeSimulator.years.append(year)
            if year == 2:
                FakeSimulator.during()
            yield {"type": "progress", "year": year, "total_years": 3, "progress": 0.3}
        if FakeSimulator.error:
            raise FakeSimulator.error
        result = SimulationResult(
            success_rate=0.75,
            median_final_value=1,
            mean_final_value=1,
            percentiles={"p5": 1, "p95": 1},
            total_withdrawn_median=1,
            total_taxes_median=1,
            net_withdrawn_median=0,
            percentile_paths={"p50": [1.0]},
            initial_withdrawal_rate=10,
        )
        yield {"type": "complete", "result": result.model_dump()}


@pytest.fixture(autouse=True)
def fake_simulator(monkeypatch):
    monkeypatch.setattr(FakeSimulator, "years", [])
    monkeypatch.setattr(FakeSimulator, "during", staticmethod(lambda: None))
    monkeypatch.setattr(FakeSimulator, "error", None)
    monkeypatch.setattr(simulation_jobs, "MonteCarloSimulator", FakeSimulator)


class Jobs:
    """One kind of job, two API containers and a worker, over one store."""

    def __init__(self, kind: str):
        self.store = StagedStore()
        self.prefix = {
            "simulation": "simulation:",
            "core": "core:",
            "option": OPTION_PREFIX,
        }[kind]
        self.is_core = kind == "core"
        self.work = build_us_retirement_scenario(PARAMS) if self.is_core else PARAMS
        self.a = self.container()
        self.b = self.container()

    def container(self, max_records=100, in_process=False, ttl_seconds=HOUR):
        manager = (CoreJobManager if self.is_core else SimulationJobManager)(
            max_workers=1,
            ttl_seconds=ttl_seconds,
            max_records=max_records,
            snapshot_store=self.store,
            snapshot_prefix=self.prefix,
        )
        if not in_process:
            manager.set_external_runner(lambda job_id, work: None)
        return manager

    def submit(self) -> str:
        return self.a.submit(self.work).job_id

    def run_worker(self, job_id: str) -> None:
        run = run_core_job_to_store if self.is_core else run_simulation_job_to_store
        run(job_id, self.work, self.store, snapshot_prefix=self.prefix)

    def key(self, job_id: str) -> str:
        return f"{self.prefix}{job_id}"

    def change(self, job_id: str, **changes) -> None:
        key = self.key(job_id)
        self.store.data[key] = {**self.store.data[key], **changes}

    def write_as_the_last_release_did(self, job_id: str, **changes) -> None:
        """One record per job, which holds its end itself and no deadline."""
        self.change(job_id, **changes)
        self.store.data[self.key(job_id)].pop("deadline", None)

    def stop_worker_before_it_writes(self, status: str, then) -> None:
        self.store.stop(
            lambda operation, _, value: operation == "put"
            and value.get("status") == status,
            then,
        )


KINDS = ["simulation", "core", "option"]


@pytest.fixture(params=KINDS)
def jobs(request):
    return Jobs(request.param)


@pytest.fixture(params=KINDS)
def submitted(request):
    """Makes one submitted job, ``job_id``, in a new store."""

    def make(**changes):
        jobs = Jobs(request.param)
        jobs.job_id = jobs.submit()
        jobs.told = []
        if changes:
            jobs.change(jobs.job_id, **changes)
        return jobs

    return make


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


# === An end never changes ===


def test_a_result_that_lands_as_a_reader_gives_up_stands(submitted, clock):
    """A silent worker delivers after all, at any point while a reader is
    giving up on it."""

    def make():
        jobs = submitted(status="running")
        clock.move(121)
        return jobs

    def give_up(jobs):
        jobs.told.append(jobs.a.get(jobs.job_id))

    def deliver(jobs):
        jobs.run_worker(jobs.job_id)
        jobs.told.append(jobs.b.get(jobs.job_id))

    outcomes = set()
    for jobs in at_every_step(make, give_up, deliver):
        by_b, by_a = jobs.told
        outcomes.add(by_b.status)
        # At worst the other answer is a moment old, never a different end.
        assert by_a == by_b or by_a.status == "running"
        assert jobs.a.get(jobs.job_id) == by_b
        assert jobs.b.get(jobs.job_id) == by_b
    # Delivered in time at first, and too late once the reader has written.
    assert outcomes == {"succeeded", "failed"}


@pytest.mark.parametrize("error", [None, ValueError("Cannot simulate this")])
def test_a_worker_cannot_change_what_a_reader_was_told(submitted, clock, error):
    """A reader gives up at any point of the worker's run, also as the worker
    is about to write its result or its error."""
    FakeSimulator.error = error
    given_up = 0

    def give_up(jobs):
        clock.move(121)
        jobs.told.append(jobs.a.get(jobs.job_id))

    for jobs in at_every_step(
        submitted, lambda jobs: jobs.run_worker(jobs.job_id), give_up
    ):
        final = jobs.b.get(jobs.job_id)
        assert final.completed_at
        told = jobs.told[0]
        if told.completed_at:
            given_up += "stopped before it finished" in told.error if told.error else 0
            assert final == told
        assert jobs.a.get(jobs.job_id) == final
    assert given_up > 3


def test_progress_in_flight_cannot_undo_an_end(jobs, clock):
    """A progress report is on its way to the store when a reader gives up.
    The worker then stops at its next report."""
    job_id = jobs.submit()
    told = []

    def give_up():
        clock.move(121)
        told.append(jobs.a.get(job_id))

    FakeSimulator.during = lambda: jobs.stop_worker_before_it_writes("running", give_up)
    jobs.run_worker(job_id)

    assert told[0].status == "failed"
    assert jobs.b.get(job_id) == told[0]
    assert FakeSimulator.years == [1, 2, 3]
    assert jobs.a.get(job_id) == told[0]


def test_two_readers_that_give_up_at_once_say_the_same(jobs, clock):
    job_id = jobs.submit()
    jobs.change(job_id, status="running")
    clock.move(121)
    told = []

    def other_reader():
        clock.move(1)
        told.append(jobs.b.get(job_id))

    jobs.stop_worker_before_it_writes("failed", other_reader)

    assert jobs.a.get(job_id) == told[0]
    assert jobs.b.get(job_id) == told[0]


# === Nothing comes back after deletion ===


@pytest.mark.parametrize("error", [None, ValueError("Cannot simulate this")])
def test_a_write_in_flight_does_not_bring_back_a_deleted_job(submitted, clock, error):
    """The sweep deletes the job at any point of its worker's run."""
    FakeSimulator.error = error

    def delete(jobs):
        clock.move(HOUR + 1)
        assert jobs.b.get("another") is None
        assert jobs.store.data == {}

    for jobs in at_every_step(
        submitted, lambda jobs: jobs.run_worker(jobs.job_id), delete
    ):
        assert jobs.store.data == {}
        assert jobs.a.get(jobs.job_id) is None


def test_a_reader_does_not_bring_back_a_deleted_job(submitted, clock):
    """The hour ends and the sweep deletes the job while a reader gives up
    on it."""

    def make():
        jobs = submitted(status="running")
        clock.move(HOUR - 1)
        jobs.a.get("another")
        return jobs

    def delete(jobs):
        clock.move(2)
        assert jobs.b.get("another") is None
        assert jobs.store.data == {}

    for jobs in at_every_step(make, lambda jobs: jobs.a.get(jobs.job_id), delete):
        assert jobs.store.data == {}
        assert jobs.a.get(jobs.job_id) is None


@pytest.mark.parametrize("swept", [False, True])
def test_a_worker_that_fails_after_the_hour_writes_nothing(jobs, clock, swept):
    """Its last step was long, and fails without another report before it."""
    job_id = jobs.submit()
    before = []

    def long_step():
        clock.move(HOUR + 1)
        if swept:
            jobs.b.get("another")
        before.append(dict(jobs.store.data))
        raise ValueError("Cannot simulate this")

    FakeSimulator.during = long_step
    jobs.run_worker(job_id)

    assert jobs.store.data == before[0]
    assert (jobs.store.data == {}) == swept
    assert jobs.a.get(job_id) is None


def test_a_result_is_gone_at_the_deadline_before_any_sweep(jobs, clock):
    """An hour after the job was submitted, not after it finished."""
    job_id = jobs.submit()
    clock.move(600)
    jobs.run_worker(job_id)

    clock.move(HOUR - 601)
    status = jobs.a.get(job_id)
    assert (status.status, status.current_year) == ("succeeded", 3)
    # Whole, with the yearly paths that only comparisons leave out.
    result = status.result.model_dump()
    if jobs.is_core:
        result = result["outputs"]["us_simulation_result"]
    assert result["percentile_paths"] == {"p50": [1.0]}
    waiting = jobs.submit()
    clock.move(2)
    assert jobs.a.get(job_id) is None

    # Nor does a job that never ended outlive it, where none can be lost.
    clock.move(HOUR - 60)
    jobs.a.sweep()
    clock.move(59)
    assert waiting in " ".join(jobs.store.data)
    assert jobs.container(in_process=True)._read(waiting) is None


def test_the_container_that_deletes_can_have_a_faster_clock(jobs, clock):
    """Its clock says the hour is over up to two minutes before the worker's
    does, and the worker still knows to stop."""
    job_id = jobs.submit()

    def delete():
        clock.move(HOUR - 118)
        with clock.ahead(119):
            assert jobs.b.get(job_id) is None
        assert jobs.store.data == {}

    jobs.stop_worker_before_it_writes("running", delete)
    jobs.run_worker(job_id)

    assert jobs.store.data == {}
    assert FakeSimulator.years == []


def test_a_worker_whose_job_is_gone_does_nothing(jobs):
    jobs.run_worker("gone")

    assert jobs.store.data == {}
    assert FakeSimulator.years == []


def test_a_worker_past_the_deadline_does_nothing(jobs, clock):
    """Nobody has asked for anything since, so nothing was swept. The deadline
    is the job's own: this one was given half an hour."""
    job_id = jobs.container(ttl_seconds=HOUR // 2).submit(jobs.work).job_id
    jobs.change(job_id, status="running")
    clock.move(HOUR // 2 + 1)
    before = dict(jobs.store.data)

    jobs.run_worker(job_id)

    assert jobs.store.data == before
    assert FakeSimulator.years == []


def test_a_job_removed_to_make_room_stays_gone(submitted, clock):
    """Its worker was given up on, but was only slow: the job is removed at any
    point of its run."""
    removed = 0

    def give_up_and_remove(jobs):
        clock.move(121)
        told = jobs.a.get(jobs.job_id)
        jobs.container(max_records=0).get("another")
        jobs.told.append(told.completed_at is not None)
        assert (jobs.a.get(jobs.job_id) is None) == jobs.told[0]

    for jobs in at_every_step(
        submitted, lambda jobs: jobs.run_worker(jobs.job_id), give_up_and_remove
    ):
        if jobs.told[0]:
            removed += 1
            assert jobs.a.get(jobs.job_id) is None
            assert jobs.b.get(jobs.job_id) is None
            # What keeps it gone stays, without the result.
            ends = [v for k, v in jobs.store.data.items() if k.endswith(":end")]
            assert [set(end) for end in ends] == [{"status", "created_at", "deadline"}]
            created, deadline = (
                datetime.fromisoformat(ends[0][name])
                for name in ("created_at", "deadline")
            )
            assert (deadline - created).total_seconds() == HOUR
    assert removed > 3


def test_a_thread_of_this_process_does_not_bring_its_job_back(jobs, clock):
    """Without Modal the same rules hold: the job is deleted while it runs."""
    local = jobs.container(in_process=True)

    def delete():
        clock.move(HOUR + 1)
        assert jobs.b.get("another") is None
        assert jobs.store.data == {}

    FakeSimulator.during = delete
    job_id = local.submit(jobs.work).job_id
    local._executor.shutdown(wait=True)

    assert FakeSimulator.years == [1, 2]
    assert jobs.store.data == {}
    assert local.get(job_id) is None

    # A thread's error ends its job, as a worker's does.
    FakeSimulator.during = lambda: None
    FakeSimulator.error = ValueError("Cannot simulate this")
    local = jobs.container(in_process=True)
    job_id = local.submit(jobs.work).job_id
    local._executor.shutdown(wait=True)
    assert jobs.b.get(job_id).status == "failed"
    assert jobs.b.get(job_id).error == "Cannot simulate this"


# === Waiting, silence and clocks ===


def test_a_worker_that_starts_too_late_ends_its_job_unasked(jobs, clock):
    """Nobody polls, so the worker itself finds that the job waited too long."""
    in_time, too_late = jobs.submit(), jobs.submit()
    clock.move(899)
    jobs.run_worker(in_time)
    assert FakeSimulator.years == [1, 2, 3]
    clock.move(2)
    jobs.run_worker(too_late)
    assert FakeSimulator.years == [1, 2, 3]
    assert "failed" in [value["status"] for value in jobs.store.data.values()]

    assert jobs.a.get(in_time).status == "succeeded"
    status = jobs.a.get(too_late)
    assert status.status == "failed"
    assert "waited too long" in status.error


@pytest.mark.parametrize(
    ("worker_ahead", "silent_for", "status"),
    [
        # Clocks may differ by about 100 seconds without harm to a worker that
        # reports every 20.
        (-99, 20, "running"),
        (119, 0, "running"),
        (0, 121, "failed"),
    ],
)
def test_a_wrong_clock_does_not_keep_a_job_alive(
    jobs, clock, worker_ahead, silent_for, status
):
    """A small difference harms no worker, and a time from the far future is a
    wrong clock, not a sign of life."""
    job_id, other = jobs.submit(), jobs.submit()
    with clock.ahead(worker_ahead):
        jobs.stop_worker_before_it_writes("succeeded", _stop_the_worker)
        with pytest.raises(KeyboardInterrupt):
            jobs.run_worker(job_id)
    clock.move(silent_for)

    assert jobs.a.get(job_id).status == status
    jobs.change(other, status="running", updated_at="2999-01-01T00:00:00Z")
    assert jobs.a.get(other).status == "failed"


def _stop_the_worker():
    raise KeyboardInterrupt


def test_a_job_from_the_far_future_is_deleted(jobs, clock):
    with clock.ahead(30 * 24 * HOUR):
        job_id = jobs.submit()

    assert jobs.b.get(job_id) is None
    assert jobs.store.data == {}


def test_sweeps_go_on_after_the_clock_is_set_back(jobs, clock):
    with clock.ahead(24 * HOUR):
        jobs.a.get("another")
    jobs.submit()
    clock.move(HOUR + 1)

    jobs.a.get("another")

    assert jobs.store.data == {}


# === Jobs from the release before this one ===


def test_a_worker_of_the_last_release_is_given_its_fifteen_minutes(jobs, clock):
    """It sends no heartbeat, so only its time limit says that it is dead."""
    job_id = jobs.submit()
    jobs.write_as_the_last_release_did(job_id, status="running")

    clock.move(899)
    assert jobs.a.get(job_id).status == "running"
    clock.move(2)
    assert jobs.a.get(job_id).status == "failed"


def test_a_job_the_last_release_submitted_runs(jobs, clock):
    """Its record has no deadline, so the worker gives it an hour."""
    in_time, too_late = jobs.submit(), jobs.submit()
    jobs.write_as_the_last_release_did(in_time)
    jobs.write_as_the_last_release_did(too_late, status="running")

    clock.move(60)
    jobs.run_worker(in_time)
    assert jobs.a.get(in_time).status == "succeeded"

    clock.move(HOUR)
    FakeSimulator.years.clear()
    jobs.run_worker(too_late)
    assert FakeSimulator.years == []


def test_an_end_the_last_release_wrote_stands(submitted, clock):
    """An old worker writes its result into the job's own record at any point
    while a reader gives up on it, and another reader sees that result."""

    def make():
        jobs = submitted()
        jobs.write_as_the_last_release_did(jobs.job_id, status="running")
        clock.move(901)
        return jobs

    def old_worker_finishes(jobs):
        done = clock.time.isoformat()
        jobs.write_as_the_last_release_did(
            jobs.job_id, status="succeeded", updated_at=done, completed_at=done
        )
        jobs.told.append(jobs.b.get(jobs.job_id))

    def give_up(jobs):
        jobs.told.append(jobs.a.get(jobs.job_id))

    for jobs in at_every_step(make, give_up, old_worker_finishes):
        by_b, by_a = jobs.told
        assert by_a == by_b
        assert jobs.a.get(jobs.job_id) == by_b
        assert jobs.b.get(jobs.job_id) == by_b


def test_giving_up_does_not_lose_a_result_the_last_release_wrote(submitted, clock):
    """Nobody has read the old worker's result when a reader, going by what it
    read before, gives up on the job."""
    from eggnest.job_store import StoredJobs

    jobs = submitted()
    done = clock.time.isoformat()
    jobs.write_as_the_last_release_did(jobs.job_id, status="succeeded", updated_at=done)

    ended = StoredJobs(jobs.store, jobs.prefix).fail(jobs.job_id, "Silent")

    assert (ended["status"], ended["error"]) == ("succeeded", None)
    assert ended["completed_at"] == done
    assert jobs.a.get(jobs.job_id).status == "succeeded"
