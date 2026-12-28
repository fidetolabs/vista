"""A Qanat project declaring ITSELF onto the run screen, with no agent at all.

The author, 2026-12-28: *"I hope the vista show current status of qanat
basically. qanat has all data we need, and other mcp servers like lemma and
vela is for about processing, visualizing."* Started the way he starts it --
``vista run --project <a real project>``, nothing attached -- the screen read
*no agent connected / no stage yet / no tool is known in this stage yet*. The
rail was built only from what an agent declares, and nothing was declaring.

So the project says the same two line shapes about itself, and every claim
below is one way that can quietly stop being true:

* the rail stops being **Qanat's own stages in Qanat's own order**;
* a definition Qanat has **never executed** stops being a row and becomes an
  absence -- the idle board emptying itself, which is the whole ticket;
* a call stops being **one execution as Qanat's log reports it** -- a status,
  a count, a timestamp or a reason that Vista made up instead;
* a failure stops carrying **Qanat's own error text**;
* a restart appends Qanat's executions a second time, so one pass reads as two.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from vista.adapters.qanat import (
    EXECUTION_STATUS,
    calls_of,
    declarations,
    declares,
    server_of,
    stage_of,
)
from vista.agentrun import FAILED, FINISHED, IDLE, RUNNING
from vista.run import Run
from vista.store import Store
from vista.workspace import Widget, WidgetSpec

# --------------------------------------------------------------- a project
#
# The shapes Qanat's own loader hands back, with nothing in them but what this
# adapter reads: a project's name, its stages in file order, and the
# definitions with their declared `writes`/`reads`.


@dataclass(frozen=True)
class Stage:
    id: str
    kind: str = ""


@dataclass(frozen=True)
class Definition:
    id: str
    writes: list[str] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    connector: str | None = None


@dataclass
class Project:
    name: str
    stages: list[Stage]
    definitions: list[Definition]

    def store_url(self, root: Any) -> str:
        return f"{root}/data"


def a_project() -> Project:
    return Project(
        name="check",
        stages=[Stage("raw", "raw"), Stage("normalized", "normalized"),
                Stage("features", "features"), Stage("metrics", "metrics")],
        definitions=[
            Definition("filings", ["raw.documents"], connector="sec"),
            Definition("prices", ["raw.prices"], connector="csv"),
            Definition("parse_facts", ["normalized.facts"], ["raw.documents"]),
            Definition("span_tone", ["features.span_tone"], ["normalized.spans"]),
            Definition("filing_tone", ["metrics.filing_tone"], ["features.span_tone"]),
            # Declared, and Qanat has never executed it.
            Definition("eps_growth", ["metrics.eps_growth"], ["metrics.eps_annual"]),
        ],
    )


#: Rows exactly as `_qanat_job_execution` holds them, through the child reader.
EXECUTIONS = [
    {"execution_id": 101, "definition_id": "filings", "kind": "ingestion", "attempt": 1,
     "started_at": "2026-12-26 04:43:09", "ended_at": "2026-12-26 04:43:11",
     "status": "failed", "rows_out": 0, "targets": "raw.documents",
     "error": "ValueError: raw.documents: the incoming rows do not match the table"},
    {"execution_id": 102, "definition_id": "prices", "kind": "ingestion", "attempt": 1,
     "started_at": "2026-12-28 11:14:48", "ended_at": "2026-12-28 11:14:48",
     "status": "failed", "rows_out": 0, "targets": "raw.prices",
     "error": "KeyError: \"unknown connector 'csv'. known: sec, yfinance\""},
    {"execution_id": 103, "definition_id": "parse_facts", "kind": "transform", "attempt": 1,
     "started_at": "2026-11-02 01:50:18", "ended_at": "2026-11-02 01:50:41",
     "status": "ok", "rows_out": 17716, "targets": "normalized.facts", "error": None},
    {"execution_id": 104, "definition_id": "span_tone", "kind": "transform", "attempt": 1,
     "started_at": "2026-11-02 01:50:19", "ended_at": None,
     "status": "running", "rows_out": None, "targets": "features.span_tone",
     "error": None},
]


def source(rows=EXECUTIONS, **kw) -> declares:
    return declares.of(a_project(), Path("/tmp/a-project"),
                       read=lambda n: {"executions": rows, "held": False}, **kw)


# ------------------------------------------------------- the rail is Qanat's


def test_the_rail_is_qanats_own_stages_in_qanats_own_order():
    """One server per stage, every one named from the project, in file order.

    Qanat: *"Order in the file is order in the pipeline."* Sort these, group
    them differently, or hardcode the four words, and the rail stops being the
    project's.
    """
    declared = declarations(a_project())
    assert [d.phase for d in declared] == ["raw", "normalized", "features", "metrics"]
    assert [d.server for d in declared] == [
        "check.raw", "check.normalized", "check.features", "check.metrics",
    ]
    assert declared[0].tools == ("filings", "prices")
    assert declared[3].tools == ("filing_tone", "eps_growth")
    # The name is the project's, never Vista's word for Qanat.
    assert all(d.server.startswith("check") for d in declared)


def test_a_definition_sits_in_the_stage_it_writes_into_and_nowhere_else():
    assert stage_of(Definition("pe", ["metrics.pe"], ["raw.prices"])) == "metrics"
    # Writes nothing, so Qanat puts it in no stage -- and this says so rather
    # than filing it under a guess.
    assert stage_of(Definition("nothing")) is None
    assert server_of("check", None) == "check"


def test_a_definition_that_writes_no_table_is_listed_under_no_phase():
    project = a_project()
    project.definitions.append(Definition("audit"))
    declared = declarations(project)
    assert declared[-1].phase is None and declared[-1].tools == ("audit",)


# --------------------------------------------- declared and never executed


def test_a_definition_qanat_never_ran_is_a_row_and_not_an_absence():
    """The idle board. **Delete the declaration and this is what empties.**

    `eps_growth` is in the project and in no execution anywhere; it has to be
    on the board at idle, because an idle screen with no rows has nothing to
    name -- which is exactly what the author was shown.
    """
    watcher = source()
    assert {t.tool for t in watcher.state.tools()} == {
        "filings", "prices", "parse_facts", "span_tone", "filing_tone", "eps_growth",
    }
    assert all(t.declared for t in watcher.state.tools())
    assert {t.status for t in watcher.state.tools()} == {IDLE}

    # ...and it stays a row once the log has been read, with no call on it.
    watcher.fold(EXECUTIONS)
    idle = watcher.state.get("check.metrics/eps_growth")
    assert idle is not None and idle.status == IDLE
    assert idle.order is None and idle.calls == 0


def test_the_board_is_answerable_before_the_log_is_read_at_all():
    watcher = declares.of(a_project(), Path("/tmp/a-project"),
                          read=lambda n: {"held": True, "error": "StoreBusy"})
    shape = watcher.shape()
    assert [s["server"] for s in shape["servers"]][0] == "check.raw"
    assert shape["counts"][IDLE] == 6 and shape["calls"] == 0


# ----------------------------------------------------- a call is an execution


def test_a_call_is_one_execution_with_qanats_own_status_count_and_times():
    calls = calls_of(EXECUTIONS[2], "check.normalized")
    # Qanat writes the row twice -- before it starts and after it ends -- so
    # both of its instants are reported, and the duration on the screen is the
    # difference between two timestamps Qanat wrote.
    assert [c.status for c in calls] == [RUNNING, FINISHED]
    assert [c.at for c in calls] == ["2026-11-02 01:50:18", "2026-11-02 01:50:41"]
    # Qanat's own execution id is the call's order: three attempts at one
    # definition are three calls, and re-reading cannot make one into two.
    assert {c.order for c in calls} == {103}
    assert all(c.tool == "parse_facts" for c in calls)
    # Its own word, its own count, its own target. No count of Vista's.
    assert calls[-1].ref == "ok · 17716 rows → normalized.facts"


def test_an_execution_qanat_timed_once_is_reported_once():
    """A duration Vista does not know is not a zero, and not an invention."""
    once = calls_of(EXECUTIONS[1], "check.raw")       # started_at == ended_at
    assert len(once) == 1 and once[0].at == "2026-12-28 11:14:48"
    running = calls_of(EXECUTIONS[3], "check.features")   # no ended_at at all
    assert len(running) == 1 and running[0].status == RUNNING
    assert running[0].at == "2026-11-02 01:50:19"
    # Nothing was produced yet, and that is not a count of zero.
    assert "rows" not in running[0].ref


def test_a_failed_execution_carries_qanats_own_reason():
    call = calls_of(EXECUTIONS[1], "check.raw")[0]
    assert call.status == FAILED
    assert call.error == "KeyError: \"unknown connector 'csv'. known: sec, yfinance\""
    assert "failed" in call.ref


def test_an_execution_with_no_error_says_so_rather_than_keeping_an_older_one():
    """A reason survives the report that gave it -- so a clean one must clear it.

    `prices` failing on Monday and succeeding on Tuesday had Monday's
    traceback drawn on Tuesday's call, because an absent reason means
    *unchanged* everywhere else in Vista.
    """
    watcher = source()
    watcher.fold(EXECUTIONS + [
        {"execution_id": 110, "definition_id": "prices", "kind": "ingestion",
         "started_at": "2026-12-28 12:00:00", "ended_at": "2026-12-28 12:00:02",
         "status": "ok", "rows_out": 2700, "targets": "raw.prices", "error": None},
    ])
    state = watcher.state.get("check.raw/prices")
    assert state is not None and state.status == FINISHED and state.order == 110
    assert not state.error


def test_a_word_qanat_uses_that_a_call_has_no_room_for_is_still_printed():
    """`interrupted` is a real one. It must not read as finished, or vanish."""
    assert set(EXECUTION_STATUS) == {"ok", "running", "failed"}
    call = calls_of(
        {"execution_id": 9, "definition_id": "pe", "status": "interrupted",
         "started_at": "2026-12-01 09:00:00", "ended_at": "2026-12-01 09:00:00",
         "rows_out": 0, "targets": "metrics.pe",
         "error": "the process ended before this execution did"},
        "check.metrics",
    )[0]
    assert call.status == FAILED
    assert call.error == "the process ended before this execution did"
    assert call.ref.startswith("interrupted")


def test_an_execution_of_a_definition_the_project_no_longer_has_keeps_its_stage():
    """A removal is keyed by its table; a renamed transform is gone from the file.

    Its row still names its own targets, so the stage word is Qanat's either
    way -- and the execution is not dropped for being unrecognised.
    """
    watcher = source()
    moved = watcher.fold([
        {"execution_id": 200, "definition_id": "metrics.pe_rank", "kind": "removal",
         "started_at": "2026-12-10 01:59:11", "ended_at": "2026-12-10 01:59:11",
         "status": "ok", "rows_out": 1553, "targets": "metrics.pe_rank", "error": None},
    ])
    assert moved == ["check.metrics/metrics.pe_rank"]
    state = watcher.state.get("check.metrics/metrics.pe_rank")
    assert state is not None and state.declared is False and state.status == FINISHED


def test_the_newest_execution_is_what_the_board_says_a_definition_is_doing():
    watcher = source()
    watcher.fold([
        {"execution_id": 300, "definition_id": "pe", "started_at": "2026-12-01 09:00:00",
         "ended_at": "2026-12-01 09:00:01", "status": "failed", "rows_out": 0,
         "targets": "metrics.pe", "error": "divide by zero"},
        {"execution_id": 301, "definition_id": "pe", "started_at": "2026-12-02 09:00:00",
         "ended_at": "2026-12-02 09:00:01", "status": "ok", "rows_out": 12,
         "targets": "metrics.pe", "error": None},
    ])
    state = watcher.state.get("check.metrics/pe")
    assert state is not None and state.order == 301 and state.status == FINISHED
    assert state.calls == 2, "two executions are two calls, not one overwritten one"


def test_reading_the_same_log_again_does_not_put_a_finished_call_back_to_running():
    """The log is read whole on every round. **Qanat said it once.**

    An execution's opening report would otherwise be applied again a round
    later and the definition would flip finished → running → finished for as
    long as the screen was open, writing a report each time it did.
    """
    watcher = source()
    first = watcher.fold(EXECUTIONS)
    assert "check.normalized/parse_facts" in first
    assert watcher.state.get("check.normalized/parse_facts").status == FINISHED
    assert watcher.fold(EXECUTIONS) == [], "nothing moved; nothing new was said"
    assert watcher.state.get("check.normalized/parse_facts").status == FINISHED
    assert watcher.state.calls == 4, "four executions, read twice, are four calls"


# ----------------------------------------------------- through the record


def screen(tmp_path, rows=EXECUTIONS, store=None):
    """The screen as `vista run --project P` builds it: one run source, recorded."""
    from vista.run import recording

    store = store or Store(tmp_path / "vista.sqlite3")
    built = source(rows)
    run = store.start_run(source="qanat-run", label="the run", run=built.run_key())
    spec = WidgetSpec(id="qanat", source="qanat-run", kind="status",
                      stage="the project's own record", options={"project": "/tmp/a-project"})
    widget = Widget.of(spec, recording(built, store, run), tick=0.0)
    return Run("qanat · check", [widget], store=store, run_id=run), built, store


def drive(built, store, run):
    """Pull what the source has to say, through the recorder, synchronously."""
    from vista.session import Session

    session = Session(run.widget("qanat").source)
    for _ in session.run():
        pass


def test_the_whole_screen_is_filled_by_the_project_with_no_agent_connected(tmp_path):
    """The gap this ticket closed: nothing attached, and the screen is full.

    Four stages on the rail, Qanat's own definitions in the call list, its own
    executions as the calls and as the log -- out of the record, which is what
    makes it survive a restart.
    """
    run, built, store = screen(tmp_path, rows=EXECUTIONS[:3])
    built.rounds = 1
    drive(built, store, run)
    doc = run.document()

    assert [s["stage"] for s in doc["stages"]] == [
        "raw", "normalized", "features", "metrics",
    ]
    assert doc["stages"][0]["servers"] == ["check.raw"]
    assert doc["counts"]["tools"] == 6 and doc["counts"]["servers"] == 4
    # Two executions of two definitions in `raw`, and nothing idle there.
    assert doc["stages"][0]["calls"] == 2 and doc["stages"][0]["status"] == FAILED
    # ...and the stage holding the definitions nobody has ever run still lists
    # them: `filing_tone` has no execution in this log, `eps_growth` has none
    # anywhere.
    metrics = next(s for s in doc["stages"] if s["stage"] == "metrics")
    assert metrics["idle_tools"] == 2 and metrics["status"] == IDLE

    failed = next(c for c in doc["calls"] if c["tool"] == "prices")
    assert failed["status"] == FAILED and failed["order"] == 102
    assert "unknown connector 'csv'" in failed["error"]
    assert failed["phase"] == "raw"

    # The duration is the gap between Qanat's own two timestamps.
    ran = next(c for c in doc["calls"] if c["tool"] == "parse_facts")
    assert ran["started_at"] == "2026-11-02 01:50:18"
    assert ran["last_at"] == "2026-11-02 01:50:41"
    assert ran["elapsed"] == 23.0
    assert ran["ref"] == "ok · 17716 rows → normalized.facts"

    idle = next(c for c in doc["calls"] if c["tool"] == "eps_growth")
    assert idle["order"] is None and idle["status"] == IDLE and idle["idle"] is True

    # The log is Qanat's own execution rows, on Qanat's own clock.
    assert doc["log"], "the log is the executions, not narration"
    assert all(line["clock"] == "emitter" for line in doc["log"])
    assert {line["tool"] for line in doc["log"]} == {"filings", "prices", "parse_facts"}
    assert any("do not match the table" in (line["error"] or "") for line in doc["log"])

    # And the screen knows what it is reading.
    assert doc["stream"]["connected"] is True
    assert "check" in (doc["stream"]["name"] or "")


def test_a_cold_restart_shows_the_last_known_qanat_state_with_nothing_open(tmp_path):
    run, built, store = screen(tmp_path, rows=EXECUTIONS[:3])
    built.rounds = 1
    drive(built, store, run)

    # Everything closed; a new Vista over the same record, no project open.
    store.close()
    cold = Run("qanat · check", (), store=Store(tmp_path / "vista.sqlite3"))
    doc = cold.document()
    assert [s["stage"] for s in doc["stages"]] == [
        "raw", "normalized", "features", "metrics",
    ]
    assert doc["stream"]["connected"] is False
    assert doc["counts"]["never_called"] == 3   # span_tone, filing_tone, eps_growth
    assert next(c for c in doc["calls"] if c["tool"] == "prices")["status"] == FAILED


def test_reading_qanats_log_again_does_not_append_its_executions_twice(tmp_path):
    """A restart must not draw yesterday's pass beside itself.

    Qanat owns these rows and Vista re-reads all of them every start; the run
    id is the project's own and an identical report is not appended again.
    """
    run, built, store = screen(tmp_path, rows=EXECUTIONS[:3])
    built.rounds = 1
    drive(built, store, run)
    first = len(store.statuses())
    assert first > 0

    again, built_again, _ = screen(tmp_path, rows=EXECUTIONS[:3], store=store)
    built_again.rounds = 1
    drive(built_again, store, again)
    assert len(store.statuses()) == first, "the same executions, told twice"
    assert len(store.runs()) == 1, "one project, one run handle"

    # ...and a new execution of the same definition still lands.
    third, built_third, _ = screen(
        tmp_path, store=store,
        rows=EXECUTIONS[:3] + [
            {"execution_id": 400, "definition_id": "prices", "started_at": "2026-12-28 13:00:00",
             "ended_at": "2026-12-28 13:00:01", "status": "ok", "rows_out": 2700,
             "targets": "raw.prices", "error": None},
        ],
    )
    built_third.rounds = 1
    drive(built_third, store, third)
    assert len(store.statuses()) > first
    orders = [c["order"] for c in third.document()["calls"] if c["tool"] == "prices"]
    assert sorted(orders) == [102, 400]


def test_an_agents_own_repeat_is_never_dropped_as_a_repeat(tmp_path):
    """The de-duplication belongs to a re-read record, not to a live stream."""
    from vista.agentrun import Call

    store = Store(tmp_path / "vista.sqlite3")
    run = store.start_run(run="r1")
    call = Call(server="qanat", tool="find_filings", order=0, status=RUNNING, at="14:01:52")
    store.record_call(call, run=run)
    assert store.knows_call(call, run=run) is True
    store.record_call(call, run=run)
    assert len(store.statuses()) == 2, "an agent's record is what it said, as often"


def test_the_source_is_reachable_from_the_command_line():
    from vista.cli import SOURCES, build_parser, build_source
    from vista.workspace import qanat_status

    assert "qanat-run" in SOURCES
    with pytest.raises(SystemExit, match="needs --project"):
        build_source(build_parser().parse_args(["serve", "--source", "qanat-run"]))

    # `vista run --project P` puts it first, and it is the run itself.
    specs = qanat_status("/tmp/a-project")
    assert specs[0].source == "qanat-run" and specs[0].kind == "status"
    assert specs[0].options["project"] == "/tmp/a-project"


def test_a_ref_from_another_tool_is_refused():
    watcher = source()
    with pytest.raises(ValueError, match="not a Qanat definition reference"):
        watcher.describe("agent:qanat/find_filings")
    assert watcher.describe("qanat:definition:check.raw/prices")["tool"] == "prices"


# ------------------------------------------------- against a real project
#
# The scratch copy of a real Qanat project, read through the child process the
# log must be read by. Skipped where it is absent, so the suite stays honest on
# a clean machine rather than quietly asserting nothing.

LIVE = Path.home() / ".hermes" / "cache" / "scratch" / "qanat-live"


@pytest.mark.skipif(not (LIVE / "qanat.yaml").exists(), reason="no scratch Qanat project")
def test_against_a_real_project_every_value_is_one_qanat_wrote():
    watcher = declares(str(LIVE), rounds=1, poll=0.0)
    answer = watcher._read(200)
    if answer.get("held"):
        pytest.skip(f"qanat's log is held: {answer.get('error')}")
    rows = list(answer["executions"])
    watcher.fold(rows)
    by_id = {r["execution_id"]: r for r in rows}
    for tool in watcher.state.tools():
        if tool.order is None:
            assert tool.status == IDLE, "never executed is idle, and a row"
            continue
        row = by_id[tool.order]
        assert str(row["status"]) in tool.ref
        assert tool.at in (str(row["ended_at"]), str(row["started_at"]))
        assert tool.error == (row["error"] or "")
