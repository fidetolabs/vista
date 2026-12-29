"""The ingest edge: it renames, it never derives, and a bad line is counted.

The guard under test that no later code can repair: a derivation made here
becomes a fact nobody stated. Everything downstream is a fold over the record,
so a status the adapter inferred is indistinguishable, forever, from a status
an emitter reported.
"""
import json
import os
import threading
import time

import pytest

from vista.core.address import mint
from vista.core.ingest import ADAPTERS, Ingest, agent_events, run_address
from vista.core.record import PRODUCED, READ, Event, Record


@pytest.fixture()
def record(tmp_path):
    kept = Record(tmp_path / "record.sqlite3")
    yield kept
    kept.close()


def lines(*objs):
    return "".join(json.dumps(o) + "\n" for o in objs)


# -------------------------------------------------------------- the run name


def test_a_run_named_by_the_operator_says_so_and_so_does_one_named_by_vista(record):
    """The single carve-out, and it is visible rather than hidden."""
    named = Ingest(record, run="apple-2026-12")
    assert str(named.run) == "vista:run/apple-2026-12"
    (event,) = record.read(subject=str(named.run))
    assert event.fields["named_by"] == "operator"

    mine = Ingest(record, run=None)
    (event,) = record.read(subject=str(mine.run))
    assert event.fields["named_by"] == "vista"
    assert str(mine.run).startswith("vista:run/")


# ------------------------------------------------------------ a declaration


def test_a_declaration_puts_every_tool_on_the_board_as_its_own_subject(record):
    """Idle is a row. Remove the per-tool event and an untouched Vista is blank."""
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "phase": "analysis",
                            "tools": ["kalman_filter", "pca_project"]}))

    assert record.subjects("vista:server/") == ["vista:server/lemma"]
    assert record.subjects("vista:tool/") == [
        "vista:tool/lemma/kalman_filter",
        "vista:tool/lemma/pca_project",
    ]
    (tool,) = record.read(subject="vista:tool/lemma/pca_project")
    assert tool.kind == "declared"
    assert tool.fields == {"server": "lemma", "tool": "pca_project", "phase": "analysis"}


def test_a_declaration_with_no_phase_carries_no_phase(record):
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "vela", "tools": ["create_chart"]}))
    (server,) = record.read(subject="vista:server/vela")
    assert "phase" not in server.fields, "an absent phase became a helpful blank"


# -------------------------------------------------------------------- a call


def test_a_call_carries_the_emitters_own_words_and_nothing_else(record):
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 3,
                            "status": "finished", "at": "09:31:08", "progress": 1.0,
                            "ref": "vela:chart/7"}))

    (event,) = record.read(prefix="vista:call/")
    assert str(event.subject) == "vista:call/r1/lemma/kalman_filter/3"
    assert event.kind == "finished"          # the emitter's word, as the kind
    assert event.at == "09:31:08"            # the emitter's clock, untouched
    assert event.fields["progress"] == 1.0
    assert event.fields["order"] == 3
    assert event.relations == ((PRODUCED, "vela:chart/7"),)


def test_an_unreported_progress_is_absent_and_never_a_zero(record):
    """The derivation guard. Default `progress` to 0.0 and this is what fails."""
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                            "status": "running"}))
    (event,) = record.read(prefix="vista:call/")
    assert "progress" not in event.fields
    assert "error" not in event.fields
    assert "ref" not in event.fields
    assert event.at is None, "a missing clock was filled in"


def test_no_duration_is_computed_at_the_edge(record):
    """Two clocks arrive; no event carries their difference."""
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                            "status": "running", "at": "09:31:02"}))
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                            "status": "finished", "at": "09:31:08"}))
    for event in record.read(prefix="vista:call/"):
        assert not {"duration", "elapsed", "took", "seconds"} & set(event.fields)


def test_an_opaque_ref_stays_a_field_and_an_addressed_ref_becomes_an_edge(record):
    """`ref` is opaque by contract; Vista reads it only far enough to address it."""
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                            "status": "finished", "ref": "agent:kalman/120"}))
    ingest.feed(json.dumps({"server": "qanat", "tool": "read_section", "call": 2,
                            "status": "finished",
                            "ref": "qanat:section/0000320193-24-000123/7"}))

    opaque, addressed = record.read(prefix="vista:call/")
    assert opaque.fields["ref"] == "agent:kalman/120"
    assert opaque.relations == ()
    assert addressed.relations == ((READ, "qanat:section/0000320193-24-000123/7"),)


