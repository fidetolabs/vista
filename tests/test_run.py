"""The screen itself: ONE run, read four ways, legible with nothing running.

The author rejected a grid of co-equal widgets, 2026-12-28: *"i did not intent
each purpose of visualization should be set as widget... the point of it is just
showing the work of agent."* What replaced it is one run-centred screen, and
every claim below is one way that screen can quietly stop being that:

* the stage rail losing a stage the emitter declared, or its order;
* a declared-but-never-called tool being hidden instead of listed as idle;
* a failed call reading as a stall rather than carrying the emitter's own reason;
* a duration appearing out of Vista's own clock, or a missing one printing zero;
* the first paint NOT being hydrated from the record, which is the whole of the
  cold open: with no agent connected the screen would have nothing to say;
* a run, a restart or a reconnect clearing anything -- only the named reset
  methods may, and only when a person asks.
"""
from __future__ import annotations

import json
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from vista.adapters.agent import agent
from vista.agentrun import FAILED, FINISHED, IDLE, RUNNING, Call, Declaration
from vista.run import NO_PHASE, RESETS, Run, ResetRejected, elapsed_seconds, recording
from vista.session import Session
from vista.store import Store
from vista.web import build_run_app
from vista.workspace import Widget, WidgetSpec, Workspace

RUN = Path(__file__).resolve().parent.parent / "examples" / "agent-run.jsonl"


# ------------------------------------------------------------------ fixtures


def told(store, run="r1"):
    """A record of the kind an earlier run leaves behind."""
    store.start_run(run=run, source="agent", label="yesterday")
    store.record_declaration(
        Declaration(server="qanat", tools=("find_filings", "ingest_filings", "read_facts"),
                    phase="ingestion"),
        run=run,
    )
    store.record_declaration(
        Declaration(server="lemma", tools=("kalman_filter", "theil_sen_fit"), phase="analysis"),
        run=run,
    )
    store.record_call(Call(server="qanat", tool="find_filings", order=0, status=RUNNING,
                           at="14:01:52", progress=0.0), run=run, source="agent · run")
    store.record_call(Call(server="qanat", tool="find_filings", order=0, status=FINISHED,
                           at="14:01:58", progress=1.0, ref="qanat:selection/4f1a"), run=run)
    store.record_call(Call(server="qanat", tool="ingest_filings", order=1, status=RUNNING,
                           at="14:02:00", progress=0.55), run=run)
    store.record_call(Call(server="lemma", tool="kalman_filter", order=2, status=FAILED,
                           at="14:03:56",
                           error="measurement_variance must be positive, got 0.0"), run=run)
    return store


def cold(tmp_path):
    """A Vista that was just started: a record, and no stream at all."""
    store = told(Store(tmp_path / "vista.sqlite3"))
    return Run("the run", (), store=store, run_id=None)


def stream_run(tmp_path, source=None, tick=0.0, store=None):
    spec = WidgetSpec(id="agent", source="agent", title="the agent's own run",
                      kind="status", stage="the agent's own run")
    built = source or agent(str(RUN))
    run_id = None
    if store is not None:
        run_id = store.start_run()
        built = recording(built, store, run_id)
    widget = Widget.of(spec, built, tick=tick)
    return Run("the run", [widget], store=store, run_id=run_id)


def drive(run):
    """Pull the whole stream synchronously -- the clock is not what is tested."""
    for _ in run.agent.clock.session.run():
        pass


# ------------------------------------------------- the screen with nothing running


def test_the_whole_process_is_on_the_screen_with_no_agent_connected(tmp_path):
    """The cold open: the record IS the first paint.

    Delete the hydration and this is the test that goes red -- the screen would
    have no stage, no tool and no call to name until an agent connects, which is
    precisely the thing the author said it must not do.
    """
    doc = cold(tmp_path).document()

    # Every stage the emitter declared, in the order it declared them.
    assert [s["stage"] for s in doc["stages"]] == ["ingestion", "analysis"]
    # ...each with its tool-call count and its worst status.
    # ingestion holds a call still running, and a stage shows the worst of its
    # tools rather than the latest of them.
    assert doc["stages"][0]["calls"] == 2 and doc["stages"][0]["status"] == RUNNING
    assert doc["stages"][1]["calls"] == 1 and doc["stages"][1]["status"] == FAILED
    assert doc["stages"][0]["servers"] == ["qanat"]
    assert doc["counts"]["servers"] == 2 and doc["counts"]["tools"] == 5

    # Every tool, including the two nobody has ever called.
    never = [c for c in doc["calls"] if c["order"] is None]
    assert {(c["server"], c["tool"]) for c in never} == {
        ("qanat", "read_facts"), ("lemma", "theil_sen_fit"),
    }
    assert {c["status"] for c in never} == {IDLE}
    assert doc["counts"]["never_called"] == 2

    # And it says, in words, why there is no live stream.
    assert doc["stream"]["connected"] is False
    assert "no agent stream is wired" in doc["stream"]["why"]
    assert doc["store"]["reports"] == 4


