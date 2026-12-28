"""The claim this file exists to prove: a declared tool nobody called is STATUS.

An agent run is a sequence of tool calls, and the servers and tools themselves
are state. The hard part is not the calls -- it is the tool that has not been
called yet, which must read as **known and idle**, not as an absence. Delete the
declaration handling and the idle screen has nothing to draw while every
call-based test still passes, so it gets tests of its own here.

The other two guards inherited from the generic transport (a malformed line
reported by line number; a stalled run that is not an ended one) are tested the
same way and for the same reason: both are invisible when they are removed.

Nothing in `src/vista` knows what any of these tools do. The names below live
on the *other* side of the pipe -- in `examples/agent-run.jsonl` and in this
file -- which is the whole point of the contract.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
from pathlib import Path

import pytest

from vista.adapters.agent import agent
from vista.adapters.jsonl import ENDED, READING, STALLED
from vista.agentrun import (
    FAILED,
    FINISHED,
    IDLE,
    RUNNING,
    STATUS_NUMBER,
    Declaration,
    LineRejected,
    RunState,
    read_line,
)
from vista.session import Session

RECORDED = Path(__file__).resolve().parent.parent / "examples" / "agent-run.jsonl"


def declare(server: str, *tools: str, phase: str | None = None) -> str:
    line: dict = {"server": server, "tools": list(tools)}
    if phase is not None:
        line["phase"] = phase
    return json.dumps(line)


def call(server: str, tool: str, order: int, status: str, **kw) -> str:
    return json.dumps({"server": server, "tool": tool, "call": order, "status": status, **kw})


def feed(*lines: str) -> agent:
    return agent(io.StringIO("\n".join(lines) + "\n"), stall_after=0.05)


def run(*lines: str) -> tuple[agent, list]:
    source = feed(*lines)
    return source, list(Session(source).run())


# ------------------------------------- a tool nobody called is known and idle


def test_a_declared_server_puts_its_tools_on_the_board_with_no_calls_at_all():
    """The idle screen, which is the state the view sits in most of the time."""
    source, steps = run(declare("one", "alpha", "beta", phase="ingestion"))

    assert [s.item for s in steps] == ["one/alpha", "one/beta"]
    assert all(s.state["status"] == STATUS_NUMBER[IDLE] for s in steps)
    # Known, and declared, and never called: three different facts, all carried.
    assert all(s.state["declared"] == 1.0 for s in steps)
    assert all(s.state["call"] is None for s in steps)
    assert all(s.state["calls"] == 0.0 for s in steps)
    assert source.state.counts()[IDLE] == 2


def test_an_idle_tool_reports_no_time_and_no_progress_rather_than_zero():
    """Vista times nothing and invents nothing: an unknown number is null.

    A tool drawn at 0% looks like a call that started and got nowhere, which is
    a different and much more alarming thing than one nobody has called.
    """
    _, steps = run(declare("one", "alpha"))
    assert steps[0].values["progress"] is None
    assert steps[0].t == "declared"


def test_the_declared_board_is_served_before_anything_runs():
    source = agent(io.StringIO(declare("one", "alpha", phase="ingestion") + "\n"))
    list(source.steps())
    shape = source.shape()
    assert shape["calls"] == 0
    assert shape["counts"][IDLE] == 1
    assert shape["servers"] == [{
        "server": "one",
        "phase": "ingestion",
        "idle": 1,
        "running": 0,
        "failed": 0,
        "tools": [{
            "server": "one", "tool": "alpha", "declared": True, "status": IDLE,
            "call": None, "at": None, "progress": None, "error": None,
            "ref": None, "calls": 0,
        }],
    }]


def test_a_server_declared_with_no_tools_is_still_a_known_server():
    """Which servers are known is itself status, tools or no tools."""
    source, steps = run(declare("one"))
    assert steps == []
    assert [s["server"] for s in source.shape()["servers"]] == ["one"]


def test_a_tool_never_called_stays_idle_while_its_neighbours_run():
    source, _ = run(
        declare("one", "alpha", "beta"),
        call("one", "alpha", 0, RUNNING),
        call("one", "alpha", 0, FINISHED, progress=1.0),
    )
    assert [t.tool for t in source.state.idle()] == ["beta"]
    assert source.state.get("one/beta").status == IDLE
    assert source.state.counts() == {IDLE: 1, RUNNING: 0, FINISHED: 1, FAILED: 0}


def test_declaring_a_tool_that_already_ran_does_not_rewind_it():
    """A late declaration promises the tool exists; it does not un-finish it."""
    source, _ = run(
        call("one", "alpha", 0, FINISHED, progress=1.0),
        declare("one", "alpha", "beta"),
    )
    assert source.state.get("one/alpha").status == FINISHED
    assert source.state.get("one/alpha").declared is True
    assert source.state.get("one/beta").status == IDLE


def test_a_tool_called_without_being_declared_is_known_by_having_happened():
    """Refusing it would hide real work; it is simply not a promised tool."""
    source, steps = run(call("two", "gamma", 0, RUNNING))
    assert steps[0].item == "two/gamma"
    assert steps[0].state["declared"] == 0.0
    assert [s["server"] for s in source.shape()["servers"]] == ["two"]


# ----------------------------------------------------------------- the calls


def test_the_calls_appear_in_the_order_the_agent_gave_with_its_own_times():
    source, steps = run(
        declare("one", "alpha", "beta"),
        call("one", "beta", 0, RUNNING, at="14:01:52"),
        call("one", "beta", 0, FINISHED, at="14:01:58", progress=1.0, ref="r/1"),
        call("one", "alpha", 1, RUNNING, at="14:02:00", progress=0.25),
    )
    moved = [s for s in steps if s.state["call"] is not None]
    assert [(s.item, s.t) for s in moved] == [
        ("one/beta", "14:01:52"),
        ("one/beta", "14:01:58"),
        ("one/alpha", "14:02:00"),
    ]
    # The ORDER is the agent's `call` number, not Vista's step number.
    assert [s.state["call"] for s in moved] == [0.0, 0.0, 1.0]
    assert [s.step for s in steps] == list(range(len(steps)))
    assert source.state.get("one/beta").calls == 1  # two reports, one call


def test_a_running_call_is_distinguishable_from_a_finished_one():
    _, steps = run(
        call("one", "alpha", 0, RUNNING, progress=0.4),
        call("one", "alpha", 0, FINISHED, progress=1.0),
    )
    assert steps[0].state["status"] == STATUS_NUMBER[RUNNING]
    assert steps[1].state["status"] == STATUS_NUMBER[FINISHED]
    assert steps[0].values["progress"] == 0.4


def test_a_failed_call_reads_as_failed_with_the_reason_the_emitter_gave():
    """Not as a stalled one, and not with a reason Vista made up."""
    source, steps = run(
        declare("one", "alpha"),
        call("one", "alpha", 0, RUNNING),
        call("one", "alpha", 0, FAILED, error="measurement_variance must be positive"),
    )
    assert steps[-1].state["status"] == STATUS_NUMBER[FAILED]
    assert STATUS_NUMBER[FAILED] < 0 < STATUS_NUMBER[FINISHED]
    told = source.describe(steps[-1].ref)
    assert told["status"] == FAILED
    assert told["error"] == "measurement_variance must be positive"
    assert source.log()["failed"] == 1


def test_a_call_that_moved_nothing_emits_nothing():
    """A repeated report is not a change, and a page redraw is a claim."""
    _, steps = run(
        call("one", "alpha", 0, RUNNING, at="14:00:00", progress=0.5),
        call("one", "alpha", 0, RUNNING, at="14:00:00", progress=0.5),
    )
    assert len(steps) == 1


def test_a_ref_points_back_at_the_tool_and_the_call_it_came_from():
    source, steps = run(call("one", "alpha", 7, FINISHED, ref="produced/9"))
    assert steps[0].ref == "agent:one/alpha#7"
    assert source.describe(steps[0].ref)["ref"] == "produced/9"
    with pytest.raises(ValueError, match="not an agent reference"):
        source.describe("qanat:something")
    with pytest.raises(ValueError, match="no tool known"):
        source.describe("agent:one/nobody")


# ------------------------------------------------------- the whole chain

def test_the_whole_chain_is_expressible_at_once_not_one_stage_at_a_time():
    source, _ = run(
        declare("one", "alpha", phase="ingestion"),
        declare("two", "beta", phase="analysis"),
        declare("three", "gamma", phase="charts"),
        call("one", "alpha", 0, FINISHED, progress=1.0),
        call("two", "beta", 1, RUNNING, progress=0.3),
    )
    board = source.shape()["servers"]
    assert [(s["server"], s["phase"]) for s in board] == [
        ("one", "ingestion"), ("two", "analysis"), ("three", "charts"),
    ]
    # Ingestion done, analysis in flight, charts idle -- in one answer.
    assert [s["tools"][0]["status"] for s in board] == [FINISHED, RUNNING, IDLE]


# ------------------------------------------------------------ the bad lines


def test_a_malformed_line_is_reported_with_its_line_number_and_the_run_goes_on():
    source, steps = run(
        declare("one", "alpha"),
        "{not json at all",
        call("one", "alpha", 0, RUNNING),
        json.dumps({"server": "one", "tool": "alpha", "call": 1, "status": "maybe"}),
        call("one", "alpha", 1, FINISHED, progress=1.0),
    )
    assert len(steps) == 3  # the idle one, plus the two good calls
    assert [bad["line"] for bad in source.refused] == [2, 4]
    assert "not JSON" in source.refused[0]["error"]
    assert "status" in source.refused[1]["error"]
    assert source.log()["refused"] == 2
    assert any("line 2" in entry["text"] for entry in source.log()["lines"])


@pytest.mark.parametrize(
    "message, complaint",
    [
        ({"server": "one", "tool": "alpha", "call": 0, "status": RUNNING, "porgress": 1},
         "unknown field"),
        ({"server": "one", "tools": ["alpha"], "tool": "alpha"}, "not both"),
        ({"server": "one"}, "needs 'tools'"),
        ({"tool": "alpha", "call": 0, "status": RUNNING}, "needs 'server'"),
        ({"server": "one", "tool": "alpha", "status": RUNNING}, "needs 'call'"),
        ({"server": "one", "tool": "alpha", "call": 0, "status": IDLE}, "must be one of"),
        ({"server": "one", "tool": "alpha", "call": 0, "status": RUNNING, "progress": 1.5},
         "between 0 and 1"),
        ({"server": "one", "tool": "alpha", "call": -1, "status": RUNNING}, "nonnegative"),
        ({"server": "one", "tools": "alpha"}, "must be a list"),
        (["not", "an", "object"], "must be an object"),
    ],
)
def test_a_line_that_cannot_be_read_is_refused_at_the_boundary(message, complaint):
    with pytest.raises(LineRejected, match=complaint):
        read_line(message)


def test_a_call_cannot_claim_to_be_idle_because_it_happened():
    """`idle` is Vista's word for never called; an emitter cannot assert it."""
    source, steps = run(json.dumps(
        {"server": "one", "tool": "alpha", "call": 0, "status": IDLE}))
    assert steps == []
    assert "must be one of" in source.refused[0]["error"]


