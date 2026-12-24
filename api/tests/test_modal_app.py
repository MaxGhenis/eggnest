"""Tests for the Modal job snapshot store adapter in modal_app.py.

Submits and polls sweep the shared store (at most once a minute per job
manager), so the adapter's items() runs on the request path. modal is not a test dependency,
so the module is imported with modal stubbed out and the Dict replaced by a
stand-in for Modal's blocking interface.
"""

import importlib
import sys
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from eggnest.simulation_jobs import InMemorySnapshotStore


class BlockingModalDict:
    """Mirrors modal.Dict's blocking interface: items() is a plain generator,
    which `async for` rejects with TypeError."""

    def __init__(self):
        self._data: dict[str, dict] = {}

    def put(self, key, value, *, skip_if_exists=False):
        """As in modal 1.3.0.post1: False if the key was there and kept."""
        if skip_if_exists and key in self._data:
            return False
        self._data[key] = value
        return True

    def get(self, key, default=None):
        return self._data.get(key, default)

    def pop(self, key, default=None):
        return self._data.pop(key, default)

    def items(self):
        yield from list(self._data.items())


@pytest.fixture
def store(monkeypatch):
    monkeypatch.setitem(sys.modules, "modal", MagicMock())
    monkeypatch.delitem(sys.modules, "modal_app", raising=False)
    modal_app = importlib.import_module("modal_app")
    yield modal_app.ModalDictJobSnapshotStore(BlockingModalDict())
    sys.modules.pop("modal_app", None)


def test_items_reads_the_blocking_dict(store):
    store.put("core:a", {"status": "succeeded"})
    store.put("simulation:b", {"status": "running"})

    assert sorted(store.items()) == [
        ("core:a", {"status": "succeeded"}),
        ("simulation:b", {"status": "running"}),
    ]
    store.delete("core:a")
    store.delete("never-stored")
    assert store.items() == [("simulation:b", {"status": "running"})]


@pytest.mark.parametrize("local", [False, True])
def test_the_first_of_two_writers_has_the_key(store, local):
    """In Modal's store and in the one used without it."""
    if local:
        store = InMemorySnapshotStore()
    assert store.put_if_absent("core:a:end", {"status": "succeeded"}) is True
    assert store.put_if_absent("core:a:end", {"status": "failed"}) is False
    assert store.get("core:a:end") == {"status": "succeeded"}


@pytest.mark.parametrize("kind", ["core", "simulation"])
def test_job_reads_sweep_the_modal_store(store, kind):
    """A read below local capacity sweeps the shared store; with the Modal
    adapter that sweep must expire snapshots instead of failing the read."""
    from eggnest.simulation_jobs import CoreJobManager, SimulationJobManager

    manager_class = CoreJobManager if kind == "core" else SimulationJobManager
    manager = manager_class(
        max_workers=1, ttl_seconds=60, max_records=100, snapshot_store=store
    )
    expired = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    store.put(
        f"{kind}:old",
        {"status": "succeeded", "completed_at": expired, "updated_at": expired},
    )

    assert manager.get("missing") is None
    assert store.items() == []


class FakeModalFunction:
    """A deployed function: callable, and spawn() records what it was given."""

    def __init__(self, function):
        self.function = function
        self.spawned = []

    def __call__(self, *args):
        return self.function(*args)

    def spawn(self, *args):
        self.spawned.append(args)


def test_comparison_options_run_in_their_own_modal_workers(monkeypatch):
    """The API hands each option to run_comparison_option_worker, whose result
    the API then reads back from the shared store."""
    import main
    from eggnest import simulation_jobs
    from tests.test_comparison_jobs import FakeSimulator, make_manager

    modal = MagicMock()
    modal.App.return_value.function = lambda **_: FakeModalFunction
    modal.concurrent = lambda **_: lambda function: function
    modal.asgi_app = lambda: lambda function: function
    modal.Dict.from_name.return_value = BlockingModalDict()
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.delitem(sys.modules, "modal_app", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    monkeypatch.setattr(simulation_jobs, "MonteCarloSimulator", FakeSimulator)
    for name in ("simulation_jobs", "core_jobs"):
        monkeypatch.setattr(main, name, MagicMock())
    monkeypatch.setattr(main, "comparison_jobs", make_manager())
    modal_app = importlib.import_module("modal_app")

    client = TestClient(modal_app.fastapi_app())
    created = client.post(
        "/compare-allocations/jobs",
        json={
            "base_input": {
                "initial_capital": 500_000,
                "annual_spending": 40_000,
                "current_age": 65,
            },
            "allocations": [0.2, 0.8],
        },
    )
    assert created.status_code == 202
    assert created.json()["status"] == "queued"
    worker = modal_app.run_comparison_option_worker
    assert len(worker.spawned) == 2
    assert modal_app.run_simulation_job_worker.spawned == []

    for args in worker.spawned:
        worker(*args)

    finished = client.get(f"/comparison-jobs/{created.json()['job_id']}").json()
    assert finished["status"] == "succeeded"
    assert [r["stock_allocation"] for r in finished["result"]["results"]] == [0.2, 0.8]
    sys.modules.pop("modal_app", None)
