"""The session store: it appends, and there is no other verb.

A history that changes is not a history. These tests are what makes that a
property of the code rather than an intention: one asserts a reopened session
replays byte for byte, and one reads this module's own source and fails if the
words UPDATE or DELETE appear in it at all.
"""
from __future__ import annotations

import inspect
import json
import re

import pytest

from vista.chat import store as store_module
from vista.chat.store import REMOVAL, TURN, SessionRefused, Store

SURFACE = [
    {"createSurface": {"surfaceId": "s:1", "root": "root"}},
    {"updateComponents": {"surfaceId": "s:1", "components": [
        {"id": "root", "component": "Column", "children": ["note", "chart"]},
        {"id": "note", "component": "Note",
         "properties": {"text": "the rank flipped twice"}},
        {"id": "chart", "component": "MetricChart",
         "properties": {"address": "qanat:table/check/metrics.pe"}},
    ]}},
]
MODEL = {"chart": {"thing": {"identity": "qanat:table/check/metrics.pe",
                             "status": "finished"}, "bound_by": ["resolve"]}}


@pytest.fixture()
def path(tmp_path):
    return tmp_path / "sessions.sqlite3"


def _code(source: str) -> str:
    """The module with its prose removed and its SQL left in.

    The rule being checked is about the statements the store executes, and the
    store's own docstring says the words UPDATE and DELETE out loud in order to
    promise it never executes them. Stripping every string would strip the SQL
    too -- which is precisely where a forbidden verb would hide -- so comments
    and docstrings go and ordinary string literals stay.
    """
    import io
    import tokenize

    kept: list[str] = []
    start_of_line = True
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            continue
        if token.type == tokenize.STRING and start_of_line:
            continue  # a string standing alone is a docstring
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


def test_a_session_is_its_providers_session(path):
    """One thread, one session id, and no mapping between two names for it."""
    store = Store(path)
    session = store.open_session("why did the PE drop")
    # A UUID, because that is the shape the Claude Code CLI requires of a
    # session id -- the id is usable as `--session-id` with nothing translated.
    assert re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
        session.id,
    )
    assert store.session(session.id) == session


def test_turns_append_and_reopening_replays_byte_identically(path):
    """The acceptance: what it said then is what it says on reopening."""
    store = Store(path)
    session = store.open_session("why did the PE drop")
    first = store.append_turn(session.id, "why did it drop", SURFACE, MODEL)
    second = store.append_turn(session.id, "and in March", SURFACE, MODEL)
    store.close()

    # A brand new process on the same file: no cache, no object carried over.
    again = Store(path)
    replayed = again.turns(session.id)
    assert [t.seq for t in replayed] == [first.seq, second.seq]
    assert [t.asked for t in replayed] == ["why did it drop", "and in March"]
    for before, after in zip((first, second), replayed):
        assert after.messages_json == before.messages_json
        assert after.data_json == before.data_json
        assert after.as_dict() == before.as_dict()


def test_a_replayed_turn_carries_the_data_it_was_bound_to(path):
    """Replay is a read of this file: no fetch, no model, no recomputation."""
    store = Store(path)
    session = store.open_session("a thread")
    store.append_turn(session.id, "ask", SURFACE, MODEL)
    store.close()

    turn = Store(path).turns(session.id)[0]
    assert turn.data == MODEL
    assert json.loads(turn.data_json)["chart"]["thing"]["status"] == "finished"


def test_a_correction_is_another_turn_and_the_first_one_stays(path):
    store = Store(path)
    session = store.open_session("a thread")
    wrong = store.append_turn(session.id, "show me the PE", SURFACE, MODEL)
    right = store.append_turn(session.id, "no -- the margin", SURFACE, MODEL)
    assert [t.seq for t in store.turns(session.id)] == [wrong.seq, right.seq]


def test_a_removal_is_an_appended_removal_not_a_missing_row(path):
    store = Store(path)
    session = store.open_session("a thread")
    first = store.append_turn(session.id, "one", SURFACE, MODEL)
    kept = store.append_turn(session.id, "two", SURFACE, MODEL)
    store.append_removal(session.id, first.seq, why="asked the wrong thing")

    # The reader does not see the removed turn...
    assert [t.seq for t in store.turns(session.id)] == [kept.seq]
    # ...and the file still says what happened, removal and all.
    whole = store.turns(session.id, include_removed=True)
    assert [t.kind for t in whole] == [TURN, TURN, REMOVAL]
    assert whole[2].about == {"removes": first.seq, "why": "asked the wrong thing"}
    # The removed turn itself is still there, unedited.
    assert store.turn(first.seq).asked == "one"


def test_there_is_no_update_or_delete_path(path):
    """The mechanical form of 'nothing is ever edited'.

    Not a test of behaviour but of the module's own text, and deliberately so:
    a behavioural test can only prove that the paths it thought of are absent,
    while this one fails the moment anybody writes the verb at all.
    """
    sql = " ".join(_code(inspect.getsource(store_module)).upper().split())
    for verb in ("UPDATE ", "DELETE ", "DROP TABLE", "REPLACE INTO"):
        assert verb not in sql, f"the session store must not {verb.strip().lower()}"
    assert not hasattr(Store, "update")
    assert not hasattr(Store, "delete")
    assert not hasattr(Store, "edit")
    # The one word it IS allowed is INSERT, and only in the two append methods.
    inserts = [
        name for name, fn in vars(Store).items()
        if callable(fn) and "INSERT" in (inspect.getsource(fn).upper())
    ]
    assert sorted(inserts) == ["__init__", "append_mark", "append_turn",
                               "open_session"]


