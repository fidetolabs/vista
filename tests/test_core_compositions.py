"""The four pages are compositions now, and the catalog is what says so.

**T-08's claim is a claim about the catalog**: that it is complete enough to
answer the questions the hand-built pages already answered. The only honest way
to check it is to compose every route and hold each component against the
catalog the server generates -- which is what ``tests/compositions_check.mjs``
does, in Node, against the real `core.js`. This file is the wire that makes
``pytest`` run it, plus the few assertions that belong in Python because they
are about the shipped asset rather than about the DOM.

The catalog is handed to the check as a file rather than looked up by it,
because the page and the server disagreeing about what exists is the failure
the catalog was built to prevent, and a second copy of the list is how that
disagreement starts.
"""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from vista.core import catalog

REPO = Path(__file__).resolve().parent.parent
CHECK = REPO / "tests" / "compositions_check.mjs"
STATIC = REPO / "src" / "vista" / "static" / "core"

#: The four routes the plan says must survive untouched. A widget needs a
#: canonical target -- for a bookmark, for a cron report, and for the agent to
#: point at -- so a route disappearing is a worse failure than a panel looking
#: different.
#:
#: ``boards`` is NOT among them any more, and that is a removal rather than an
#: omission: **a dashboard is opened every morning and the mornings start in
#: the chat**, so the boards are rows in the chat app's own rail now. A page
#: here for them would be a second door to one room, reached across two origins
#: with a ``?at=`` argument naming where the other process lives. The four
#: pages moved the other way -- they are drawn inside the chat app too, from
#: these same compositions -- and they keep answering here with the chat
#: stopped, which is what keeps the chat optional.
ROUTES = ("agent", "mcp", "financials", "research")


def _code() -> str:
    """`core.js` with its prose removed.

    The comments explain the rules and may say anything; what is being asserted
    here is what the file DOES.
    """
    said = (STATIC / "core.js").read_text(encoding="utf-8")
    said = re.sub(r"/\*.*?\*/", "", said, flags=re.S)
    return re.sub(r"^\s*//.*$", "", said, flags=re.M)


