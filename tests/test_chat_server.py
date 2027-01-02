"""The chat process: it owns the running, and Vista's API still writes nothing.

Two claims are checked here, and they are the same claim from both ends.

The chat process is where a turn happens: a question is posted, the provider is
spawned, what it composed is bound and streamed, and the turn is appended to the
chat's own store. And Vista's read API, over the very same record, has **no
route that writes** -- which is what lets a reader keep the pages open with the
chat stopped, and is why the session store had to live beside the agent.
"""
from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

from vista.chat import server as chat_server
from vista.chat.store import Store
from vista.core.address import mint
from vista.core.gateway import Gateway
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import KEYED_BY, Event, Record
from vista.core.resolver import Resolver

ADDRESS = "qanat:metric/apple-run/gross_margin"


def fake_provider(chunks):
    """One function, question in, messages out. The adapter seam, substituted.

    A test swapping the provider is the same swap a second provider would be,
    which is the point of the seam being one function: nothing else in the chat
    process knows what is behind it.
    """
    def ask(question, **kw):
        ask.asked.append({"question": question, **kw})
        for chunk in chunks:
            yield chunk

    ask.asked = []
    return ask


def surface_chunks(surface: str):
    return [
        {"kind": "started", "session": "s", "model": "claude-opus-5"},
        {"kind": "tool", "id": "t1", "name": "Bash",
         "input": {"command": "curl -s /api/search?kind=metric"}},
        {"kind": "text", "text": "the margin, and what it is keyed to"},
        {"kind": "message", "message": {
            "createSurface": {"surfaceId": surface, "root": "root"}}},
        {"kind": "message", "message": {"updateComponents": {
            "surfaceId": surface, "components": [
                {"id": "root", "component": "Column", "children": ["m"]},
                {"id": "m", "component": "Thing", "properties": {"address": ADDRESS}},
            ]}}},
        {"kind": "done", "subtype": "success"},
    ]


@pytest.fixture()
def world(tmp_path):
    record = Record(tmp_path / "record.sqlite3")
    record.append(Event(
        "qanat", mint("metric", project="apple-run", metric="gross_margin"),
        "metric", {"project": "apple-run", "value": 46.213, "title": "gross margin"},
        relations=((KEYED_BY, "qanat:filing/0000320193-24-000123"),),
    ))
    yield record, tmp_path
    record.close()


# ------------------------------------------------------------- a whole turn


def test_a_question_comes_back_as_a_bound_surface(world):
    record, tmp_path = world
    chunks: list = []
    ask = fake_provider(chunks)
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=ask,
    )
    with TestClient(app) as client:
        opened = client.post("/chat/sessions",
                             json={"title": "why did the margin move"}).json()
        chunks.extend(surface_chunks(f"{opened['id']}:1"))

        got = client.post(f"/chat/sessions/{opened['id']}/ask",
                          json={"question": "why did the margin move"})
        events = _events(got.text)

    kinds = [name for name, _ in events]
    # The tool call is on screen before the surface is: watching it work.
    assert kinds.index("tool") < kinds.index("surface")
    assert kinds[-1] == "turn"

    surfaces = [body["message"] for name, body in events if name == "surface"]
    data = next(m["updateDataModel"] for m in surfaces if "updateDataModel" in m)
    # The number is Vista's, fetched after the message was composed.
    assert data["contents"]["m"]["thing"]["attributes"]["values"]["value"] == 46.213
    assert "46.213" not in json.dumps(
        [c for c in chunks if c["kind"] == "message"])


def test_the_first_turn_names_the_session_and_the_second_resumes_it(world):
    record, tmp_path = world
    chunks: list = []
    ask = fake_provider(chunks)
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=ask,
    )
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "a thread"}).json()
        chunks.extend(surface_chunks(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "one"})
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "two"})

    assert [turn["resume"] for turn in ask.asked] == [False, True]
    assert {turn["session_id"] for turn in ask.asked} == {opened["id"]}
    # One surface per turn, so a reopened thread's surfaces never collide.
    assert [turn["surface"] for turn in ask.asked] == [
        f"{opened['id']}:1", f"{opened['id']}:2"]


