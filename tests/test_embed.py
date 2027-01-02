"""The chart on the screen is Vela's, and Vista knows only where it is.

What these tests hold down, in the order the screen meets them:

* a ref that is one of Vela's handles resolves to an address, and every other
  ref resolves to nothing -- a ref naming a row count is not a chart;
* the run document carries that address on the call that produced it, and the
  newest one at the top level, so a live view and a finished chart are on the
  screen at once (A14);
* the address is still there after a cold restart, out of the record alone,
  with nothing asked of Vela and no chart data kept (A16);
* no chart-drawing code and no ``vela`` import got into Vista to make any of
  this work.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

from vista.agentrun import Call, Declaration
from vista.embed import embedded_chart
from vista.run import Run
from vista.store import Store

HANDLE = "vela://127.0.0.1:8799/v/tok3n/c/ch4rt"
SOURCE = Path(__file__).resolve().parent.parent / "src" / "vista"


# ------------------------------------------------------------ the handle


def test_a_vela_handle_resolves_to_an_address_and_a_way_to_ask():
    found = embedded_chart(HANDLE)
    assert found == {
        "handle": HANDLE,
        "drawn_by": "vela",
        "url": "http://127.0.0.1:8799/v/tok3n/c/ch4rt",
        "probe": "http://127.0.0.1:8799/v/tok3n/c/ch4rt/alive",
        "origin": "http://127.0.0.1:8799",
    }


@pytest.mark.parametrize("ref", [
    None, "", "   ",
    # The refs every other call writes. None of them is a chart, and a screen
    # that framed them would be framing a string.
    "lemma:kalman/100", "lemma:segments/2", "vela:dashboard/abc", "vela:svg/8120",
    # Nearly a handle, and refused rather than half-read.
    "vela://", "vela:///v/t/c/c", "http://127.0.0.1:8799/v/t/c/c",
    "vela://user:pw@127.0.0.1/v/t/c/c", "vela://127.0.0.1/v/t/c/c?x=1",
])
def test_everything_that_is_not_a_handle_resolves_to_no_chart(ref):
    assert embedded_chart(ref) is None


# ------------------------------------------------------- on the screen


def fill(store: Store, run: str, *, handle: str = HANDLE) -> None:
    store.record_declaration(
        Declaration(server="lemma", tools=("kalman_filter",), phase="analysis"), run=run
    )
    store.record_declaration(
        Declaration(server="vela", tools=("create_chart", "export_image"), phase="charts"),
        run=run,
    )
    store.record_call(Call("lemma", "kalman_filter", 0, "finished", at="14:02:11",
                           ref="lemma:kalman/100"), run=run)
    store.record_call(Call("vela", "create_chart", 1, "finished", at="14:02:14",
                           ref=handle), run=run)


def find(doc, server, tool):
    return next(c for c in doc["calls"] if c["server"] == server and c["tool"] == tool)


def test_the_call_that_produced_a_chart_carries_its_address():
    store = Store(":memory:")
    run = store.start_run()
    fill(store, run)
    doc = Run("the Nile", store=store, run_id=run).document()
    assert find(doc, "vela", "create_chart")["chart"]["url"] == \
        "http://127.0.0.1:8799/v/tok3n/c/ch4rt"
    # ...and no other call pretends to have one.
    assert find(doc, "lemma", "kalman_filter")["chart"] is None
    assert find(doc, "vela", "export_image")["chart"] is None
    assert doc["counts"]["charts"] == 1


def test_the_screen_names_the_newest_chart_whatever_call_is_selected():
    """A14: one live view and one Vela chart at the same time.

    The surface follows whichever call is moving; the chart stays where it was
    put, which is only possible if the screen names it on its own.
    """
    store = Store(":memory:")
    run = store.start_run()
    fill(store, run)
    doc = Run("the Nile", store=store, run_id=run).document()
    assert doc["chart"]["handle"] == HANDLE
    # With provenance, because an unattributed chart on this screen would be
    # the one thing on it nobody has to answer for.
    assert (doc["chart"]["server"], doc["chart"]["tool"]) == ("vela", "create_chart")
    assert doc["chart"]["order"] == 1
    assert doc["chart"]["at"] == "14:02:14"


def test_a_later_chart_replaces_the_one_the_screen_names():
    store = Store(":memory:")
    run = store.start_run()
    fill(store, run)
    newer = "vela://127.0.0.1:8799/v/tok3n/c/second"
    store.record_call(Call("vela", "create_chart", 2, "finished", at="14:03:01",
                           ref=newer), run=run)
    doc = Run("the Nile", store=store, run_id=run).document()
    assert doc["chart"]["handle"] == newer
    assert doc["counts"]["charts"] == 2


def test_a_screen_with_no_chart_says_so_with_a_null_rather_than_a_guess():
    store = Store(":memory:")
    run = store.start_run()
    store.record_declaration(Declaration(server="vela", tools=("create_chart",),
                                         phase="charts"), run=run)
    doc = Run("nothing yet", store=store, run_id=run).document()
    assert doc["chart"] is None
    assert doc["counts"]["charts"] == 0
    assert find(doc, "vela", "create_chart")["chart"] is None


# ------------------------------------------------------- the cold restart


def test_the_chart_is_still_on_the_screen_after_a_cold_restart(tmp_path):
    """A16, settled: Vista keeps the ADDRESS, and asks Vela for nothing.

    The handle is already kept -- ``ref`` is a column of ``status_events`` --
    so this needs no new storage and no re-serving. What comes back is where
    the chart is; what does not come back is any number out of it, because
    Vela's chart state is Vela's.
    """
    path = tmp_path / "vista.sqlite3"
    first = Store(path)
    run = first.start_run()
    fill(first, run)
    first.close()

    # A new process, a new Store, no agent, nothing running.
    second = Store(path)
    doc = Run("the Nile", store=second).document()
    assert doc["chart"]["url"] == "http://127.0.0.1:8799/v/tok3n/c/ch4rt"
    assert doc["chart"]["probe"].endswith("/alive")
    assert doc["stream"]["connected"] is False
    # The record kept an address and not a chart: no series, no labels, no
    # numbers of Vela's anywhere in what Vista holds.
    kept = second.statuses()
    assert [row["ref"] for row in kept if row["server"] == "vela"] == [HANDLE]
    assert all("series" not in (row["ref"] or "") for row in kept)
    second.close()


# -------------------------------------------- and nothing was drawn here


def test_vista_imports_vela_nowhere_but_the_one_place_that_asks_it_at_runtime():
    """`vela` is not imported by Vista's core -- the diff's own claim, tested.

    ``vista.servers`` asks each server for its own tool names, inside a
    function, which is the one place the name may appear at all; everything
    that puts a chart on the screen does it with a URL.
    """
    offenders = {}
    for module in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(module.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            if any(n == "vela" or n.startswith("vela.") for n in names):
                offenders.setdefault(module.name, []).append(node.lineno)
    assert set(offenders) == {"servers.py"}


def test_the_embed_reads_no_number_out_of_the_chart():
    """Everything Vista knows about the chart is an address.

    If a key ever appears here that is not one, something started holding a
    chart's contents -- which is the failure this whole task is shaped to avoid.
    """
    assert set(embedded_chart(HANDLE)) == {"handle", "drawn_by", "url", "probe", "origin"}
    # One module, one job: a single function, and no arithmetic anywhere in it.
    # Arithmetic here would mean Vista had started doing something to a chart.
    tree = ast.parse((SOURCE / "embed.py").read_text(encoding="utf-8"))
    # `_is_loopback` answers whether a host is THIS machine, which decides the
    # transport a remote reader needs; it reads no chart and does no arithmetic.
    assert [n.name for n in tree.body if isinstance(n, ast.FunctionDef)] == [
        "_is_loopback", "embedded_chart"]
    arithmetic = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow)
    assert not [n for n in ast.walk(tree)
                if isinstance(n, (ast.BinOp, ast.AugAssign)) and isinstance(n.op, arithmetic)]
