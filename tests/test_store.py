"""The claim this file exists to prove: **a run appends, it never clears.**

The author, 2026-12-28: *"i do not want it to be reset for whenever agent work.
again and again."* Every guard below is one way that promise can be broken while
the rest of the suite stays green:

* a second run of the same tool quietly overwriting the first run's row;
* a new run clearing the board before writing to it;
* a tool the new run did not mention losing the state it had;
* a declared-but-never-called tool not being stored, which leaves the idle
  screen with nothing to name;
* the emitter's clock and Vista's receipt clock being confused for each other,
  or a missing ``at`` being filled in with a helpful one;
* a widget's result or the layout not surviving a restart;
* something other than an explicit reset emptying any of it.

The acceptance lines these stand for are A15 (the status survives the run) and
A16 (nothing leaves the screen until the watcher clears it).
"""
from __future__ import annotations

import io
import json
import sqlite3
from pathlib import Path

import pytest

from vista.adapters.agent import agent
from vista.agentrun import FAILED, FINISHED, IDLE, RUNNING, Call, Declaration
from vista.session import Session
from vista.store import (
    CURRENT,
    LAYOUT,
    RESULT,
    SCHEMA_VERSION,
    Store,
    StoreError,
    call_from_state,
    default_path,
    record_run_state,
)

RECORDED = Path(__file__).resolve().parent.parent / "examples" / "agent-run.jsonl"


@pytest.fixture()
def store(tmp_path: Path):
    with Store(tmp_path / "vista.sqlite3") as opened:
        yield opened


def declaration(server: str, *tools: str, phase: str | None = None) -> Declaration:
    return Declaration(server=server, tools=tools, phase=phase)


def call(server: str, tool: str, order: int, status: str, **kw) -> Call:
    return Call(server=server, tool=tool, order=order, status=status, **kw)


def find(board: dict, server: str, tool: str) -> dict:
    for one in board["servers"]:
        if one["server"] == server:
            for entry in one["tools"]:
                if entry["tool"] == tool:
                    return entry
    raise AssertionError(f"{server}/{tool} is not on the board")


# ------------------------------------------------------- append, never clear


def test_a_second_run_of_the_same_tool_leaves_the_first_runs_row_intact(store):
    """Two runs of one tool are two records, not one overwritten one."""
    first = store.start_run(label="first")
    store.record(declaration("lemma", "kalman_filter", phase="analysis"), run=first)
    store.record(call("lemma", "kalman_filter", 0, FINISHED, at="14:03:56"), run=first)

    before = store.statuses(server="lemma", tool="kalman_filter")
    assert [row["status"] for row in before] == [FINISHED]

    second = store.start_run(label="second")
    store.record(declaration("lemma", "kalman_filter", phase="analysis"), run=second)
    store.record(
        call("lemma", "kalman_filter", 0, FAILED, at="15:10:02",
             error="measurement_variance must be positive, got 0.0"),
        run=second,
    )

    after = store.statuses(server="lemma", tool="kalman_filter")
    # The first run's row is still there, by run and by what it reported.
    assert [(row["run"], row["status"]) for row in after] == [
        (first, FINISHED),
        (second, FAILED),
    ]
    assert len(store.latest_per_run("lemma", "kalman_filter")) == 2
    # And the board reads the latest, without having lost the earlier one.
    assert find(store.board(), "lemma", "kalman_filter")["status"] == FAILED


def test_a_new_run_does_not_clear_the_tools_it_never_mentions(store):
    """A tool a new run says nothing about keeps its state AND its last-heard."""
    first = store.start_run()
    store.record(declaration("qanat", "find_filings", "ingest_filings"), run=first)
    store.record(
        call("qanat", "find_filings", 0, FINISHED, at="14:01:58",
             ref="qanat:selection/4f1a"),
        run=first,
    )
    kept = find(store.board(), "qanat", "find_filings")

    second = store.start_run()
    store.record(declaration("qanat", "ingest_filings"), run=second)
    store.record(call("qanat", "ingest_filings", 0, RUNNING, at="15:00:00"), run=second)

    now = find(store.board(), "qanat", "find_filings")
    assert now["status"] == FINISHED
    assert now["at"] == "14:01:58"            # the emitter's own clock, untouched
    assert now["ref"] == "qanat:selection/4f1a"
    assert now["received_at"] == kept["received_at"]  # when it was last heard from
    assert now["run"] == first


