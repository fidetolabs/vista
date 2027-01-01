"""One web app: the chat, the boards, the four pages and a thing beside them.

The author's ruling was short -- *integrate all, the chat interface as a main
with our past pages too* -- and it has three consequences this file is
answerable for:

* **The one app asks one origin.** The four pages and a thing's own view are
  drawn inside the chat now, and a page binds itself through the six reads by a
  recorded decision (a page that needed the chat's binder could not be drawn
  with the chat stopped). So the chat process re-mounts *the very handlers*
  :func:`vista.core.api.routes` builds under ``/chat/api/``. Vista's API still
  answers exactly six reads; the chat process implements none of its own; and
  the author, reading over a tailnet, needs one port reachable rather than two.
* **The standalone pages app is untouched.** With the chat stopped, every page
  route is still served by ``vista api`` -- and that is asserted here from the
  other end, by building the API app alone.
* **Opening a widget's detail does not rewrite a stored turn.** This is the
  freeze, and it is stated the only way a freeze can honestly be stated: the
  stored turn is hashed, every read the right panel makes is made, and the turn
  is hashed again.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from starlette.testclient import TestClient

from vista.chat import server as chat_server
from vista.core import api as core_api
from vista.core.address import mint
from vista.core.gateway import Gateway
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import KEYED_BY, Event, Record
from vista.core.resolver import Resolver

from test_chat_shell import build, chunks_for, world  # noqa: F401

REPO = Path(__file__).resolve().parent.parent
SHELL = REPO / "src" / "vista" / "static" / "chat"

#: The six, by the name of the route. A seventh anywhere is a design failure.
SIX = ("live", "resolve", "graph", "search", "content", "log")

#: The four pages, by the name the rail and both route tables use.
PAGES = ("agent", "mcp", "financials", "research")


# ------------------------------------------------ one app, one origin


def test_the_chat_process_serves_the_same_six_reads_and_no_seventh(world):
    """The one app's values come from its own origin, through the six.

    **They are not a second implementation.** The routes are built from
    :func:`vista.core.api.routes` and re-pathed, so a read cannot answer one
    thing here and another thing there -- which is the failure a proxy or a
    copy would eventually be.
    """
    record, tmp_path = world
    app = build(tmp_path, [])
    served = {route.path for route in app.routes}
    for read in SIX:
        assert f"/chat/api/{read}" in served or any(
            path.startswith(f"/chat/api/{read}") for path in served
        ), f"the one app cannot reach {read} on its own origin"
    under_api = {path for path in served if "/api/" in path}
    assert len(under_api) == len(SIX), (
        f"the chat process serves {len(under_api)} reads and there are six: "
        f"{sorted(under_api)}"
    )

    with TestClient(app) as client:
        resolved = client.get(
            "/chat/api/resolve/qanat:metric/apple-run/gross_margin")
        assert resolved.status_code == 200
        assert resolved.json()["known"] is True
        assert client.get("/chat/api/search?q=&limit=50").status_code == 200
        assert client.get(
            "/chat/api/graph?root=qanat:metric/apple-run/gross_margin&depth=2"
        ).status_code == 200
        assert client.get("/chat/api/log?limit=10").status_code == 200
        # A seventh read, asked for by name, is a 404 and not a guess.
        assert client.get("/chat/api/summary").status_code == 404


def test_the_one_app_answers_the_same_as_the_pages_app(world):
    """Two doors, one answer. The handlers are the same functions.

    A widget drawn in the chat and the same widget drawn on the standalone page
    must show the same value, and the mechanical form of that is: the read
    behind them is literally the same callable.
    """
    record, tmp_path = world
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    address = "qanat:metric/apple-run/gross_margin"
    with TestClient(core_api.app(record, resolver, Gateway(artifacts))) as pages, \
            TestClient(build(tmp_path, [])) as one:
        assert (pages.get(f"/api/resolve/{address}").json()
                == one.get(f"/chat/api/resolve/{address}").json())


def test_the_pages_app_still_answers_every_page_route_with_the_chat_stopped(world):
    """The recorded acceptance, asserted from the other end.

    The chat is optional. Nothing built here is running a chat process, and the
    document, the script and the shared parts every page route needs are all
    served.
    """
    record, tmp_path = world
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    with TestClient(core_api.app(record, resolver, Gateway(artifacts))) as pages:
        assert pages.get("/").status_code == 200
        for asset in ("core.js", "core.css", "parts.js", "a2ui.js", "widgets.js",
                      "catalog.json"):
            assert pages.get(f"/static/core/{asset}").status_code == 200, asset
        script = pages.get("/static/core/core.js").text
        # The routes are hash routes inside that one document, so "the route
        # still answers" is "the document still composes it".
        for name in PAGES:
            assert f"pages.{name} = composedPage('{name}')" in script, name
        # And the one that moved is gone from here, nav and all.
        assert "pages.boards" not in script
        assert 'href="#/boards"' not in pages.get("/").text


def test_the_chat_app_serves_the_pages_own_module_rather_than_a_copy(world):
    """**A composition defined twice in two languages is two screens.**

    The four pages are drawn in the chat from ``core.js``'s own
    ``COMPOSITIONS``, and a thing's own view from its ``thingComposition``. The
    honest form of "not a copy" is that the chat shell imports them and the
    chat process serves that module -- which is what is read back here.
    """
    record, tmp_path = world
    with TestClient(build(tmp_path, [])) as client:
        served = client.get("/static/core/core.js")
        assert served.status_code == 200
        assert "export const COMPOSITIONS" in served.text
        assert "export async function thingComposition" in served.text
        shell = client.get("/static/chat/chat.js").text
    imported = re.search(r"import \{([^}]*)\} from '\.\./core/core\.js'", shell)
    assert imported, "the chat shell does not import the pages' own module"
    named = {one.strip() for one in imported.group(1).split(",") if one.strip()}
    assert {"COMPOSITIONS", "bindHere", "surfaceMessages",
            "thingComposition"} <= named, named
    # And it defines none of them itself.
    assert "const COMPOSITIONS" not in shell
    assert "function thingComposition" not in shell


def test_the_rail_lists_the_threads_the_boards_and_the_four_pages(world):
    """One navigation, because the ruling was one app.

    A tab bar for the pages above a rail for the threads would be two, and a
    reader would have to know which of them held what they came for.
    """
    record, tmp_path = world
    with TestClient(build(tmp_path, [])) as client:
        page = client.get("/").text
    for holder in ('id="threads"', 'id="boards"', 'id="pages"', 'id="panel"'):
        assert holder in page, holder
    shell = (SHELL / "chat.js").read_text(encoding="utf-8")
    assert "export const PAGES = Object.keys(COMPOSITIONS)" in shell, (
        "the rail names its own list of pages instead of reading the one "
        "definition"
    )


def test_the_shell_still_knows_no_tool_and_takes_no_address_apart():
    """The two rules the new navigation could most easily have broken.

    The right panel is opened with an address read out of the hash, and a hash
    reader that split an address would open a panel about something that does
    not exist.
    """
    said = (SHELL / "chat.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", said, flags=re.S)
    code = re.sub(r"^\s*//.*$", "", code, flags=re.M)
    for tool in ("qanat", "lemma", "vela"):
        assert tool not in code.lower(), f"chat.js names {tool}"
    assert "split(':')" not in code and 'split(":")' not in code
    assert "address.split" not in code


# ----------------------------------------------------------- the freeze


def _digest(payload: object) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def test_opening_a_widgets_detail_leaves_the_stored_turn_byte_identical(world):
    """**A turn is frozen, and the right panel is not allowed to thaw it.**

    What the panel does is read six reads about one address. What it must not
    do is touch the turn the widget was drawn in -- not re-bind it, not restamp
    it, not rewrite the data model it was bound to. So the stored turn is
    hashed, every read the panel makes is made against the same process, and it
    is hashed again: identical, byte for byte, or this product is lying about
    what a history is.
    """
    record, tmp_path = world
    chunks: list = []
    app = build(tmp_path, chunks)
    address = "qanat:metric/apple-run/gross_margin"
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(chunks_for(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask",
                    json={"question": "why did the margin move"})

        before_bytes = client.get(f"/chat/sessions/{opened['id']}").content
        before = json.loads(before_bytes)["turns"]
        before_rows = [t.as_dict() for t in app.state.chat.store.turns(opened["id"])]

        # Exactly what the panel asks for: `thingComposition` resolves the
        # address, then draws its lineage and everything stated about it.
        for path in (
            f"/chat/api/resolve/{address}",
            f"/chat/api/graph?root={address}&depth=2",
            f"/chat/api/log?subject={address}&limit=200",
        ):
            assert client.get(path).status_code == 200, path
        # And closing it is another read of nothing at all.
        after_bytes = client.get(f"/chat/sessions/{opened['id']}").content
        after = json.loads(after_bytes)["turns"]
        after_rows = [t.as_dict() for t in app.state.chat.store.turns(opened["id"])]

    assert _digest(before) == _digest(after), (
        f"the stored turn changed: {_digest(before)} -> {_digest(after)}"
    )
    assert before_bytes == after_bytes, "the replayed turn is not byte-identical"
    assert _digest(before_rows) == _digest(after_rows), (
        "the row in the store changed when a panel was opened"
    )
    # The value is still the one it was bound to, which is what all of this is
    # protecting: a number on a frozen turn is of its own moment.
    assert before[0]["data"]["m"]["thing"]["attributes"]["values"]["value"] == 46.213


def test_a_thing_opened_beside_a_thread_reads_only_the_record(world):
    """The panel is a read, and the session store is not among the things read.

    A panel that wrote anywhere would be a screen with a side effect, and the
    one process with side effects writes sessions and boards -- never a turn
    that has already been appended.
    """
    record, tmp_path = world
    chunks: list = []
    app = build(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(chunks_for(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "why"})
        turns = len(app.state.chat.store.turns(opened["id"]))
        for _ in range(3):
            client.get("/chat/api/resolve/qanat:metric/apple-run/gross_margin")
        assert len(app.state.chat.store.turns(opened["id"])) == turns
        # The reads are GET-only where they are re-served, so the one app
        # cannot be made to write through them by changing a verb.
        assert client.post(
            "/chat/api/resolve/qanat:metric/apple-run/gross_margin"
        ).status_code == 405


def test_the_record_is_never_written_by_the_one_app(world):
    """Vista computes nothing, invents nothing and executes nothing.

    The record's only writer is the ingest. Re-serving the reads on this origin
    must not have introduced a way in.
    """
    record, tmp_path = world
    app = build(tmp_path, [])
    for route in app.routes:
        if "/api/" in route.path:
            assert set(route.methods or set()) <= {"GET", "HEAD"}, (
                f"{route.path} answers {route.methods}; a read writes nothing"
            )


def test_the_record_behind_both_doors_is_one_record(world):
    """One record, and a new statement is seen through both doors at once.

    A chat process holding its own snapshot would be a screen that disagrees
    with the page beside it about what has happened.
    """
    record, tmp_path = world
    app = build(tmp_path, [])
    with TestClient(app) as client:
        before = client.get("/chat/api/log?limit=500").json()["count"]
        record.append(Event(
            "qanat", mint("metric", project="apple-run", metric="pe"),
            "metric", {"project": "apple-run", "value": 31.4, "title": "pe"},
            relations=((KEYED_BY, "qanat:filing/0000320193-24-000123"),),
        ))
        after = client.get("/chat/api/log?limit=500").json()["count"]
        assert after == before + 1
        assert client.get("/chat/api/resolve/qanat:metric/apple-run/pe"
                          ).json()["known"] is True