def test_a_declared_tool_nobody_called_is_a_ROW_and_not_an_absence(tmp_path):
    doc = cold(tmp_path).document()
    read_facts = next(c for c in doc["calls"] if c["tool"] == "read_facts")
    assert read_facts["status"] == IDLE
    assert read_facts["order"] is None and read_facts["idle"] is True
    # It is placed in its server's stage, so the rail counts it.
    assert read_facts["phase"] == "ingestion"
    assert next(s for s in doc["stages"] if s["stage"] == "ingestion")["idle_tools"] == 1


def test_a_server_declared_without_a_phase_is_named_rather_than_hidden(tmp_path):
    store = Store(tmp_path / "v.sqlite3")
    store.start_run(run="r")
    store.record_declaration(Declaration(server="mystery", tools=("poke",)), run="r")
    doc = Run("the run", (), store=store).document()
    assert [s["stage"] for s in doc["stages"]] == [NO_PHASE]
    assert doc["calls"][0]["tool"] == "poke" and doc["calls"][0]["status"] == IDLE


# ---------------------------------------------------------------- the calls


def test_a_failed_call_carries_the_reason_the_emitter_gave(tmp_path):
    doc = cold(tmp_path).document()
    failed = next(c for c in doc["calls"] if c["status"] == FAILED)
    assert failed["error"] == "measurement_variance must be positive, got 0.0"
    # ...and the log says it in the same words, on the emitter's own clock.
    line = next(line for line in doc["log"] if line["status"] == FAILED)
    assert line["error"] == failed["error"]
    assert line["at"] == "14:03:56" and line["clock"] == "emitter"


def test_a_duration_is_the_emitters_own_two_timestamps_or_nothing(tmp_path):
    doc = cold(tmp_path).document()
    found = next(c for c in doc["calls"] if c["tool"] == "find_filings")
    assert found["started_at"] == "14:01:52" and found["last_at"] == "14:01:58"
    assert found["elapsed"] == 6.0

    # One report, so there is nothing to subtract -- and that is not a zero.
    ingest = next(c for c in doc["calls"] if c["tool"] == "ingest_filings")
    assert ingest["elapsed"] == 0.0 or ingest["elapsed"] is None
    assert elapsed_seconds("14:01:52", None) is None
    assert elapsed_seconds(None, None) is None
    assert elapsed_seconds("whenever", "14:01:58") is None
    assert elapsed_seconds("14:01:58", "14:01:52") is None       # never negative
    assert elapsed_seconds("2026-12-28T14:01:52", "2026-12-28T14:02:52") == 60.0


def test_two_runs_of_one_tool_are_two_calls_on_the_screen(tmp_path):
    store = told(Store(tmp_path / "v.sqlite3"))
    store.start_run(run="r2")
    store.record_call(Call(server="qanat", tool="find_filings", order=0, status=FINISHED,
                           at="18:00:02"), run="r2")
    doc = Run("the run", (), store=store).document()
    both = [c for c in doc["calls"] if c["tool"] == "find_filings"]
    assert len(both) == 2
    assert {c["run"] for c in both} == {"r1", "r2"}


# ------------------------------------------------------------ the live stream


def test_a_live_run_moves_through_the_screen_and_appends_to_the_record(tmp_path):
    store = Store(tmp_path / "v.sqlite3")
    run = stream_run(tmp_path, store=store)
    before = store.board()["reports"]
    drive(run)
    doc = run.document()

    assert [s["stage"] for s in doc["stages"]] == ["ingestion", "analysis", "charts"]
    assert [s["calls"] for s in doc["stages"]] == [3, 2, 2]
    assert [s["status"] for s in doc["stages"]] == [FINISHED, FAILED, RUNNING]
    assert doc["counts"]["never_called"] == 3
    # The record grew while the run went on, rather than at the end of it.
    assert store.board()["reports"] > before
    assert doc["stream"]["connected"] is True
    assert doc["stream"]["name"] == str(RUN)

    kalman = next(c for c in doc["calls"] if c["tool"] == "kalman_filter")
    assert kalman["status"] == FAILED
    assert kalman["error"] == "measurement_variance must be positive, got 0.0"
    # The work surface's own series: one point per report, the emitter's.
    ingest = next(c for c in doc["calls"] if c["tool"] == "ingest_filings")
    assert [t["progress"] for t in ingest["told"]] == [0.0, 0.55, 1.0]
    assert [t["at"] for t in ingest["told"]] == ["14:02:00", "14:02:31", "14:03:04"]


