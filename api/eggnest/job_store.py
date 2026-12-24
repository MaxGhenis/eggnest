"""Background jobs in a store that several containers read and write.

The store has no transactions, so nothing here depends on reading a value and
writing it back unchanged by others. A job has two keys:

- ``<prefix><id>``, its record: what was asked, its deadline, and how far it
  has got. Submitting writes it, and its worker rewrites it as it goes.
- ``<prefix><id>:end``, its end: the finished snapshot, with the result or the
  error. It is written with ``put_if_absent``, so the first writer decides,
  whether that is the worker or a reader that finds the job silent, and
  everybody else reads that key and accepts it.

Two properties of the store carry this. ``put_if_absent`` lets one of several
writers win. And a finished write is visible to every container from then on.
Modal documents the option behind the first, and nothing about the second.

An end outranks the record, so late progress can never undo it. Every job has
one deadline, fixed when it is submitted. Readers ignore a job past its
deadline whatever the store still holds, and the sweep deletes it.

Records written before ends had their own key hold their end themselves and
have no deadline. They are read too, so a deploy loses no job.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Protocol
from uuid import uuid4

END_SUFFIX = ":end"

# An outside worker rewrites its job's updated_at this often, so a slow step
# doesn't look like a dead worker.
WORKER_HEARTBEAT_SECONDS = 20.0
# Silence after which a worker counts as dead: several missed heartbeats, and
# room for a preempted worker to restart elsewhere. The reader's clock judges
# times the worker's clock wrote, so a live worker is safe while its clock is
# less than about 100 seconds behind the reader's (120 less one heartbeat) or
# 120 ahead. A dead worker whose clock ran ahead is noticed that much later.
WORKER_SILENCE_LIMIT_SECONDS = 120.0
# A job no worker has picked up in this long will not be waited for. Modal
# stops a worker after the same time.
QUEUE_LIMIT_SECONDS = 900.0
# A worker stops writing this long before the deadline (or a tenth of the job's
# life, if that is less), so that it has stopped by the time a container whose
# clock is ahead deletes the job.
DEADLINE_MARGIN_SECONDS = 120.0
# For records written before jobs had a deadline.
DEFAULT_LIFETIME_SECONDS = 3600.0

FINISHED_STATES = frozenset({"succeeded", "failed"})
# Left in place of an end removed for lack of room, so that a late worker
# cannot write another one.
REMOVED = "removed"


class JobSnapshotStore(Protocol):
    """Minimal shared store for job status snapshots."""

    def put(self, key: str, value: dict) -> None: ...

    def put_if_absent(self, key: str, value: dict) -> bool:
        """Store the value unless the key exists, in one step.

        False means the key was there. It can also mean that a retry found
        this caller's own first attempt, so read the key to know who won.
        """
        ...

    def get(self, key: str) -> dict | None: ...

    def delete(self, key: str) -> None: ...

    def items(self) -> list[tuple[str, dict]]: ...


class StoreUnavailable(Exception):
    """The store didn't answer, which says nothing about any job in it."""


class GuardedStore:
    """A store whose every fault is raised as StoreUnavailable.

    Callers can then tell a store that is down from a job that is gone, for
    which ``get`` returns None, and from a fault in this code.
    """

    def __init__(self, store: JobSnapshotStore):
        self._store = store.unguarded if isinstance(store, GuardedStore) else store

    @property
    def unguarded(self) -> JobSnapshotStore:
        return self._store

    def put(self, key: str, value: dict) -> None:
        self._call(self._store.put, key, value)

    def put_if_absent(self, key: str, value: dict) -> bool:
        return self._call(self._store.put_if_absent, key, value)

    def get(self, key: str) -> dict | None:
        return self._call(self._store.get, key)

    def delete(self, key: str) -> None:
        self._call(self._store.delete, key)

    def items(self) -> list[tuple[str, dict]]:
        return self._call(self._store.items)

    @staticmethod
    def _call(operation: Callable, *args):
        try:
            return operation(*args)
        except Exception as exc:
            raise StoreUnavailable("The job store is unavailable") from exc


class InMemorySnapshotStore:
    """Job store for one process, used when no shared store is configured."""

    def __init__(self) -> None:
        self._data: dict[str, dict] = {}
        self._lock = Lock()

    def put(self, key: str, value: dict) -> None:
        with self._lock:
            self._data[key] = value

    def put_if_absent(self, key: str, value: dict) -> bool:
        with self._lock:
            if key in self._data:
                return False
            self._data[key] = value
            return True

    def get(self, key: str) -> dict | None:
        with self._lock:
            return self._data.get(key)

    def delete(self, key: str) -> None:
        with self._lock:
            self._data.pop(key, None)

    def items(self) -> list[tuple[str, dict]]:
        with self._lock:
            return list(self._data.items())


