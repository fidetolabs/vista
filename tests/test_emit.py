"""The emitter: what a harness writes, and what it must never cost the harness.

Everything here reads the lines back through :mod:`vista.agentrun` -- the
parser Vista actually uses -- because a line this module is happy with and the
screen refuses is worse than no line at all.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time

import importlib.util

import pytest

from vista.adapters.agent import agent
from vista.agentrun import Call, Declaration, RunState, read_line
from vista.emit import Emitter, Sink, open_sink
from vista.servers import (
    LEMMA_PHASE,
    VELA_PHASE,
    declare_lemma,
    declare_vela,
    lemma_tools,
    vela_tools,
)


def lines(path) -> list[dict]:
    return [json.loads(text) for text in path.read_text(encoding="utf-8").splitlines() if text]


def parsed(path) -> list:
    """Every line as Vista's own parser reads it. A refusal raises here."""
    return [read_line(message) for message in lines(path)]


# ----------------------------------------------------------- the two shapes


def test_a_declaration_is_read_back_as_a_declaration(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    emit.declare("lemma", ["kalman_filter", "detect_mean_shifts"], phase="analysis")
    emit.close()
    (record,) = parsed(sink)
    assert record == Declaration(
        server="lemma", tools=("kalman_filter", "detect_mean_shifts"), phase="analysis"
    )


def test_a_declaration_with_no_tools_is_still_a_declaration(tmp_path):
    """An honest empty list beats invented names, so it must survive the parser."""
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    emit.declare("vela", (), phase="charts")
    emit.close()
    (record,) = parsed(sink)
    assert record == Declaration(server="vela", tools=(), phase="charts")


def test_a_call_runs_then_finishes_on_one_call_number(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    with emit.call("lemma", "kalman_filter") as c:
        c.produced("lemma:kalman/100")
    emit.close()
    started, ended = parsed(sink)
    assert (started.status, started.order, started.tool) == ("running", 0, "kalman_filter")
    assert (ended.status, ended.order, ended.ref) == ("finished", 0, "lemma:kalman/100")


def test_the_order_is_the_order_the_caller_called_them_in(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    for tool in ("kalman_filter", "detect_mean_shifts", "theil_sen_fit"):
        with emit.call("lemma", tool):
            pass
    emit.close()
    calls = [(r.tool, r.order) for r in parsed(sink) if isinstance(r, Call)]
    assert calls == [
        ("kalman_filter", 0), ("kalman_filter", 0),
        ("detect_mean_shifts", 1), ("detect_mean_shifts", 1),
        ("theil_sen_fit", 2), ("theil_sen_fit", 2),
    ]


def test_a_failure_carries_the_servers_own_words_and_re_raises(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    with pytest.raises(ValueError, match="x must contain at least two distinct values"):
        with emit.call("lemma", "theil_sen_fit"):
            raise ValueError("x must contain at least two distinct values")
    emit.close()
    _, failed = parsed(sink)
    assert failed.status == "failed"
    assert failed.error == "x must contain at least two distinct values"


def test_nothing_is_invented_for_a_field_the_caller_did_not_give(tmp_path):
    """No helpful zero, no empty string, no guessed ref."""
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    with emit.call("vela", "create_chart"):
        pass
    emit.close()
    started, ended = lines(sink)
    assert set(started) == {"server", "tool", "call", "status", "at"}
    assert set(ended) == {"server", "tool", "call", "status", "at"}
    assert parsed(sink)[0].progress is None


def test_progress_is_written_only_when_the_caller_reports_it(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    with emit.call("qanat", "ingest_filings") as c:
        c.progress(0.55)
    emit.close()
    started, moved, ended = parsed(sink)
    assert (started.progress, moved.progress, ended.progress) == (None, 0.55, None)
    assert moved.status == "running" and moved.order == 0


def test_the_caller_may_pass_its_own_clock_and_its_own_call_number(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink), clock=lambda: "14:02:11")
    handle = emit.start("lemma", "kalman_filter", call=7)
    handle.finish(at="14:02:19", progress=1.0)
    emit.close()
    started, ended = parsed(sink)
    assert (started.order, started.at) == (7, "14:02:11")
    assert (ended.order, ended.at, ended.progress) == (7, "14:02:19", 1.0)


def test_the_default_clock_is_a_time_vista_can_subtract(tmp_path):
    from vista.run import elapsed_seconds

    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    handle = emit.start("lemma", "kalman_filter")
    time.sleep(0.01)
    handle.finish()
    emit.close()
    started, ended = parsed(sink)
    assert elapsed_seconds(started.at, ended.at) >= 0.005


def test_a_caller_that_already_said_how_it_ended_is_not_overruled(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    with emit.call("vela", "export_image") as c:
        c.fail("path must end in .svg")
    emit.close()
    statuses = [r.status for r in parsed(sink)]
    assert statuses == ["running", "failed"]


# ------------------------------------------------------- one line, one flush


def test_every_line_is_readable_the_moment_it_is_written(tmp_path):
    """The sensitivity test: buffer the lines and the screen goes blind.

    A line still sitting in a buffer is a call Vista does not have, so each one
    is checked on disk from a SECOND handle before the next is written.
    """
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    emit.declare("lemma", ["kalman_filter"], phase="analysis")
    assert len(lines(sink)) == 1
    handle = emit.start("lemma", "kalman_filter")
    assert len(lines(sink)) == 2
    handle.progress(0.5)
    assert len(lines(sink)) == 3
    handle.finish()
    assert len(lines(sink)) == 4
    emit.close()


def test_a_live_reader_sees_a_call_before_the_emitter_is_closed(tmp_path):
    """The agent adapter, reading the same file while it is still being written."""
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    emit.declare("vela", ["create_chart"], phase="charts")
    handle = emit.start("vela", "create_chart")
    with open(sink, encoding="utf-8") as reader:
        watcher = agent(reader, stall_after=0.05)
        state = RunState()
        for text in reader:
            state.apply(read_line(json.loads(text)))
    board = state.servers()
    assert board[0]["server"] == "vela"
    assert board[0]["tools"][0]["status"] == "running"
    assert watcher.state is not None  # the adapter accepted the stream
    handle.finish()
    emit.close()


# ----------------------------------------------------- a sink that is not there


def test_a_sink_whose_directory_does_not_exist_costs_the_caller_nothing(tmp_path):
    missing = tmp_path / "no-such-dir" / "run.jsonl"
    emit = Emitter(str(missing))
    emit.declare("lemma", ["kalman_filter"], phase="analysis")
    with emit.call("lemma", "kalman_filter") as c:
        c.progress(0.5)
    emit.close()
    assert not missing.exists()
    assert not (tmp_path / "no-such-dir").exists()
    assert emit.lines == 0
    assert emit.sink.dropped == 4
    assert emit.stats()["available"] is False


def test_no_sink_at_all_writes_nothing_and_raises_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    emit = Emitter(None)
    emit.declare("vela", ["create_chart"], phase="charts")
    with emit.call("vela", "create_chart"):
        pass
    emit.close()
    assert emit.lines == 0
    assert list(tmp_path.iterdir()) == []
    assert emit.stats()["sink"] == "<none>"


def test_the_callers_own_failure_still_reaches_the_caller_with_no_sink():
    emit = Emitter(None)
    with pytest.raises(ZeroDivisionError):
        with emit.call("lemma", "kalman_filter"):
            1 / 0


@pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs")
def test_a_fifo_nobody_reads_does_not_block_and_does_not_raise(tmp_path):
    fifo = tmp_path / "run.fifo"
    os.mkfifo(fifo)
    emit = Emitter(str(fifo))
    started = time.monotonic()
    emit.declare("lemma", ["kalman_filter"], phase="analysis")
    with emit.call("lemma", "kalman_filter"):
        pass
    assert time.monotonic() - started < 2.0
    assert emit.lines == 0
    assert emit.sink.reason == "nothing is reading this FIFO"
    emit.close()


@pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs")
def test_a_fifo_with_a_reader_carries_the_lines(tmp_path):
    fifo = tmp_path / "run.fifo"
    os.mkfifo(fifo)
    seen: list[str] = []

    def read() -> None:
        with open(fifo, encoding="utf-8") as handle:
            for text in handle:
                seen.append(text)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    emit = Emitter(str(fifo), retry_after=0.0)
    deadline = time.monotonic() + 5
    while not emit.sink.available and time.monotonic() < deadline:
        time.sleep(0.01)
    emit.declare("lemma", ["kalman_filter"], phase="analysis")
    with emit.call("lemma", "kalman_filter") as c:
        c.produced("lemma:kalman/100")
    emit.close()
    reader.join(timeout=5)
    assert [json.loads(t)["server"] for t in seen] == ["lemma"] * 3
    assert emit.lines == 3


@pytest.mark.skipif(sys.platform == "win32", reason="no FIFOs")
def test_a_reader_that_goes_away_mid_run_does_not_stop_the_work(tmp_path):
    fifo = tmp_path / "run.fifo"
    os.mkfifo(fifo)
    reader = open(os.open(fifo, os.O_RDONLY | os.O_NONBLOCK), encoding="utf-8")
    emit = Emitter(str(fifo), retry_after=600.0)
    assert emit.declare("lemma", ["kalman_filter"], phase="analysis") is True
    reader.close()
    # Whatever the pipe does now, the caller's loop must finish.
    for _ in range(3):
        with emit.call("lemma", "kalman_filter"):
            pass
    assert emit.calls == 3
    emit.close()


def test_a_stream_it_was_handed_is_not_closed_under_the_caller(tmp_path):
    path = tmp_path / "run.jsonl"
    handle = open(path, "w", encoding="utf-8")
    emit = Emitter(handle)
    emit.declare("vela", ["create_chart"], phase="charts")
    emit.close()
    assert not handle.closed
    handle.close()
    assert lines(path)[0]["server"] == "vela"


def test_standard_output_is_a_sink(capsys):
    emit = Emitter("-")
    emit.declare("lemma", ["kalman_filter"], phase="analysis")
    captured = capsys.readouterr().out.strip()
    assert json.loads(captured)["tools"] == ["kalman_filter"]


def test_open_sink_hands_back_a_sink_unchanged():
    sink = open_sink(None)
    assert isinstance(sink, Sink)
    assert open_sink(sink) is sink


# ------------------------------------------- the servers declare themselves


def test_lemma_declares_the_tools_lemma_itself_registers():
    from lemma.server import mcp

    registered = tuple(tool.name for tool in mcp._tool_manager.list_tools())
    assert lemma_tools() == registered
    assert "kalman_filter" in registered


def test_vela_declares_the_tools_vela_itself_registers():
    vela = pytest.importorskip("vela.server")
    from vela.state import Store

    registered = tuple(
        tool.name for tool in vela.create_mcp(Store("http://127.0.0.1:0"))._tool_manager.list_tools()
    )
    assert vela_tools() == registered
    assert "create_chart" in registered


def test_the_declarations_carry_the_servers_own_names_and_their_phases(tmp_path):
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    declare_lemma(emit)
    declare_vela(emit)
    emit.close()
    one, two = parsed(sink)
    assert (one.server, one.phase) == ("lemma", LEMMA_PHASE)
    assert (two.server, two.phase) == ("vela", VELA_PHASE)
    assert one.tools == lemma_tools() and two.tools == vela_tools()


def test_a_server_that_cannot_be_read_declares_an_empty_list_not_invented_names(monkeypatch, tmp_path):
    """The fallback is honesty: here, not a name."""
    import vista.servers as servers

    monkeypatch.setattr(servers, "_names", lambda mcp: (_ for _ in ()).throw(ImportError("no mcp")))
    sink = tmp_path / "run.jsonl"
    emit = Emitter(str(sink))
    assert servers.declare_lemma(emit) == ()
    assert servers.declare_vela(emit) == ()
    emit.close()
    one, two = parsed(sink)
    assert one.tools == () and two.tools == ()
    assert (one.server, two.server) == ("lemma", "vela")


def test_declaring_starts_no_process_and_binds_no_port(monkeypatch):
    """Reading a registry is reading. Per no-mcp-tool-starts-or-supervises."""
    import socket
    import subprocess

    def refuse(*args, **kwargs):
        raise AssertionError("the emitter started something")

    monkeypatch.setattr(subprocess, "Popen", refuse)
    monkeypatch.setattr(socket.socket, "bind", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert lemma_tools()
    # Vela is an OPTIONAL extra. Where it is installed, reading its registry
    # must also start nothing; where it is not, an empty declaration is the
    # documented answer and there is nothing to read.
    if importlib.util.find_spec("vela") is None:
        pytest.skip("vela is not installed in this environment (optional extra)")
    assert vela_tools()
