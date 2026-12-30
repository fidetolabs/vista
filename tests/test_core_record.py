"""The record: it appends, it keeps the source's words, and a link is two addresses.

Three guards are tested here because all three are invisible once broken. An
overwrite looks like a working screen until yesterday's run is asked for. A
substituted clock looks like data. A label stored where a link belongs looks
like a link until a second page tries to follow it.
"""
import json

import pytest

from vista.core.address import mint
from vista.core.record import (
    EDGES,
    PRODUCED,
    PRODUCES,
    READ,
    RESET_CONFIRMATION,
    Event,
    EventRefused,
    Record,
)

CALL = mint("call", run="run-7", server="lemma", tool="kalman_filter", call=3)
CHART = mint("chart", chart=7)
FILING = mint("filing", accession="0000320193-24-000123")


@pytest.fixture()
def record(tmp_path):
    kept = Record(tmp_path / "record.sqlite3")
    yield kept
    kept.close()


def test_a_later_statement_is_a_later_event_not_an_overwrite(record):
    """The guard behind 'history survives the run'.

    Three statements about one call must all still be there afterwards, in the
    order they were made. Replace the append with an upsert and this is the
    test that fails -- and the screen would look perfectly fine.
    """
    for status, at in (("running", "09:31:02"), ("running", "09:31:05"), ("finished", "09:31:08")):
        record.append(Event("lemma", CALL, "call", {"status": status}, at=at))

    seen = record.read(subject=str(CALL))
    assert [e.fields["status"] for e in seen] == ["running", "running", "finished"]
    assert [e.at for e in seen] == ["09:31:02", "09:31:05", "09:31:08"]
    assert [e.seq for e in seen] == sorted(e.seq for e in seen)


def test_a_second_run_adds_to_the_first(record):
    """His words: 'i do not want it to be reset for whenever agent work.'"""
    first = mint("call", run="run-7", server="lemma", tool="kalman_filter", call=1)
    second = mint("call", run="run-8", server="lemma", tool="kalman_filter", call=1)
    record.append(Event("lemma", first, "call", {"status": "finished"}))
    record.append(Event("lemma", second, "call", {"status": "running"}))

    assert record.count() == 2
    assert len(record.read(prefix="vista:call/run-7")) == 1
    assert len(record.read(prefix="vista:call/run-8")) == 1


