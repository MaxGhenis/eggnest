"""Background jobs for long-running simulation and core engine requests.

Jobs run in this process, or in outside workers when an external runner is
configured. ``eggnest.job_store`` says how the store they share is used.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Event, Lock, Thread
from typing import Any, ClassVar

from pydantic import BaseModel, ValidationError

from eggnest.core.schemas import (
    EngineJobState,
    EngineJobStatus,
    EngineResult,
    EngineScenario,
)
from eggnest.job_store import (
    FINISHED_STATES,
    QUEUE_LIMIT_SECONDS,
    WORKER_HEARTBEAT_SECONDS,
    WORKER_SILENCE_LIMIT_SECONDS,
    GuardedStore,
    InMemorySnapshotStore,
    JobOver,
    JobSnapshotStore,
    StoredJobs,
    iso,
    new_job_id,
    now_iso,
    parse_timestamp,
)
from eggnest.models import (
    SimulationInput,
    SimulationJobState,
    SimulationJobStatus,
    SimulationResult,
)
from eggnest.simulation import MonteCarloSimulator

__all__ = [
    "QUEUE_LIMIT_SECONDS",
    "WORKER_SILENCE_LIMIT_SECONDS",
    "CoreJobManager",
    "InMemorySnapshotStore",
    "SimulationJobManager",
    "run_core_job_to_store",
    "run_simulation_job_to_store",
]

logger = logging.getLogger(__name__)


# Shared-store sweeps list the whole store (every job's snapshot), so each
# manager sweeps at most this often rather than on every 1-3 s poll.
SNAPSHOT_SWEEP_INTERVAL_SECONDS = 60.0

Update = Callable[..., None]


def _safe_error(exc: Exception) -> str:
    """Client-safe error message; the full traceback goes to server logs.

    Input-validation errors keep their detail because callers need it to fix
    their request; everything else is reduced to the exception class name.
    """
    logger.exception("Background job failed")
    if isinstance(exc, (ValueError, ValidationError)):
        return str(exc)[:500]
    return f"Internal error ({type(exc).__name__}); see server logs"


# === What a job does, wherever it runs ===


def _simulate(
    params: SimulationInput, update: Update, *, comparison: bool = False
) -> SimulationResult:
    """Run one simulation, reporting each simulated year."""
    simulator = MonteCarloSimulator(params)
    for event in simulator.run_with_progress():
        if event["type"] == "progress":
            update(
                status="running",
                current_year=float(event["year"]),
                total_years=int(event["total_years"]),
                progress=float(event.get("progress", 0)),
                message=event.get("message"),
                year_summary=event.get("year_summary"),
            )
        elif event["type"] == "complete":
            result = SimulationResult.model_validate(event["result"])
            if comparison:
                result.path_taxes = simulator._total_taxes.tolist()
            return result
    raise RuntimeError("Simulation job did not produce a result")


def _run_simulation(
    params: SimulationInput, update: Update, summary_only: bool = False
) -> dict:
    """The final fields of a simulation job.

    ``summary_only`` leaves the yearly paths and the year table out of the
    result, for callers that read only its totals.
    """
    update(status="running", message="Starting simulation")
    result = _simulate(params, update, comparison=summary_only)
    if summary_only:
        result = result.model_copy(
            update={"percentile_paths": {}, "year_breakdown": []}
        )
    return {"current_year": params.max_age - params.current_age, "result": result}


def _run_core(scenario: EngineScenario, update: Update) -> dict:
    """The final fields of a core engine job."""
    update(status="running", progress=0.01, message="Starting core engine")
    if scenario.engine == "us_retirement":
        from eggnest.core.us_retirement import build_us_retirement_result

        params = SimulationInput.model_validate(scenario.inputs)
        result = _simulate(params, update)
        return {
            "current_year": params.max_age - params.current_age,
            "result": build_us_retirement_result(scenario, params, result),
        }

    from eggnest.core.router import run_core_scenario

    update(status="running", progress=0.25, message="Running core engine")
    return {"result": run_core_scenario(scenario)}


# === Job managers, one per kind of job ===


@dataclass
class _JobRecord:
    job_id: str
    params: SimulationInput
    status: SimulationJobState
    current_year: float
    total_years: int
    progress: float
    message: str | None
    year_summary: dict | None
    result: SimulationResult | None
    error: str | None
    created_at: str
    updated_at: str
    completed_at: str | None
    future: Future | None = None
    deadline: str | None = None

    @property
    def work(self) -> SimulationInput:
        return self.params

    def snapshot(self) -> SimulationJobStatus:
        return SimulationJobStatus(
            job_id=self.job_id,
            status=self.status,
            current_year=self.current_year,
            total_years=self.total_years,
            progress=self.progress,
            message=self.message,
            year_summary=self.year_summary,
            result=self.result,
            error=self.error,
            created_at=self.created_at,
            updated_at=self.updated_at,
            completed_at=self.completed_at,
        )


@dataclass
class _CoreJobRecord:
    job_id: str
    scenario: EngineScenario
    status: EngineJobState
    progress: float
    current_year: float | None
    total_years: int | None
    message: str | None
    year_summary: dict | None
    result: EngineResult | None
    error: str | None
    created_at: str
    updated_at: str
    completed_at: str | None
    future: Future | None = None
    deadline: str | None = None

    @property
    def work(self) -> EngineScenario:
        return self.scenario

    def snapshot(self) -> EngineJobStatus:
        return EngineJobStatus(
            job_id=self.job_id,
            status=self.status,
            engine=self.scenario.engine,
            country=self.scenario.country,
            progress=self.progress,
            current_year=self.current_year,
            total_years=self.total_years,
            message=self.message,
            year_summary=self.year_summary,
            result=self.result,
            error=self.error,
            created_at=self.created_at,
            updated_at=self.updated_at,
            completed_at=self.completed_at,
        )


class _JobManager:
    """Pollable background jobs of one kind.

    With a store, the store holds the truth about every job and this process's
    own registry only what its threads need. Without one, the registry is all
    there is.
    """

    status_model: ClassVar[type[BaseModel]]
    default_prefix: ClassVar[str]
    thread_name_prefix: ClassVar[str]

    def __init__(
        self,
        max_workers: int,
        ttl_seconds: int,
        max_records: int,
        snapshot_store: JobSnapshotStore | None = None,
        snapshot_prefix: str | None = None,
        snapshot_sweep_interval_seconds: float = SNAPSHOT_SWEEP_INTERVAL_SECONDS,
    ):
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix=self.thread_name_prefix,
        )
        self._ttl_seconds = ttl_seconds
        self._max_records = max_records
        self._snapshot_sweep_interval = snapshot_sweep_interval_seconds
        self._last_snapshot_sweep: datetime | None = None
        self._external_runner: Callable[[str, Any], None] | None = None
        self._jobs: dict[str, Any] = {}
        self._lock = Lock()
        self.set_snapshot_store(snapshot_store, snapshot_prefix)

    def set_snapshot_store(
        self, snapshot_store: JobSnapshotStore | None, prefix: str | None = None
    ) -> None:
        """Configure the shared status store used across API containers."""
        self._stored = (
            None
            if snapshot_store is None
            else StoredJobs(GuardedStore(snapshot_store), prefix or self.default_prefix)
        )

    def set_external_runner(self, runner: Callable[[str, Any], None] | None) -> None:
        """Run newly submitted jobs outside this API process when configured."""
        self._external_runner = runner

    def submit(self, work):
        """Start a job and return its first status."""
        self._cleanup()
        now = datetime.now(UTC)
        record = self._new_record(
            work.model_copy(deep=True),
            created_at=iso(now),
            updated_at=iso(now),
            deadline=iso(now + timedelta(seconds=self._ttl_seconds)),
        )
        self._add(record)
        self._start(record)
        return record.snapshot()

    def get(self, job_id: str):
        self._cleanup()
        return self._read(job_id)

    def sweep(self) -> None:
        """Delete expired jobs without submitting or reading one."""
        self._cleanup()

    def _new_record(self, work, **times: str):
        """A queued job for this work."""
        raise NotImplementedError

    def _execute(self, work, update: Update) -> dict:
        """Do the work and return the job's final fields."""
        raise NotImplementedError

    def _add(self, record) -> None:
        """Make a job readable, before anything works on it."""
        with self._lock:
            self._jobs[record.job_id] = record
        if self._stored is not None:
            self._stored.create(
                record.job_id,
                record.snapshot().model_dump(mode="json"),
                record.deadline,
            )

    def _start(self, record) -> None:
        """Hand a job to a worker, in this process or outside it."""
        job_id = record.job_id
        if self._external_runner is None:
            with self._lock:
                record.future = self._executor.submit(self._run, job_id)
            return
        try:
            self._external_runner(job_id, record.work.model_copy(deep=True))
        except Exception as exc:
            now = now_iso()
            self._update(
                job_id,
                status="failed",
                message="Failed to start worker",
                error=_safe_error(exc),
                updated_at=now,
                completed_at=now,
            )
        finally:
            # The external worker reports through the snapshot store; the local
            # record would stay "queued" forever, so drop it here.
            with self._lock:
                self._jobs.pop(job_id, None)

    def _read(self, job_id: str):
        if self._stored is not None:
            data = self._stored.read(
                job_id, may_be_lost=self._external_runner is not None
            )
            return None if data is None else self.status_model.model_validate(data)
        with self._lock:
            record = self._jobs.get(job_id)
            return record.snapshot() if record else None

    def _run(self, job_id: str) -> None:
        """Run one job on a thread of this process."""

        def update(**updates: object) -> None:
            self._update(job_id, updated_at=now_iso(), **updates)

        with self._lock:
            record = self._jobs.get(job_id)
        if record is None:
            return
        try:
            outcome = self._execute(record.work, update)
            update(
                status="succeeded",
                progress=1,
                message="Complete",
                completed_at=now_iso(),
                **outcome,
            )
        except JobOver:
            logger.warning("Job %s was over; its thread stopped", job_id)
        except Exception as exc:
            error = _safe_error(exc)
            try:
                update(
                    status="failed",
                    message="Failed",
                    error=error,
                    completed_at=now_iso(),
                )
            except JobOver:
                logger.warning("Job %s was over before it failed", job_id)

    def _update(self, job_id: str, **updates: object) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                raise JobOver
            for key, value in updates.items():
                setattr(record, key, value)
            if self._stored is None:
                return
            snapshot = record.snapshot().model_dump(mode="json")
            if record.status in FINISHED_STATES:
                self._stored.end(job_id, **snapshot)
            else:
                self._stored.report(job_id, **snapshot)

    def _cleanup(self) -> None:
        now = datetime.now(UTC)
        self._cleanup_registry(now)
        # The shared store also holds jobs this container never ran (external
        # runners, other containers), so its expiry cannot depend on the
        # local registry being over capacity.
        self._cleanup_snapshots(now)

    def _cleanup_registry(self, now: datetime) -> None:
        with self._lock:
            for job_id, record in list(self._jobs.items()):
                # Every job goes at its deadline. A record without one expires
                # after its completion or, if a worker was lost, its last
                # update, so the registry cannot grow without bound.
                expires = parse_timestamp(record.deadline)
                if expires is None:
                    expires = parse_timestamp(
                        record.completed_at or record.updated_at
                    ) + timedelta(seconds=self._ttl_seconds)
                if now > expires:
                    self._jobs.pop(job_id, None)

            finished = [
                record
                for record in self._jobs.values()
                if record.status in FINISHED_STATES
            ]
            if self._max_records is None or len(finished) <= self._max_records:
                return
            finished.sort(key=lambda record: record.updated_at)
            # As in the shared store, only finished records count toward
            # capacity: queued and running jobs can't push out a result a
            # client is about to read.
            for record in finished[: len(finished) - self._max_records]:
                self._jobs.pop(record.job_id, None)
                if self._stored is not None:
                    self._stored.remove(record.job_id)

    def _cleanup_snapshots(self, now: datetime) -> None:
        if self._stored is None:
            return
        # Claim the sweep under the lock so concurrent requests run at most
        # one sweep per interval; the sweep itself (remote I/O) runs unlocked.
        with self._lock:
            if is_sweep_recent(
                self._last_snapshot_sweep, now, self._snapshot_sweep_interval
            ):
                return
            self._last_snapshot_sweep = now
        self._stored.sweep(
            self._stored.store.items(),
            now=now,
            ttl_seconds=self._ttl_seconds,
            max_records=self._max_records,
        )