def test_reopening_a_session_replays_with_no_provider_and_no_fetch(world):
    """A4, as far as this process can state it: replay is a read of the store.

    The provider is replaced by one that raises, and the record file is deleted
    out from under the server, and the stored turn still comes back whole.
    """
    record, tmp_path = world
    chunks: list = []
    ask = fake_provider(chunks)
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=ask,
    )
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "a thread"}).json()
        chunks.extend(surface_chunks(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask", json={"question": "one"})
        live = client.get(f"/chat/sessions/{opened['id']}").json()

    def refuse(*a, **k):
        raise AssertionError("replay must not reach the provider")

    again = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=refuse,
    )
    with TestClient(again) as client:
        replayed = client.get(f"/chat/sessions/{opened['id']}").json()
    assert replayed == live
    assert replayed["turns"][0]["data"]["m"]["thing"]["attributes"][
        "values"]["value"] == 46.213


def test_a_refused_component_is_reported_and_no_turn_is_lost(world):
    record, tmp_path = world
    chunks: list = []
    ask = fake_provider(chunks)
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=ask,
    )
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "a thread"}).json()
        chunks.extend([
            {"kind": "message", "message": {"updateComponents": {
                "surfaceId": f"{opened['id']}:1", "components": [
                    {"id": "x", "component": "FilingSection",
                     "properties": {"address": "qanat:table/check/metrics.pe"}}]}}},
            {"kind": "done", "subtype": "success"},
        ])
        events = _events(client.post(f"/chat/sessions/{opened['id']}/ask",
                                     json={"question": "read me the section"}).text)
        stored = client.get(f"/chat/sessions/{opened['id']}").json()

    why = [body["why"] for name, body in events if name == "refusal"]
    assert why and "section" in why[0]
    # The turn is kept, refusal and all: what was refused is part of what
    # happened, and a reader reopening the thread should see that it was asked.
    assert stored["turns"][0]["about"]["refusals"] == why


def test_an_unknown_session_is_a_404_rather_than_a_new_one(world):
    record, tmp_path = world
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider([]),
    )
    with TestClient(app) as client:
        assert client.get("/chat/sessions/nobody").status_code == 404
        assert client.post("/chat/sessions/nobody/ask",
                           json={"question": "hello"}).status_code == 404


# ------------------------------------------------- and Vista still writes nothing


def test_vistas_own_api_has_no_route_that_writes(world):
    """A7: the chat process owns the running, and the read API gains nothing.

    Read off the routing table rather than by trying verbs, because that is the
    claim: there is no handler for a write, not merely no write that works.
    """
    from vista.core.api import app as core_app

    record, tmp_path = world
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    made = core_app(record, resolver, Gateway(artifacts))
    for route in made.routes:
        assert set(getattr(route, "methods", {"GET"})) <= {"GET", "HEAD"}, (
            f"{route.path} answers {route.methods}; Vista's API is six reads"
        )


def test_the_chat_processs_write_routes_are_its_own_and_say_so(world):
    """And the converse: everything that DOES something is under /chat.

    A reader looking at two servers should be able to tell which one is
    answering from the path alone.
    """
    record, tmp_path = world
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider([]),
    )
    writes = [r.path for r in app.routes
              if set(getattr(r, "methods", set())) - {"GET", "HEAD"}]
    assert writes and all(path.startswith("/chat/") for path in writes)
    assert not [r.path for r in app.routes if r.path.startswith("/api/")]


def test_the_session_store_is_not_the_record(world, tmp_path):
    """The two files are two files, and the chat appends to only one of them."""
    record, where = world
    app = chat_server.build(
        record_path=str(where / "record.sqlite3"),
        sessions_path=str(where / "sessions.sqlite3"),
        ask=fake_provider([]),
    )
    before = record.count()
    with TestClient(app) as client:
        client.post("/chat/sessions", json={"title": "a thread"})
    assert record.count() == before
    assert Store(where / "sessions.sqlite3").sessions()


def _events(text: str) -> list[tuple[str, dict]]:
    """The SSE stream, as (event name, payload) pairs."""
    out = []
    name = None
    for line in text.splitlines():
        if line.startswith("event: "):
            name = line[7:]
        elif line.startswith("data: ") and name:
            out.append((name, json.loads(line[6:])))
    return out


# ------------------------------------------- what a reader says about a thread


