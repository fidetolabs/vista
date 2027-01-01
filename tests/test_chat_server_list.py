"""The mcp page, bound through the CHAT's binder, and the two binders held together.

The regression this file exists for: the ``#/mcp`` page was re-expressed as a
catalog composition and came back flattened -- every server row led with the
sentence its owner wrote instead of with the server's own address, and the
tools were drawn as siblings of the servers rather than nested under the one
that declared each. The author reported both in one line: *"it show the past
explanational title not the address per each mcp server ... each tools show up
mainly in that page not each mcp server with it's inner tools."*

Two halves of the fix are asserted here, and only one of them is about Python:

* **The chat binder fills the slot the widget actually reads**, row by row,
  with a server's address under ``address`` and its tools under ``tools``.
* **The page binder and the chat binder write the same keys.** That is checked
  where both can be run -- in Node, by ``tests/compositions_check.mjs`` -- and
  this file is the wire that hands the chat binder's own answer over as a
  file. ``binds`` in the catalog already said what a slot is CALLED; nothing
  said what is inside one, which is how the chat came to hand whole ``resolve``
  bodies (address under ``identity``) to a widget the page was handing rows
  with an ``address``. Both suites were green and the chat linked every server
  to ``#/thing/undefined``.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from vista.chat.binding import UPDATE_COMPONENTS, Binder
from vista.core import catalog
from vista.core.gateway import Gateway
from vista.core.ingest import Ingest
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import Record
from vista.core.resolver import Resolver
from vista.core.sources.servers import events as tool_declarations

REPO = Path(__file__).resolve().parent.parent
CHECK = REPO / "tests" / "compositions_check.mjs"

#: What the mcp page composes, written out here rather than imported: the
#: composition lives in `core.js` and this is the Python side checking that the
#: SAME arrangement binds through the chat process.
MCP = [
    {"createSurface": {"surfaceId": "s:1", "root": "root"}},
    {UPDATE_COMPONENTS: {"surfaceId": "s:1", "components": [
        {"id": "root", "component": "Column", "children": ["servers", "history"]},
        {"id": "servers", "component": "ServerList", "properties": {}},
        {"id": "history", "component": "Statements", "properties": {"limit": 400}},
    ]}},
]


@pytest.fixture()
def servers(tmp_path):
    """Two servers, two tools each, one of them never called.

    A tool nobody called is an idle row and not an absence, so one is left
    uncalled on purpose: the widget must still place it under its server.
    """
    record = Record(tmp_path / "record.sqlite3")
    ingest = Ingest(record, run="r1")
    for line in (
        {"server": "qanat", "phase": "ingestion",
         "tools": ["read_section", "find_filings"]},
        {"server": "lemma", "phase": "analysis",
         "tools": ["kalman_filter", "pca_project"]},
        {"server": "qanat", "tool": "read_section", "call": 1,
         "status": "finished", "at": "09:30:00"},
        {"server": "lemma", "tool": "kalman_filter", "call": 2,
         "status": "finished", "at": "09:31:08"},
    ):
        ingest.feed(json.dumps(line))
    # The servers' own words about their own tools, exactly as
    # `vista.core.sources.servers` records them -- which is where the titles
    # that displaced the addresses came from.
    for server, tools in (
        ("qanat", [{"name": "read_section", "description": "One section, a page at a time."},
                   {"name": "find_filings", "description": "What EDGAR holds."}]),
        ("lemma", [{"name": "kalman_filter", "description": "A scalar hidden state."},
                   {"name": "pca_project", "description": "Principal components."}]),
    ):
        for event in tool_declarations(server, tools):
            record.append(event)

    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    resolver.refresh()
    yield record, Binder(record, resolver, Gateway(artifacts))
    record.close()


def _bound(binder: Binder) -> dict:
    """The mcp composition's data model, as the chat process would send it."""
    _messages, model = binder.bind(MCP)
    return model