# What uuid4().hex gives: 32 lowercase hex digits, two of them limited by the
# version and variant of the id.
_JOB_ID = re.compile(r"[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}")


def new_job_id() -> str:
    return uuid4().hex


def is_job_id(value: str) -> bool:
    """Whether this could be an id from ``new_job_id``.

    An id becomes part of a key, so anything else could name another kind of
    entry, such as ``<id>:end``.
    """
    return _JOB_ID.fullmatch(value) is not None


class JobOver(Exception):
    """The job has ended, is gone or is out of time, so its worker should stop."""


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def now_iso() -> str:
    return iso(utc_now())


def parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def seconds_apart(now: datetime, then: datetime) -> float:
    """How far a stored time is from now, in either direction.

    Another container's clock may be a little ahead, so a time in the future
    counts as recent, but only as far as the same time in the past would:
    otherwise a wrong clock could keep a dead job alive for ever.
    """
    return abs((now - then).total_seconds())


def is_expired(value: dict, now: datetime) -> bool:
    """Whether a value with a deadline is past it."""
    deadline = parse_timestamp(value.get("deadline"))
    if deadline is None:
        return False
    created = parse_timestamp(value.get("created_at"))
    # A creation time further ahead than the job's whole life is no clock
    # difference.
    return now > deadline or (
        created is not None and created - now > deadline - created
    )


def lost_job_error(record: dict, now: datetime) -> str | None:
    """Why a job run by an outside worker will never finish, if it won't."""
    updated = parse_timestamp(record.get("updated_at"))
    if updated is None:
        return None
    silence = seconds_apart(now, updated)
    status = record.get("status")
    # A worker from before heartbeats can be silent for as long as it may run.
    limit = (
        WORKER_SILENCE_LIMIT_SECONDS if "deadline" in record else QUEUE_LIMIT_SECONDS
    )
    if status == "running" and silence > limit:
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


