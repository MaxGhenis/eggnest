"""In-process background jobs for long-running simulation requests."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Event, Lock, Thread
from typing import Protocol
from uuid import uuid4

from pydantic import ValidationError

from eggnest.core.schemas import (
    EngineJobState,
    EngineJobStatus,
    EngineResult,
    EngineScenario,
)
from eggnest.models import (
    SimulationInput,
    SimulationJobState,
    SimulationJobStatus,
    SimulationResult,
)
from eggnest.simulation import MonteCarloSimulator

logger = logging.getLogger(__name__)


# Shared-store sweeps list the whole store (every job's snapshot), so each
# manager sweeps at most this often rather than on every 1-3 s poll.
SNAPSHOT_SWEEP_INTERVAL_SECONDS = 60.0

# An outside worker rewrites its job's updated_at this often, so a slow step
# doesn't look like a dead worker.
WORKER_HEARTBEAT_SECONDS = 20.0
# Silence after which a worker counts as dead: several missed heartbeats, and
# room for a preempted worker to restart elsewhere.
WORKER_SILENCE_LIMIT_SECONDS = 120.0
# A job no worker has picked up in this long will not be waited for.
QUEUE_LIMIT_SECONDS = 900.0

FINISHED_STATES = frozenset({"succeeded", "failed"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _safe_error(exc: Exception) -> str:
    """Client-safe error message; the full traceback goes to server logs.

    Input-validation errors keep their detail because callers need it to fix
    their request; everything else is reduced to the exception class name.
    """
    logger.exception("Background job failed")
    if isinstance(exc, (ValueError, ValidationError)):
        return str(exc)[:500]
    return f"Internal error ({type(exc).__name__}); see server logs"


class JobSnapshotStore(Protocol):
    """Minimal shared store for job status snapshots."""

    def put(self, key: str, value: dict) -> None: ...

    def get(self, key: str) -> dict | None: ...

    def delete(self, key: str) -> None: ...

    def items(self) -> list[tuple[str, dict]]: ...


class InMemorySnapshotStore:
    """Job store for one process, used when no shared store is configured."""

    def __init__(self) -> None:
        self._data: dict[str, dict] = {}
        self._lock = Lock()

    def put(self, key: str, value: dict) -> None:
        with self._lock:
            self._data[key] = value

    def get(self, key: str) -> dict | None:
        with self._lock:
            return self._data.get(key)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def items(self) -> list[tuple[str, dict]]:
        with self._lock:
            return list(self._data.items())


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


class SimulationJobManager:
    """Small in-memory job manager for API clients that prefer polling."""

    def __init__(
        self,
        max_workers: int,
        ttl_seconds: int,
        max_records: int,
        snapshot_store: JobSnapshotStore | None = None,
        snapshot_prefix: str = "simulation:",
        snapshot_sweep_interval_seconds: float = SNAPSHOT_SWEEP_INTERVAL_SECONDS,
    ):
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="simulation-job",
        )
        self._ttl_seconds = ttl_seconds
        self._max_records = max_records
        self._snapshot_store = snapshot_store
        self._snapshot_prefix = snapshot_prefix
        self._snapshot_sweep_interval = snapshot_sweep_interval_seconds
        self._last_snapshot_sweep: datetime | None = None
        self._external_runner: Callable[[str, SimulationInput], None] | None = None
        self._jobs: dict[str, _JobRecord] = {}
        self._lock = Lock()

    def set_snapshot_store(
        self, snapshot_store: JobSnapshotStore | None, prefix: str = "simulation:"
    ) -> None:
        """Configure the shared status store used across API containers."""
        self._snapshot_store = snapshot_store
        self._snapshot_prefix = prefix

    def set_external_runner(
        self, runner: Callable[[str, SimulationInput], None] | None
    ) -> None:
        """Run newly submitted jobs outside this API process when configured."""
        self._external_runner = runner

    def submit(self, params: SimulationInput) -> SimulationJobStatus:
        self._cleanup()
        job_id = uuid4().hex
        now = _now_iso()
        record = _JobRecord(
            job_id=job_id,
            params=params.model_copy(deep=True),
            status="queued",
            current_year=0,
            total_years=params.max_age - params.current_age,
            progress=0,
            message="Queued",
            year_summary=None,
            result=None,
            error=None,
            created_at=now,
            updated_at=now,
            completed_at=None,
        )

        with self._lock:
            self._jobs[job_id] = record
            self._put_snapshot(record)

        if self._external_runner is not None:
            try:
                self._external_runner(job_id, record.params.model_copy(deep=True))
            except Exception as exc:
                self._update(
                    job_id,
                    status="failed",
                    message="Failed to start worker",
                    error=_safe_error(exc),
                    updated_at=_now_iso(),
                    completed_at=_now_iso(),
                )
            # The external worker reports through the snapshot store; the
            # local record would stay "queued" forever, so drop it here.
            with self._lock:
                self._jobs.pop(job_id, None)
            return record.snapshot()

        with self._lock:
            record.future = self._executor.submit(self._run, job_id)

        return record.snapshot()

    def sweep(self) -> None:
        """Delete expired jobs without submitting or reading one."""
        self._cleanup()

    def get(self, job_id: str) -> SimulationJobStatus | None:
        self._cleanup()
        snapshot = self._get_snapshot(job_id)
        if snapshot is not None:
            return snapshot
        with self._lock:
            record = self._jobs.get(job_id)
            if record:
                return record.snapshot()
        return self._get_snapshot(job_id)

    def _run(self, job_id: str) -> None:
        self._update(
            job_id,
            status="running",
            message="Starting simulation",
            updated_at=_now_iso(),
        )
        try:
            with self._lock:
                record = self._jobs[job_id]
                params = record.params

            simulator = MonteCarloSimulator(params)
            for event in simulator.run_with_progress():
                if event["type"] == "progress":
                    self._update(
                        job_id,
                        status="running",
                        current_year=float(event["year"]),
                        total_years=int(event["total_years"]),
                        progress=float(event.get("progress", 0)),
                        message=event.get("message"),
                        year_summary=event.get("year_summary"),
                        updated_at=_now_iso(),
                    )
                elif event["type"] == "complete":
                    result = SimulationResult.model_validate(event["result"])
                    now = _now_iso()
                    self._update(
                        job_id,
                        status="succeeded",
                        current_year=params.max_age - params.current_age,
                        progress=1,
                        message="Complete",
                        result=result,
                        updated_at=now,
                        completed_at=now,
                    )
        except (
            Exception
        ) as exc:  # pragma: no cover - defensive catch for worker threads
            now = _now_iso()
            self._update(
                job_id,
                status="failed",
                message="Failed",
                error=_safe_error(exc),
                updated_at=now,
                completed_at=now,
            )

    def _update(self, job_id: str, **updates: object) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return
            for key, value in updates.items():
                setattr(record, key, value)
            self._put_snapshot(record)

    def _snapshot_key(self, job_id: str) -> str:
        return f"{self._snapshot_prefix}{job_id}"

    def _put_snapshot(self, record: _JobRecord) -> None:
        if self._snapshot_store is None:
            return
        self._snapshot_store.put(
            self._snapshot_key(record.job_id),
            record.snapshot().model_dump(mode="json"),
        )

    def _get_snapshot(self, job_id: str) -> SimulationJobStatus | None:
        if self._snapshot_store is None:
            return None
        key = self._snapshot_key(job_id)
        data = self._snapshot_store.get(key)
        # Only outside workers send heartbeats, and only they can die without
        # taking this process with them.
        if data and self._external_runner is not None:
            data = _end_lost_job(self._snapshot_store, key, data)
        return SimulationJobStatus.model_validate(data) if data else None

    def _cleanup(self) -> None:
        now = datetime.now(UTC)
        with self._lock:
            removable = []
            for job_id, record in self._jobs.items():
                # Finished records expire after their completion; records that
                # stop receiving updates (e.g. a lost worker) expire on their
                # last update so the local store cannot grow without bound.
                reference = (
                    record.completed_at or record.updated_at
                    if record.status in {"succeeded", "failed"}
                    else record.updated_at
                )
                completed = datetime.fromisoformat(reference.replace("Z", "+00:00"))
                if (now - completed).total_seconds() > self._ttl_seconds:
                    removable.append(job_id)

            for job_id in removable:
                self._jobs.pop(job_id, None)

            if len(self._jobs) > self._max_records:
                finished = [
                    record
                    for record in self._jobs.values()
                    if record.status in {"succeeded", "failed"}
                ]
                finished.sort(key=lambda record: record.updated_at)
                # As in the shared store, only finished records count toward
                # capacity: queued and running jobs can't push out a result a
                # client is about to read.
                excess = max(len(finished) - self._max_records, 0)
                for record in finished[:excess]:
                    self._jobs.pop(record.job_id, None)
                    if self._snapshot_store is not None:
                        self._snapshot_store.delete(self._snapshot_key(record.job_id))

        # The shared store also holds jobs this container never ran (external
        # runners, other containers), so its expiry cannot depend on the
        # local registry being over capacity.
        self._cleanup_snapshots(now)

    def _cleanup_snapshots(self, now: datetime) -> None:
        if self._snapshot_store is None:
            return
        # Claim the sweep under the lock so concurrent requests run at most
        # one sweep per interval; the sweep itself (remote I/O) runs unlocked.
        with self._lock:
            if (
                self._last_snapshot_sweep is not None
                and (now - self._last_snapshot_sweep).total_seconds()
                < self._snapshot_sweep_interval
            ):
                return
            self._last_snapshot_sweep = now
        _sweep_snapshots(
            self._snapshot_store,
            self._snapshot_prefix,
            now=now,
            ttl_seconds=self._ttl_seconds,
            max_records=self._max_records,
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


class CoreJobManager:
    """In-memory background jobs for stable core engine envelopes."""

    def __init__(
        self,
        max_workers: int,
        ttl_seconds: int,
        max_records: int,
        snapshot_store: JobSnapshotStore | None = None,
        snapshot_prefix: str = "core:",
        snapshot_sweep_interval_seconds: float = SNAPSHOT_SWEEP_INTERVAL_SECONDS,
    ):
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="core-job",
        )
        self._ttl_seconds = ttl_seconds
        self._max_records = max_records
        self._snapshot_store = snapshot_store
        self._snapshot_prefix = snapshot_prefix
        self._snapshot_sweep_interval = snapshot_sweep_interval_seconds
        self._last_snapshot_sweep: datetime | None = None
        self._external_runner: Callable[[str, EngineScenario], None] | None = None
        self._jobs: dict[str, _CoreJobRecord] = {}
        self._lock = Lock()

    def set_snapshot_store(
        self, snapshot_store: JobSnapshotStore | None, prefix: str = "core:"
    ) -> None:
        """Configure the shared status store used across API containers."""
        self._snapshot_store = snapshot_store
        self._snapshot_prefix = prefix

    def set_external_runner(
        self, runner: Callable[[str, EngineScenario], None] | None
    ) -> None:
        """Run newly submitted jobs outside this API process when configured."""
        self._external_runner = runner

    def submit(self, scenario: EngineScenario) -> EngineJobStatus:
        self._cleanup()
        job_id = uuid4().hex
        now = _now_iso()
        total_years = None
        if scenario.engine == "us_retirement":
            inputs = SimulationInput.model_validate(scenario.inputs)
            total_years = inputs.max_age - inputs.current_age

        record = _CoreJobRecord(
            job_id=job_id,
            scenario=scenario.model_copy(deep=True),
            status="queued",
            progress=0,
            current_year=0 if total_years is not None else None,
            total_years=total_years,
            message="Queued",
            year_summary=None,
            result=None,
            error=None,
            created_at=now,
            updated_at=now,
            completed_at=None,
        )

        with self._lock:
            self._jobs[job_id] = record
            self._put_snapshot(record)

        if self._external_runner is not None:
            try:
                self._external_runner(job_id, record.scenario.model_copy(deep=True))
            except Exception as exc:
                self._update(
                    job_id,
                    status="failed",
                    message="Failed to start worker",
                    error=_safe_error(exc),
                    updated_at=_now_iso(),
                    completed_at=_now_iso(),
                )
            # The external worker reports through the snapshot store; the
            # local record would stay "queued" forever, so drop it here.
            with self._lock:
                self._jobs.pop(job_id, None)
            return record.snapshot()

        with self._lock:
            record.future = self._executor.submit(self._run, job_id)

        return record.snapshot()

    def get(self, job_id: str) -> EngineJobStatus | None:
        self._cleanup()
        snapshot = self._get_snapshot(job_id)
        if snapshot is not None:
            return snapshot
        with self._lock:
            record = self._jobs.get(job_id)
            if record:
                return record.snapshot()
        return self._get_snapshot(job_id)

    def _run(self, job_id: str) -> None:
        self._update(
            job_id,
            status="running",
            progress=0.01,
            message="Starting core engine",
            updated_at=_now_iso(),
        )
        try:
            with self._lock:
                scenario = self._jobs[job_id].scenario

            if scenario.engine == "us_retirement":
                result = self._run_us_retirement(job_id, scenario)
            else:
                from eggnest.core.router import run_core_scenario

                self._update(
                    job_id,
                    status="running",
                    progress=0.25,
                    message="Running core engine",
                    updated_at=_now_iso(),
                )
                result = run_core_scenario(scenario)

            now = _now_iso()
            self._update(
                job_id,
                status="succeeded",
                progress=1,
                message="Complete",
                result=result,
                updated_at=now,
                completed_at=now,
            )
        except (
            Exception
        ) as exc:  # pragma: no cover - defensive catch for worker threads
            now = _now_iso()
            self._update(
                job_id,
                status="failed",
                message="Failed",
                error=_safe_error(exc),
                updated_at=now,
                completed_at=now,
            )

    def _run_us_retirement(self, job_id: str, scenario: EngineScenario) -> EngineResult:
        from eggnest.core.us_retirement import build_us_retirement_result

        params = SimulationInput.model_validate(scenario.inputs)
        simulator = MonteCarloSimulator(params)
        for event in simulator.run_with_progress():
            if event["type"] == "progress":
                self._update(
                    job_id,
                    status="running",
                    current_year=float(event["year"]),
                    total_years=int(event["total_years"]),
                    progress=float(event.get("progress", 0)),
                    message=event.get("message"),
                    year_summary=event.get("year_summary"),
                    updated_at=_now_iso(),
                )
            elif event["type"] == "complete":
                simulation_result = SimulationResult.model_validate(event["result"])
                return build_us_retirement_result(scenario, params, simulation_result)
        raise RuntimeError("Core job did not produce a result")

    def _update(self, job_id: str, **updates: object) -> None:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return
            for key, value in updates.items():
                setattr(record, key, value)
            self._put_snapshot(record)

    def _snapshot_key(self, job_id: str) -> str:
        return f"{self._snapshot_prefix}{job_id}"

    def _put_snapshot(self, record: _CoreJobRecord) -> None:
        if self._snapshot_store is None:
            return
        self._snapshot_store.put(
            self._snapshot_key(record.job_id),
            record.snapshot().model_dump(mode="json"),
        )

    def _get_snapshot(self, job_id: str) -> EngineJobStatus | None:
        if self._snapshot_store is None:
            return None
        key = self._snapshot_key(job_id)
        data = self._snapshot_store.get(key)
        # Only outside workers send heartbeats, and only they can die without
        # taking this process with them.
        if data and self._external_runner is not None:
            data = _end_lost_job(self._snapshot_store, key, data)
        return EngineJobStatus.model_validate(data) if data else None

    def _cleanup(self) -> None:
        now = datetime.now(UTC)
        with self._lock:
            removable = []
            for job_id, record in self._jobs.items():
                # Finished records expire after their completion; records that
                # stop receiving updates (e.g. a lost worker) expire on their
                # last update so the local store cannot grow without bound.
                reference = (
                    record.completed_at or record.updated_at
                    if record.status in {"succeeded", "failed"}
                    else record.updated_at
                )
                completed = datetime.fromisoformat(reference.replace("Z", "+00:00"))
                if (now - completed).total_seconds() > self._ttl_seconds:
                    removable.append(job_id)

            for job_id in removable:
                self._jobs.pop(job_id, None)

            if len(self._jobs) > self._max_records:
                finished = [
                    record
                    for record in self._jobs.values()
                    if record.status in {"succeeded", "failed"}
                ]
                finished.sort(key=lambda record: record.updated_at)
                # As in the shared store, only finished records count toward
                # capacity: queued and running jobs can't push out a result a
                # client is about to read.
                excess = max(len(finished) - self._max_records, 0)
                for record in finished[:excess]:
                    self._jobs.pop(record.job_id, None)
                    if self._snapshot_store is not None:
                        self._snapshot_store.delete(self._snapshot_key(record.job_id))

        # The shared store also holds jobs this container never ran (external
        # runners, other containers), so its expiry cannot depend on the
        # local registry being over capacity.
        self._cleanup_snapshots(now)

    def _cleanup_snapshots(self, now: datetime) -> None:
        if self._snapshot_store is None:
            return
        # Claim the sweep under the lock so concurrent requests run at most
        # one sweep per interval; the sweep itself (remote I/O) runs unlocked.
        with self._lock:
            if (
                self._last_snapshot_sweep is not None
                and (now - self._last_snapshot_sweep).total_seconds()
                < self._snapshot_sweep_interval
            ):
                return
            self._last_snapshot_sweep = now
        _sweep_snapshots(
            self._snapshot_store,
            self._snapshot_prefix,
            now=now,
            ttl_seconds=self._ttl_seconds,
            max_records=self._max_records,
        )


def _parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _snapshot_reference(value: object) -> tuple[bool, datetime | None]:
    """Whether a snapshot is finished, and the time its expiry counts from."""
    if not isinstance(value, dict):
        return False, None
    done = value.get("status") in {"succeeded", "failed"}
    reference = _parse_timestamp(
        (value.get("completed_at") or value.get("updated_at"))
        if done
        else value.get("updated_at")
    )
    return done, reference


def _sweep_snapshots(
    store: JobSnapshotStore,
    prefix: str,
    *,
    now: datetime,
    ttl_seconds: float,
    max_records: int,
) -> None:
    """Expire and trim one manager's snapshots in the shared store.

    Finished snapshots expire ``ttl_seconds`` after completion. Unfinished
    ones expire ``ttl_seconds`` after their last update, as the local
    registry does: a worker that dies (timeout, out of memory) never
    finishes its snapshot. Only finished snapshots count toward
    ``max_records``, so stuck or running jobs cannot push out results a
    client is about to read. Entries without a readable timestamp are left
    alone rather than failing the request that triggered the sweep.
    """
    finished = []
    for key, value in store.items():
        if not key.startswith(prefix):
            continue
        done, reference = _snapshot_reference(value)
        if reference is None:
            continue
        if (now - reference).total_seconds() > ttl_seconds:
            # A worker may have refreshed the snapshot since the listing, so
            # re-read it and delete only if it is still expired. The store
            # has no conditional delete, so this narrows the race to one
            # read-then-delete rather than closing it.
            done, reference = _snapshot_reference(store.get(key))
            if reference is None:
                continue
            if (now - reference).total_seconds() > ttl_seconds:
                store.delete(key)
                continue
        if done:
            finished.append((reference, key))

    excess = len(finished) - max_records
    if excess > 0:
        finished.sort()
        for _, key in finished[:excess]:
            store.delete(key)


def _lost_job_error(snapshot: dict, now: datetime) -> str | None:
    """Why a job run by an outside worker will never finish, if it won't."""
    updated = _parse_timestamp(snapshot.get("updated_at"))
    if updated is None:
        return None
    silence = (now - updated).total_seconds()
    status = snapshot.get("status")
    if status == "running" and silence > WORKER_SILENCE_LIMIT_SECONDS:
        return (
            "The calculation stopped before it finished. The server stops any "
            "that runs for 15 minutes. Please try again, with a shorter plan if "
            "this keeps happening."
        )
    if status == "queued" and silence > QUEUE_LIMIT_SECONDS:
        return (
            "The calculation waited too long to start because the service is "
            "busy. Please try again in a few minutes."
        )
    return None