def test_the_chat_binds_every_server_with_its_own_address(servers):
    """A server row leads with the ADDRESS the record minted for it.

    The title is still carried -- it is the emitter's own word and the widget
    may show it as a description -- but it is not what the row is named by.
    """
    _, binder = servers
    rows = _bound(binder)["servers"]["servers"]

    assert {row["address"] for row in rows} == {
        "vista:server/qanat", "vista:server/lemma"
    }
    for row in rows:
        assert row["name"] in ("qanat", "lemma")
        assert row["title"], "the server's own sentence is dropped, not kept beside"


def test_the_chat_nests_every_tool_under_the_server_that_declared_it(servers):
    """The tools are INSIDE their server, grouped by the emitter's own field.

    Flattened, the page cannot answer *which server declared this*, which is
    the one question it exists for.
    """
    _, binder = servers
    rows = {row["address"]: row for row in _bound(binder)["servers"]["servers"]}

    under = {address: sorted(t["address"] for t in row["tools"])
             for address, row in rows.items()}
    assert under == {
        "vista:server/qanat": ["vista:tool/qanat/find_filings",
                               "vista:tool/qanat/read_section"],
        "vista:server/lemma": ["vista:tool/lemma/kalman_filter",
                               "vista:tool/lemma/pca_project"],
    }

    tools = {t["address"]: t for row in rows.values() for t in row["tools"]}
    # What the record says about a tool in an inventory: its call count, and
    # nothing Vista worked out. A tool nobody called keeps its row.
    assert tools["vista:tool/lemma/kalman_filter"]["calls"] == 1
    assert tools["vista:tool/lemma/pca_project"]["calls"] == 0


def test_the_bound_rows_are_rows_and_not_resolve_bodies(servers):
    """The keys the widget reads, and no second name for any of them.

    Handing whole ``resolve`` answers over is what put the address under
    ``identity``, where the widget does not look.
    """
    _, binder = servers
    rows = _bound(binder)["servers"]["servers"]
    for row in rows:
        assert set(row) == {"address", "name", "title", "status", "at", "tools"}
        for tool in row["tools"]:
            assert set(tool) == {"address", "title", "status", "calls", "at"}


def test_the_page_binder_and_the_chat_binder_write_the_same_keys(servers, tmp_path):
    """The anti-drift check, run where the page binder actually runs.

    The catalog's ``binds`` holds both halves to one slot NAME; this holds them
    to one shape inside it. It runs in Node because the page binder is
    JavaScript, and the chat binder's own answer is handed over as a file so
    neither side is described twice.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the two-binder check needs it")

    _, binder = servers
    contents = _bound(binder)
    handed = {
        "servers": {
            # The component and its properties ride along, so the check can
            # run the PAGE binder on the same question rather than guessing
            # which page binder answers this slot.
            "__component": "ServerList",
            "__properties": {},
            "servers": contents["servers"]["servers"],
        },
    }
    theirs = tmp_path / "bound.json"
    theirs.write_text(json.dumps(handed), encoding="utf-8")
    asset = tmp_path / "catalog.json"
    asset.write_text(catalog.as_json(), encoding="utf-8")

    done = subprocess.run(
        [str(node), str(CHECK), str(asset), str(theirs)],
        cwd=REPO, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, (
        f"the two binders disagree:\n{done.stdout}\n{done.stderr}"
    )


def test_a_divergence_between_the_two_binders_fails(servers, tmp_path):
    """The sensitivity check: break one half and the check must notice.

    A guard nothing can fail is a guard that proves nothing, so the chat
    binder's answer is bent back into the shape it used to have -- the address
    under ``identity`` -- and the check is expected to refuse it.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the two-binder check needs it")

    _, binder = servers
    rows = _bound(binder)["servers"]["servers"]
    bent = [{**row, "identity": row.pop("address")} for row in rows]
    handed = {"servers": {"__component": "ServerList", "__properties": {},
                          "servers": bent}}
    theirs = tmp_path / "bound.json"
    theirs.write_text(json.dumps(handed), encoding="utf-8")
    asset = tmp_path / "catalog.json"
    asset.write_text(catalog.as_json(), encoding="utf-8")

    done = subprocess.run(
        [str(node), str(CHECK), str(asset), str(theirs)],
        cwd=REPO, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode != 0, (
        "the check passed a chat binder whose rows name the address "
        "differently from the page's"
    )
    assert "disagree about what is inside" in done.stderr, done.stderr
