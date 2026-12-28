"""The write door: an agent composes the screen of a Vista already running.

T-10, reinterpreted for the screen as it is now (the author changed the design
on 2026-12-28: one run-centred instrument, not a grid of arrangeable widgets).
*The agent composes the screen* therefore means it **adds to and shapes a
running Vista's run screen** -- what it watches, what a surface draws for, what
the screen is called -- and every claim below is one way that stops being true:

* a posted screen that does not reach the watcher without a reload;
* a screen that could carry values, which would let an agent draw a number no
  tool computed;
* an unknown name silently drawn as an empty panel, or quietly guessed at,
  instead of refused in a sentence;
* a stream that is mid-run and unchanged being thrown away by a post;
* a composed screen that does not survive a cold restart (A16), or one that
  something other than an explicit reset clears;
* **anything on this path starting a process** (A12, A9,
  no-mcp-tool-starts-or-supervises-a-process) -- the door is addressed, never
  spawned, and an agent that finds nothing listening starts nothing.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from vista.cli import build_parser, build_run
from vista.run import ComposeRejected, Run, composed_specs
from vista.store import Store
from vista.web import build_run_app

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "examples" / "agent-run.jsonl"
NILE = ROOT / "data" / "nile.csv"


# ------------------------------------------------------------------ fixtures


def vista(tmp_path, *extra):
    """A Vista started the only way Vista is started: from a command line."""
    return build_run(build_parser().parse_args(
        ["run", "--agent", str(RUN), "--store", str(tmp_path / "v.sqlite3"),
         "--tick", "0", *extra]
    ))


def surface(metric="line_band", **kw):
    """One stream an agent might post: a Lemma method over a recorded series."""
    return {
        "id": "analysis",
        "source": "lemma",
        "title": "the filter working",
        "kind": "data",
        "stage": "analysis",
        "tool": "lemma/kalman_filter",
        "method": "kalman_filter",
        "data": str(NILE),
        **kw,
    }


# -------------------------------------------------- the screen actually changes


def test_a_posted_screen_reaches_the_watcher_without_a_reload(tmp_path):
    """The watcher's own read of the screen changes, with nothing reloaded.

    The browser polls `/run`; this is that poll, before and after. Nothing is
    restarted between the two reads -- the same client, the same process, the
    same open connection.
    """
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        before = client.get("/run").json()
        assert [s["id"] for s in before["surfaces"]] == ["agent"]

        answer = client.post("/compose", json={
            "title": "the filings, ingested and read",
            "watch": [surface()],
        })
        assert answer.status_code == 200, answer.text
        assert answer.json()["composed"] == ["analysis"]

        after = client.get("/run").json()
        assert after["title"] == "the filings, ingested and read"
        assert [s["id"] for s in after["surfaces"]] == ["agent", "analysis"]
        drawn = next(s for s in after["surfaces"] if s["id"] == "analysis")
        assert drawn["tool"] == "lemma/kalman_filter"
        assert drawn["stage"] == "analysis"
        # ...and the stream it named is open to the page on its own door.
        assert client.get("/w/analysis/state").status_code == 200


def test_the_screen_in_force_can_be_read_back(tmp_path):
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        client.post("/compose", json={"watch": [surface()]})
        back = client.get("/compose").json()
        assert back["persisted"] is True and back["revision"] == 1
        watched = {w["id"]: w for w in back["composition"]["watch"]}
        assert set(watched) == {"agent", "analysis"}
        assert watched["analysis"]["source"] == "lemma"
        assert watched["analysis"]["data"] == str(NILE)
        # The read-back is the vocabulary it was posted in, so it re-posts.
        again = client.post("/compose", json=back["composition"])
        assert again.status_code == 200, again.text


def test_a_title_alone_is_a_composition(tmp_path):
    """Naming the screen is one of the things an agent shapes."""
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        answer = client.post("/compose", json={"title": "ingesting 2019-2024"})
        assert answer.status_code == 200
        assert client.get("/run").json()["title"] == "ingesting 2019-2024"


# --------------------------------------------------------------- the refusals


def test_an_unknown_source_is_refused_by_name_and_nothing_is_drawn(tmp_path):
    """The refusal names what was said and what exists. Nothing is invented."""
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        answer = client.post("/compose", json={
            "watch": [{"id": "guess", "source": "qanat-magic", "kind": "data"}],
        })
        assert answer.status_code == 400
        error = answer.json()["error"]
        assert "unknown source 'qanat-magic'" in error
        # ...and it says which names this build does have, so the agent can
        # act on the sentence rather than retry at random.
        assert "this build knows" in error and "qanat-progress" in error
        # No empty panel was drawn for it, and the screen is as it was.
        assert [s["id"] for s in client.get("/run").json()["surfaces"]] == ["agent"]
        assert "guess" not in run.widgets


def test_a_screen_that_carries_values_is_refused(tmp_path):
    """A1's line: a layout that could hold numbers is a way to draw a lie."""
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        answer = client.post("/compose", json={
            "watch": [surface(values=[1.0, 2.0, 3.0])],
        })
        assert answer.status_code == 400
        error = answer.json()["error"]
        assert "carries values" in error
        assert "NAMES SOURCES and never carries values" in error
        assert "analysis" not in run.widgets