def _end_lost_job(store: JobSnapshotStore, key: str, snapshot: dict) -> dict:
    """Record a job whose worker died as failed, and return its snapshot.

    The failure is stored, not just reported, so that every container gives
    the same answer and a worker that turns up late sees its job has ended.
    """
    if _lost_job_error(snapshot, datetime.now(UTC)) is None:
        return snapshot
    # The worker may have written since. The store has no compare-and-set, so
    # this narrows the race rather than closing it.
    snapshot = store.get(key) or snapshot
    error = _lost_job_error(snapshot, datetime.now(UTC))
    if error is None:
        return snapshot
    now = _now_iso()
    ended = {
        **snapshot,
        "status": "failed",
        "message": "Failed",
        "error": error,
        "updated_at": now,
        "completed_at": now,
    }
    store.put(key, ended)
    return ended


class _JobEnded(Exception):
    """The job already has its final state, so this worker should stop."""


@contextmanager
def _worker_job(
    store: JobSnapshotStore, key: str, model_cls, fallback: dict
) -> Iterator[Callable[..., None]]:
    """Report one job from an outside worker, and yield the update function.

    Sends heartbeats until the block ends, records an error raised in it as
    the job's failure, and stops the block quietly if the job has ended
    already. An interrupt (preemption, or the time limit) is not recorded:
    after a preemption the same input restarts in another worker.
    """
    lock = Lock()
    stopped = Event()

    def update(**updates: object) -> None:
        # The heartbeat and the simulation both read, change and write.
        with lock:
            current = store.get(key) or fallback
            if current.get("status") in FINISHED_STATES:
                raise _JobEnded
            payload = model_cls.model_validate(current).model_dump(mode="json")
            store.put(key, {**payload, **updates, "updated_at": _now_iso()})

    def beat() -> None:
        while not stopped.wait(WORKER_HEARTBEAT_SECONDS):
            try:
                update()
            except _JobEnded:
                return
            except Exception:
                logger.exception("Job heartbeat failed")

    heartbeat = Thread(target=beat, name="job-heartbeat", daemon=True)
    try:
        heartbeat.start()
        yield update
    except _JobEnded:
        logger.warning("Job %s had already ended; its worker stopped", key)
    except Exception as exc:
        with suppress(_JobEnded):
            update(
                status="failed",
                message="Failed",
                error=_safe_error(exc),
                completed_at=_now_iso(),
            )
    finally:
        stopped.set()