def is_sweep_recent(last: datetime | None, now: datetime, interval: float) -> bool:
    """Whether the last sweep makes another one unnecessary.

    A last sweep in the future means the clock was set back, not that sweeps
    can wait until it catches up.
    """
    return last is not None and 0 <= (now - last).total_seconds() < interval


class SimulationJobManager(_JobManager):
    """Background US simulations for API clients that prefer polling."""

    status_model = SimulationJobStatus
    default_prefix = "simulation:"
    thread_name_prefix = "simulation-job"

    def _new_record(self, work: SimulationInput, **times: str) -> _JobRecord:
        return _JobRecord(
            job_id=new_job_id(),
            params=work,
            status="queued",
            current_year=0,
            total_years=work.max_age - work.current_age,
            progress=0,
            message="Queued",
            year_summary=None,
            result=None,
            error=None,
            completed_at=None,
            **times,
        )

    def _execute(self, work: SimulationInput, update: Update) -> dict:
        return _run_simulation(work, update)


class CoreJobManager(_JobManager):
    """Background jobs for stable core engine envelopes."""

    status_model = EngineJobStatus
    default_prefix = "core:"
    thread_name_prefix = "core-job"

    def _new_record(self, work: EngineScenario, **times: str) -> _CoreJobRecord:
        total_years = None
        if work.engine == "us_retirement":
            inputs = SimulationInput.model_validate(work.inputs)
            total_years = inputs.max_age - inputs.current_age
        return _CoreJobRecord(
            job_id=new_job_id(),
            scenario=work,
            status="queued",
            progress=0,
            current_year=0 if total_years is not None else None,
            total_years=total_years,
            message="Queued",
            year_summary=None,
            result=None,
            error=None,
            completed_at=None,
            **times,
        )

    def _execute(self, work: EngineScenario, update: Update) -> dict:
        return _run_core(work, update)