def test_every_route_composes_and_draws_through_the_renderer(tmp_path):
    """The acceptance of T-08, run where the composition actually runs."""
    node = shutil.which("node")
    if node is None:
        # Skipped rather than failed, for the renderer check's own reason: the
        # pages ship as an asset the browser runs, so a machine with no Node
        # can still install, serve and test Vista.
        pytest.skip("node is not installed; the composition check needs it")

    asset = tmp_path / "catalog.json"
    asset.write_text(catalog.as_json(), encoding="utf-8")

    done = subprocess.run(
        [str(node), str(CHECK), str(asset)],
        cwd=REPO, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, (
        f"the composition check failed:\n{done.stdout}\n{done.stderr}"
    )
    # The script says how much it checked, and a run that checks nothing passes
    # for the wrong reason.
    assert "checks passed" in done.stdout, done.stdout + done.stderr


def test_the_four_pages_are_drawn_by_the_renderer_and_not_by_hand():
    """The migration itself, asserted on the shipped file.

    A page that still built its own panels would be a second opinion about
    every shape a widget already draws -- and the two would drift the day one
    of them learned something the other did not.
    """
    code = _code()
    for name in ("agent", "mcp", "financials", "research"):
        assert f"pages.{name} = composedPage('{name}')" in code, (
            f"#/{name} is not drawn from a composition"
        )
    # The renderer and the widgets, imported rather than reimplemented.
    assert "from './a2ui.js'" in code
    assert "from './widgets.js'" in code


def test_the_routes_survive_as_identity():
    """Every route a bookmark, a cron report or the agent may already hold."""
    code = _code()
    for route in ROUTES:
        assert f"pages.{route} " in code or f"pages.{route} =" in code, (
            f"#/{route} answers nothing"
        )
    # And the old names still land somewhere rather than 404ing.
    for moved in ("status", "log", "live", "events", "activity", "pipeline",
                  "step", "lineage", "view", "boards"):
        assert f"  {moved}:" in code, f"the moved route {moved} was dropped"
    page = (STATIC / "core.html").read_text(encoding="utf-8")
    for route in ROUTES:
        assert f'href="#/{route}"' in page, f"#/{route} is in no nav"


def test_the_page_binder_reaches_only_the_six_reads():
    """A composition filled from a seventh read would be a page's endpoint.

    The page binds its own compositions -- it must, or a page would need the
    chat process running to draw at all -- and the thing that keeps that
    honest is that it has exactly the same six doors every other part of the
    wrapper has.
    """
    code = _code()
    called = {
        line.split("/api/")[1].split("?")[0].split("$")[0].split("`")[0].strip("/")
        for line in code.splitlines() if "/api/" in line
    }
    assert called == {"live", "resolve", "graph", "search", "content", "log"}


def test_a_page_still_never_takes_an_address_apart():
    """The rule that survives the migration unchanged.

    The server binder may narrow a log read by parsing a run out of an address,
    because it goes through `vista.core.address`. A page has no address book,
    so it asks the thing itself and uses the fields its emitter stated -- and
    the mechanical form of that is: nothing here splits an address.
    """
    code = _code()
    # The one split in the file is the ROUTE's own, which is the opposite of
    # taking an address apart: everything after the page name is the address,
    # whole.
    splits = [line for line in code.splitlines()
              if ".split(" in line and "address" in line.lower()]
    assert not splits, f"a page is taking an address apart: {splits}"


def test_the_boards_page_is_gone_and_the_four_pages_are_not():
    """The boards moved into the chat, and this is the removal asserted.

    **A dashboard is the thing a reader opens every morning, and the mornings
    start in the chat.** This file used to hold a ``#/boards`` page that asked
    the chat process across two origins for each pin bound as of now, with a
    ``?at=`` argument to say where that process lived. The boards are rows in
    the chat app's own rail now; a page here would be a second door to one
    room.

    What did NOT move is the four pages. They are *also* drawn inside the chat
    app -- from the very compositions above, imported rather than copied -- and
    they still answer here, with the chat stopped, which is the recorded
    acceptance this whole split exists for.
    """
    code = _code()
    assert "pages.boards" not in code, "the boards page is still here"
    assert "/chat/dashboards" not in code, (
        "this file still asks the chat process for a board; the boards live in "
        "the chat app's rail now"
    )
    page = (STATIC / "core.html").read_text(encoding="utf-8")
    assert 'href="#/boards"' not in page, "the nav still points at a gone page"
    # And the thing the chat app imports out of here is still exported, because
    # a composition defined twice in two languages is two screens that will
    # disagree about what a page contains.
    for name in ("COMPOSITIONS", "bindHere", "surfaceMessages", "readsAt",
                 "thingComposition", "PAGE_OWNER", "HEADLINE"):
        assert f"export const {name}" in code or f"export function {name}" in code \
            or f"export async function {name}" in code, (
                f"{name} is not exported, so the chat app would need its own copy"
            )


def test_a_list_of_tables_is_ordered_the_way_the_work_flows():
    """**Raw is read before normalized, which is read before metrics.**

    A list of tables in whatever order a search returned them reads as
    unordered, and tables are not unordered -- qanat states where each one
    sits as its own `stage`. Sorting on a stated field orders what Vista was
    told; it derives nothing, and a list with no stages keeps the store's
    order exactly as it came.
    """
    widgets = (Path(__file__).resolve().parent.parent
               / "src" / "vista" / "static" / "core" / "widgets.js").read_text()
    thinglist = widgets[widgets.index("const ThingList"):]
    thinglist = thinglist[:thinglist.index("const RunActivity")]
    assert "inOrder" in thinglist, "the list is drawn in whatever order it arrived"
    assert "r.after === 'number'" in thinglist, (
        "the order is not the position the record's own edges give each thing"
    )
    assert "placed.length !== rows.length" in thinglist, (
        "a list where only some rows state a stage must keep the store's order, "
        "or Vista would be inventing a position for the rest"
    )