def test_nothing_in_the_module_updates_or_deletes_outside_the_named_reset():
    """A sensitivity check on the file itself, not on behaviour.

    `append` being the only write is a property of the source, so it is read as
    one: every DELETE in the module must sit inside `reset`, and there must be
    no UPDATE at all.
    """
    import ast
    import inspect
    import textwrap

    from vista.core import record as module

    tree = ast.parse(inspect.getsource(module))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef))
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    sql = [
        node.value.upper()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]
    assert not [s for s in sql if "UPDATE " in s], "the record learned to overwrite"

    reset = ast.parse(textwrap.dedent(inspect.getsource(module.Record.reset)))
    in_reset = {
        node.value.upper()
        for node in ast.walk(reset)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    deletes = [s for s in sql if "DELETE FROM" in s]
    assert deletes, "the named reset disappeared"
    for statement in deletes:
        assert statement in in_reset, f"a delete outside the named reset: {statement}"


def test_the_reset_will_not_be_reached_by_a_default(record):
    record.append(Event("lemma", CALL, "call", {"status": "finished"}))
    for wrong in ("", "yes", "reset", RESET_CONFIRMATION.upper()):
        with pytest.raises(PermissionError):
            record.reset(wrong)
    assert record.count() == 1

    record.reset(RESET_CONFIRMATION)
    assert record.count() == 0


def test_the_emitters_clock_and_vistas_receipt_are_different_columns(record):
    """One timestamp may never stand in for the other."""
    record.append(Event("lemma", CALL, "call", {"status": "running"}, at="09:31:02"))
    record.append(Event("lemma", CHART, "chart", {}))  # no clock sent

    with_clock, without = record.read()
    assert with_clock.at == "09:31:02"
    assert without.at is None, "an absent clock became a helpful substitute"

    rows = record._db.execute("SELECT at, received_at FROM events ORDER BY seq").fetchall()
    assert rows[1]["at"] is None
    assert rows[1]["received_at"], "Vista's own receipt clock went unrecorded"


def test_an_absent_field_is_absent_and_never_a_zero(record):
    record.append(Event("lemma", CALL, "call", {"status": "running"}))
    (kept,) = record.read()
    assert "progress" not in kept.fields
    assert kept.fields.get("progress") is None


def test_the_sources_own_words_survive_untouched(record):
    sentence = "StoreBusy: another process holds apple-run's log"
    record.append(Event("qanat", FILING, "failed", {"error": sentence, "한글": "유지"}))
    (kept,) = record.read()
    assert kept.fields["error"] == sentence
    assert kept.fields["한글"] == "유지"


def test_a_relation_is_two_addresses_and_a_label_is_refused(record):
    """A link is a fact in the record. This is where that is enforced."""
    record.append(
        Event("lemma", CALL, "call", {"status": "finished"},
              relations=((PRODUCED, str(CHART)), (READ, str(FILING))))
    )
    assert record.relations_of(str(CALL)) == [
        (PRODUCED, str(CHART)),
        (READ, str(FILING)),
    ]

    with pytest.raises(EventRefused) as raised:
        record.append(Event("lemma", CALL, "call", relations=((PRODUCED, "chart 7"),)))
    assert "not an address" in str(raised.value)

    with pytest.raises(EventRefused):
        record.append(Event("lemma", CALL, "call", relations=(("made", str(CHART)),)))


def test_the_graph_is_walkable_in_both_directions(record):
    definition = mint("definition", project="apple-run", name="metrics")
    table = mint("table", project="apple-run", name="metrics")
    record.append(Event("qanat", definition, "definition", relations=((PRODUCES, str(table)),)))

    assert record.relations_of(str(definition)) == [(PRODUCES, str(table))]
    assert record.relations_to(str(table)) == [(PRODUCES, str(definition))]


def test_a_relation_stated_twice_is_one_edge(record):
    for _ in range(3):
        record.append(Event("lemma", CALL, "call", relations=((PRODUCED, str(CHART)),)))
    assert record.relations_of(str(CALL)) == [(PRODUCED, str(CHART))]


def test_a_subject_that_is_not_an_address_is_refused(record):
    with pytest.raises(EventRefused) as raised:
        record.append(Event("lemma", "kalman_filter call 3", "call"))
    assert "subject is not an address" in str(raised.value)


def test_a_statement_with_no_source_or_no_kind_is_refused(record):
    with pytest.raises(EventRefused):
        record.append(Event("", CALL, "call"))
    with pytest.raises(EventRefused):
        record.append(Event("lemma", CALL, "  "))


def test_fields_that_will_not_survive_json_are_refused_at_the_door(record):
    with pytest.raises(EventRefused) as raised:
        record.append(Event("lemma", CALL, "call", {"result": object()}))
    assert "JSON" in str(raised.value)


def test_a_subscriber_replays_from_where_it_left_off(record):
    """`after` is exclusive, which is what makes a reconnect a replay not a gap."""
    for n in range(1, 6):
        record.append(Event("lemma", CALL, "call", {"status": "running", "n": n}))
    first_two = record.read(limit=2)
    rest = record.read(after=first_two[-1].seq)
    assert [e.fields["n"] for e in first_two] == [1, 2]
    assert [e.fields["n"] for e in rest] == [3, 4, 5]


def test_the_record_is_read_back_whole_after_a_restart(tmp_path):
    """A17/A4: the run is still readable with the agent long gone."""
    path = tmp_path / "record.sqlite3"
    writing = Record(path)
    writing.append(Event("lemma", CALL, "call", {"status": "finished"}, at="09:31:08",
                         relations=((PRODUCED, str(CHART)),)))
    writing.close()

    reopened = Record(path)
    (kept,) = reopened.read()
    assert kept.fields["status"] == "finished"
    assert kept.at == "09:31:08"
    assert kept.relations == ((PRODUCED, str(CHART)),)
    assert reopened.last_seq() == 1
    reopened.close()


def test_a_reader_does_not_block_a_writer(tmp_path):
    """The page being refreshed may not stall an ingest."""
    path = tmp_path / "record.sqlite3"
    writing = Record(path)
    reading = Record(path)
    writing.append(Event("lemma", CALL, "call", {"status": "running"}))
    assert reading.count() == 1
    writing.append(Event("lemma", CALL, "call", {"status": "finished"}))
    assert [e.fields["status"] for e in reading.read()] == ["running", "finished"]
    writing.close()
    reading.close()


def test_subjects_are_listed_in_first_mention_order(record):
    record.append(Event("lemma", CALL, "call"))
    record.append(Event("vela", CHART, "chart"))
    record.append(Event("lemma", CALL, "call"))
    assert record.subjects() == [str(CALL), str(CHART)]
    assert record.subjects("vela:") == [str(CHART)]


def test_every_edge_the_record_keeps_is_one_a_source_can_state():
    """Six words, and a sixth was earned rather than assumed.

    `used` joined them last, on his own wish -- *"I hope the relation exist. if
    qanat used lemma for getting a metric"* -- and it is a fact the transform
    writes down itself by importing the algorithm, not a guess.

    `ran` joined the five because a run and its calls were connected by nothing
    but the shape of their addresses -- a run's page read "connected to 0"
    while every call carried its name, and no page may take an address apart to
    notice that. The adapter knows both ends, so the adapter states it.
    """
    assert EDGES == ("produces", "feeds", "keyed_by", "read", "produced", "ran", "used")