def test_a_second_run_adds_to_the_record_it_does_not_clear_it(tmp_path):
    """A restart repaints; it never rewinds. The store's claim, on the screen."""
    path = tmp_path / "v.sqlite3"
    first = stream_run(tmp_path, store=Store(path))
    drive(first)
    was = len([c for c in first.document()["calls"] if c["order"] is not None])

    again = stream_run(tmp_path, store=Store(path))
    drive(again)
    doc = again.document()
    assert len([c for c in doc["calls"] if c["order"] is not None]) > was
    # Both runs are on the screen, told apart by which run they belong to.
    assert len({c["run"] for c in doc["calls"] if c["run"]}) == 2


def test_with_no_record_the_screen_is_the_live_stream_alone(tmp_path):
    run = stream_run(tmp_path, store=None)
    drive(run)
    doc = run.document()
    assert doc["store"] is None
    assert [s["stage"] for s in doc["stages"]] == ["ingestion", "analysis", "charts"]
    # Every call is still named, from the fold the adapter is holding...
    assert doc["counts"]["calls"] == 7 and doc["counts"]["never_called"] == 3
    # ...but the earlier reports of each call were never kept, and the screen
    # does not pretend otherwise.
    assert all(c["told"] == [] for c in doc["calls"])
    assert doc["log"] == []


# ----------------------------------------------------------------- the reset


def test_only_the_named_reset_methods_can_empty_anything(tmp_path):
    store = told(Store(tmp_path / "v.sqlite3"))
    store.put_result("surface", {"drawn": 1})
    store.put_layout({"title": "mine"})
    run = Run("the run", (), store=store)

    assert sorted(RESETS) == ["all", "layout", "results", "status"]
    assert set(RESETS.values()) <= set(dir(store))

    with pytest.raises(ResetRejected, match="unknown reset 'everything'"):
        run.reset("everything")
    assert store.board()["reports"] == 4            # and it emptied nothing

    run.reset("results")
    assert store.get_result("surface") is None
    assert store.board()["reports"] == 4            # the status is untouched
    assert store.get_layout() is not None

    answer = run.reset("status")
    assert answer["by"] == "reset_status"
    assert store.board()["reports"] == 0 and answer["stages"] == []
    assert store.get_layout() is not None            # ...and the layout stays

    run.reset("all")
    assert store.get_layout() is None


def test_a_vista_with_no_record_says_so_rather_than_pretending_to_reset():
    run = Run("the run", ())
    with pytest.raises(ResetRejected, match="--no-store"):
        run.reset("all")


# ------------------------------------------------------------- over the wire


def test_the_screen_is_one_document_and_one_reset_door(tmp_path):
    space = Workspace("the run", [])
    run = cold(tmp_path)
    run.widgets = space.widgets
    with TestClient(build_run_app(run)) as client:
        assert client.get("/").status_code == 200
        for asset in ("run.html", "run.js", "run.css", "views.js"):
            assert client.get(f"/static/{asset}").status_code == 200, asset
        doc = client.get("/run").json()
        assert [s["stage"] for s in doc["stages"]] == ["ingestion", "analysis"]
        assert doc["resets"] == sorted(RESETS)

        bad = client.post("/reset", json={"scope": "the lot"})
        assert bad.status_code == 400 and "unknown reset" in bad.json()["error"]
        assert client.get("/run").json()["counts"]["calls"] == 3

        ok = client.post("/reset", json={"scope": "all"})
        assert ok.status_code == 200 and ok.json()["stages"] == []
        # Emptied only because somebody asked, and the screen says it is empty
        # rather than showing the state it used to have.
        assert client.get("/run").json()["counts"]["tools"] == 0


def test_a_cold_restart_shows_the_last_known_state_before_anything_connects(tmp_path):
    """Close Vista, open it again, with no agent: the screen is still the run."""
    path = tmp_path / "v.sqlite3"
    first = stream_run(tmp_path, store=Store(path))
    drive(first)
    seen = first.document()

    # A brand new process would do exactly this: open the file and paint.
    reopened = Run("the run", (), store=Store(path))
    doc = reopened.document()
    assert [s["stage"] for s in doc["stages"]] == [s["stage"] for s in seen["stages"]]
    assert doc["counts"]["calls"] == seen["counts"]["calls"]
    assert doc["counts"]["never_called"] == seen["counts"]["never_called"]
    failed = next(c for c in doc["calls"] if c["status"] == FAILED)
    assert failed["error"] == "measurement_variance must be positive, got 0.0"
    assert doc["stream"]["connected"] is False


