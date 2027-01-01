"""Dashboards: a pin copies the question, not the answer.

The test that carries T-09 is
:func:`test_a_pinned_widget_shows_todays_numbers_and_the_turn_still_shows_then`.
It is the acceptance written out: a composition is pinned while the record
holds four events, four more are appended, the board is opened again, and the
pinned widget reports the new ones while the composition it was pinned with is
byte for byte what it was. Everything else in this file exists to make that one
property impossible to break by accident -- the store cannot hold a value, the
file is never edited, and the module cannot reach a session at all.
"""
from __future__ import annotations

import inspect
import io
import json
import tokenize

import pytest
from starlette.applications import Starlette
from starlette.testclient import TestClient

from vista.chat import dashboards as dashboards_module
from vista.chat import store as session_module
from vista.chat.binding import UPDATE_COMPONENTS, UPDATE_DATA_MODEL, Binder
from vista.chat.dashboards import (
    COLUMNS,
    LAYOUT,
    MIN_H,
    MIN_W,
    PIN,
    REMOVAL,
    DashboardRefused,
    Store,
    check_composition,
    check_place,
    routes,
    slug,
    surface_id,
)
from vista.core import catalog
from vista.core.gateway import Gateway
from vista.core.ingest import Ingest
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import Record
from vista.core.resolver import Resolver

RUN = "vista:run/r1"

#: What a pin holds: the arrangement and its addresses. There is not a number
#: in it, and that is the thing being asserted everywhere below.
COMPOSITION = {
    "root": "root",
    "components": [
        {"id": "root", "component": "Column", "children": ["said", "what"]},
        {"id": "said", "component": "Note",
         "properties": {"text": "what the morning run has done so far"}},
        {"id": "what", "component": "RunActivity",
         "properties": {"address": RUN, "live": False}},
    ],
}


def world(tmp_path, calls=2):
    """A record with one run and ``calls`` calls under it."""
    record = Record(tmp_path / "record.sqlite3")
    feed(record, 1, calls)
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    resolver.refresh()
    return record, Binder(record, resolver, Gateway(artifacts))


def feed(record, first, last):
    """Calls ``first``..``last``, as a harness would report them."""
    ingest = Ingest(record, run="r1")
    for n in range(first, last + 1):
        ingest.feed(json.dumps({
            "server": "one", "tool": "read_section", "call": n,
            "status": "finished", "at": f"09:3{n % 10}:00",
        }))


def _code(source: str) -> str:
    """The module with its prose removed and its SQL left in.

    The same reading the session store's test uses, and for the same reason:
    the rule is about the statements this store executes, and stripping every
    string would strip the SQL -- which is precisely where a forbidden verb
    would hide.
    """
    kept: list[str] = []
    start_of_line = True
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            continue
        if token.type == tokenize.STRING and start_of_line:
            continue
        if token.type == tokenize.STRING:
            kept.append(token.string)
        elif token.type in (tokenize.NEWLINE, tokenize.NL, tokenize.INDENT,
                            tokenize.DEDENT):
            pass
        else:
            kept.append(token.string)
        if token.type not in (tokenize.INDENT, tokenize.DEDENT, tokenize.NL,
                              tokenize.NEWLINE):
            start_of_line = False
        if token.type in (tokenize.NEWLINE, tokenize.NL):
            start_of_line = True
    return " ".join(kept)


# ----------------------------------------------------- the one that matters