class StoredJobs:
    """The jobs of one kind, under one prefix of the store."""

    def __init__(self, store: JobSnapshotStore, prefix: str):
        self.store = store
        self.prefix = prefix

    def key(self, job_id: str) -> str:
        return f"{self.prefix}{job_id}"

    def end_key(self, job_id: str) -> str:
        return f"{self.prefix}{job_id}{END_SUFFIX}"

    def create(self, job_id: str, snapshot: dict, deadline: str | None) -> None:
        """Write a new job's record. Nothing else brings a record into being."""
        self.store.put(self.key(job_id), {**snapshot, "deadline": deadline})

    def start(self, job_id: str) -> None:
        """Check that a worker may begin, ending a job that waited too long."""
        record = self._open_record(job_id)
        if record.get("status") == "queued":
            error = lost_job_error(record, utc_now())
            if error is not None:
                self.fail(job_id, error)
                raise JobOver

    def report(self, job_id: str, /, **updates: object) -> None:
        """Record progress, or raise JobOver if there is no job to work on."""
        record = self._open_record(job_id)
        key = self.key(job_id)
        self.store.put(key, {**record, **updates, "updated_at": now_iso()})
        # The sweep may have deleted the record since it was read, which it
        # does only after the deadline. Then this has just put it back.
        if self._out_of_time(record):
            self.store.delete(key)
            raise JobOver

    def end(self, job_id: str, /, **outcome: object) -> dict | None:
        """End the job unless it has ended, and return the end that stands.

        None if the job is gone.
        """
        key, end_key = self.key(job_id), self.end_key(job_id)
        record = self.store.get(key)
        if record is None or is_expired(record, utc_now()):
            return self._read_end(job_id)
        if record.get("status") in FINISHED_STATES:
            # Written before ends had their own key: that end stands.
            outcome = {
                "completed_at": record.get("completed_at") or record["updated_at"]
            }
        proposed = {**record, **outcome}
        self.store.put_if_absent(end_key, proposed)
        # The sweep deletes the record before the end, so if the record is
        # gone the sweep may already have passed the end's key.
        if self.store.get(key) is None and self.store.get(end_key) == proposed:
            self.store.delete(end_key)
        return self._read_end(job_id)

    def fail(self, job_id: str, error: str) -> dict | None:
        now = now_iso()
        return self.end(
            job_id,
            status="failed",
            message="Failed",
            error=error,
            updated_at=now,
            completed_at=now,
        )

    def read(self, job_id: str, *, may_be_lost: bool) -> dict | None:
        """The job's end if it has one, or else its record.

        ``may_be_lost`` says that outside workers run these jobs: only they
        send heartbeats, and only they can die without taking this process
        with them. A job found silent, or queued too long, is ended here.
        """
        ended = self.store.get(self.end_key(job_id))
        if ended is not None:
            return self._visible(ended)
        for _ in range(2):
            record = self.store.get(self.key(job_id))
            if record is None or is_expired(record, utc_now()):
                # Another reader may have ended and removed it meanwhile.
                return None
            if record.get("status") in FINISHED_STATES:
                return self.end(job_id)
            error = lost_job_error(record, utc_now()) if may_be_lost else None
            if error is None:
                return record
            # Look once more: the worker may have written since.
        return self.fail(job_id, error)

    def remove(self, job_id: str) -> None:
        """Remove an ended job before its deadline, to make room."""
        ended = self.store.get(self.end_key(job_id))
        if ended is not None:
            now = utc_now()
            self.store.put(
                self.end_key(job_id),
                {
                    "status": REMOVED,
                    "created_at": ended.get("created_at"),
                    "deadline": ended.get("deadline")
                    or iso(now + timedelta(seconds=DEFAULT_LIFETIME_SECONDS)),
                },
            )
        self.store.delete(self.key(job_id))

    def sweep(
        self,
        listing: list[tuple[str, dict]],
        *,
        now: datetime,
        ttl_seconds: float,
        max_records: int | None,
    ) -> None:
        """Delete expired jobs, then the oldest ended ones over ``max_records``.

        Only ended jobs count toward ``max_records``, so stuck or running jobs
        cannot push out results a client is about to read. Values without a
        readable time are left alone rather than failing the request that
        triggered the sweep.
        """
        finished: dict[str, datetime] = {}
        # Records go before ends: see end().
        for key, value in sorted(
            listing, key=lambda item: item[0].endswith(END_SUFFIX)
        ):
            if not key.startswith(self.prefix) or not isinstance(value, dict):
                continue
            if _is_sweepable(value, now, ttl_seconds):
                # Without a deadline, a worker may have moved the expiry since
                # the listing.
                current = value if "deadline" in value else self.store.get(key)
                if isinstance(current, dict) and _is_sweepable(
                    current, now, ttl_seconds
                ):
                    self.store.delete(key)
                    continue
            if value.get("status") in FINISHED_STATES:
                reference = _finished_at(value)
                if reference is not None:
                    job_id = key.removeprefix(self.prefix).removesuffix(END_SUFFIX)
                    finished[job_id] = reference

        if max_records is None:
            return
        oldest_first = sorted(finished, key=lambda job_id: (finished[job_id], job_id))
        for job_id in oldest_first[: max(len(finished) - max_records, 0)]:
            self.remove(job_id)

    def _open_record(self, job_id: str) -> dict:
        """The record of a job a worker may still work on."""
        if self.store.get(self.end_key(job_id)) is not None:
            raise JobOver
        record = self.store.get(self.key(job_id))
        if (
            record is None
            or record.get("status") in FINISHED_STATES
            or self._out_of_time(record)
        ):
            raise JobOver
        return record

    @staticmethod
    def _out_of_time(record: dict) -> bool:
        """Whether a worker should leave this job alone from now on."""
        created = parse_timestamp(record.get("created_at"))
        if created is None:
            return False
        deadline = parse_timestamp(record.get("deadline")) or created + timedelta(
            seconds=DEFAULT_LIFETIME_SECONDS
        )
        margin = min(
            timedelta(seconds=DEADLINE_MARGIN_SECONDS), (deadline - created) / 10
        )
        return utc_now() > deadline - margin

    def _read_end(self, job_id: str) -> dict | None:
        ended = self.store.get(self.end_key(job_id))
        return None if ended is None else self._visible(ended)

    @staticmethod
    def _visible(ended: dict) -> dict | None:
        gone = ended.get("status") == REMOVED or is_expired(ended, utc_now())
        return None if gone else ended


def _finished_at(value: dict) -> datetime | None:
    return parse_timestamp(value.get("completed_at") or value.get("updated_at"))


def _is_sweepable(value: dict, now: datetime, ttl_seconds: float) -> bool:
    if parse_timestamp(value.get("deadline")) is not None:
        return is_expired(value, now)
    # From before jobs had deadlines: an hour from the end, or from the last
    # update of a job that never ended.
    reference = _finished_at(value)
    return reference is not None and seconds_apart(now, reference) > ttl_seconds