# ------------------------------------------------------- ended versus stalled


def test_a_finished_run_says_ended_and_a_thinking_agent_says_stalled():
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = agent(reader, stall_after=0.05)
    seen: list = []
    done = threading.Event()

    def drain():
        for step in source.steps():
            seen.append(step)  # noqa: PERF402
        done.set()

    worker = threading.Thread(target=drain, daemon=True)
    worker.start()

    writer.write(declare("one", "alpha") + "\n")
    writer.flush()
    deadline = time.time() + 5
    while not seen and time.time() < deadline:
        time.sleep(0.01)
    assert len(seen) == 1 and seen[0].state["status"] == STATUS_NUMBER[IDLE]

    # The agent is thinking: open, quiet, NOT over. The board still reads idle.
    time.sleep(0.3)
    assert source.status == STALLED
    assert not done.is_set()
    assert source.shape()["counts"][IDLE] == 1

    writer.write(call("one", "alpha", 0, RUNNING, at="14:00:00") + "\n")
    writer.flush()
    deadline = time.time() + 5
    while len(seen) < 2 and time.time() < deadline:
        time.sleep(0.01)
    assert len(seen) == 2
    assert source.status == READING

    writer.close()
    worker.join(timeout=5)
    assert done.is_set() and source.status == ENDED
    reader.close()
    # A run that ended with a call still in flight is not a finished call.
    assert source.state.get("one/alpha").status == RUNNING