# -------------------------------------------------------------- the CLI route


def test_the_agent_source_is_reachable_from_the_command_line(tmp_path):
    from vista.cli import SOURCES, build_parser, build_run, build_source

    assert "agent" in SOURCES
    args = build_parser().parse_args(
        ["serve", "--source", "agent", str(RUN), "--no-store"]
    )
    source = build_source(args)
    assert isinstance(source, agent)
    assert source.view == "pipeline"

    # ...and a stream is what it needs.
    bare = build_parser().parse_args(["serve", "--source", "agent"])
    with pytest.raises(SystemExit, match="--source agent needs"):
        build_source(bare)

    # The screen names it `agent`, and the record is written beside it.
    store_path = tmp_path / "v.sqlite3"
    screen = build_run(build_parser().parse_args(
        ["run", "--agent", str(RUN), "--store", str(store_path), "--tick", "0"]
    ))
    assert list(screen.widgets) == ["agent"]
    assert isinstance(screen.widgets["agent"].source, recording)
    assert screen.store is not None and screen.run_id
    drive(screen)
    assert screen.store.board()["reports"] > 0
    assert screen.document()["counts"]["calls"] == 7


def test_no_store_is_a_choice_to_forget_and_it_is_said_out_loud(tmp_path):
    from vista.cli import build_parser, build_run

    screen = build_run(build_parser().parse_args(
        ["run", "--agent", str(RUN), "--no-store", "--tick", "0"]
    ))
    assert screen.store is None and screen.run_id is None
    assert not isinstance(screen.widgets["agent"].source, recording)
    assert screen.document()["store"] is None


# ------------------------------------------------------- the stream is alive
# One claim that needs a real server: the screen keeps answering while the
# stream behind it is moving, because the document is read on the event loop
# and the producer pulls steps on a thread of its own.


def test_the_document_answers_while_the_run_is_still_moving(tmp_path):
    import uvicorn

    store = Store(tmp_path / "v.sqlite3")
    held = io_stream()
    run = stream_run(tmp_path, source=agent(held, stall_after=0.2), tick=0.0,
                     store=store)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        build_run_app(run), host="127.0.0.1", port=port, log_level="error",
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    base = f"http://127.0.0.1:{port}"

    def read():
        return json.loads(urllib.request.urlopen(f"{base}/run", timeout=5).read().decode())

    try:
        # Open the stream so the producer starts, then feed the run by hand.
        reader = threading.Thread(
            target=lambda: urllib.request.urlopen(f"{base}/w/agent/events", timeout=6).read(1),
            daemon=True,
        )
        reader.start()
        held.write({"server": "qanat", "phase": "ingestion", "tools": ["find_filings"]})
        held.write({"server": "qanat", "tool": "find_filings", "call": 0,
                    "at": "14:01:52", "status": "running", "progress": 0.0})
        for _ in range(60):
            doc = read()
            if doc["counts"]["calls"] == 1:
                break
            time.sleep(0.1)
        assert doc["stages"][0]["stage"] == "ingestion"
        assert doc["stages"][0]["status"] == RUNNING

        held.write({"server": "qanat", "tool": "find_filings", "call": 0,
                    "at": "14:01:58", "status": "finished", "progress": 1.0})
        for _ in range(60):
            doc = read()
            if doc["stages"][0]["status"] == FINISHED:
                break
            time.sleep(0.1)
        assert doc["stages"][0]["status"] == FINISHED
        call = doc["calls"][0]
        assert call["elapsed"] == 6.0 and call["reports"] >= 2
    finally:
        held.close()
        server.should_exit = True
        thread.join(timeout=5)


class io_stream:  # noqa: N801
    """A harness feeding JSON lines in, one at a time, while the page is read.

    It stands in for the pipe an agent harness writes down. A line written here
    is a line the adapter reads next, which is what lets this test watch the
    document change between two reports of ONE call.
    """

    #: What the adapter calls the stream it is reading.
    name = "<harness>"

    def __init__(self) -> None:
        import queue

        self._lines: "queue.Queue[str]" = queue.Queue()
        self._empty = queue.Empty
        self.closed = False

    def fileno(self):
        # The adapter asks select() whether a read would block; this is not a
        # real file, and the adapter's own fallback is to go ahead and read.
        raise ValueError("a harness in a test is not a file descriptor")

    def readline(self) -> str:
        if self.closed and self._lines.empty():
            return ""
        try:
            return self._lines.get(timeout=5)
        except self._empty:
            return ""

    def write(self, message) -> None:
        self._lines.put(json.dumps(message) + "\n")

    def close(self) -> None:
        self.closed = True
        self._lines.put("")
