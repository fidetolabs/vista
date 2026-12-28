"""The plumbing: one stream per source, one clock each, failures contained.

A11 is a claim about a screen, not about a library: several streams, at least
two live at once with neither waiting on the other, one finishing in place while
another runs, and one source dying marking only its own stream. Two of those are
claims about *time*, so they are asserted against a real server with real
concurrent streams -- a TestClient drives the app through one portal and would
let a shared clock pass.

The framing above this plumbing is :mod:`vista.run`'s and is tested in
``test_run.py``; what is tested here is that the machinery it stands on still
isolates one stream from another.
"""
import json
import socket
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from vista.run import Run
from vista.session import Session
from vista.step import Step
from vista.web import build_run_app
from vista.workspace import (
    LayoutRejected,
    Widget,
    WidgetSpec,
    Workspace,
    read_layout,
    specify,
    specify_flag,
)

NILE = Path(__file__).resolve().parent.parent / "data" / "nile.csv"


# --------------------------------------------------------------- the sources
# Hand-written adapters, because what is under test is the container: a source
# that never ends, one that ends quickly, and one that breaks.


class ticking:
    """Steps for as long as it is asked, with a wait between them."""

    view = "line_band"

    def __init__(self, name, pause=0.0, limit=None):
        self.stage = name
        self.pause = pause
        self.limit = limit

    def steps(self):
        n = 0
        while self.limit is None or n < self.limit:
            if self.pause:
                time.sleep(self.pause)
            yield Step(stage=self.stage, step=n, t=str(n), values={"observation": float(n)})
            n += 1


class breaks:
    """A source that raises partway, the way a killed pipe does."""

    stage, view = "breaks", "line_band"

    def steps(self):
        yield Step(stage="breaks", step=0, t="0", values={"observation": 1.0})
        raise RuntimeError("the source went away")


def widget(widget_id, source, *, tick=0.0, stage="", kind="data", tool=""):
    return Widget.of(
        WidgetSpec(id=widget_id, source="jsonl", stage=stage, kind=kind, tool=tool),
        source,
        tick=tick,
    )


def screen(*widgets, title="test screen"):
    return Workspace(title, widgets)


def app(space):
    """The screen these streams are behind, which is one run-centred screen."""
    return build_run_app(Run(space.title, space.widgets.values()))


# ----------------------------------------------------------------- the layout


def test_a_saved_layout_is_the_screen_that_comes_back_tomorrow(tmp_path):
    path = tmp_path / "research.yaml"
    path.write_text(
        "title: research\n"
        "widgets:\n"
        "  - id: nile\n"
        "    title: the Nile, filtered\n"
        "    stage: analysis\n"
        "    source: lemma\n"
        "    method: kalman_filter\n"
        f"    data: {NILE}\n"
        "    label: time\n"
        "  - id: shifts\n"
        "    stage: analysis\n"
        "    source: lemma\n"
        "    method: detect_mean_shifts\n"
        f"    data: {NILE}\n"
        "    label: time\n"
        "  - id: feed\n"
        "    stage: the agent's own run\n"
        "    kind: status\n"
        "    source: jsonl\n"
        "    stream: /tmp/does-not-matter.jsonl\n"
        "    tool: lemma/kalman_filter\n",
        encoding="utf-8",
    )
    title, specs = read_layout(path)
    assert title == "research"
    assert [s.id for s in specs] == ["nile", "shifts", "feed"]
    assert specs[0].options["method"] == "kalman_filter"
    assert specs[2].kind == "status" and specs[2].tool == "lemma/kalman_filter"
    # The flags, not a second vocabulary: what is typed can be saved.
    assert specs[0].watching().startswith("lemma kalman_filter · ")