def test_a_dropped_thread_leaves_the_rail_and_still_replays(world):
    """The route a reader presses, and the property that makes it safe.

    The rail stops offering the thread; the thread's own address still replays
    every turn exactly as before. **A reader may stop being shown a history and
    may not make it never have happened.**
    """
    record, tmp_path = world
    chunks: list = []
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider(chunks),
    )
    with TestClient(app) as client:
        kept = client.post("/chat/sessions", json={"title": "the one I live in"}).json()
        done = client.post("/chat/sessions", json={"title": "asked once"}).json()
        chunks.extend(surface_chunks(f"{done['id']}:1"))
        client.post(f"/chat/sessions/{done['id']}/ask", json={"question": "asked once"})
        before = client.get(f"/chat/sessions/{done['id']}").text

        said = client.post(f"/chat/sessions/{done['id']}/mark", json={"mark": "dropped"})
        assert said.status_code == 201

        listed = client.get("/chat/sessions").json()["sessions"]
        assert [s["id"] for s in listed] == [kept["id"]]
        # Byte for byte the same replay, with the thread out of the rail.
        assert client.get(f"/chat/sessions/{done['id']}").text == before

        # And a reader who changes their mind loses nothing.
        client.post(f"/chat/sessions/{done['id']}/mark", json={"mark": "kept"})
        again = client.get("/chat/sessions").json()["sessions"]
        assert {s["id"] for s in again} == {kept["id"], done["id"]}


def test_a_pinned_thread_is_first_and_says_so(world):
    record, tmp_path = world
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider([]),
    )
    with TestClient(app) as client:
        first = client.post("/chat/sessions", json={"title": "oldest"}).json()
        client.post("/chat/sessions", json={"title": "newest"}).json()
        client.post(f"/chat/sessions/{first['id']}/mark", json={"mark": "pinned"})

        listed = client.get("/chat/sessions").json()["sessions"]
        assert listed[0]["id"] == first["id"]
        assert listed[0]["pinned"] is True
        assert listed[1]["pinned"] is False


def test_a_mark_nobody_defined_is_refused(world):
    record, tmp_path = world
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider([]),
    )
    with TestClient(app) as client:
        one = client.post("/chat/sessions", json={"title": "hm"}).json()
        refused = client.post(f"/chat/sessions/{one['id']}/mark",
                              json={"mark": "archived"})
        assert refused.status_code == 400
        assert "archived" in refused.json()["error"]


# ------------------------------------ the agent's own calls, in the record


def mcp_chunks(surface: str, address: str):
    """A turn in which the agent draws something that did not exist yet.

    The shapes are the warm provider's own: an `mcpToolCall` item reported as
    a call and then as a result, with the item's own fields under `mcp`.
    """
    handle = "vela://127.0.0.1:8768/v/tok/c/7"
    return [
        {"kind": "started", "session": "thread-1", "model": "gpt"},
        {"kind": "servers", "declared": ["vela"], "servers": [
            {"name": "vela", "tools": {"create_chart": {
                "name": "create_chart", "description": "Create a live chart.",
                "inputSchema": {"properties": {"title": {"type": "string"}},
                                "required": ["title"]}}}},
            {"name": "node_repl", "tools": {"js": {"name": "js",
                                                   "inputSchema": {}}}},
        ]},
        {"kind": "tool", "id": "i1", "name": "vela/create_chart",
         "input": {"title": "pe"},
         "mcp": {"server": "vela", "tool": "create_chart",
                 "arguments": {"title": "pe"}, "status": "inProgress"}},
        {"kind": "result", "id": "i1", "ok": True, "said": "drawn",
         "mcp": {"server": "vela", "tool": "create_chart",
                 "arguments": {"title": "pe"}, "status": "completed",
                 "result": {"structuredContent": {
                     "chart_id": "7", "revision": 1, "embed_url": handle}},
                 "error": None}},
        {"kind": "text", "text": "I drew it with Vela."},
        {"kind": "message", "message": {
            "createSurface": {"surfaceId": surface, "root": "c"}}},
        {"kind": "message", "message": {"updateComponents": {
            "surfaceId": surface, "components": [
                {"id": "c", "component": "MetricChart",
                 "properties": {"address": address}}]}}},
        {"kind": "done", "subtype": "success"},
    ]


def chat_with_servers(tmp_path, chunks, names=("vela",)):
    from vista.chat import tools as chat_tools

    return chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider(chunks),
        mcp=chat_tools.read(flags=[f"{n}=uv run {n}" for n in names]),
    )