def test_a_declaration_never_rewinds_a_tool_that_has_already_run(store):
    """Re-declaring a finished tool must not put it back to idle."""
    first = store.start_run()
    store.record(declaration("vela", "create_chart"), run=first)
    store.record(call("vela", "create_chart", 5, FINISHED, at="14:04:03"), run=first)

    second = store.start_run()
    store.record(declaration("vela", "create_chart", "add_series"), run=second)

    assert find(store.board(), "vela", "create_chart")["status"] == FINISHED
    assert find(store.board(), "vela", "add_series")["status"] == IDLE
    # Declaring writes no status row: the emitter never reported one.
    assert store.statuses(server="vela", tool="add_series") == []


def test_every_report_of_one_call_is_kept_not_folded_away(store):
    run = store.start_run()
    store.record(call("qanat", "ingest_filings", 1, RUNNING, at="14:02:00", progress=0.0),
                 run=run)
    store.record(call("qanat", "ingest_filings", 1, RUNNING, at="14:02:31", progress=0.55),
                 run=run)
    store.record(call("qanat", "ingest_filings", 1, FINISHED, at="14:03:04", progress=1.0),
                 run=run)

    rows = store.statuses(server="qanat", tool="ingest_filings")
    assert [row["progress"] for row in rows] == [0.0, 0.55, 1.0]
    entry = find(store.board(), "qanat", "ingest_filings")
    assert (entry["status"], entry["reports"], entry["calls"]) == (FINISHED, 3, 1)


# ------------------------------------------------------------- idle is a row


def test_a_declared_server_with_no_calls_at_all_is_a_board_vista_can_name(store):
    """The idle screen: known, declared, never called -- stored as rows."""
    run = store.start_run()
    store.record(declaration("qanat", "find_filings", "read_facts", phase="ingestion"),
                 run=run)

    board = store.board()
    assert [s["server"] for s in board["servers"]] == ["qanat"]
    assert board["servers"][0]["phase"] == "ingestion"
    assert [t["tool"] for t in board["servers"][0]["tools"]] == [
        "find_filings", "read_facts"
    ]
    assert all(t["status"] == IDLE for t in board["servers"][0]["tools"])
    assert all(t["declared"] and t["call"] is None for t in board["servers"][0]["tools"])
    assert board["counts"][IDLE] == 2
    # Idle carries no emitter clock, because the emitter said nothing about it;
    # it still carries Vista's receipt time, which is a different column.
    assert board["servers"][0]["tools"][0]["at"] is None
    assert board["servers"][0]["tools"][0]["received_at"]


def test_a_server_declared_with_no_tools_is_still_on_the_board(store):
    run = store.start_run()
    store.record(declaration("vela", phase="charts"), run=run)
    assert [s["server"] for s in store.board()["servers"]] == ["vela"]


def test_a_tool_called_without_being_declared_is_known_by_having_happened(store):
    run = store.start_run()
    store.record(call("mystery", "whatever", 0, RUNNING, at="09:00:00"), run=run)
    entry = find(store.board(), "mystery", "whatever")
    assert entry["declared"] is False and entry["status"] == RUNNING


def test_an_empty_store_is_an_idle_board_not_an_error(tmp_path: Path):
    with Store(tmp_path / "fresh.sqlite3") as fresh:
        board = fresh.board()
    assert board["servers"] == []
    assert board["counts"] == {IDLE: 0, RUNNING: 0, FINISHED: 0, FAILED: 0}
    assert board["runs"] == 0 and board["reports"] == 0


def test_a_missing_store_is_created_rather_than_refused(tmp_path: Path):
    """A fresh machine has no store, and Vista still starts."""
    path = tmp_path / "nothing" / "here" / "vista.sqlite3"
    assert not path.exists()
    with Store(path) as made:
        assert made.schema_version == SCHEMA_VERSION
    assert path.exists()


def test_deleting_the_store_leaves_it_startable_with_everything_idle(tmp_path: Path):
    path = tmp_path / "vista.sqlite3"
    with Store(path) as first:
        run = first.start_run()
        first.record(declaration("qanat", "run_project"), run=run)
        first.record(call("qanat", "run_project", 2, FINISHED, at="14:03:48"), run=run)
    path.unlink()
    with Store(path) as second:
        assert second.board()["servers"] == []


# ---------------------------------------------------- what it was told, as told