def run_simulation_job_to_store(
    job_id: str,
    params: SimulationInput,
    snapshot_store: JobSnapshotStore,
    snapshot_prefix: str = "simulation:",
    summary_only: bool = False,
) -> None:
    """Execute a legacy simulation job and persist status to a shared store.

    ``summary_only`` leaves the yearly paths and the year table out of the
    stored result, for callers that read only its totals.
    """
    key = f"{snapshot_prefix}{job_id}"
    now = _now_iso()
    fallback = SimulationJobStatus(
        job_id=job_id,
        status="queued",
        current_year=0,
        total_years=params.max_age - params.current_age,
        progress=0,
        message="Queued",
        year_summary=None,
        created_at=now,
        updated_at=now,
    ).model_dump(mode="json")

    with _worker_job(snapshot_store, key, SimulationJobStatus, fallback) as update:
        update(status="running", message="Starting simulation")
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
                if summary_only:
                    result = result.model_copy(
                        update={"percentile_paths": {}, "year_breakdown": []}
                    )
                update(
                    status="succeeded",
                    current_year=params.max_age - params.current_age,
                    progress=1,
                    message="Complete",
                    result=result.model_dump(mode="json"),
                    completed_at=_now_iso(),
                )
                return
        raise RuntimeError("Simulation job did not produce a result")


