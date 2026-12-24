"""Tests for the script that deletes comparisons after a rollback."""

import sys
from contextlib import suppress
from types import SimpleNamespace

import pytest

from eggnest import comparison_jobs
from scripts import delete_comparisons


class ModalDict:
    """The part of modal.Dict the script uses: keys() is a plain generator."""

    def __init__(self, keys):
        self.data = dict.fromkeys(keys, {})

    def keys(self):
        yield from list(self.data)

    def pop(self, key, default):
        return self.data.pop(key, default)


OTHERS = ["simulation:a", "simulation:a:end", "core:b", "comparisons", 7]
COMPARISONS = [
    "comparison:c",
    "comparison-option:d",
    "comparison-option:d:end",
    "comparison-claim:e:495000:0",
]


def test_it_knows_every_kind_of_comparison_key():
    prefixes = {v for k, v in vars(comparison_jobs).items() if k.endswith("_PREFIX")}
    assert prefixes == set(delete_comparisons.PREFIXES)


@pytest.mark.parametrize("delete", [False, True])
def test_it_deletes_comparisons_only_and_only_when_told(monkeypatch, capsys, delete):
    store = ModalDict(OTHERS + COMPARISONS)
    opened = []

    def from_name(name, environment_name=None):
        opened.append((name, environment_name))
        return store

    modal = SimpleNamespace(Dict=SimpleNamespace(from_name=from_name))
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.setattr(
        sys, "argv", ["x", "--env", "staging", *(["--delete"] if delete else [])]
    )

    delete_comparisons.main()

    assert opened == [("eggnest-job-statuses", "staging")]
    assert list(store.data) == (OTHERS if delete else OTHERS + COMPARISONS)
    printed = capsys.readouterr().out
    assert "1 comparison:…, 2 comparison-option:…, 1 comparison-claim:…" in printed
    assert ("0 left" in printed) == delete
    assert ("Nothing deleted" in printed) == (not delete)


@pytest.mark.parametrize("flag", ["--delete"[:n] for n in range(1, len("--delete"))])
@pytest.mark.parametrize("env", [[], ["--env", "staging"]])
def test_no_shortened_flag_deletes_anything(monkeypatch, flag, env):
    store = ModalDict(OTHERS + COMPARISONS)
    modal = SimpleNamespace(
        Dict=SimpleNamespace(from_name=lambda name, environment_name=None: store)
    )
    monkeypatch.setitem(sys.modules, "modal", modal)
    monkeypatch.setattr(sys, "argv", ["x", *env, flag])

    # Some versions of Python accept "--" alone, which ends the flags.
    with suppress(SystemExit) if flag == "--" else pytest.raises(SystemExit):
        delete_comparisons.main()

    assert list(store.data) == OTHERS + COMPARISONS