def test_a_timestamp_the_emitter_did_not_give_is_never_invented(store):
    """No helpful substitute: the emitter's clock is NULL when it said nothing."""
    run = store.start_run()
    store.record(call("lemma", "theil_sen_fit", 0, RUNNING), run=run)

    row = store.statuses(server="lemma", tool="theil_sen_fit")[0]
    assert row["reported_at"] is None
    assert row["progress"] is None and row["error"] is None and row["ref"] is None
    # Vista's own receipt time exists, under a column that says whose it is.
    assert row["received_at"]
    assert find(store.board(), "lemma", "theil_sen_fit")["at"] is None


def test_the_emitters_clock_and_vistas_receipt_clock_are_separate_columns(tmp_path: Path):
    with Store(tmp_path / "v.sqlite3", now=lambda: "RECEIPT") as fixed:
        run = fixed.start_run()
        fixed.record(call("qanat", "find_filings", 0, FINISHED, at="14:01:58"), run=run)
        row = fixed.statuses()[0]
    assert row["reported_at"] == "14:01:58"
    assert row["received_at"] == "RECEIPT"


def test_the_status_stored_is_the_status_reported(store):
    run = store.start_run()
    for status in (RUNNING, FINISHED, FAILED):
        store.record(call("s", f"t-{status}", 0, status, at="x", error="why"), run=run)
    assert sorted(row["status"] for row in store.statuses()) == sorted(
        [RUNNING, FINISHED, FAILED]
    )


def test_a_failure_keeps_the_reason_the_emitter_gave(store):
    run = store.start_run()
    store.record(
        call("lemma", "kalman_filter", 4, FAILED, at="14:03:56",
             error="measurement_variance must be positive, got 0.0"),
        run=run,
    )
    entry = find(store.board(), "lemma", "kalman_filter")
    assert entry["error"] == "measurement_variance must be positive, got 0.0"
    assert entry["status"] == FAILED


def test_the_store_refuses_a_record_it_does_not_know(store):
    with pytest.raises(StoreError):
        store.record({"server": "qanat"}, run=store.start_run())  # type: ignore[arg-type]


# --------------------------------------------------------- read at first paint


def test_the_whole_board_comes_back_from_a_cold_reopen_with_no_agent(tmp_path: Path):
    """A15: Vista stopped and restarted, the agent long gone."""
    path = tmp_path / "vista.sqlite3"
    with Store(path) as writing:
        run = writing.start_run(source="examples/agent-run.jsonl")
        writing.record(declaration("qanat", "find_filings", "read_facts",
                                   phase="ingestion"), run=run)
        writing.record(declaration("lemma", "kalman_filter", phase="analysis"), run=run)
        writing.record(call("qanat", "find_filings", 0, FINISHED, at="14:01:58"), run=run)
        writing.record(call("lemma", "kalman_filter", 1, FAILED, at="14:03:56",
                            error="boom"), run=run)

    with Store(path) as reopened:                 # a new connection, no stream
        board = reopened.board()
    assert [s["server"] for s in board["servers"]] == ["qanat", "lemma"]
    assert find(board, "qanat", "find_filings")["status"] == FINISHED
    assert find(board, "qanat", "read_facts")["status"] == IDLE
    assert find(board, "lemma", "kalman_filter")["status"] == FAILED
    assert board["counts"] == {IDLE: 1, RUNNING: 0, FINISHED: 1, FAILED: 1}


def test_the_board_is_one_read_and_keeps_the_order_things_became_known(store):
    run = store.start_run()
    store.record(declaration("qanat", "a", "b"), run=run)
    store.record(declaration("lemma", "c"), run=run)
    store.record(declaration("vela", "d"), run=run)
    board = store.board()
    assert [s["server"] for s in board["servers"]] == ["qanat", "lemma", "vela"]
    assert [t["tool"] for t in board["servers"][0]["tools"]] == ["a", "b"]


def test_one_tool_can_be_asked_for_by_name(store):
    run = store.start_run()
    store.record(declaration("qanat", "run_project"), run=run)
    assert store.tool("qanat", "run_project")["status"] == IDLE
    assert store.tool("qanat", "nothing") is None


# ------------------------------------------- the results and the layout persist


def test_a_finished_widget_comes_back_finished_after_a_restart(tmp_path: Path):
    """A16, part one: the last result is kept, not recomputed."""
    path = tmp_path / "vista.sqlite3"
    result = {"segments": [{"from": 0, "to": 12, "mean": 1.5}], "source": "lemma"}
    with Store(path) as writing:
        writing.put_result("mean-shifts", result, source="lemma", reported_at="14:03:53")
    with Store(path) as reopened:
        kept = reopened.get_result("mean-shifts")
        assert [r["key"] for r in reopened.results()] == ["mean-shifts"]
    assert kept["body"] == result
    assert kept["source"] == "lemma" and kept["reported_at"] == "14:03:53"
    assert kept["revision"] == 1


