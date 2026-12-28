"""Two panels on one Qanat project must not fight over opening its store.

The symptom this pins, seen on the author's own screen: a workspace with three
widgets over one project killed the filings panel outright with
``TransactionException: Catalog write-write conflict on alter`` -- opening a
store declares the project's views, and two opens landing together made DuckDB
refuse one of them.
"""
from __future__ import annotations

import threading
import time

import pytest

from vista.adapters import qanat as qa


class _Catalog:
    """A store whose opening alters a shared catalog, like DuckDB's does."""

    def __init__(self) -> None:
        self.inside = 0
        self.conflicts = 0
        self.opens = 0

    def open(self, _url: str = ""):
        self.opens += 1
        if self.inside:                       # somebody else is altering it
            self.conflicts += 1
            raise RuntimeError(
                'TransactionException: Catalog write-write conflict on alter'
            )
        self.inside += 1
        try:
            time.sleep(0.01)                  # the alter takes a moment
        finally:
            self.inside -= 1
        return object()


def test_two_panels_opening_one_project_do_not_conflict(monkeypatch):
    """The REAL _open is under test: a fake qanat.store stands in for DuckDB."""
    import sys
    import types

    catalog = _Catalog()
    fake = types.ModuleType("qanat.store")
    fake.Store = catalog.open                 # type: ignore[attr-defined]
    fake.StoreBusy = RuntimeError             # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "qanat.store", fake)

    errors: list[BaseException] = []

    def hammer():
        for _ in range(12):
            try:
                qa._open("x")
            except BaseException as exc:      # noqa: BLE001 - the thing under test
                errors.append(exc)

    threads = [threading.Thread(target=hammer) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert catalog.opens == 48
    assert catalog.conflicts == 0, "two panels altered the catalog at once"
    assert errors == []


def test_every_store_in_the_adapter_is_opened_through_the_lock():
    """No adapter may construct a Store directly, or the lock is a decoration."""
    import inspect

    lines = inspect.getsource(qa).splitlines()
    constructions = [
        (i + 1, line.strip())
        for i, line in enumerate(lines)
        if "Store(" in line and "import" not in line and not line.strip().startswith("#")
    ]
    assert len(constructions) == 1, f"a Store is built outside _open(): {constructions}"
    assert constructions[0][1] == "return Store(url)"


def test_a_round_that_cannot_open_the_store_says_nothing_and_lives(monkeypatch):
    """A refused open is a quiet round, not a dead panel."""
    tries = {'n': 0}

    def flaky(_url: str):
        tries['n'] += 1
        raise RuntimeError('TransactionException: Catalog write-write conflict on alter')

    progress = qa.progress.__new__(qa.progress)
    progress.project = object()
    progress.root = 'nowhere'
    progress.filer = None
    progress.poll = 0.0
    progress.rounds = 1
    progress.stage = 'qanat'
    monkeypatch.setattr(qa, '_open', flaky)
    progress.project = type('P', (), {'store_url': lambda self, root: 'x'})()

    assert progress._snapshot() == {}
    assert tries['n'] == 1