def test_a_layout_mistake_is_refused_by_name_rather_than_shown_as_an_empty_panel(tmp_path):
    with pytest.raises(LayoutRejected, match="unknown source 'vela'"):
        specify({"source": "vela"}, at="widget 1")
    with pytest.raises(LayoutRejected, match="unknown option\\(s\\) colour"):
        specify({"source": "lemma", "colour": "blue"}, at="widget 1")
    with pytest.raises(LayoutRejected, match="unknown kind 'chartt'"):
        specify({"source": "lemma", "kind": "chartt"}, at="widget 1")
    with pytest.raises(LayoutRejected, match="no source given"):
        specify({"title": "nameless"}, at="widget 1")
    # ...and a surface that names a tool without naming its server.
    with pytest.raises(LayoutRejected, match="as server/tool"):
        specify({"source": "lemma", "tool": "kalman_filter"}, at="widget 1")
    path = tmp_path / "empty.yaml"
    path.write_text("title: nothing\n", encoding="utf-8")
    with pytest.raises(LayoutRejected, match="names no widgets"):
        read_layout(path)


def test_the_one_off_case_is_repeated_watch_flags():
    spec = specify_flag(
        f"source=lemma,method=detect_mean_shifts,data={NILE},label=time,penalty=40000",
        at="--watch 1",
    )
    assert spec.source == "lemma" and spec.options["penalty"] == 40000
    with pytest.raises(LayoutRejected, match="is not key=value"):
        specify_flag("source lemma", at="--watch 1")


def test_with_nothing_named_the_default_screen_is_where_qanats_data_stands():
    """Qanat holds the data; a screen told nothing opens on Qanat's status."""
    from vista.cli import build_parser, build_run
    from vista.workspace import qanat_status

    specs = qanat_status("/tmp/a-project", metric="filing_tone")
    # The project declaring ITSELF comes first and IS the run; the three after
    # it are surfaces -- what one of its definitions produced.
    assert [s.id for s in specs] == ["qanat", "pipeline", "filings", "metric"]
    assert [s.source for s in specs] == [
        "qanat-run", "qanat-pipeline", "qanat-progress", "qanat",
    ]
    assert [s.process_stage() for s in specs] == [
        "the project's own record", "ingestion", "ingestion", "facts and metrics",
    ]
    assert specs[0].kind == "status"
    assert all(s.options["project"] == "/tmp/a-project" for s in specs)

    # ...and a screen told nothing at all, with no record either, says every
    # way there is to name one rather than opening blank.
    args = build_parser().parse_args(["run", "--no-store"])
    with pytest.raises(SystemExit, match="give --agent with the agent's JSON lines"):
        build_run(args)


def test_two_streams_may_not_answer_to_one_name():
    with pytest.raises(LayoutRejected, match="both called 'a'"):
        screen(widget("a", ticking("one")), widget("a", ticking("two")))


# ------------------------------------------------------- the screen at rest


def test_every_stream_says_what_it_is_watching_before_anything_has_run():
    """A stream that only names itself once data arrives says nothing at rest."""
    space = screen(
        widget("ingest", ticking("ingest"), stage="ingestion"),
        widget("filter", ticking("filter"), stage="analysis", tool="lemma/kalman_filter"),
        widget("run", ticking("run"), stage="the agent's own run", kind="status"),
    )
    with TestClient(app(space)) as client:
        described = client.get("/run").json()["surfaces"]
    assert [w["id"] for w in described] == ["ingest", "filter", "run"]
    # Nothing has been fed to any of them, and every one of them says so.
    assert {w["presence"] for w in described} == {"idle"}
    assert all(w["step"] == 0 for w in described)
    assert described[0]["watching"]                     # it says what it watches
    assert described[1]["tool"] == "lemma/kalman_filter"
    assert described[2]["kind"] == "status"


def test_a_stream_asked_for_by_a_name_this_screen_does_not_have_is_refused():
    space = screen(widget("a", ticking("a")))
    with TestClient(app(space)) as client:
        for door in ("state", "events", "shape", "log", "source", "inside"):
            answer = client.get(f"/w/ghost/{door}")
            assert answer.status_code == 404, door
            assert "no stream named 'ghost'" in answer.json()["error"]
        assert client.post("/w/ghost/control", json={"action": "pause"}).status_code == 404
        assert client.get("/").status_code == 200
        for asset in ("run.html", "run.js", "run.css", "views.js"):
            assert client.get(f"/static/{asset}").status_code == 200, asset