def test_a_pinned_widget_shows_todays_numbers_and_the_turn_still_shows_then(tmp_path):
    """A9, mechanically. **A pin keeps the question; the turn keeps the answer.**

    The chat turn and the dashboard are built from the same composition and
    then diverge on purpose: the turn carries the data model it was bound to
    and never binds again, and the board carries no data and binds every time.
    Both halves are asserted here, because either one alone would pass for the
    wrong reason -- a board that re-bound a turn would also show today's
    numbers, and it would have rewritten the history to do it.
    """
    record, binder = world(tmp_path, calls=2)
    sessions = session_module.Store(tmp_path / "sessions.sqlite3")
    boards = Store(tmp_path / "boards.sqlite3")

    # THE TURN, as the chat stored it: the composition and the model it bound.
    composed = [
        {"createSurface": {"surfaceId": "s:1", "root": "root"}},
        {UPDATE_COMPONENTS: {"surfaceId": "s:1",
                             "components": COMPOSITION["components"]}},
    ]
    bound, model = binder.bind(composed)
    session = sessions.open_session("what has the run done")
    turn = sessions.append_turn(session.id, "what has the run done", bound, model)
    then = len(model["what"]["calls"])
    assert then == 2, "the world was not seeded as this test believes"

    # THE PIN, taken out of that turn. Pinning copies the structure and names
    # the turn it came from; it does not touch the turn.
    board = boards.open_board("the morning run")
    pin = boards.pin(board.id, COMPOSITION,
                     about={"turn": {"session": session.id, "seq": turn.seq}})
    assert "data" not in pin.composition_json
    assert UPDATE_DATA_MODEL not in pin.composition_json

    # THE RECORD MOVES.
    feed(record, 3, 6)

    # THE BOARD, OPENED AGAIN: bound now, from the same arrangement.
    again = dashboards_module.surface_of(binder, pin)
    model_now = next(m[UPDATE_DATA_MODEL]["contents"]
                     for m in again if UPDATE_DATA_MODEL in m)
    now = len(model_now["what"]["calls"])
    assert now == 6, (
        f"the board bound {now} calls where the record now holds six; a "
        "dashboard that does not re-read is a history with today's date on it"
    )
    assert now > then

    # ...and the composition is unchanged, byte for byte.
    assert boards.pins(board.id)[0].composition_json == pin.composition_json
    assert [c["component"] for c in boards.pins(board.id)[0].composition["components"]] \
        == ["Column", "Note", "RunActivity"]

    # ...and the turn still says what it said then, byte for byte.
    replayed = session_module.Store(tmp_path / "sessions.sqlite3").turn(turn.seq)
    assert replayed.data_json == turn.data_json
    assert len(replayed.data["what"]["calls"]) == then

    record.close()


# --------------------------------------------------------- what a pin may be


def test_a_pin_carrying_an_answer_is_refused_by_the_name_that_gave_it_away(tmp_path):
    """The rule, enforced at the door rather than on the way out.

    A pin that reached the file with a number in it would be a number this
    process could later serve under today's date, and no care at read time can
    undo that.
    """
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")

    with pytest.raises(DashboardRefused) as refused:
        boards.pin(board.id, {**COMPOSITION, "contents": {"what": {"calls": []}}})
    assert "contents" in str(refused.value)

    with pytest.raises(DashboardRefused) as refused:
        boards.pin(board.id, {**COMPOSITION, UPDATE_DATA_MODEL: {"contents": {}}})
    assert UPDATE_DATA_MODEL in str(refused.value)

    carried = json.loads(json.dumps(COMPOSITION))
    carried["components"][2]["data"] = {"calls": [{"seq": 1}]}
    with pytest.raises(DashboardRefused) as refused:
        boards.pin(board.id, carried)
    assert "'what'" in str(refused.value) and "data" in str(refused.value)


def test_a_component_the_catalog_does_not_advertise_is_refused_verbatim(tmp_path):
    """The catalog's own sentence, so the caller is told what to fix."""
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    with pytest.raises(catalog.CatalogRefused) as refused:
        boards.pin(board.id, {"root": "root", "components": [
            {"id": "root", "component": "PieOfEverything"}]})
    assert "PieOfEverything" in str(refused.value)
    assert "Thing" in str(refused.value), (
        "a refusal must say what DOES exist; a model told only 'no' guesses again"
    )


def test_a_pin_naming_a_child_it_does_not_carry_is_refused(tmp_path):
    """A turn may stream a child before its parent. A board may not.

    A dashboard binds one message and never a second, so a child that was still
    in flight when the turn ended can never arrive -- and a widget that can
    never arrive is a hole in a screen somebody checks every morning.
    """
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    with pytest.raises(DashboardRefused) as refused:
        boards.pin(board.id, {"root": "root", "components": [
            {"id": "root", "component": "Column", "children": ["gone"]}]})
    assert "gone" in str(refused.value)