def run_core_job_to_store(
    job_id: str,
    scenario: EngineScenario,
    snapshot_store: JobSnapshotStore,
    snapshot_prefix: str = "core:",
) -> None:
    """Execute a core engine job and persist status to a shared store."""
    key = f"{snapshot_prefix}{job_id}"
    now = _now_iso()
    total_years = None
    if scenario.engine == "us_retirement":
        params = SimulationInput.model_validate(scenario.inputs)
        total_years = params.max_age - params.current_age
    fallback = EngineJobStatus(
        job_id=job_id,
        status="queued",
        engine=scenario.engine,
        country=scenario.country,
        progress=0,
        current_year=0 if total_years is not None else None,
        total_years=total_years,
        message="Queued",
        year_summary=None,
        created_at=now,
        updated_at=now,
    ).model_dump(mode="json")

    with _worker_job(snapshot_store, key, EngineJobStatus, fallback) as update:
        update(status="running", progress=0.01, message="Starting core engine")
        if scenario.engine == "us_retirement":
            from eggnest.core.us_retirement import build_us_retirement_result

            params = SimulationInput.model_validate(scenario.inputs)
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
                    simulation_result = SimulationResult.model_validate(event["result"])
                    result = build_us_retirement_result(
                        scenario, params, simulation_result
                    )
                    update(
                        status="succeeded",
                        progress=1,
                        current_year=params.max_age - params.current_age,
                        message="Complete",
                        result=result.model_dump(mode="json"),
                        completed_at=_now_iso(),
                    )
                    return
            raise RuntimeError("Core job did not produce a result")

        from eggnest.core.router import run_core_scenario

        update(status="running", progress=0.25, message="Running core engine")
        result = run_core_scenario(scenario)
        update(
            status="succeeded",
            progress=1,
            message="Complete",
            result=result.model_dump(mode="json"),
            completed_at=_now_iso(),
        )