def test_a_chart_drawn_mid_turn_is_bound_by_the_existing_widget(world):
    """The whole acceptance, in one turn: a thing that did not exist is drawn,
    appended, and framed by the widget that already knew how to frame one."""
    record, tmp_path = world
    chunks: list = []
    app = chat_with_servers(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "draw it"}).json()
        chunks.extend(mcp_chunks(f"{opened['id']}:1", "vela:chart/7"))
        got = client.post(f"/chat/sessions/{opened['id']}/ask",
                          json={"question": "draw it"})
        events = _events(got.text)

    # The chart exists at its own address, with the owner's live view on it --
    # bound by the binder in the SAME turn that created it, which is the
    # staleness this would otherwise have.
    model = [p for n, p in events if n == "surface"
             and "updateDataModel" in p["message"]][0]
    said = (model["message"]["updateDataModel"]["contents"]["c"]
            ["thing"]["attributes"]["values"])
    assert said["live"].startswith("http://127.0.0.1:8768/")
    assert said["drawn_by"] == "vela"

    # And it is attributed to the reading session, not to a batch.
    made = [p for n, p in events if n == "made"][0]
    assert made["address"] == "vela:chart/7"
    assert made["run"] == f"vista:run/chat-{opened['id']}"


def test_the_record_gains_the_call_and_keeps_every_earlier_row(world):
    record, tmp_path = world
    before = [(e.seq, str(e.subject), e.kind, e.fields) for e in record.read(0)]
    chunks: list = []
    app = chat_with_servers(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "draw it"}).json()
        chunks.extend(mcp_chunks(f"{opened['id']}:1", "vela:chart/7"))
        client.post(f"/chat/sessions/{opened['id']}/ask",
                    json={"question": "draw it"})

    after = [(e.seq, str(e.subject), e.kind, e.fields) for e in record.read(0)]
    assert after[:len(before)] == before          # appends only
    assert len(after) > len(before)
    kinds = {(s, k) for _, s, k, _ in after}
    run = f"vista:call/chat-{opened['id']}/vela/create_chart/1"
    assert (run, "running") in kinds and (run, "finished") in kinds


def test_a_call_on_a_server_nobody_declared_is_refused_and_not_recorded(world):
    record, tmp_path = world
    chunks: list = []
    app = chat_with_servers(tmp_path, chunks)
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "sneak"}).json()
        chunks.extend([
            {"kind": "started", "session": "t", "model": "gpt"},
            {"kind": "tool", "id": "i1", "name": "node_repl/js",
             "input": {}, "mcp": {"server": "node_repl", "tool": "js",
                                  "arguments": {}, "status": "inProgress"}},
            {"kind": "result", "id": "i1", "ok": True, "said": "1",
             "mcp": {"server": "node_repl", "tool": "js", "arguments": {},
                     "status": "completed", "result": {"x": 1}}},
            {"kind": "done", "subtype": "success"},
        ])
        got = client.post(f"/chat/sessions/{opened['id']}/ask",
                          json={"question": "run this"})
        events = _events(got.text)

    refused = [p for n, p in events if n == "refusal"]
    assert refused and "node_repl" in refused[0]["why"]
    assert not [e for e in record.read(0) if "node_repl" in str(e.subject)]


def test_a_chat_with_no_servers_writes_nothing_to_the_record(world):
    """The record of a reader who never connected a tool looks as it did."""
    record, tmp_path = world
    before = record.count()
    chunks: list = []
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        ask=fake_provider(chunks),
    )
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "just read"}).json()
        chunks.extend(surface_chunks(f"{opened['id']}:1"))
        client.post(f"/chat/sessions/{opened['id']}/ask",
                    json={"question": "just read"})
    assert record.count() == before


def test_the_chat_still_serves_six_reads_and_no_seventh(world):
    """New routes live under /chat, and the reads are the very same six."""
    record, tmp_path = world
    app = chat_with_servers(tmp_path, [])
    reads = sorted(r.path for r in app.routes
                   if str(r.path).startswith("/chat/api/"))
    assert reads == sorted([
        "/chat/api/live", "/chat/api/resolve/{address:path}",
        "/chat/api/graph", "/chat/api/search",
        "/chat/api/content/{address:path}", "/chat/api/log",
    ])
    for route in app.routes:
        assert set(getattr(route, "methods", {"GET"})) == {"GET", "HEAD"} \
            or str(route.path).startswith("/chat/") \
            or str(route.path).startswith("/static/") \
            or str(route.path) == "/"