def test_two_components_with_one_id_are_refused(tmp_path):
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    with pytest.raises(DashboardRefused) as refused:
        boards.pin(board.id, {"root": "root", "components": [
            {"id": "root", "component": "Column", "children": ["x"]},
            {"id": "x", "component": "Note", "properties": {"text": "one"}},
            {"id": "x", "component": "Note", "properties": {"text": "two"}}]})
    assert "'x'" in str(refused.value)


def test_a_composition_is_normalised_to_one_shape(tmp_path):
    """Both spellings of a component arrive in the wild; one is stored.

    The renderer accepts `component` or `componentName` because refusing one
    would be an interoperability bug dressed as strictness. A *store* has no
    such excuse: two shapes in one file is two things every later reader must
    handle.
    """
    held = check_composition({"rootId": "root", "components": [
        {"componentId": "root", "componentName": "Column", "childIds": ["n"]},
        {"componentId": "n", "componentName": "Note", "props": {"text": "hello"}}]})
    assert held == {"root": "root", "components": [
        {"id": "root", "component": "Column", "properties": {}, "children": ["n"]},
        {"id": "n", "component": "Note", "properties": {"text": "hello"},
         "children": []}]}


# ------------------------------------------------------- a board is a route


def test_a_board_is_named_by_something_a_reader_can_type(tmp_path):
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("The Pipeline, this month")
    assert board.id == "the-pipeline-this-month"
    assert boards.board(board.id) == board
    assert surface_id(board.id, 7) == "board:the-pipeline-this-month:7"

    with pytest.raises(DashboardRefused):
        slug("…")
    # Two boards a reader cannot tell apart is the real problem; a numbered
    # suffix only hides it.
    with pytest.raises(DashboardRefused) as refused:
        boards.open_board("the pipeline this month")
    assert "already exists" in str(refused.value)


def test_several_boards_exist_side_by_side(tmp_path):
    """Each for one job: one for the pipeline, one for a company, one for now."""
    boards = Store(tmp_path / "boards.sqlite3")
    for name in ("the pipeline", "apple", "this month"):
        boards.open_board(name)
    for name in ("the-pipeline", "apple", "this-month"):
        boards.pin(name, COMPOSITION)
    assert {b.id for b in boards.boards()} == {"the-pipeline", "apple", "this-month"}
    assert all(b.pinned == 1 for b in boards.boards())
    # And they do not see each other's widgets.
    assert [p.board_id for p in boards.pins("apple")] == ["apple"]


# ------------------------------------------------------------ append only


def test_a_removal_is_an_appended_removal_not_a_missing_row(tmp_path):
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    first = boards.pin(board.id, COMPOSITION)
    kept = boards.pin(board.id, COMPOSITION)
    boards.append_removal(board.id, first.seq, why="it was answered")

    assert [p.seq for p in boards.pins(board.id)] == [kept.seq]
    whole = boards.pins(board.id, include_removed=True)
    assert [p.kind for p in whole] == [PIN, PIN, REMOVAL]
    assert whole[2].about == {"removes": first.seq, "why": "it was answered"}
    # The removed pin itself is still there, unedited.
    assert boards.entry(first.seq).composition == first.composition
    assert boards.board(board.id).pinned == 1


