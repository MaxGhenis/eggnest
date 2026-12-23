"""Background comparisons: one simulation job per option.

A comparison is a parent record, written once, that lists its option jobs.
Nothing coordinates them: the comparison's state is worked out from those jobs
each time it is read, so there is no coordinator to die and concurrent polls
cannot overwrite each other.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock
from uuid import uuid4

from pydantic import BaseModel

from eggnest.comparisons import OPTION_COMPARISONS, OptionComparison
from eggnest.models import (
    ComparisonJobState,
    ComparisonJobStatus,
    ComparisonOptionStatus,
    SimulationInput,
    SimulationJobStatus,
)
from eggnest.simulation_jobs import (
    FINISHED_STATES,
    SNAPSHOT_SWEEP_INTERVAL_SECONDS,
    InMemorySnapshotStore,
    JobSnapshotStore,
    SimulationJobManager,
    _now_iso,
    _sweep_snapshots,
)

PARENT_PREFIX = "comparison:"
OPTION_PREFIX = "comparison-option:"
# One record listing the last hour's comparisons, for limits and repeats.
RECENT_KEY = "comparison-recent"


class ComparisonLimitReached(Exception):
    """Too many unfinished comparisons, for this caller or in total."""


class ComparisonJobManager:
    """Runs comparisons as groups of ordinary simulation jobs."""

    def __init__(
        self,
        max_workers: int,
        ttl_seconds: int,
        max_option_records: int,
        max_active_per_caller: int,
        max_active_options: int,
        snapshot_store: JobSnapshotStore | None = None,
    ):
        self._options = SimulationJobManager(
            max_workers=max_workers,
            ttl_seconds=ttl_seconds,
            max_records=max_option_records,
            snapshot_prefix=OPTION_PREFIX,
        )
        self._ttl_seconds = ttl_seconds
        self._max_active_per_caller = max_active_per_caller
        self._max_active_options = max_active_options
        self._last_sweep: datetime | None = None
        self._submit_lock = Lock()
        self._recent_lock = Lock()
        self._sweep_lock = Lock()
        self.set_snapshot_store(snapshot_store)

    def set_snapshot_store(self, snapshot_store: JobSnapshotStore | None) -> None:
        """Share comparisons across API containers, or keep them in memory."""
        self._store = snapshot_store or InMemorySnapshotStore()
        self._options.set_snapshot_store(snapshot_store, prefix=OPTION_PREFIX)

    def set_external_runner(
        self, runner: Callable[[str, SimulationInput], None] | None
    ) -> None:
        """Run options outside this API process when configured."""
        self._options.set_external_runner(runner)

    def submit(
        self, comparison: OptionComparison, request: BaseModel, caller: str
    ) -> ComparisonJobStatus:
        """Start a comparison, or return the same one if it already ran.

        Raises ValueError for an option that cannot be simulated, and
        ComparisonLimitReached when too much is already running.
        """
        # A repeated option is the same simulation. Validating here reports a
        # bad option to the caller instead of failing in a worker.
        options = {
            option: SimulationInput.model_validate(params.model_dump())
            for option, params in comparison.options(request)
        }
        payload = request.model_dump(mode="json")
        fingerprint = _digest(
            json.dumps([comparison.kind, payload], sort_keys=True).encode()
        )

        # Held while the options start, so a repeat that arrives meanwhile
        # finds this comparison.
        with self._submit_lock:
            earlier = self._recent().get(fingerprint)
            if earlier is not None:
                status = self.get(earlier["job_id"])
                if status is not None and status.status not in {"partial", "failed"}:
                    return status

            caller_key = _digest(caller.encode())
            self._check_limits(caller_key, len(options))

            jobs = [
                {"option": option, "job_id": self._options.submit(params).job_id}
                for option, params in options.items()
            ]
            job_id = uuid4().hex
            created_at = _now_iso()
            self._store.put(
                f"{PARENT_PREFIX}{job_id}",
                {
                    "job_id": job_id,
                    "kind": comparison.kind,
                    "request": payload,
                    "options": jobs,
                    "created_at": created_at,
                    # The sweep expires a record by this time.
                    "updated_at": created_at,
                },
            )
            entry = {
                "job_id": job_id,
                "caller": caller_key,
                "n_options": len(options),
                "created_at": created_at,
                "finished": False,
            }
            self._change_recent(lambda recent: recent.update({fingerprint: entry}))

        status = self.get(job_id)
        assert status is not None
        return status

    def get(self, job_id: str) -> ComparisonJobStatus | None:
        self.sweep()
        parent = self._store.get(f"{PARENT_PREFIX}{job_id}")
        if parent is None:
            return None
        comparison = OPTION_COMPARISONS[parent["kind"]]
        request = comparison.input_model.model_validate(parent["request"])

        options = []
        rows = []
        jobs = []
        for entry in parent["options"]:
            job = self._options.get(entry["job_id"])
            if job is None:
                options.append(
                    ComparisonOptionStatus(
                        option=entry["option"],
                        status="failed",
                        progress=1,
                        error="This result is no longer available.",
                    )
                )
                continue
            jobs.append(job)
            options.append(
                ComparisonOptionStatus(
                    option=entry["option"],
                    status=job.status,
                    progress=1 if job.status in FINISHED_STATES else job.progress,
                    error=job.error,
                )
            )
            if job.status == "succeeded" and job.result is not None:
                rows.append(comparison.row(request, entry["option"], job.result))

        status = _overall_status([option.status for option in options])
        ended = status in {"succeeded", "partial", "failed"}
        updated_at = max((job.updated_at for job in jobs), default=parent["created_at"])
        return ComparisonJobStatus(
            job_id=job_id,
            kind=parent["kind"],
            status=status,
            progress=sum(option.progress for option in options) / len(options),
            options=options,
            result=comparison.combine(request, rows) if rows else None,
            error=(
                next((option.error for option in options if option.error), None)
                if status == "failed"
                else None
            ),
            created_at=parent["created_at"],
            updated_at=updated_at,
            completed_at=updated_at if ended else None,
        )

    def _recent(self) -> dict[str, dict]:
        """The last hour's comparisons by fingerprint."""
        now = datetime.now(UTC)
        recent = self._store.get(RECENT_KEY) or {}
        return {
            fingerprint: dict(entry)
            for fingerprint, entry in recent.items()
            if not self._is_expired(entry, now)
        }

    def _is_expired(self, entry: dict, now: datetime) -> bool:
        created = datetime.fromisoformat(entry["created_at"].replace("Z", "+00:00"))
        return (now - created).total_seconds() > self._ttl_seconds

    def _change_recent(self, change: Callable[[dict[str, dict]], None]) -> dict:
        """Apply one change to the shared list, and drop its expired entries.

        Reads the list again just before writing it, because another container
        may have added to it since. The store has no compare-and-set, so this
        narrows that race to one read and one write rather than closing it.
        """
        with self._recent_lock:
            recent = self._recent()
            change(recent)
            self._store.put(RECENT_KEY, recent)
        return recent

    def _check_limits(self, caller: str, adding: int) -> None:
        recent = self._recent()
        if self._limit_problem(recent, caller, adding) is None:
            return
        # Nothing marks an entry finished when its comparison ends, so ask
        # before refusing. Asking only now keeps the usual submit quick.
        finished = {
            entry["job_id"]
            for entry in recent.values()
            if entry["finished"] or self._is_finished(entry["job_id"])
        }

        def mark_finished(recent: dict[str, dict]) -> None:
            for entry in recent.values():
                entry["finished"] = entry["finished"] or entry["job_id"] in finished

        recent = self._change_recent(mark_finished)
        problem = self._limit_problem(recent, caller, adding)
        if problem is not None:
            raise ComparisonLimitReached(problem)

    def _limit_problem(
        self, recent: dict[str, dict], caller: str, adding: int
    ) -> str | None:
        active = [entry for entry in recent.values() if not entry["finished"]]
        if (
            sum(entry["caller"] == caller for entry in active)
            >= self._max_active_per_caller
        ):
            return (
                f"You already have {self._max_active_per_caller} comparisons "
                "running. Please wait for one to finish, then try again."
            )
        if (
            sum(entry["n_options"] for entry in active) + adding
            > self._max_active_options
        ):
            return (
                "Too many comparisons are running right now. "
                "Please try again in a few minutes."
            )
        return None

    def _is_finished(self, job_id: str) -> bool:
        parent = self._store.get(f"{PARENT_PREFIX}{job_id}")
        if parent is None:
            return True
        for entry in parent["options"]:
            job: SimulationJobStatus | None = self._options.get(entry["job_id"])
            if job is not None and job.status not in FINISHED_STATES:
                return False
        return True

    def sweep(self) -> None:
        """Delete what is over an hour old, at most once a minute.

        The records hold a household's inputs and results, and the list of
        recent comparisons holds hashed addresses. Requests for other kinds of
        job call this too, so they don't outstay the hour just because nobody
        is comparing.
        """
        now = datetime.now(UTC)
        with self._sweep_lock:
            if (
                self._last_sweep is not None
                and (now - self._last_sweep).total_seconds()
                < SNAPSHOT_SWEEP_INTERVAL_SECONDS
            ):
                return
            self._last_sweep = now
        _sweep_snapshots(
            self._store,
            PARENT_PREFIX,
            now=now,
            ttl_seconds=self._ttl_seconds,
            # Applies to records marked finished; parents never are.
            max_records=0,
        )
        recent = self._store.get(RECENT_KEY) or {}
        if any(self._is_expired(entry, now) for entry in recent.values()):
            self._change_recent(lambda recent: None)
        self._options.sweep()


def _overall_status(states: list[str]) -> ComparisonJobState:
    if all(state == "queued" for state in states):
        return "queued"
    if not FINISHED_STATES.issuperset(states):
        return "running"
    if all(state == "succeeded" for state in states):
        return "succeeded"
    if all(state == "failed" for state in states):
        return "failed"
    return "partial"


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()[:32]