def test_one_streams_control_leaves_every_other_stream_alone():
    space = screen(widget("a", ticking("a")), widget("b", ticking("b")))
    with TestClient(app(space)) as client:
        assert client.post("/w/a/control", json={"action": "pause"}).json()["playing"] is False
        assert client.get("/w/b/state").json()["playing"] is True
        assert client.post("/w/a/control", json={"action": "speed", "value": 4}).json()["speed"] == 4
        assert client.get("/w/b/state").json()["speed"] == 1.0


# ------------------------------------------------------ the live acceptance
# These three need a real server and real concurrent connections.


def serve(space):
    import uvicorn

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(
        app(space), host="127.0.0.1", port=port, log_level="error",
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):
        if server.started:
            break
        time.sleep(0.05)
    return f"http://127.0.0.1:{port}", server, thread


def follow(base, widget_id, seconds, counter):
    """Read one widget's stream, recording (when, step) as each one lands."""
    stream = urllib.request.urlopen(f"{base}/w/{widget_id}/events", timeout=seconds + 5)
    deadline = time.time() + seconds
    name = None
    try:
        while time.time() < deadline:
            line = stream.readline().decode()
            if line.startswith("event: "):
                name = line[7:].strip()
            elif line.startswith("data: ") and name == "step":
                counter.append((time.time(), json.loads(line[6:])["step"]))
            elif line.startswith("data: ") and name in ("done", "failed"):
                counter.append((time.time(), name))
                return
    finally:
        stream.close()