def test_the_layout_comes_back_as_it_was(tmp_path: Path):
    """A16, part two: the screen he left is the screen he returns to."""
    path = tmp_path / "vista.sqlite3"
    layout = {"widgets": [
        {"id": "mean-shifts", "source": "lemma", "view": "segments"},
        {"id": "filing-tone", "source": "vela", "view": "embed"},
    ]}
    with Store(path) as writing:
        writing.put_layout(layout)
    with Store(path) as reopened:
        assert reopened.get_layout()["body"] == layout
        assert reopened.get_layout(CURRENT)["key"] == CURRENT


def test_writing_a_result_again_keeps_the_revision_it_replaced(store):
    store.put_result("chart", {"n": 1})
    store.put_result("chart", {"n": 2})
    assert store.get_result("chart")["body"] == {"n": 2}
    assert store.get_result("chart")["revision"] == 2
    assert [r["body"] for r in store.blob_history(RESULT, "chart")] == [{"n": 1}, {"n": 2}]


def test_results_and_layouts_are_kept_apart(store):
    store.put_result("same-name", {"kind": "result"})
    store.put_layout({"kind": "layout"}, name="same-name")
    assert store.get_result("same-name")["body"] == {"kind": "result"}
    assert store.get_layout("same-name")["body"] == {"kind": "layout"}
    assert store.get_blob(LAYOUT, "absent") is None


def test_a_body_that_cannot_be_stored_is_refused_by_name(store):
    with pytest.raises(StoreError):
        store.put_result("bad", {1, 2, 3})
    with pytest.raises(StoreError):
        store.put_result("", {"ok": True})


def test_a_run_does_not_touch_the_results_or_the_layout(store):
    """Nothing a new run does empties a widget. That is the whole of A16."""
    store.put_result("mean-shifts", {"segments": 3})
    store.put_layout({"widgets": ["mean-shifts"]})

    run = store.start_run()
    store.record(declaration("lemma", "detect_mean_shifts"), run=run)
    store.record(call("lemma", "detect_mean_shifts", 0, RUNNING, at="14:03:50"), run=run)

    assert store.get_result("mean-shifts")["body"] == {"segments": 3}
    assert store.get_layout()["body"] == {"widgets": ["mean-shifts"]}


# ------------------------------------------------------- the reset, and only it


def test_only_an_explicit_reset_empties_the_store(store):
    run = store.start_run()
    store.record(declaration("qanat", "find_filings"), run=run)
    store.record(call("qanat", "find_filings", 0, FINISHED, at="14:01:58"), run=run)
    store.put_result("chart", {"n": 1})
    store.put_layout({"widgets": ["chart"]})

    store.reset_all()

    assert store.board()["servers"] == []
    assert store.statuses() == [] and store.runs() == []
    assert store.get_result("chart") is None and store.get_layout() is None
    assert store.blob_history(RESULT, "chart") == []


def test_each_reset_empties_only_what_it_is_named_for(store):
    run = store.start_run()
    store.record(call("qanat", "find_filings", 0, FINISHED, at="14:01:58"), run=run)
    store.put_result("chart", {"n": 1})
    store.put_result("table", {"n": 2})
    store.put_layout({"widgets": ["chart"]})

    store.reset_result("chart")
    assert store.get_result("chart") is None
    assert store.get_result("table")["body"] == {"n": 2}
    assert store.get_layout() is not None
    assert store.statuses() != []

    store.reset_status()
    assert store.statuses() == [] and store.board()["servers"] == []
    assert store.get_result("table") is not None and store.get_layout() is not None

    store.reset_layout()
    assert store.get_layout() is None and store.get_result("table") is not None

    store.reset_results()
    assert store.results() == []


# ------------------------------------------------------------ where it lives