@pytest.mark.parametrize("document, says", [
    ([{"source": "lemma"}], "must be a JSON object"),
    ({"layout": []}, "unknown key(s) layout"),
    ({"watch": {"source": "lemma"}}, "must be a list of streams"),
    ({"watch": ["lemma"]}, "a stream must be an object naming a source"),
    ({"watch": [{"id": "a"}]}, "no source given"),
    ({"watch": [{"source": "lemma", "colour": "red"}]}, "unknown option(s) colour"),
    ({"watch": [{"source": "lemma", "kind": "widget"}]}, "unknown kind 'widget'"),
    ({"watch": [{"source": "lemma", "tool": "kalman_filter"}]}, "as server/tool"),
    ({"title": "  "}, "title is empty"),
    ({}, "says nothing"),
    ({"replace": "yes", "title": "x"}, "replace must be true or false"),
])
def test_every_refusal_is_a_sentence_a_reader_can_act_on(tmp_path, document, says):
    run = vista(tmp_path)
    with pytest.raises(ComposeRejected, match=None) as raised:
        run.compose(document)
    assert says in str(raised.value)
    assert list(run.widgets) == ["agent"]


def test_two_streams_with_one_name_are_refused(tmp_path):
    run = vista(tmp_path)
    with pytest.raises(ComposeRejected, match="both called 'analysis'"):
        run.compose({"watch": [surface(), surface(method="detect_mean_shifts")]})


def test_a_source_that_cannot_open_is_refused_in_the_builders_own_words(tmp_path):
    """A stream naming a source that needs a project it did not give."""
    run = vista(tmp_path)
    with pytest.raises(ComposeRejected, match="needs --project"):
        run.compose({"watch": [{"id": "filings", "source": "qanat-progress"}]})
    assert list(run.widgets) == ["agent"]


# ------------------------------------------- a mid-run stream is not thrown away


def test_a_stream_mid_run_and_unchanged_keeps_its_clock(tmp_path):
    """The ux rule: a post must not restart what is already running."""
    run = vista(tmp_path)
    run.compose({"watch": [surface()]})
    standing = run.widgets["analysis"]
    clock = standing.clock
    # It is mid-run: pull a few steps so there is something to lose.
    for _ in zip(range(5), clock.session.run()):
        pass
    moved = clock.state()["step"]
    assert moved > 0

    answer = run.compose({"title": "still going", "watch": [surface()]})
    assert answer["kept"] == ["analysis"] and answer["composed"] == ["analysis"]
    assert run.widgets["analysis"] is standing
    assert run.widgets["analysis"].clock is clock
    assert clock.state()["step"] == moved
    # The agent's own stream, which the post never mentioned, is still there.
    assert list(run.widgets) == ["agent", "analysis"]


def test_a_changed_stream_is_rebuilt_and_the_old_clock_is_retired(tmp_path):
    run = vista(tmp_path)
    run.compose({"watch": [surface()]})
    first = run.widgets["analysis"]
    run.compose({"watch": [surface(method="detect_mean_shifts")]})
    assert run.widgets["analysis"] is not first
    assert run.widgets["analysis"].spec.options["method"] == "detect_mean_shifts"
    assert first in run._retired


def test_replace_drops_what_the_screen_had_and_the_default_adds_to_it(tmp_path):
    run = vista(tmp_path)
    run.compose({"watch": [surface()]})
    assert list(run.widgets) == ["agent", "analysis"]
    answer = run.compose({"replace": True, "watch": [surface()]})
    assert answer["replaced"] is True
    assert list(run.widgets) == ["analysis"]
    assert "agent" in answer["retired"]


# ------------------------------------------------------ it survives a restart


def test_a_composed_screen_comes_back_after_a_cold_restart(tmp_path):
    """A16: the screen he left is the screen he returns to, agent long gone."""
    path = tmp_path / "v.sqlite3"
    first = build_run(build_parser().parse_args(
        ["run", "--agent", str(RUN), "--store", str(path), "--tick", "0"]
    ))
    with TestClient(build_run_app(first)) as client:
        client.post("/compose", json={
            "title": "the filings, ingested and read", "watch": [surface()],
        })
    first.store.close()

    # A brand new process, told nothing by anybody: the same file, and no agent.
    again = build_run(build_parser().parse_args(
        ["run", "--store", str(path), "--tick", "0"]
    ))
    assert again.title == "the filings, ingested and read"
    assert set(again.widgets) == {"agent", "analysis"}
    assert again.widgets["analysis"].spec.tool == "lemma/kalman_filter"
    doc = again.document()
    assert [s["id"] for s in doc["surfaces"]] == ["agent", "analysis"]
    assert doc["composition"]["persisted"] is True