def test_two_streams_are_live_at_once_and_neither_waits_on_the_other():
    """A Qanat-ish slow round must not set the pace for a Lemma-ish filter.

    The proof is a trace over time, not a before/after pair: both counters have
    to advance inside the SAME seconds. One shared clock pulls one step at a
    time from one iterator, so the fast widget would be dragged to the slow
    one's rhythm and the two traces would interleave one-for-one.
    """
    space = screen(
        widget("slow", ticking("slow", pause=0.25), tick=0.0),
        widget("fast", ticking("fast", pause=0.0), tick=0.02),
        widget("quiet", ticking("quiet", pause=0.0, limit=3), tick=0.02),
    )
    base, server, thread = serve(space)
    slow, fast = [], []
    try:
        threads = [
            threading.Thread(target=follow, args=(base, "slow", 2.0, slow), daemon=True),
            threading.Thread(target=follow, args=(base, "fast", 2.0, fast), daemon=True),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=8)

        assert len(slow) >= 3, f"the slow widget never moved: {slow}"
        assert len(fast) >= 20, f"the fast widget was held back: {fast}"

        # The numeric trace: in every second where the slow widget advanced, the
        # fast one advanced too -- they were live in the same seconds.
        def per_second(trace):
            out = {}
            start = min(t for t, _ in trace)
            for when, value in trace:
                if isinstance(value, int):
                    out.setdefault(int(when - start), []).append(value)
            return out

        slow_by_second, fast_by_second = per_second(slow), per_second(fast)
        shared = sorted(set(slow_by_second) & set(fast_by_second))
        assert shared, f"no second held both: {slow_by_second} / {fast_by_second}"
        for second in shared:
            assert len(slow_by_second[second]) >= 1
            assert len(fast_by_second[second]) >= 2, (
                f"second {second}: fast advanced {len(fast_by_second[second])} times while "
                f"slow advanced {len(slow_by_second[second])} -- the fast widget is waiting "
                "on the slow one"
            )
        # And the fast one ran far ahead rather than in lockstep.
        assert fast[-1][1] > slow[-1][1] * 3
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_one_stream_finishes_in_place_while_another_is_still_running():
    space = screen(
        widget("short", ticking("short", limit=4), tick=0.01),
        widget("long", ticking("long"), tick=0.02),
    )
    base, server, thread = serve(space)
    short, long_ = [], []
    try:
        a = threading.Thread(target=follow, args=(base, "short", 1.5, short), daemon=True)
        b = threading.Thread(target=follow, args=(base, "long", 1.5, long_), daemon=True)
        a.start(); b.start(); a.join(timeout=8); b.join(timeout=8)

        assert short[-1][1] == "done", f"the short widget never finished: {short}"
        assert len([v for _, v in long_ if isinstance(v, int)]) > 4

        described = json.loads(
            urllib.request.urlopen(f"{base}/run", timeout=5).read().decode()
        )
        panels = {w["id"]: w for w in described["surfaces"]}
        # It did not disappear: it is still a stream on this screen, and it is
        # the one holding its result.
        assert set(panels) == {"short", "long"}
        assert panels["short"]["presence"] == "finished" and panels["short"]["step"] == 4
        assert panels["long"]["presence"] == "live" and panels["long"]["running"] is True

        # ...and a reload of the finished panel gets its RESULT back out of the
        # ring rather than an empty box.
        again = []
        follow(base, "short", 1.0, again)
        assert [v for _, v in again if isinstance(v, int)] == [0, 1, 2, 3]
        assert again[-1][1] == "done"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_a_source_that_dies_marks_its_own_stream_and_no_other():
    space = screen(
        widget("broken", breaks(), tick=0.01),
        widget("alive", ticking("alive"), tick=0.02),
    )
    base, server, thread = serve(space)
    broken, alive = [], []
    try:
        a = threading.Thread(target=follow, args=(base, "broken", 1.5, broken), daemon=True)
        b = threading.Thread(target=follow, args=(base, "alive", 1.5, alive), daemon=True)
        a.start(); b.start(); a.join(timeout=8); b.join(timeout=8)

        assert broken[-1][1] == "failed", f"the broken widget said nothing: {broken}"
        assert len([v for _, v in alive if isinstance(v, int)]) > 4

        described = json.loads(
            urllib.request.urlopen(f"{base}/run", timeout=5).read().decode()
        )
        panels = {w["id"]: w for w in described["surfaces"]}
        assert panels["broken"]["presence"] == "failed"
        assert "the source went away" in panels["broken"]["failed"]
        # Only that one. The other stream is untouched and still moving.
        assert panels["alive"]["presence"] == "live"
        assert panels["alive"]["failed"] is None
        before = panels["alive"]["step"]
        time.sleep(0.3)
        after = json.loads(
            urllib.request.urlopen(f"{base}/w/alive/state", timeout=5).read().decode()
        )["step"]
        assert after > before, "the surviving widget stopped when the other one broke"
    finally:
        server.should_exit = True
        thread.join(timeout=5)


# ------------------------------------------------------- empty, past, live


def test_a_stream_says_which_of_the_five_states_it_is_in():
    """Empty, live, holding the past, finished and failed are five facts.

    "no data yet" and "never fed" are the same picture, so the server names the
    state rather than letting the page guess from an absence.
    """
    one = widget("one", ticking("one", limit=2), tick=0.0)
    assert one.presence() == "idle"                      # declared, never fed
    assert one.describe_self()["presence"] == "idle"

    session = Session(ticking("one", limit=2))
    for step in session.run():
        one.clock.session.ring.append(step)
    assert one.presence() == "live"                      # it has values now

    # A stream that is open and silent holds the past; it does not claim to be
    # live and it does not blank. The adapter's own word decides.
    one.clock.session.adapter.status = "stalled"
    assert one.presence() == "holding"

    one.clock.session.adapter.status = "reading"
    one.clock.finished = True
    assert one.presence() == "finished"                  # the result, in place
    one.clock.failed = "RuntimeError: gone"
    assert one.presence() == "failed"