def test_a_move_is_an_appended_entry_and_the_earlier_one_is_still_there(tmp_path):
    """**A layout is appended, and the newest entry for a pin wins.**

    Two moves of one tile leave two entries and the pin row untouched. The
    failure this is the guard against is the obvious one: a board whose
    arrangement was a column somebody wrote over, so the only record of where
    a widget used to be is gone the moment it moves.
    """
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    first = boards.pin(board.id, COMPOSITION)
    second = boards.pin(board.id, COMPOSITION)

    was = boards.entry(first.seq)
    one = boards.append_place(board.id, first.seq, {"x": 0, "y": 0, "w": 6, "h": 10})
    two = boards.append_place(board.id, first.seq, {"x": 6, "y": 4, "w": 4, "h": 8})
    boards.append_place(board.id, second.seq, {"x": 0, "y": 0, "w": 6, "h": 10})

    assert one.kind == LAYOUT and two.kind == LAYOUT
    assert two.seq > one.seq
    # Both moves are still in the file, in order, with the earlier one intact.
    layouts = [p for p in boards.pins(board.id, include_removed=True)
               if p.kind == LAYOUT]
    assert [p.about for p in layouts] == [
        {"places": first.seq, "x": 0, "y": 0, "w": 6, "h": 10},
        {"places": first.seq, "x": 6, "y": 4, "w": 4, "h": 8},
        {"places": second.seq, "x": 0, "y": 0, "w": 6, "h": 10},
    ]
    # And the read takes the last word, which is the only thing that makes the
    # appended form usable as a layout at all.
    assert boards.layout(board.id) == {
        first.seq: {"x": 6, "y": 4, "w": 4, "h": 8},
        second.seq: {"x": 0, "y": 0, "w": 6, "h": 10},
    }
    # The pin itself never moved: a move is an entry, not an edit.
    assert boards.entry(first.seq).composition_json == was.composition_json
    assert boards.entry(first.seq).at == was.at
    # A tile is still a pin, not a third thing on the board.
    assert [p.seq for p in boards.pins(board.id)] == [first.seq, second.seq]


def test_a_layout_carries_geometry_and_is_refused_by_the_name_of_anything_else(
        tmp_path):
    """The size of a tile is still a number this file may not be trusted with.

    Same rule as :func:`check_composition`, same reason: a key that rode in
    beside ``x`` would be a reading the dashboard could serve back tomorrow
    under today's date.
    """
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    pinned = boards.pin(board.id, COMPOSITION)

    with pytest.raises(DashboardRefused) as refused:
        boards.append_place(board.id, pinned.seq,
                            {"x": 0, "y": 0, "w": 6, "h": 10, "rows": 482})
    assert "rows" in str(refused.value)
    with pytest.raises(DashboardRefused):
        boards.append_place(board.id, pinned.seq, {"x": 0, "y": 0, "w": 6})
    with pytest.raises(DashboardRefused):
        boards.append_place(board.id, pinned.seq, {"x": "left", "y": 0,
                                                   "w": 6, "h": 10})
    with pytest.raises(DashboardRefused):
        boards.append_place(board.id, pinned.seq, [0, 0, 6, 10])
    # A pin on another board, or no pin at all, has nowhere on this one to be.
    other = boards.open_board("another board")
    with pytest.raises(DashboardRefused):
        boards.append_place(other.id, pinned.seq, {"x": 0, "y": 0, "w": 6, "h": 10})
    with pytest.raises(DashboardRefused):
        boards.append_place(board.id, 9999, {"x": 0, "y": 0, "w": 6, "h": 10})
    # Nothing of the refused geometry reached the file.
    assert boards.layout(board.id) == {}
    assert b"482" not in boards.path.read_bytes()


def test_a_hand_that_went_past_the_edge_is_clamped_and_not_refused(tmp_path):
    """A reader who dragged past the right edge meant "as far as it goes".

    The numbers come off a pointer, so an error would be this process telling
    him his hand was wrong. The floors are the store's, and the page clamps to
    the same ones so a tile does not jump on the next open.
    """
    assert check_place({"x": 99, "y": -4, "w": 99, "h": 1}) == {
        "x": 0, "y": 0, "w": COLUMNS, "h": MIN_H}
    assert check_place({"x": 11, "y": 3, "w": 4, "h": 9}) == {
        "x": COLUMNS - 4, "y": 3, "w": 4, "h": 9}
    assert check_place({"x": 0, "y": 0, "w": 0, "h": 0})["w"] == MIN_W


def test_a_removed_tile_takes_its_geometry_out_of_the_layout(tmp_path):
    """A removal is still the only way off a board, and it is still appended.

    The layout entries stay in the file -- nothing is ever edited -- but a pin
    that is not on the board is not in the arrangement, because a geometry for
    a widget nobody can see is a geometry nobody can account for.
    """
    boards = Store(tmp_path / "boards.sqlite3")
    board = boards.open_board("a board")
    pinned = boards.pin(board.id, COMPOSITION)
    boards.append_place(board.id, pinned.seq, {"x": 2, "y": 2, "w": 5, "h": 7})
    boards.append_removal(board.id, pinned.seq, why="taken off the board")

    assert boards.layout(board.id) == {}
    kinds = [p.kind for p in boards.pins(board.id, include_removed=True)]
    assert kinds == [PIN, LAYOUT, REMOVAL]


