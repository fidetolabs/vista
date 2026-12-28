"""The claim this file exists to prove: a burst is read in full, not once.

A real harness does not write one line and wait. It writes a declaration and
several calls in a single `write`, and the operating system hands all of them to
whoever reads the pipe first. Python's buffered reader takes the lot in one read
and returns the first line; the rest are in **this** process. An adapter that
then asks `select` whether the *pipe* has anything is asking the wrong party,
gets a truthful "nothing", and declares a stall while holding the answer.

That is exactly what happened on a live instance: sixteen lines in, two read,
`calls: 0`, `status: stalled`. These tests are written against a real
`os.pipe()` and a real FIFO with **one** write per burst, because that is the
only shape in which the bug exists -- a regular file refills on every read and
cannot reproduce it.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
from pathlib import Path

from vista.adapters.agent import agent
from vista.adapters.jsonl import ENDED, STALLED, jsonl

BURST = 16          # the number of lines the author's own harness emitted
DEADLINE = 10.0     # generous: a correct reader needs milliseconds


def observation(step: int) -> str:
    return json.dumps({
        "stage": "a harness that writes in bursts",
        "step": step,
        "t": f"seq {step}",
        "values": {"observation": float(step)},
        "state": {},
    })


def agent_burst() -> list[str]:
    """One declaration and seven calls -- the shape of the live failure."""
    lines = [json.dumps({"server": "lemma", "phase": "analysis",
                         "tools": [f"tool_{i}" for i in range(7)]})]
    for i in range(7):
        lines.append(json.dumps({"server": "lemma", "tool": f"tool_{i}",
                                 "call": i, "at": "14:00:00",
                                 "status": "finished"}))
    return lines


def drain(source, seen: list, done: threading.Event) -> threading.Thread:
    def run() -> None:
        for step in source.steps():
            seen.append(step)  # noqa: PERF402
        done.set()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    return worker


def until(predicate, deadline: float = DEADLINE) -> None:
    stop = time.time() + deadline
    while not predicate() and time.time() < stop:
        time.sleep(0.01)


# ------------------------------------------------------------- the regression


def test_a_burst_down_a_pipe_in_one_write_is_read_in_full():
    """THE regression. Sixteen lines, one `write`, and the writer stays open.

    Against the unfixed adapter this reads exactly one line and then sits in
    `select` forever: the other fifteen are in Python's buffer, which the OS
    knows nothing about.
    """
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = jsonl(reader, stall_after=0.2)
    seen: list = []
    done = threading.Event()
    worker = drain(source, seen, done)

    # ONE write. This is the whole test.
    writer.write("".join(observation(i) + "\n" for i in range(BURST)))
    writer.flush()

    until(lambda: len(seen) >= BURST)
    assert len(seen) == BURST, f"read {len(seen)} of {BURST}: {source.log()}"
    assert source.lines_read == BURST
    assert [s.step for s in seen] == list(range(BURST))
    assert not done.is_set()          # the writer is still there: not ended

    writer.close()
    worker.join(timeout=DEADLINE)
    assert done.is_set() and source.status == ENDED
    reader.close()


def test_an_agent_burst_down_a_pipe_in_one_write_is_read_in_full():
    """The same failure on the adapter the author was actually watching:
    one declaration and seven calls in a single write must leave `calls: 7`,
    not `calls: 0, status: stalled`."""
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = agent(reader, stall_after=0.2)
    seen: list = []
    done = threading.Event()
    worker = drain(source, seen, done)

    lines = agent_burst()
    writer.write("".join(text + "\n" for text in lines))
    writer.flush()

    until(lambda: source.state.calls >= 7)
    assert source.lines_read == len(lines), source.log()
    assert source.state.calls == 7, source.log()
    assert not source.refused, source.refused
    assert not done.is_set()

    writer.close()
    worker.join(timeout=DEADLINE)
    assert done.is_set() and source.status == ENDED
    reader.close()


def test_a_burst_down_a_real_fifo_in_one_write_is_read_in_full(tmp_path):
    """A FIFO on disk, which is what `vista run --agent <a fifo>` opens."""
    fifo = str(tmp_path / "run.fifo")
    os.mkfifo(fifo)
    source = agent(fifo, stall_after=0.2)
    seen: list = []
    done = threading.Event()
    worker = drain(source, seen, done)

    # `open` for write unblocks the adapter's `open` for read.
    with open(fifo, "w", encoding="utf-8") as writer:
        lines = agent_burst()
        writer.write("".join(text + "\n" for text in lines))
        writer.flush()
        until(lambda: source.state.calls >= 7)
        assert source.lines_read == len(lines), source.log()
        assert source.state.calls == 7, source.log()
        assert not done.is_set()

    worker.join(timeout=DEADLINE)
    assert done.is_set() and source.status == ENDED


# ------------------------------- the guarantees the fix must not have spent


def test_a_pipe_that_is_genuinely_quiet_still_reads_stalled():
    """The distinction is the point: holding lines is not being quiet, and
    being quiet is still not being over."""
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = jsonl(reader, stall_after=0.05)
    seen: list = []
    done = threading.Event()
    worker = drain(source, seen, done)

    writer.write(observation(0) + "\n")
    writer.flush()
    until(lambda: len(seen) == 1)
    assert len(seen) == 1

    time.sleep(0.3)                  # nothing written, nothing buffered
    assert source.status == STALLED
    assert not done.is_set()

    writer.close()
    worker.join(timeout=DEADLINE)
    assert source.status == ENDED
    reader.close()


def test_a_malformed_line_inside_a_burst_is_refused_by_number_and_the_rest_arrive():
    """A bad line in the middle of one write must not take the burst with it."""
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = jsonl(reader, stall_after=0.2)
    seen: list = []
    done = threading.Event()
    worker = drain(source, seen, done)

    writer.write(observation(0) + "\n" + "oh dear\n" + observation(1) + "\n")
    writer.flush()
    until(lambda: len(seen) == 2)
    assert [s.step for s in seen] == [0, 1]
    assert source.refused == [
        {"line": 2, "error": "not JSON: Expecting value", "text": "oh dear"},
    ]

    writer.close()
    worker.join(timeout=DEADLINE)
    assert source.status == ENDED
    reader.close()


def test_a_split_line_is_waited_for_rather_than_called_a_stall():
    """Half a line is not a line. The reader must hold the fragment, keep
    waiting, and then hand over one whole line -- never half of one."""
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, "r"), os.fdopen(write_fd, "w")
    source = jsonl(reader, stall_after=0.5)
    seen: list = []
    done = threading.Event()
    worker = drain(source, seen, done)

    text = observation(0)
    writer.write(text[:12])
    writer.flush()
    time.sleep(0.1)
    assert seen == []
    writer.write(text[12:] + "\n")
    writer.flush()
    until(lambda: len(seen) == 1)
    assert len(seen) == 1 and seen[0].step == 0

    writer.close()
    worker.join(timeout=DEADLINE)
    assert source.status == ENDED
    reader.close()


def test_sources_with_no_descriptor_at_all_still_work():
    """A `StringIO` has no fd to select or read; the fallback must stand."""
    text = "\n".join(observation(i) for i in range(3)) + "\n"
    source = jsonl(io.StringIO(text), stall_after=0.05)
    steps = list(source.steps())
    assert [s.step for s in steps] == [0, 1, 2]
    assert source.status == ENDED


def test_a_regular_file_still_reads_every_line_and_ends(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text("\n".join(observation(i) for i in range(5)) + "\n")
    source = jsonl(str(path), stall_after=0.05)
    steps = list(source.steps())
    assert [s.step for s in steps] == list(range(5))
    assert source.status == ENDED
    assert source.lines_read == 5


def test_the_recorded_agent_run_still_replays_from_its_file():
    recorded = Path(__file__).resolve().parent.parent / "examples" / "agent-run.jsonl"
    source = agent(str(recorded))
    list(source.steps())
    assert source.status == ENDED
    assert source.state.calls == 7
    assert not source.refused