def test_a_call_is_reported_as_often_as_the_harness_likes(record):
    ingest = Ingest(record, run="r1")
    for status in ("running", "running", "finished"):
        ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter",
                                "call": 1, "status": status}))
    kept = record.read(prefix="vista:call/")
    assert [e.kind for e in kept] == ["running", "running", "finished"]
    assert len({str(e.subject) for e in kept}) == 1, "one call became three"


# ----------------------------------------------------------- a refused line


@pytest.mark.parametrize("bad", [
    "{not json",
    json.dumps({"tool": "kalman_filter", "call": 1, "status": "running"}),   # no server
    json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1}),     # no status
    json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                "status": "idle"}),                                          # a call is not idle
    json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 1,
                "status": "running", "porgress": 0.4}),                      # a typo'd field
])
def test_a_line_it_cannot_read_is_counted_with_its_number_and_reason(record, bad):
    """Dropped-and-counted, never swallowed: silence looks like a quiet agent."""
    ingest = Ingest(record, run="r1")
    assert ingest.feed(bad) == []
    assert len(ingest.refused) == 1
    assert ingest.refused[0]["line"] == 1
    assert ingest.refused[0]["reason"]
    assert record.read(prefix="vista:call/") == []


def test_a_bad_line_does_not_raise_at_the_caller(record):
    """The caller is a pipe, and a pipe cannot handle an exception."""
    ingest = Ingest(record, run="r1")
    ingest.feed("{not json")
    ingest.feed(json.dumps({"server": "lemma", "tool": "k", "call": 1, "status": "running"}))
    assert ingest.lines_read == 2
    # Two: the call itself, and Vista saying once that this run ran that call.
    assert ingest.events_written == 2


def test_the_counters_let_a_check_compare_lines_in_against_events_out(record):
    ingest = Ingest(record, run="r1")
    ingest.feed(json.dumps({"server": "lemma", "tools": ["a", "b"]}))
    assert (ingest.lines_read, ingest.events_written) == (1, 3)  # server + two tools


# ------------------------------------------------------------- the transport


def test_a_whole_stream_is_drained_from_a_file(record, tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text(lines(
        {"server": "lemma", "tools": ["kalman_filter"]},
        {"server": "lemma", "tool": "kalman_filter", "call": 1, "status": "running"},
        {"server": "lemma", "tool": "kalman_filter", "call": 1, "status": "finished"},
    ))
    ingest = Ingest(record, run="r1")
    with path.open() as stream:
        written = ingest.drain(stream)
    # one server, one tool, two call reports, and the run->call edge, said once
    assert written == 5
    assert ingest.lines_read == 3


def test_a_burst_down_a_real_fifo_is_read_in_full(record, tmp_path):
    """The failure this transport exists for, re-tested on the new edge.

    Sixteen lines in one write. A file-backed proof cannot see this bug: a
    regular file refills on every read, so only a pipe shows it.
    """
    fifo = tmp_path / "run.fifo"
    os.mkfifo(fifo)
    burst = lines(*[
        {"server": "lemma", "tool": "kalman_filter", "call": n, "status": "finished"}
        for n in range(1, 17)
    ])

    def write():
        with open(fifo, "w") as sink:
            sink.write(burst)   # one write, sixteen lines
            sink.flush()

    writer = threading.Thread(target=write, daemon=True)
    writer.start()
    ingest = Ingest(record, run="r1")
    with open(fifo) as stream:
        ingest.drain(stream)
    writer.join(timeout=5)

    assert ingest.lines_read == 16
    assert len(record.read(prefix="vista:call/")) == 16


# --------------------------------------------------------- the edge's limits


def test_adding_a_source_is_one_entry_in_the_registry():
    """A8's shape: a new source adds an adapter and changes nothing else."""
    assert set(ADAPTERS) == {"agent"}

    def mine(obj, run):
        return [Event("mine", mint("chart", chart=obj["id"]), "drawn", {})]

    ADAPTERS["mine"] = mine
    try:
        assert "mine" in ADAPTERS
    finally:
        del ADAPTERS["mine"]


def test_an_unknown_adapter_is_refused_by_name(record):
    with pytest.raises(KeyError):
        Ingest(record, adapter="databricks")


def test_the_adapter_is_a_pure_function_of_one_line():
    """No record, no clock, no network: an adapter is testable on its own."""
    run = mint("run", run="r1")
    events = agent_events(
        {"server": "lemma", "tool": "kalman_filter", "call": 1, "status": "running"}, run
    )
    assert len(events) == 2  # the call, and this run ran that call
    assert events[0].at is None