# === Outside workers ===


def _work_on_stored_job(
    store: JobSnapshotStore,
    prefix: str,
    job_id: str,
    execute: Callable[[Update], dict],
) -> None:
    """Run one stored job in an outside worker.

    Sends heartbeats while it works, records an error as the job's failure,
    and stops quietly at its next report once the job has ended, is gone or is
    out of time. An interrupt (preemption, or the time limit) is not recorded:
    after a preemption the same input restarts in another worker.
    """
    jobs = StoredJobs(store, prefix)
    lock = Lock()
    stopped = Event()

    def update(**updates: object) -> None:
        # The heartbeat and the simulation both read, change and write.
        with lock:
            jobs.report(job_id, **updates)

    def beat() -> None:
        while not stopped.wait(WORKER_HEARTBEAT_SECONDS):
            try:
                update()
            except JobOver:
                return
            except Exception:
                logger.exception("Job heartbeat failed")

    try:
        jobs.start(job_id)
        Thread(target=beat, name="job-heartbeat", daemon=True).start()
        outcome = execute(update)
        now = now_iso()
        with lock:
            jobs.end(
                job_id,
                **{
                    **outcome,
                    "status": "succeeded",
                    "progress": 1,
                    "message": "Complete",
                    "result": outcome["result"].model_dump(mode="json"),
                    "updated_at": now,
                    "completed_at": now,
                },
            )
    except JobOver:
        logger.warning("Job %s%s was over; its worker stopped", prefix, job_id)
    except Exception as exc:
        error = _safe_error(exc)
        with lock:
            jobs.fail(job_id, error)
    finally:
        stopped.set()


def run_simulation_job_to_store(
    job_id: str,
    params: SimulationInput,
    snapshot_store: JobSnapshotStore,
    snapshot_prefix: str = "simulation:",
    summary_only: bool = False,
) -> None:
    """Execute a submitted simulation job and record its end in the store.

    ``summary_only`` leaves the yearly paths and the year table out of the
    stored result, for callers that read only its totals.
    """
    _work_on_stored_job(
        snapshot_store,
        snapshot_prefix,
        job_id,
        lambda update: _run_simulation(params, update, summary_only),
    )


def run_core_job_to_store(
    job_id: str,
    scenario: EngineScenario,
    snapshot_store: JobSnapshotStore,
    snapshot_prefix: str = "core:",
) -> None:
    """Execute a submitted core engine job and record its end in the store."""
    _work_on_stored_job(
        snapshot_store,
        snapshot_prefix,
        job_id,
        lambda update: _run_core(scenario, update),
    )
