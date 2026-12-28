"""The claim this file exists to prove: Vista needs no code to watch a program.

The adapter under test imports nothing but the step contract. The third program
here is **ping** -- BSD/Apple's, installed with the operating system, written by
people who have never heard of Vista -- and the only thing between it and the
page is an awk script in `examples/`, which is the *other* side of the pipe.

Two guards get their own tests because both of them are invisible when they are
removed: a malformed line that is silently dropped still leaves a plausible
plot, and a stalled stream drawn as a finished one still looks finished.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from vista.adapters.jsonl import ENDED, READING, STALLED, jsonl
from vista.cli import build_parser, build_source
from vista.session import Session

AWK = Path(__file__).resolve().parent.parent / "examples" / "ping-to-steps.awk"


def line(step: int, observation: float, **kw) -> str:
    message = {
        "stage": "a program vista never heard of",
        "step": step,
        "t": f"seq {step}",
        "values": {"observation": observation},
        "state": {},
    }
    message.update(kw)
    return json.dumps(message)


def stream_of(*lines: str) -> jsonl:
    return jsonl(io.StringIO("\n".join(lines) + "\n"), stall_after=0.05)


# ------------------------------------------------------------- the fidelity


def test_the_numbers_drawn_are_the_numbers_the_program_printed():
    source = stream_of(line(0, 3.767), line(1, 10.265), line(2, 9.837))
    steps = list(Session(source).run())
    assert [s.step for s in steps] == [0, 1, 2]
    assert [s.values["observation"] for s in steps] == [3.767, 10.265, 9.837]
    assert [s.t for s in steps] == ["seq 0", "seq 1", "seq 2"]


def test_the_program_names_its_own_stage_and_picks_its_own_view():
    source = stream_of(line(0, 1.0, stage="ping", view="segments"))
    steps = list(Session(source).run())
    assert steps[0].stage == "ping" and steps[0].view == "segments"
    # The adapter adopts them, so the page's heading is the program's word for
    # what it is doing and not Vista's guess at it.
    assert source.stage == "ping" and source.view == "segments"


def test_a_file_of_json_lines_is_read_the_same_way_a_pipe_is(tmp_path):
    path = tmp_path / "steps.jsonl"
    path.write_text("\n".join(line(n, float(n)) for n in range(5)) + "\n")
    steps = list(Session(jsonl(str(path))).run())
    assert [s.step for s in steps] == [0, 1, 2, 3, 4]
    assert jsonl(str(path)).log()["stream"].endswith("steps.jsonl")


# -------------------------------------------------------- the malformed line


def test_a_malformed_line_is_reported_with_its_line_number_and_the_run_goes_on():
    source = stream_of(
        line(0, 1.0),
        "{not json at all",
        line(1, 2.0),
        '{"step": 2}',                       # no stage: refused at the boundary
        line(3, 4.0),
    )
    steps = list(Session(source).run())

    # Every good line still drew, which is the "run continues" half.
    assert [s.step for s in steps] == [0, 1, 3]
    # And the bad ones are named by LINE NUMBER, which is the half that makes
    # the complaint actionable against the program that wrote them.
    assert [bad["line"] for bad in source.refused] == [2, 4]
    assert "not JSON" in source.refused[0]["error"]
    assert "stage" in source.refused[1]["error"]
    assert source.log()["refused"] == 2
    assert any("line 2" in entry["text"] for entry in source.log()["lines"])


def test_a_step_number_that_did_not_increase_is_refused_and_not_fatal():
    """The ring refuses a repeated step number -- correctly. But a foreign
    program's numbering must not be able to kill the watch, so it is refused
    here with its line number like any other bad line."""
    source = stream_of(line(0, 1.0), line(0, 2.0), line(1, 3.0))
    steps = list(Session(source).run())
    assert [s.step for s in steps] == [0, 1]
    assert source.refused[0]["line"] == 2
    assert "must increase" in source.refused[0]["error"]


def test_every_refusal_keeps_the_offending_text_so_it_can_be_shown():
    source = stream_of(line(0, 1.0), "oh dear")
    list(Session(source).run())
    assert source.refused[0]["text"] == "oh dear"


# ------------------------------------------------------- ended versus stalled


def test_a_stream_that_ended_says_ended():
    source = stream_of(line(0, 1.0), line(1, 2.0))
    list(Session(source).run())
    assert source.status == ENDED
    assert source.log()["status"] == ENDED


def test_a_stream_that_stalled_is_not_a_stream_that_ended():
    """The distinction this adapter exists to keep.

    Both look identical on a page -- no new point -- and they mean opposite
    things. So: a pipe nobody writes to for a while must read as STALLED and
    still be open, and must become ENDED only when the far end actually closes.
    """
    read_fd, write_fd = os.pipe()
    reader = os.fdopen(read_fd, "r")
    writer = os.fdopen(write_fd, "w")
    source = jsonl(reader, stall_after=0.05)
    seen = []
    done = threading.Event()

    def drain():
        # One at a time on purpose: the test needs to see steps arrive while
        # the stream is still open, which a list copy would not show.
        for step in source.steps():
            seen.append(step)  # noqa: PERF402
        done.set()

    worker = threading.Thread(target=drain, daemon=True)
    worker.start()

    writer.write(line(0, 1.0) + "\n")
    writer.flush()
    deadline = time.time() + 5
    while not seen and time.time() < deadline:
        time.sleep(0.01)
    assert len(seen) == 1

    # Nothing written for several stall windows: open, quiet, NOT over.
    time.sleep(0.3)
    assert source.status == STALLED
    assert not done.is_set()
    quiet = source.log()["quiet_seconds"]
    assert quiet is not None and quiet > 0

    # Writing again is not an error and not a restart: it is reading again.
    writer.write(line(1, 2.0) + "\n")
    writer.flush()
    deadline = time.time() + 5
    while len(seen) < 2 and time.time() < deadline:
        time.sleep(0.01)
    assert len(seen) == 2
    assert source.status == READING

    # Only closing the far end ends it.
    writer.close()
    worker.join(timeout=5)
    assert done.is_set()
    assert source.status == ENDED
    reader.close()
    statuses = [entry["status"] for entry in source.log()["lines"]]
    assert STALLED in statuses and ENDED in statuses


# ------------------------------------------------------------- the interface


def test_the_cli_builds_this_adapter_from_source_jsonl_and_a_dash():
    args = build_parser().parse_args(["serve", "--source", "jsonl", "-"])
    assert args.stream == "-"
    source = build_source(args)
    assert isinstance(source, jsonl)
    assert source.log()["stream"] == "<stdin>"


def test_the_cli_refuses_source_jsonl_without_a_stream():
    args = build_parser().parse_args(["serve", "--source", "jsonl"])
    with pytest.raises(SystemExit):
        build_source(args)


def test_the_existing_sources_still_parse_with_a_positional_added():
    args = build_parser().parse_args(["serve", "--data", "data/nile.csv"])
    assert args.source == "lemma" and args.stream is None


# ------------------------------------------------------- the third program


@pytest.mark.skipif(shutil.which("ping") is None, reason="no ping on this machine")
def test_a_third_program_is_watched_end_to_end_with_nothing_added_to_vista(tmp_path):
    """ping -> awk -> the adapter. Nothing in src/vista knows ping exists.

    Loopback, so this needs no network and no name resolution; the round-trip
    times are still ping's own measurements and not Vista's idea of them.
    """
    raw = subprocess.run(
        ["ping", "-c", "4", "127.0.0.1"], capture_output=True, text=True, timeout=60, check=False,
    )
    if raw.returncode != 0 or "time=" not in raw.stdout:
        pytest.skip(f"ping produced nothing here: {raw.stderr.strip()[:120]}")

    translated = subprocess.run(
        ["awk", "-f", str(AWK)], input=raw.stdout, capture_output=True, text=True, timeout=60,
        check=False,
    )
    path = tmp_path / "ping.jsonl"
    path.write_text(translated.stdout)
    source = jsonl(str(path))
    steps = list(Session(source).run())

    assert len(steps) >= 2
    assert source.status == ENDED
    assert not source.refused, source.refused
    assert all(step.stage == "ping" for step in steps)

    # The drawn number is the one PING printed, read off ping's own output
    # here rather than through the same awk script the adapter was fed -- a
    # comparison of a thing with itself is not evidence.
    printed = [
        float(piece.split("=", 1)[1])
        for row in raw.stdout.splitlines()
        for piece in row.split()
        if piece.startswith("time=")
    ]
    assert [step.values["observation"] for step in steps] == printed
