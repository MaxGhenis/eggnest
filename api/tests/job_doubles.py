"""A clock and a store that tests control, for races between containers.

A "container" in these tests is a job manager; several share one store. To
interleave two of them exactly, one runs normally and the store stops it at a
chosen read or write, runs the other there, and then lets it go on.
"""

import importlib
from collections.abc import Callable
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

JOB_MODULES = (
    "eggnest.job_store",
    "eggnest.simulation_jobs",
    "eggnest.comparison_jobs",
)


class Clock:
    """The time every job module sees. It moves only when the test moves it."""

    def __init__(self, monkeypatch, start: datetime | None = None):
        self.time = start or datetime.now(UTC)
        self._ahead = timedelta(0)
        clock = self

        class ControlledDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.time + clock._ahead

        for name in JOB_MODULES:
            try:
                module = importlib.import_module(name)
            except ModuleNotFoundError:
                continue
            monkeypatch.setattr(module, "datetime", ControlledDatetime)

    def move(self, seconds: float) -> None:
        self.time += timedelta(seconds=seconds)

    @contextmanager
    def ahead(self, seconds: float):
        """What runs inside is in a container whose clock is this far ahead."""
        before, self._ahead = self._ahead, timedelta(seconds=seconds)
        try:
            yield
        finally:
            self._ahead = before


class StagedStore:
    """A store that can stop a caller just before one of its operations.

    ``steps`` lists every operation as ``(operation, key, value)``. An
    exception that ``then`` raises is the store failing: the operation raises
    it, and has no effect unless ``then`` gave it one.
    """

    def __init__(self):
        self.data: dict[str, dict] = {}
        self.steps: list[tuple[str, str, dict | None]] = []
        self._stops: list[tuple[Callable[..., bool], Callable[[], None]]] = []

    def stop(self, when: Callable[..., bool], then: Callable[[], None]) -> None:
        """Run ``then`` once, before the first operation that ``when`` accepts."""
        self._stops.append((when, then))

    def stop_at_step(self, number: int, then: Callable[[], None]) -> None:
        """Run ``then`` before the ``number``-th operation from now, from 0."""
        target = len(self.steps) + number
        self.stop(lambda *_: len(self.steps) - 1 == target, then)

    @property
    def stops_left(self) -> int:
        return len(self._stops)

    def _step(self, operation: str, key: str = "", value: dict | None = None) -> None:
        self.steps.append((operation, key, value))
        for stop in list(self._stops):
            if stop[0](operation, key, value):
                self._stops.remove(stop)
                try:
                    stop[1]()
                except AssertionError as exc:
                    # A worker would record it as its job's failure.
                    pytest.fail(f"While stopped: {exc}")

    def put(self, key: str, value: dict) -> None:
        self._step("put", key, value)
        self.data[key] = value

    def put_if_absent(self, key: str, value: dict) -> bool:
        self._step("put", key, value)
        if key in self.data:
            return False
        self.data[key] = value
        return True

    def get(self, key: str) -> dict | None:
        self._step("get", key)
        return self.data.get(key)

    def delete(self, key: str) -> None:
        self._step("delete", key)
        self.data.pop(key, None)

    def items(self) -> list[tuple[str, dict]]:
        self._step("items")
        return list(self.data.items())


def at_every_step(make, act, meanwhile):
    """Run ``act`` once for each of its store operations, with ``meanwhile``
    happening just before that operation, and yield the state after each.

    ``make`` returns a fresh state, which has a ``store``, for each run.
    """
    step = 0
    while True:
        state = make()
        state.store.stop_at_step(step, lambda state=state: meanwhile(state))
        act(state)
        if state.store.stops_left:
            assert step >= 3, "the action used the store less than expected"
            return
        yield state
        step += 1