# -------------------------------------------------------- the recorded run


def test_a_recorded_run_is_replayed_end_to_end_through_the_adapter():
    """`examples/agent-run.jsonl`: three servers, seven calls, one failure,
    three tools nobody ever called."""
    source = agent(str(RECORDED))
    steps = list(Session(source).run())

    assert source.status == ENDED
    assert not source.refused, source.refused
    assert source.state.calls == 7

    # Every declared tool is on the board, and the ones never called are idle
    # rather than missing.
    idle = sorted(t.key for t in source.state.idle())
    assert idle == ["lemma/theil_sen_fit", "qanat/read_facts", "vela/export_image"]

    # The failure reads as a failure, with the emitter's own reason.
    failed = [s for s in steps if s.state["status"] == STATUS_NUMBER[FAILED]]
    assert [s.item for s in failed] == ["lemma/kalman_filter"]
    assert "measurement_variance" in source.describe(failed[0].ref)["error"]

    # One call was still running when the recording stopped: still running.
    assert source.state.get("vela/add_series").status == RUNNING
    assert source.state.counts() == {IDLE: 3, RUNNING: 1, FINISHED: 5, FAILED: 1}

    # The order drawn is the order the agent reported, with its own clock.
    called = [s for s in steps if s.state["call"] is not None]
    assert [s.state["call"] for s in called] == sorted(s.state["call"] for s in called)
    assert called[0].t == "14:01:52"


def test_a_recorded_run_read_from_a_pipe_draws_what_the_file_does(tmp_path):
    """The same lines through a live pipe, which is how a real harness feeds it."""
    text = RECORDED.read_text()
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = agent(reader, stall_after=0.05)
    seen: list = []

    def drain():
        for step in source.steps():
            seen.append(step)  # noqa: PERF402

    worker = threading.Thread(target=drain, daemon=True)
    worker.start()
    for line in text.splitlines():
        writer.write(line + "\n")
        writer.flush()
        time.sleep(0.001)
    writer.close()
    worker.join(timeout=10)
    reader.close()

    from_file = list(Session(agent(str(RECORDED))).run())
    assert [(s.item, s.t, s.state["status"]) for s in seen] == \
           [(s.item, s.t, s.state["status"]) for s in from_file]


# ------------------------------------------------------------- the pure state


def test_the_state_can_be_folded_without_a_stream_at_all():
    state = RunState()
    assert state.declare(Declaration("one", ("alpha", "beta"))) == ["one/alpha", "one/beta"]
    assert state.declare(Declaration("one", ("alpha",))) == []   # nothing moved
    assert [t.key for t in state.idle()] == ["one/alpha", "one/beta"]
    assert state.calls == 0