def test_a_turn_in_no_session_is_refused_rather_than_orphaned(path):
    store = Store(path)
    with pytest.raises(SessionRefused) as refused:
        store.append_turn("nobody", "hello", SURFACE, MODEL)
    assert "nobody" in str(refused.value)


def test_a_turn_that_will_not_survive_json_is_refused_at_the_door(path):
    store = Store(path)
    session = store.open_session("a thread")
    with pytest.raises(SessionRefused) as refused:
        store.append_turn(session.id, "hello", [{"x": object()}], {})
    assert "JSON" in str(refused.value)


def test_the_sidebar_lists_sessions_newest_first_with_their_depth(path):
    store = Store(path)
    one = store.open_session("the first question")
    two = store.open_session("the second question")
    store.append_turn(two.id, "ask", SURFACE, MODEL)
    listed = store.sessions()
    assert {s.id for s in listed} == {one.id, two.id}
    assert next(s for s in listed if s.id == two.id).turns == 1
    assert next(s for s in listed if s.id == one.id).turns == 0


def test_the_store_is_not_the_record(path):
    """The session file is its own file, with none of the record's tables.

    The record is what tools said about their own work; a conversation is
    neither a tool nor its work, and the day they share a file is the day
    Vista's API needs a write route to serve a chat.
    """
    import sqlite3

    store = Store(path)
    store.open_session("a thread")
    tables = {
        row[0] for row in sqlite3.connect(path).execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    assert "events" not in tables and "relations" not in tables
    assert {"sessions", "turns"} <= tables


# --------------------------------------------------- what a reader keeps


def test_a_dropped_thread_stops_being_offered_and_is_still_there(path):
    """The one property that makes dropping safe to offer at all.

    A reader who is done with a thread wants it out of the rail, not out of
    existence -- what the agent answered in it is history, and history somebody
    can make disappear is history nobody can cite. So the thread leaves the
    list and every turn replays at its own address exactly as before.
    """
    store = Store(path)
    kept = store.open_session("the one I live in")
    done = store.open_session("a question I asked once")
    store.append_turn(done.id, "and the answer", SURFACE, MODEL)

    store.append_mark(done.id, "dropped")

    assert [s.id for s in store.sessions()] == [kept.id]
    # Still answerable, still whole.
    assert store.session(done.id) is not None
    assert [t.asked for t in store.turns(done.id)] == ["and the answer"]
    # And an audit sees it, flagged, the way a removed turn is seen.
    dropped = [s for s in store.sessions(include_dropped=True) if s.id == done.id]
    assert dropped and dropped[0].dropped is True


def test_dropping_is_a_mark_and_so_is_taking_it_back(path):
    """Nothing is erased, including a reader's own change of mind.

    Keeping a thread again is a NEW mark rather than the deletion of the old
    one, so the file still says that it was dropped at half past three -- which
    is what makes an accidental drop cost nothing.
    """
    store = Store(path)
    one = store.open_session("hm")
    store.append_mark(one.id, "dropped")
    store.append_mark(one.id, "kept")

    assert [s.id for s in store.sessions()] == [one.id]
    rows = store._db.execute("SELECT mark FROM marks ORDER BY seq").fetchall()
    assert [r["mark"] for r in rows] == ["dropped", "kept"]


def test_pinned_threads_come_first_and_the_rest_keep_their_order(path):
    """A pin is a statement about a few threads, not a re-sort of all of them."""
    store = Store(path)
    first = store.open_session("oldest")
    second = store.open_session("middle")
    third = store.open_session("newest")

    store.append_mark(first.id, "pinned")

    assert [s.id for s in store.sessions()] == [first.id, third.id, second.id]
    assert store.sessions()[0].pinned is True
    # Unpinning puts it back where time left it.
    store.append_mark(first.id, "unpinned")
    assert [s.id for s in store.sessions()] == [third.id, second.id, first.id]


def test_a_mark_nobody_defined_is_refused_by_name(path):
    store = Store(path)
    one = store.open_session("hm")
    with pytest.raises(SessionRefused) as refused:
        store.append_mark(one.id, "archived")
    assert "archived" in str(refused.value)
    with pytest.raises(SessionRefused):
        store.append_mark("no-such-thread", "pinned")


def test_a_mark_cannot_reach_a_turn(path):
    """Marking a thread must not be able to change what it says.

    Mechanical rather than behavioural: `append_mark` writes to `marks` and
    nowhere else, so there is no path from 'I am done with this' to 'this said
    something different'.
    """
    said = inspect.getsource(Store.append_mark).upper()
    assert "INSERT INTO MARKS" in said
    assert "TURNS" not in _code(said).upper()
