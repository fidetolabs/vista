"""The shell: served by the process that runs, replaying what it stored.

Three claims live here, and each one is the reason a file exists:

* **The shell is the chat process's screen, not Vista's.** ``GET /`` on the
  chat process is the conversation; ``GET /`` on the API is still the pages.
  The shared half -- renderer, widgets, parts, catalog -- is the same bytes
  from the same allow-list, because the chat's widgets and the pages'
  components are the same components.
* **A turn is appended, never rewritten.** Asking twice in one thread leaves
  two turns with two surfaces, in the order they were asked.
* **History is frozen.** The replay route is a read of the session store: with
  the record gone and the provider replaced by something that raises, every
  stored turn still comes back with the values it was first bound to.

The JavaScript half of the shell is checked where JavaScript runs --
``tests/chat_shell_check.mjs``, against a fake document -- and this file is
also the wire that makes ``pytest`` run it.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from vista.chat import server as chat_server
from vista.core import catalog
from vista.core.address import mint
from vista.core.record import KEYED_BY, Event, Record

REPO = Path(__file__).resolve().parent.parent
SHELL_DIR = REPO / "src" / "vista" / "static" / "chat"
CHECK = REPO / "tests" / "chat_shell_check.mjs"

ADDRESS = "qanat:metric/apple-run/gross_margin"
VALUE = 46.213


def chunks_for(surface: str) -> list[dict]:
    """What the provider streams for one turn, in the order it streams it.

    A call, then its answer, then prose, then the composition. The order is
    part of the fixture rather than incidental: the shell's whole T-10 claim is
    about what reaches the screen first.
    """
    return [
        {"kind": "started", "session": "s", "model": "claude-opus-5"},
        {"kind": "tool", "id": "t1", "name": "Bash",
         "input": {"command": "curl -s /api/search?kind=metric"}},
        {"kind": "result", "id": "t1", "ok": True,
         "said": '{"found": [{"address": "%s"}]}' % ADDRESS},
        {"kind": "text", "text": "One metric, and where it came from."},
        {"kind": "message", "message": {
            "createSurface": {"surfaceId": surface, "root": "root"}}},
        {"kind": "message", "message": {"updateComponents": {
            "surfaceId": surface, "components": [
                {"id": "root", "component": "Column",
                 "children": ["note", "m"]},
                {"id": "note", "component": "Note",
                 "properties": {"text": "keyed to one filing"}},
                {"id": "m", "component": "Thing",
                 "properties": {"address": ADDRESS}},
            ]}}},
        {"kind": "done", "subtype": "success"},
    ]


def fake_provider(chunks):
    def ask(question, **kw):
        ask.asked.append({"question": question, **kw})
        for chunk in chunks:
            yield chunk

    ask.asked = []
    return ask


@pytest.fixture()
def world(tmp_path):
    """One record holding one metric, and the paths the chat process uses."""
    record = Record(tmp_path / "record.sqlite3")
    record.append(Event(
        "qanat", mint("metric", project="apple-run", metric="gross_margin"),
        "metric", {"project": "apple-run", "value": VALUE,
                   "title": "gross margin"},
        relations=((KEYED_BY, "qanat:filing/0000320193-24-000123"),),
    ))
    yield record, tmp_path
    record.close()


def build(tmp_path, chunks, **kw):
    return chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider(chunks),
        **kw,
    )


# --------------------------------------------------- the shell is served here


def test_the_chat_process_serves_the_shell_and_the_shared_assets(world):
    record, tmp_path = world
    with TestClient(build(tmp_path, [])) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "text/html" in page.headers["content-type"]
        # The document is the conversation, and it says so in its own markup.
        assert "chat-threads" in page.text and "chat-thread" in page.text
        assert '/static/chat/chat.js' in page.text

        script = client.get("/static/chat/chat.js")
        assert script.status_code == 200
        assert "javascript" in script.headers["content-type"]
        assert client.get("/static/chat/chat.css").status_code == 200
        # **Every module the shell imports must be on the allow-list.** The
        # board's grid arithmetic is its own file so `node` can check the
        # reflow without a browser, and the first time it was added the
        # allow-list was not: the import failed, the shell never booted, and
        # the page was a rail with nothing in it and no error on screen.
        board = client.get("/static/chat/grid.js")
        assert board.status_code == 200, "the shell imports grid.js and it is a 404"
        assert "javascript" in board.headers["content-type"]
        for named in re.findall(r"from '\./([A-Za-z0-9_.-]+)'",
                                script.text):
            assert client.get(f"/static/chat/{named}").status_code == 200, named

        # The shared half, from the API module's own allow-list: one copy of
        # each file and one list of what exists.
        for asset in ("a2ui.js", "widgets.js", "parts.js", "core.css"):
            served = client.get(f"/static/core/{asset}")
            assert served.status_code == 200, asset
        advertised = client.get("/static/core/catalog.json").json()
        assert advertised["catalog"].keys() == catalog.CATALOG.keys()


def test_an_asset_nobody_named_is_a_404_rather_than_a_directory(world):
    """**Named one by one, never a directory.**

    Serving the folder would publish every file that ever lands beside the
    script, and the first mistake that makes is the day a note or a fixture is
    dropped there.
    """
    record, tmp_path = world
    with TestClient(build(tmp_path, [])) as client:
        assert client.get("/static/chat/notes.md").status_code == 404
        assert client.get("/static/chat/../chat/chat.js").status_code in (200, 404)
        assert client.get("/static/core/sessions.sqlite3").status_code == 404


def test_the_shell_is_not_served_by_vistas_read_api(world):
    """The division, from the other end: the API serves pages, not the chat.

    A reader must be able to tell which process answered from the path, and the
    screen of the thing that runs belongs to the thing that runs.
    """
    from vista.core.api import app as core_app
    from vista.core.gateway import Gateway
    from vista.core.projections.activity import Activity
    from vista.core.projections.artifacts import Artifacts
    from vista.core.projections.lineage import Lineage
    from vista.core.resolver import Resolver

    record, tmp_path = world
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    with TestClient(core_app(record, resolver, Gateway(artifacts))) as client:
        assert client.get("/static/chat/chat.js").status_code == 404
        # And the pages are still there with the chat stopped (A8).
        assert client.get("/").status_code == 200


def test_the_shell_is_told_where_the_live_view_lives(world):
    """A widget's link to ``#/thing/<address>`` is a page on the other process.

    So the href has to be absolute, and this process is the only one holding
    that address. A shell that guessed it would be a shell that knows a
    deployment.
    """
    record, tmp_path = world
    with TestClient(build(tmp_path, [], api="http://127.0.0.1:8899")) as client:
        assert client.get("/chat/sessions").json()["api"] == "http://127.0.0.1:8899"
        opened = client.post("/chat/sessions", json={"title": "a thread"}).json()
        assert client.get(f"/chat/sessions/{opened['id']}").json()["api"] == (
            "http://127.0.0.1:8899")


# ---------------------------------------------------- a turn, in arrival order


def test_the_calls_reach_the_stream_before_the_surface_does(world):
    """T-10, read off the wire the shell reads.

    The ordering is the claim: a reader handed the answer and then the calls
    has been given a transcript, which is the thing this is not.
    """
    record, tmp_path = world
    chunks: list = []
    app = build(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(chunks_for(f"{opened['id']}:1"))
        got = client.post(f"/chat/sessions/{opened['id']}/ask",
                          json={"question": "why did the margin move"})
    names = [name for name, _ in _events(got.text)]
    assert names.index("tool") < names.index("surface")
    assert names.index("result") < names.index("surface")
    assert names.index("text") < names.index("surface")
    assert names[-1] == "turn"


def test_a_turn_keeps_the_calls_and_the_prose_so_a_replay_can_show_them(world):
    """The work is part of what happened, so it is part of what is stored.

    Without it a reopened thread would show the answer and no sign of how it
    was reached -- which is the transcript again, one day later.
    """
    record, tmp_path = world
    chunks: list = []
    app = build(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(chunks_for(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "why"})
        stored = client.get(f"/chat/sessions/{opened['id']}").json()

    about = stored["turns"][0]["about"]
    assert [c["name"] for c in about["calls"]] == ["Bash"]
    assert "api/search" in about["calls"][0]["input"]["command"]
    assert about["said"] == ["One metric, and where it came from."]
    assert about["surface"] == f"{opened['id']}:1"


def test_asking_again_appends_a_turn_rather_than_rewriting_one(world):
    """A6: a new question in an old thread appends.

    Two turns, two surfaces, in the order they were asked -- and the first
    turn's stored structure is untouched by the second.
    """
    record, tmp_path = world
    chunks: list = []
    app = build(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(chunks_for(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "one"})
        first = client.get(f"/chat/sessions/{opened['id']}").json()["turns"][0]
        chunks.clear()
        chunks.extend(chunks_for(f"{opened['id']}:2"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "two"})
        both = client.get(f"/chat/sessions/{opened['id']}").json()

    assert [t["asked"] for t in both["turns"]] == ["one", "two"]
    assert both["turns"][0] == first, "the first turn changed when the second arrived"
    surfaces = [t["about"]["surface"] for t in both["turns"]]
    assert surfaces == [f"{opened['id']}:1", f"{opened['id']}:2"]
    assert len(set(surfaces)) == 2, "two turns shared one surface id"
    # The sidebar counts them, which is how the shell shows a thread has grown.
    listed = {s["id"]: s for s in client.get("/chat/sessions").json()["sessions"]}
    assert listed[opened["id"]]["turns"] == 2


# ------------------------------------------------------------ frozen history


def test_a_reopened_thread_replays_with_the_record_gone_and_the_provider_dead(world):
    """A4 and A5, stated as honestly as a test can state them.

    The record file is **deleted** and the provider is replaced by a function
    that raises. What comes back is the turn as it was first seen, values and
    all, because a turn stores the data model it was bound to and not the
    addresses it would have to fetch again.
    """
    record, tmp_path = world
    chunks: list = []
    app = build(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(chunks_for(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "one"})
        live = client.get(f"/chat/sessions/{opened['id']}").json()
    record.close()

    for leftover in tmp_path.glob("record.sqlite3*"):
        leftover.unlink()
    assert not (tmp_path / "record.sqlite3").exists()

    def refuse(*a, **k):
        raise AssertionError("a replay must not reach the provider")

    frozen = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=refuse,
    )
    with TestClient(frozen) as client:
        again = client.get(f"/chat/sessions/{opened['id']}").json()
        # And the shell itself is still served, so the thread is readable.
        assert client.get("/").status_code == 200
        assert client.get("/static/core/a2ui.js").status_code == 200

    assert again == live
    turn = again["turns"][0]
    assert turn["data"]["m"]["thing"]["attributes"]["values"]["value"] == VALUE
    # The structure replays too, so the widget is the same widget.
    composed = [m for m in turn["messages"] if "updateComponents" in m]
    drawn = [c["component"] for c in composed[0]["updateComponents"]["components"]]
    assert drawn == ["Column", "Note", "Thing"]


def test_the_record_the_replay_came_from_now_says_nothing(world):
    """The other half of the honesty: a fresh bind would come back empty.

    With the record gone the same address resolves to *Vista has never been
    told about this*. The replayed turn shows a number anyway -- which is only
    possible because it did not look.
    """
    record, tmp_path = world
    record.close()
    for leftover in tmp_path.glob("record.sqlite3*"):
        leftover.unlink()

    empty = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider([]),
    )
    bound = empty.state.chat.binder.bind_one(
        {"id": "m", "component": "Thing", "properties": {"address": ADDRESS}})
    assert bound["thing"].get("known") is False
    assert str(VALUE) not in json.dumps(bound)


# ------------------------------------------------- the shell's own rules


def _code() -> str:
    """The shell's script with its comments stripped.

    A comment may name a tool -- that is a file explaining its own rule to the
    next reader. The CODE may not.
    """
    said = (SHELL_DIR / "chat.js").read_text(encoding="utf-8")
    said = re.sub(r"/\*.*?\*/", "", said, flags=re.S)
    return re.sub(r"^\s*//.*$", "", said, flags=re.M)


def test_the_shell_knows_no_tool():
    code = _code().lower()
    for tool in ("qanat", "lemma", "vela"):
        assert tool not in code, f"chat.js names {tool}"


def test_the_shell_reads_the_record_through_nothing_of_its_own():
    """The shell asks its own process, and builds no read of its own.

    A TURN's values are bound server-side before the browser sees them -- that
    is the safety argument, and a shell that could fetch the record for a turn
    would be a second, unaudited path to the screen.

    The four pages and a thing's own view are drawn in this app now, and they
    DO go through the six reads, by the recorded decision in ``core.js``: a
    page that needed the chat's binder could not be drawn with the chat
    stopped. What keeps that honest is named here rather than waved at:

    * the shell builds no read path of its own -- it asks ``core.js``'s
      ``readsAt``, which is the one place the six are addressed, and
    * every request it makes goes to **this process**, under ``/chat``, where
      the chat re-mounts the API's own six handlers. A remote reader needs one
      port, and there is no second implementation of a read to drift.
    """
    code = _code()
    assert "/api/resolve" not in code and "/api/log" not in code
    assert "/api/search" not in code and "/api/content" not in code
    assert "EventSource" not in code, (
        "the shell opened its own stream; the live read is addressed in "
        "core.js, once, and handed back as a subscription"
    )
    assert "readsAt(READ_BASE)" in code and "export const READ_BASE = '/chat'" in code
    asked = set(re.findall(r"fetch\(\s*[`'\"]([^`'\"$]*)", code))
    asked |= set(re.findall(r"fetch\(\s*`([^`]*)`", code))
    for where in asked:
        assert where.startswith("/chat/") or where == "", (
            f"the shell fetches {where!r}; it may only ask the chat process"
        )


def test_the_shell_takes_no_address_apart():
    """A page may not take an address apart -- not even to label one.

    The address is passed whole into the live view's href, exactly as
    ``addressLink`` in ``parts.js`` does it.
    """
    code = _code()
    assert "split(':')" not in code and 'split(":")' not in code
    assert "address.split" not in code


# ------------------------------------- the JavaScript half, run as JavaScript


def test_the_shells_own_logic_holds_up_in_a_browsers_terms(tmp_path):
    """A shell checked by a Python test is a Python test.

    What needed checking is the DOM and the ordering in it, so the check is
    ``tests/chat_shell_check.mjs`` against a fake document, and this is the
    wire that makes one command run it.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed; the shell check needs it")

    asset = tmp_path / "catalog.json"
    asset.write_text(catalog.as_json(), encoding="utf-8")
    done = subprocess.run(
        [str(node), str(CHECK), str(asset)],
        cwd=REPO, capture_output=True, text=True, timeout=120, check=False,
    )
    assert done.returncode == 0, (
        f"the chat shell check failed:\n{done.stdout}\n{done.stderr}")
    assert "checks passed" in done.stdout, done.stdout + done.stderr


# ----------------------------------------------------------------- helpers


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    name = None
    for line in text.splitlines():
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: ") and name:
            out.append((name, json.loads(line[6:])))
    return out