def test_the_default_file_is_outside_the_repository_under_the_home(monkeypatch):
    monkeypatch.delenv("VISTA_STORE", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    path = default_path()
    assert path == Path.home() / ".local" / "share" / "vista" / "vista.sqlite3"
    repo = Path(__file__).resolve().parent.parent
    assert repo not in path.parents


def test_the_watcher_can_move_it(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("VISTA_STORE", raising=False)
    assert default_path() == tmp_path / "xdg" / "vista" / "vista.sqlite3"

    monkeypatch.setenv("VISTA_STORE", str(tmp_path / "chosen.sqlite3"))
    assert default_path() == tmp_path / "chosen.sqlite3"


def test_an_in_memory_store_is_honoured_for_tests():
    with Store(":memory:") as memory:
        run = memory.start_run()
        memory.record(declaration("qanat", "find_filings"), run=run)
        assert memory.board()["counts"][IDLE] == 1


def test_a_store_written_by_a_newer_vista_says_so_rather_than_guessing(tmp_path: Path):
    path = tmp_path / "vista.sqlite3"
    Store(path).close()
    conn = sqlite3.connect(path)
    conn.execute(
        "UPDATE vista_store SET value = ? WHERE key = 'schema_version'",
        (str(SCHEMA_VERSION + 1),),
    )
    conn.commit()
    conn.close()
    with pytest.raises(StoreError):
        Store(path)


# ------------------------------------- the recorded run, end to end, twice over


def phase_of(source: agent, server: str) -> str | None:
    """The emitter's own word for where a server sits, off the adapter's board."""
    for one in source.state.servers():
        if one["server"] == server:
            return one["phase"]
    return None


def drain(source: agent, store: Store, run: str) -> int:
    """Run the agent adapter and put every step it emits into the store.

    This is the real path: the adapter folds the lines, and each tool that moved
    is appended as the status it now reports. Nothing is parsed twice and no
    figure is made up here.
    """
    written = 0
    for step in Session(source).run():
        state = source.state.get(str(step.item))
        assert state is not None
        made = call_from_state(state)
        if made is None:
            store.record_declaration(
                Declaration(server=state.server, tools=(state.tool,),
                            phase=phase_of(source, state.server)), run=run
            )
        else:
            store.record_call(made, run=run, source=step.stage)
            written += 1
    return written


def test_the_recorded_run_survives_a_cold_reopen_and_a_second_run(tmp_path: Path):
    """The whole acceptance, on the run in examples/agent-run.jsonl."""
    path = tmp_path / "vista.sqlite3"
    lines = RECORDED.read_text(encoding="utf-8")

    with Store(path) as writing:
        first = writing.start_run(source=str(RECORDED), label="first")
        drain(agent(io.StringIO(lines), stall_after=0.05), writing, first)

    with Store(path) as reopened:            # no agent, no stream, new connection
        board = reopened.board()
    assert [s["server"] for s in board["servers"]] == ["qanat", "lemma", "vela"]
    assert [s["phase"] for s in board["servers"]] == ["ingestion", "analysis", "charts"]
    assert find(board, "qanat", "find_filings")["status"] == FINISHED
    assert find(board, "qanat", "find_filings")["at"] == "14:01:58"
    assert find(board, "qanat", "read_facts")["status"] == IDLE      # never called
    assert find(board, "lemma", "kalman_filter")["status"] == FAILED
    assert find(board, "lemma", "kalman_filter")["error"].startswith("measurement_variance")
    assert find(board, "lemma", "theil_sen_fit")["status"] == IDLE
    assert find(board, "vela", "add_series")["status"] == RUNNING
    assert find(board, "vela", "export_image")["status"] == IDLE
    first_rows = 0
    with Store(path) as counting:
        first_rows = len(counting.statuses(run=first))
    assert first_rows > 0

    with Store(path) as again:
        second = again.start_run(source=str(RECORDED), label="second")
        drain(agent(io.StringIO(lines), stall_after=0.05), again, second)
        # The first run is untouched, row for row.
        assert len(again.statuses(run=first)) == first_rows
        assert len(again.statuses(run=second)) == first_rows
        assert len(again.latest_per_run("qanat", "find_filings")) == 2
        assert [r["label"] for r in again.runs()] == ["first", "second"]


def test_a_whole_fold_can_be_recorded_at_once(tmp_path: Path):
    source = agent(io.StringIO(RECORDED.read_text(encoding="utf-8")), stall_after=0.05)
    list(Session(source).run())
    with Store(tmp_path / "vista.sqlite3") as store:
        run = store.start_run()
        written = record_run_state(store, source.state, run=run, source=str(RECORDED))
        board = store.board()
    assert written == 7                      # the seven tools this run called
    assert find(board, "qanat", "read_facts")["status"] == IDLE
    assert find(board, "vela", "add_series")["status"] == RUNNING
    assert find(board, "vela", "add_series")["progress"] == 0.5
