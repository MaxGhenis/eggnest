"""Background comparisons: one simulation job per option.

A comparison is an entry, written once, that lists its option jobs. Nothing
coordinates them: the comparison's state is worked out from those jobs each
time it is read, so there is no coordinator to die and concurrent polls cannot
overwrite each other. The entry and its options share one deadline, so they
disappear together.

A repeat is found through a claim, a key made from the caller, the tool and the
inputs. Claims are written with ``put_if_absent`` before any worker starts, so
of several containers that get the same request at once only one starts it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Lock

from pydantic import BaseModel

from eggnest.comparisons import OPTION_COMPARISONS, OptionComparison
from eggnest.job_store import (
    END_SUFFIX,
    FINISHED_STATES,
    GuardedStore,
    InMemorySnapshotStore,
    JobSnapshotStore,
    StoreUnavailable,
    is_expired,
    iso,
    lost_job_error,
    new_job_id,
)
from eggnest.models import (
    ComparisonJobState,
    ComparisonJobStatus,
    ComparisonOptionStatus,
    SimulationInput,
    SimulationJobStatus,
)
from eggnest.simulation_jobs import (
    SNAPSHOT_SWEEP_INTERVAL_SECONDS,
    SimulationJobManager,
    Update,
    _run_simulation,
    is_sweep_recent,
)

PARENT_PREFIX = "comparison:"
OPTION_PREFIX = "comparison-option:"
CLAIM_PREFIX = "comparison-claim:"

# How long to wait before each try at ending options that could not be started.
END_RETRY_PAUSES_SECONDS = (0.0, 0.2, 1.0)

logger = logging.getLogger(__name__)


class ComparisonLimitReached(Exception):
    """Too many comparisons, for this caller or in total."""


class ComparisonNotStarted(Exception):
    """The store failed while a comparison started. Trying again is safe."""


NOT_STARTED = "The calculation couldn't start. Please try again."
MAY_HAVE_STARTED = (
    "The comparison may have started, but we couldn't check. Please try again."
)


class _OptionJobs(SimulationJobManager):
    """The simulations behind comparisons, which keep only their totals.

    ComparisonJobManager writes, starts, reads and sweeps them with their
    comparison, so ``submit`` and ``get`` are not used.
    """

    default_prefix = OPTION_PREFIX

    def _execute(self, work: SimulationInput, update: Update) -> dict:
        return _run_simulation(work, update, summary_only=True)

    def new(self, params: SimulationInput, created_at: str, deadline: str):
        """A queued job that isn't stored yet."""
        return self._new_record(
            params, created_at=created_at, updated_at=created_at, deadline=deadline
        )

    def store(self, record) -> None:
        """Write a job without starting it. The write can land and still raise."""
        self._add(record)

    def start(self, record) -> None:
        self._start(record)

    def read(self, job_id: str) -> SimulationJobStatus | None:
        return self._read(job_id)

    def discard(self, record) -> None:
        """Delete a job that was never started."""
        self._forget(record)
        self._stored.store.delete(self._stored.key(record.job_id))

    def end_unstarted(self, records: list) -> None:
        """End jobs that no worker will run, although the store is failing.

        Tries a few times to record why. A job that still has no end is
        deleted instead, which readers also show as failed. If the store
        refuses that too, the job counts as queued until it has waited too
        long.
        """
        for record in records:
            self._forget(record)
        waiting = records
        for pause in END_RETRY_PAUSES_SECONDS:
            if not waiting:
                return
            time.sleep(pause)
            waiting = [record for record in waiting if not self._try_to_end(record)]
        for record in waiting:
            try:
                self.discard(record)
            except Exception:
                logger.exception("Option job %s stays queued", record.job_id)

    def _try_to_end(self, record) -> bool:
        try:
            self._stored.fail(record.job_id, NOT_STARTED)
        except Exception:
            logger.exception("Ending option job %s failed", record.job_id)
            return False
        return True

    def _forget(self, record) -> None:
        with self._lock:
            self._jobs.pop(record.job_id, None)

    def is_unfinished(self, job_id: str, listing: dict[str, dict]) -> bool:
        """Whether a job still runs or waits, going by a listing of the store."""
        key = self._stored.key(job_id)
        record = listing.get(key)
        if record is None or key + END_SUFFIX in listing:
            return False
        if (
            self._external_runner is not None
            and lost_job_error(record, datetime.now(UTC)) is not None
        ):
            # Reading it records that its worker is lost.
            job = self.read(job_id)
            return job is not None and job.status not in FINISHED_STATES
        return record.get("status") not in FINISHED_STATES

    def sweep_listing(self, listing: list[tuple[str, dict]], now: datetime) -> None:
        self._cleanup_registry(now)
        self._stored.sweep(
            listing, now=now, ttl_seconds=self._ttl_seconds, max_records=None
        )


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
        # Options are never removed one by one to make room, because that
        # would change a comparison that has ended. _check_limits bounds them.
        self._options = _OptionJobs(
            max_workers=max_workers, ttl_seconds=ttl_seconds, max_records=None
        )
        self._ttl_seconds = ttl_seconds
        self._max_option_records = max_option_records
        self._max_active_per_caller = max_active_per_caller
        self._max_active_options = max_active_options
        self._last_sweep: datetime | None = None
        self._submit_lock = Lock()
        self._sweep_lock = Lock()
        self.set_snapshot_store(snapshot_store)

    def set_snapshot_store(self, snapshot_store: JobSnapshotStore | None) -> None:
        """Share comparisons across API containers, or keep them in memory."""
        self._store = GuardedStore(snapshot_store or InMemorySnapshotStore())
        self._options.set_snapshot_store(self._store)

    def set_external_runner(
        self, runner: Callable[[str, SimulationInput], None] | None
    ) -> None:
        """Run options outside this API process when configured."""
        self._options.set_external_runner(runner)

    def submit(
        self, comparison: OptionComparison, request: BaseModel, caller: str
    ) -> ComparisonJobStatus:
        """Start a comparison, or return the caller's own if it repeats one.

        A repeat gets the comparison that is running or has succeeded. Once
        one has ended with a failed option, a repeat starts a new one. The
        order of the options makes no difference.

        Raises ValueError for an option that cannot be simulated,
        ComparisonLimitReached when too much is already running, and
        StoreUnavailable or ComparisonNotStarted when a read or write that the
        answer depends on fails, before or after anything was written for this
        comparison. A failure while tidying up isn't raised: when a worker
        doesn't start and that can't be recorded either, the status returned
        says that its option failed.
        """
        # Fingerprint the request before drawing a seed for the workers.
        payload = request.model_dump(mode="json")
        caller_key = _digest(caller.encode())
        choices = set(payload[comparison.options_field])
        if comparison.kind == "states":
            choices.add(request.base_input.state)
        same_for_any_order = {**payload, comparison.options_field: sorted(choices)}
        fingerprint = _digest(
            json.dumps(
                [caller_key, comparison.kind, same_for_any_order], sort_keys=True
            ).encode()
        )

        # Makes the limits exact within this container.
        with self._submit_lock:
            now = datetime.now(UTC)
            repeated = self._find_or_claim(fingerprint, now)
            if repeated is not None:
                return repeated
            # Validate before starting workers so errors reach the caller.
            options = {
                option: SimulationInput.model_validate(params.model_dump())
                for option, params in comparison.options(request)
            }
            self._check_limits(caller_key, fingerprint, len(options), now)

            # Everything a reader needs is in the store before the claim,
            # so whoever finds the claim finds the comparison. If this
            # process dies before starting the workers, the options count
            # as queued too long after 15 minutes, and the comparison ends
            # as failed, which lets a repeat start a new one.
            times = {
                "created_at": iso(now),
                "deadline": iso(now + timedelta(seconds=self._ttl_seconds)),
            }
            job_id = new_job_id()
            jobs = {}
            try:
                for option, params in options.items():
                    # Listed before its write is tried: see below.
                    jobs[option] = self._options.new(params, **times)
                    self._options.store(jobs[option])
                self._store.put(
                    f"{PARENT_PREFIX}{job_id}",
                    {
                        "job_id": job_id,
                        "kind": comparison.kind,
                        "request": payload,
                        "options": [
                            {"option": option, "job_id": job.job_id}
                            for option, job in jobs.items()
                        ],
                        "n_options": len(jobs),
                        "caller": caller_key,
                        "fingerprint": fingerprint,
                        **times,
                    },
                )
                repeated = self._find_or_claim(fingerprint, now, job_id)
            except Exception as exc:
                # The failed write may have landed all the same, be it an
                # option, the comparison or the claim. Ending every option
                # whose write was tried leaves none waiting for a worker, and
                # lets a repeat start a new comparison.
                self._options.end_unstarted(list(jobs.values()))
                raise ComparisonNotStarted(NOT_STARTED) from exc
            if repeated is not None:
                # Another container claimed it first. Nobody has seen this one.
                self._withdraw(job_id, list(jobs.values()))
                return repeated

            not_started = []
            for job in jobs.values():
                try:
                    self._options.start(job)
                except Exception:
                    # No worker, and recording that failed too. The others
                    # still get theirs.
                    logger.exception("Starting option job %s failed", job.job_id)
                    not_started.append(job)
            self._options.end_unstarted(not_started)

        # From here the comparison runs, whatever happens to this answer. A
        # repeat finds it through its claim.
        try:
            status = self.get(job_id)
        except StoreUnavailable as exc:
            raise ComparisonNotStarted(MAY_HAVE_STARTED) from exc
        if status is None:
            raise ComparisonNotStarted(MAY_HAVE_STARTED)
        return status

    def get(self, job_id: str) -> ComparisonJobStatus | None:
        self.sweep()
        parent = self._entry(job_id)
        if parent is None:
            return None
        comparison = OPTION_COMPARISONS[parent["kind"]]
        request = comparison.input_model.model_validate(parent["request"])

        options = []
        rows = []
        jobs = []
        for entry in parent["options"]:
            job = self._options.read(entry["job_id"])
            if job is None:
                # Its options go at the same moment as the comparison itself.
                if self._entry(job_id) is None:
                    return None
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

    def sweep(self) -> None:
        """Delete comparisons past their deadline, at most once a minute.

        The API calls this on every job request of any kind, so a household's
        inputs and results don't outstay the hour just because nobody is
        comparing.
        """
        now = datetime.now(UTC)
        with self._sweep_lock:
            if is_sweep_recent(self._last_sweep, now, SNAPSHOT_SWEEP_INTERVAL_SECONDS):
                return
            self._last_sweep = now
        listing = self._store.items()
        # Entries go first, so no reader finds one without its options.
        for key, value in listing:
            if key.startswith((PARENT_PREFIX, CLAIM_PREFIX)) and _is_over(value, now):
                self._store.delete(key)
        self._options.sweep_listing(listing, now)

    def _withdraw(self, job_id: str, jobs: list) -> None:
        """Delete a comparison that another one came before."""
        try:
            self._store.delete(f"{PARENT_PREFIX}{job_id}")
            for job in jobs:
                self._options.discard(job)
        except Exception:
            # Its options must not count toward the limits as waiting.
            logger.exception("Deleting comparison %s failed", job_id)
            self._options.end_unstarted(jobs)

    def _entry(self, job_id: str) -> dict | None:
        entry = self._store.get(f"{PARENT_PREFIX}{job_id}")
        return None if entry is None or _is_over(entry, datetime.now(UTC)) else entry

    def _find_or_claim(
        self, fingerprint: str, now: datetime, job_id: str | None = None
    ) -> ComparisonJobStatus | None:
        """The comparison that already answers these inputs, if there is one.

        If there is none, claims them for ``job_id`` when given.

        Claims are numbered: a comparison that ended with a failure keeps its
        claim, and the next attempt takes the next number. Whoever writes a
        number first has it, and nobody changes or frees a claim, so two
        containers cannot both think they replaced the same one.

        The numbers start again every hour, the time a comparison lives. A
        request therefore looks at the hour before as well, and first closes
        it at the first free number, so that a request still on its way there
        moves on to this hour too. Old claims are deleted only when their hour
        and the one after it are over, when no request reads them any more.
        """
        this_hour = int(now.timestamp() // self._ttl_seconds)
        hour, number = this_hour - 1, 0
        while True:
            key = f"{CLAIM_PREFIX}{fingerprint}:{hour}:{number}"
            claim = self._store.get(key)
            if claim is None:
                closing = hour < this_hour
                if job_id is None and not closing:
                    return None
                self._store.put_if_absent(
                    key, self._claim(hour, None if closing else job_id)
                )
                # Read it back, because a store that retried the write says
                # the key was there even if this wrote it.
                claim = self._store.get(key)
                if claim is None:
                    continue
            if claim["job_id"] is None:
                hour, number = hour + 1, 0
                continue
            if claim["job_id"] == job_id:
                return None
            status = self.get(claim["job_id"])
            if status is not None and status.status not in {"partial", "failed"}:
                return status
            number += 1

    def _claim(self, hour: int, job_id: str | None) -> dict:
        """A claim for a comparison, or a mark that its hour is closed."""
        start = datetime.fromtimestamp(hour * self._ttl_seconds, UTC)
        return {
            "job_id": job_id,
            "created_at": iso(start),
            "deadline": iso(start + timedelta(seconds=2 * self._ttl_seconds)),
        }

    def _check_limits(
        self, caller: str, fingerprint: str, adding: int, now: datetime
    ) -> None:
        """Refuse a comparison that would be one too many.

        Counts the entries in the store. Another container may be counting at
        the same moment, and then both can admit one, so these limits can be
        passed by a comparison per container. The cap on workers in
        modal_app.py is what bounds the cost.
        """
        listing = dict(self._store.items())
        entries = [
            value
            for key, value in listing.items()
            if key.startswith(PARENT_PREFIX) and not _is_over(value, now)
        ]
        active = [
            entry
            for entry in entries
            # The same inputs under way elsewhere: the claim decides which of
            # the two runs, so they count once.
            if entry["fingerprint"] != fingerprint
            and any(
                self._options.is_unfinished(option["job_id"], listing)
                for option in entry["options"]
            )
        ]
        if (
            sum(entry["caller"] == caller for entry in active)
            >= self._max_active_per_caller
        ):
            raise ComparisonLimitReached(
                f"You already have {self._max_active_per_caller} comparisons "
                "running. Please wait for one to finish, then try again."
            )
        if (
            sum(entry["n_options"] for entry in active) + adding
            > self._max_active_options
        ):
            raise ComparisonLimitReached(
                "Too many comparisons are running right now. "
                "Please try again in a few minutes."
            )
        # The options themselves, because one whose comparison was never
        # written takes as much room as any other.
        stored = {
            key.removesuffix(END_SUFFIX)
            for key, value in listing.items()
            if key.startswith(OPTION_PREFIX) and not _is_over(value, now)
        }
        if len(stored) + adding > self._max_option_records:
            raise ComparisonLimitReached(
                "Too many comparisons have run in the past hour. "
                "Please try again later."
            )


def _is_over(value: dict, now: datetime) -> bool:
    """Whether an entry or claim is past its deadline, or never had one."""
    return "deadline" not in value or is_expired(value, now)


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