def test_there_is_no_update_or_delete_path():
    """The mechanical form of 'nothing is ever edited'.

    Not a test of behaviour but of the module's own text, and deliberately so:
    a behavioural test can only prove the paths it thought of are absent, while
    this one fails the moment anybody writes the verb at all.
    """
    sql = " ".join(_code(inspect.getsource(dashboards_module)).upper().split())
    for verb in ("UPDATE ", "DELETE ", "DROP TABLE", "REPLACE INTO"):
        assert verb not in sql, f"the dashboard store must not {verb.strip().lower()}"
    assert not hasattr(Store, "update")
    assert not hasattr(Store, "delete")
    assert not hasattr(Store, "edit")
    inserts = [
        name for name, fn in vars(Store).items()
        if callable(fn) and "INSERT" in (inspect.getsource(fn).upper())
    ]
    assert sorted(inserts) == ["__init__", "append_place", "append_removal",
                               "open_board", "pin"]


def test_the_file_holds_no_data_column_at_all(tmp_path):
    """The absence is the design: a store that could keep a value would.

    Checked on the schema rather than on a row, because a column nobody writes
    today is a column somebody writes next month.
    """
    boards = Store(tmp_path / "boards.sqlite3")
    boards.pin(boards.open_board("a board").id, COMPOSITION)
    columns = {
        row[1]
        for row in boards._db.execute("PRAGMA table_info(entries)").fetchall()
    }
    assert columns == {"seq", "board_id", "kind", "at", "composition", "about"}
    kept = boards.path.read_bytes()
    assert b"calls" not in kept, "a value reached the dashboard file"


def test_pinning_cannot_reach_a_session_at_all(tmp_path):
    """**Pinning leaves the turn untouched**, in the strongest available form.

    Not "it does not write to the session store" but "it has no way to": this
    module imports the binder and the catalog and nothing else of the chat, so
    there is no path from a pin to a turn for a later change to find.
    """
    source = inspect.getsource(dashboards_module)
    assert "chat.store" not in source and "chat import store" not in source
    assert "Session" not in source


# ---------------------------------------------------------------- the routes


@pytest.fixture()
def client(tmp_path):
    record, binder = world(tmp_path, calls=2)
    store = Store(tmp_path / "boards.sqlite3")
    app = Starlette(routes=routes(store, binder))
    app.state.boards = store
    app.state.record = record
    with TestClient(app) as made:
        yield made
    record.close()


def test_the_routes_make_list_pin_and_read_back_one_board(client):
    assert client.get("/chat/dashboards").json() == {"dashboards": []}

    made = client.post("/chat/dashboards", json={"name": "the morning run"})
    assert made.status_code == 201
    board = made.json()
    assert board["id"] == "the-morning-run"

    pinned = client.post(f"/chat/dashboards/{board['id']}/pins",
                         json={"composition": COMPOSITION,
                               "turn": {"session": "s", "seq": 1},
                               "asked": "what has the run done"})
    assert pinned.status_code == 201, pinned.text
    assert pinned.json()["about"]["turn"] == {"session": "s", "seq": 1}

    read = client.get(f"/chat/dashboards/{board['id']}").json()
    assert read["dashboard"]["pinned"] == 1
    held = read["pins"][0]
    assert held["composition"] == check_composition(COMPOSITION)
    # **What is ON a board and what it SAYS are two questions.** This one
    # carries no values at all, which is what makes it checkable that the file
    # holds none.
    assert "data" not in held and "contents" not in json.dumps(held)

    listed = client.get("/chat/dashboards").json()["dashboards"]
    assert [b["id"] for b in listed] == ["the-morning-run"]