def test_only_an_explicit_reset_clears_the_composed_screen(tmp_path):
    path = tmp_path / "v.sqlite3"
    run = vista(tmp_path)
    assert run.store.path == path
    run.compose({"title": "mine", "watch": [surface()]})

    # A second run of the same Vista appends; it does not clear the screen.
    run.store.start_run(source="cli", label="tomorrow")
    assert composed_specs(run.store)[0] == "mine"
    # Nor does any other reset scope.
    run.reset("status")
    assert composed_specs(run.store)[0] == "mine"
    run.reset("results")
    assert composed_specs(run.store)[0] == "mine"

    # Only the one a person asks for, by name.
    run.reset("layout")
    assert composed_specs(run.store) == (None, [])
    run.store.close()
    bare = build_run(build_parser().parse_args(
        ["run", "--agent", str(RUN), "--store", str(path), "--tick", "0"]
    ))
    assert list(bare.widgets) == ["agent"]


def test_a_vista_with_no_record_says_the_screen_will_not_come_back(tmp_path):
    """Honest rather than silent: --no-store takes a screen and loses it."""
    run = build_run(build_parser().parse_args(
        ["run", "--agent", str(RUN), "--no-store", "--tick", "0"]
    ))
    answer = run.compose({"watch": [surface()]})
    assert answer["persisted"] is False
    back = run.composed()
    assert back["persisted"] is False and "--no-store" in back["why"]
    assert "analysis" in run.widgets


# --------------------------------------------------------- and it starts NOTHING
#
# A12's second half, and the hard line of
# no-mcp-tool-starts-or-supervises-a-process: the door is a plain endpoint on a
# process the author started himself. Posting a screen to it must not spawn,
# fork or exec anything at all.


SPAWNERS = (
    (subprocess, "Popen"), (subprocess, "run"), (subprocess, "call"),
    (subprocess, "check_output"), (os, "system"), (os, "fork"),
    (os, "posix_spawn"), (os, "spawnv"), (os, "execv"), (os, "execvp"),
)


@pytest.fixture
def no_process(monkeypatch):
    """Every way this interpreter can start a program, wired to an explosion."""
    started: list[str] = []

    def refuse(name):
        def trap(*args, **kw):
            started.append(f"{name}{args!r}")
            raise AssertionError(f"the write door started a process: {name}")
        return trap

    for module, name in SPAWNERS:
        if hasattr(module, name):
            monkeypatch.setattr(module, name, refuse(f"{module.__name__}.{name}"))
    import asyncio

    for name in ("create_subprocess_exec", "create_subprocess_shell"):
        monkeypatch.setattr(asyncio, name, refuse(f"asyncio.{name}"))
    return started


def test_composing_a_screen_starts_no_process(tmp_path, no_process):
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        assert client.post("/compose", json={
            "title": "watched, not started", "watch": [surface()],
        }).status_code == 200
        assert client.get("/compose").status_code == 200
        assert client.get("/run").status_code == 200
        assert client.get("/w/analysis/state").status_code == 200
    assert no_process == []
    # And the composed screen is real: a stream was built, not a program run.
    assert run.widgets["analysis"].source is not None


def test_the_write_door_path_names_no_process_api_at_all():
    """An audit, not a mock: the modules the door runs through import none.

    A monkeypatch proves this one request started nothing; this proves there is
    no line on the path that could, however it is called.
    """
    forbidden = ("subprocess", "os.system", "os.fork", "os.posix_spawn",
                 "os.exec", "os.spawn", "multiprocessing", "pty.spawn")
    for name in ("run", "web", "workspace", "store"):
        text = (ROOT / "src" / "vista" / f"{name}.py").read_text(encoding="utf-8")
        body = "\n".join(
            line for line in text.splitlines() if not line.strip().startswith("#")
        )
        for word in forbidden:
            assert word not in body, f"{name}.py mentions {word}"


# ----------------------------------------------- the agent, finding nothing there


def agent_side():
    """The example an agent actually runs, imported rather than described."""
    path = ROOT / "examples" / "compose_screen.py"
    spec = importlib.util.spec_from_file_location("compose_screen", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["compose_screen"] = module
    spec.loader.exec_module(module)
    return module


def test_an_agent_that_finds_nothing_listening_is_told_so_and_starts_nothing(
    no_process,
):
    """The other half of A12, from the agent's side of the wire."""
    import socket

    with socket.socket() as probe:          # a port with certainly nothing on it
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    side = agent_side()
    base = f"http://127.0.0.1:{port}"

    with pytest.raises(side.NothingListening) as raised:
        side.compose(base, {"title": "anybody home"})
    said = str(raised.value)
    assert "nothing is listening" in said and base in said
    # It names the command the PERSON runs, and does not run it.
    assert f"vista run --port {port}" in said
    assert no_process == []

    with pytest.raises(side.NothingListening):
        side.read(base)
    assert no_process == []


def test_the_agent_side_prints_vistas_own_refusal_rather_than_its_own(tmp_path):
    """A refused post reaches the agent as the sentence Vista wrote."""
    side = agent_side()
    run = vista(tmp_path)
    with TestClient(build_run_app(run)) as client:
        answer = client.post(
            "/compose",
            json=side.screen(str(tmp_path), "filing_tone", carry_values=True),
        )
    assert answer.status_code == 400
    assert "carries values" in answer.json()["error"]
