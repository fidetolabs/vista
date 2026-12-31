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

#: The four routes the plan says must survive untouched, plus the boards route
#: a dashboard is bookmarked at. A widget needs a canonical target -- for a
#: bookmark, for a cron report, and for the agent to point at -- so a route
#: disappearing is a worse failure than a panel looking different.
ROUTES = ("agent", "mcp", "financials", "research", "boards")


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
                  "step", "lineage", "view"):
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


def test_the_boards_page_asks_the_chat_process_and_vista_for_nothing():
    """Vista writes nothing, so a board cannot be Vista's to keep.

    The dashboards live in the process that is doing the writing. The page
    reads them from there and renders them through the same renderer -- which
    is why `#/boards` is the one page that still answers when its data is on
    another port, and says so rather than drawing an empty board.
    """
    code = _code()
    assert "/chat/dashboards" in code, "the boards page asks nobody for a board"
    for line in code.splitlines():
        if "/chat/dashboards" in line:
            assert "/api/" not in line, (
                "a board must not be served from Vista's reads: they are six "
                "and none of them writes"
            )