def test_the_surface_route_binds_fresh_on_every_open(client):
    board = client.post("/chat/dashboards", json={"name": "a board"}).json()
    client.post(f"/chat/dashboards/{board['id']}/pins",
                json={"composition": COMPOSITION})

    first = client.get(f"/chat/dashboards/{board['id']}/surface").json()
    messages = first["surfaces"][0]["messages"]
    assert [next(iter(m)) for m in messages] == [
        "createSurface", UPDATE_COMPONENTS, UPDATE_DATA_MODEL]
    before = len(messages[2][UPDATE_DATA_MODEL]["contents"]["what"]["calls"])

    feed(client.app.state.record, 3, 5)

    second = client.get(f"/chat/dashboards/{board['id']}/surface").json()
    after = len(second["surfaces"][0]["messages"][2][UPDATE_DATA_MODEL]
                ["contents"]["what"]["calls"])
    assert (before, after) == (2, 5)
    # The arrangement did not move; only the numbers did.
    assert second["surfaces"][0]["messages"][1] == messages[1]
    assert second["surfaces"][0]["surface"] == first["surfaces"][0]["surface"]


def test_the_place_route_appends_a_geometry_and_the_board_reads_it_back(client):
    """The route a drag ends in, and the read a reload begins with.

    One request per tile that moved, a 201 per request, and the board read
    carrying the newest geometry for each pin -- which is the whole of "the
    layout persists".
    """
    board = client.post("/chat/dashboards", json={"name": "a board"}).json()
    one = client.post(f"/chat/dashboards/{board['id']}/pins",
                      json={"composition": COMPOSITION}).json()
    two = client.post(f"/chat/dashboards/{board['id']}/pins",
                      json={"composition": COMPOSITION}).json()

    put = client.post(f"/chat/dashboards/{board['id']}/pins/{one['seq']}/place",
                      json={"x": 0, "y": 0, "w": 6, "h": 10})
    assert put.status_code == 201, put.text
    assert put.json()["kind"] == LAYOUT
    assert put.json()["about"] == {"places": one["seq"], "x": 0, "y": 0,
                                   "w": 6, "h": 10}
    client.post(f"/chat/dashboards/{board['id']}/pins/{two['seq']}/place",
                json={"x": 6, "y": 0, "w": 6, "h": 10})
    # The same tile again: the newest entry wins and the first is still there.
    client.post(f"/chat/dashboards/{board['id']}/pins/{one['seq']}/place",
                json={"x": 2, "y": 10, "w": 8, "h": 6})

    read = client.get(f"/chat/dashboards/{board['id']}").json()
    assert read["columns"] == COLUMNS
    assert read["layout"] == {
        str(one["seq"]): {"x": 2, "y": 10, "w": 8, "h": 6},
        str(two["seq"]): {"x": 6, "y": 0, "w": 6, "h": 10},
    }
    # A board read still says nothing about what anything is worth.
    assert "contents" not in json.dumps(read)

    # And the surface route -- the one the page actually opens a board with --
    # carries the place beside the messages it binds.
    bound = client.get(f"/chat/dashboards/{board['id']}/surface").json()
    places = {s["pin"]: s.get("place") for s in bound["surfaces"]}
    assert places == {one["seq"]: {"x": 2, "y": 10, "w": 8, "h": 6},
                      two["seq"]: {"x": 6, "y": 0, "w": 6, "h": 10}}
    assert bound["columns"] == COLUMNS


def test_a_tile_nobody_arranged_has_no_place_rather_than_a_made_up_one(client):
    """"He put it there" and "we had to put it somewhere" are two facts.

    The store answers with no geometry for a pin nobody moved; the default is
    the page's, which is the only place that knows how wide the screen is.
    """
    board = client.post("/chat/dashboards", json={"name": "a board"}).json()
    client.post(f"/chat/dashboards/{board['id']}/pins",
                json={"composition": COMPOSITION})
    assert client.get(f"/chat/dashboards/{board['id']}").json()["layout"] == {}
    assert "place" not in client.get(
        f"/chat/dashboards/{board['id']}/surface").json()["surfaces"][0]


def test_a_place_route_refuses_a_body_carrying_anything_but_geometry(client):
    board = client.post("/chat/dashboards", json={"name": "a board"}).json()
    pinned = client.post(f"/chat/dashboards/{board['id']}/pins",
                         json={"composition": COMPOSITION}).json()
    said = client.post(
        f"/chat/dashboards/{board['id']}/pins/{pinned['seq']}/place",
        json={"x": 0, "y": 0, "w": 6, "h": 10, "value": 46.213})
    assert said.status_code == 400
    assert "value" in said.json()["error"]
    assert client.post(
        f"/chat/dashboards/nowhere/pins/{pinned['seq']}/place",
        json={"x": 0, "y": 0, "w": 6, "h": 10}).status_code == 400
    assert client.get(f"/chat/dashboards/{board['id']}").json()["layout"] == {}


def test_a_removed_widget_leaves_the_board_and_the_record_of_leaving(client):
    board = client.post("/chat/dashboards", json={"name": "a board"}).json()
    pinned = client.post(f"/chat/dashboards/{board['id']}/pins",
                         json={"composition": COMPOSITION}).json()
    gone = client.post(
        f"/chat/dashboards/{board['id']}/pins/{pinned['seq']}/remove",
        json={"why": "answered"})
    assert gone.status_code == 201
    assert gone.json()["kind"] == REMOVAL
    assert client.get(f"/chat/dashboards/{board['id']}").json()["pins"] == []
    assert client.get(f"/chat/dashboards/{board['id']}/surface").json()["surfaces"] == []


def test_a_board_nobody_opened_is_a_404_and_not_an_empty_board(client):
    assert client.get("/chat/dashboards/nowhere").status_code == 404
    assert client.get("/chat/dashboards/nowhere/surface").status_code == 404
    assert client.post("/chat/dashboards/nowhere/pins",
                       json={"composition": COMPOSITION}).status_code == 404
    assert client.post("/chat/dashboards", json={}).status_code == 400


def test_a_pin_whose_address_has_gone_is_reported_in_its_own_place(client):
    """A board that quietly loses a widget is a board whose reader believes
    everything it was watching is still fine."""
    board = client.post("/chat/dashboards", json={"name": "a board"}).json()
    client.post(f"/chat/dashboards/{board['id']}/pins", json={"composition": {
        "root": "root", "components": [
            {"id": "root", "component": "Column", "children": ["s"]},
            {"id": "s", "component": "FilingSection",
             "properties": {"address": RUN}}]}})
    said = client.get(f"/chat/dashboards/{board['id']}/surface").json()
    assert "refused" in said["surfaces"][0]
    assert "section" in said["surfaces"][0]["refused"]
    assert "messages" not in said["surfaces"][0]


def test_the_boards_answer_a_page_served_from_another_origin(client):
    """The page app and the chat process are two origins by design.

    Vista serves the pages and answers reads; the chat process is the thing
    that writes. A board page therefore asks across origins, and saying so with
    a header is honest -- proxying it through Vista's own app would mean
    Vista's read-only API carrying a write route after all.
    """
    answer = client.get("/chat/dashboards",
                        headers={"origin": "http://127.0.0.1:8804"})
    assert answer.headers["access-control-allow-origin"] == "http://127.0.0.1:8804"
    assert answer.headers["vary"] == "origin"
    # Nothing is said to a caller that did not ask across origins.
    assert "access-control-allow-origin" not in client.get("/chat/dashboards").headers


def test_vista_itself_still_has_no_write_route(tmp_path):
    """A7, from the dashboards' end: the boards are not Vista's to keep.

    Every route of the read API answers GET and nothing else, with these
    dashboard routes mounted in another process entirely.
    """
    from vista.core import api as core_api

    record, binder = world(tmp_path, calls=1)
    resolver = Resolver(record, Activity(record), Lineage(record), Artifacts(record))
    app = core_api.app(record, resolver, Gateway(Artifacts(record)))
    for route in app.routes:
        assert set(getattr(route, "methods", {"GET"})) <= {"GET", "HEAD"}, (
            f"{route.path} does something; Vista answers six reads"
        )
    assert not any("dashboard" in route.path for route in app.routes)
    record.close()
