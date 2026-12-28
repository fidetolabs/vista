"""The agent adapter: an agent's own run, as the steps Vista already draws.

What this watches is not a method and not a pipeline -- it is **the agent**:
which MCP servers it knows, which tools those servers offer, which tool it
called, in what order, when each started, how far each got, and whether it is
running, finished or failed. All of it off the emitter's own lines. *Vista
times nothing and invents no status.*

**Vista learns no agent framework.** The transport is the one in
:mod:`vista.adapters.jsonl` -- one JSON object per line on a pipe or in a file
-- so an agent harness plugs in the way any program does. The only thing this
adapter adds is the *line shape*, because an agent reports tool calls rather
than observations, and asking a harness to number steps and choose a view would
be asking it to know Vista.

The contract, in full. Two line shapes, told apart by ``tools`` versus ``tool``:

**A declaration** -- a server and what it offers, before anything is called::

    {"server": "qanat", "phase": "ingestion",
     "tools": ["<a tool it offers>", "<another>", "<a third>"]}

``server`` (required) is the MCP server's name. ``tools`` (required, possibly
empty) are the tool names it offers. ``phase`` (optional) is the emitter's own
word for where the server sits in the chain -- ingestion, analysis, charts --
which is what lets one screen hold the whole chain rather than one stage.
Declaring is repeatable and additive: a second declaration may add tools, and
never rewinds a tool that has already run.

**A call** -- one tool call, at one moment in its life::

    {"server": "qanat", "tool": "<the one it called>", "call": 3,
     "at": "14:02:11", "status": "running", "progress": 0.4,
     "ref": "<opaque: what it produced>", "error": null}

``server``, ``tool``, ``call`` and ``status`` are required. ``call`` is the
integer **order** the agent called it in, from the agent. ``status`` is one of
``running``, ``finished``, ``failed`` -- a call cannot be ``idle``, because it
happened. ``at`` is the emitter's own timestamp, ``progress`` a number in
``[0, 1]``, ``error`` the reason the emitter gave for a failure, and ``ref`` an
opaque handle to what the call produced, which Vista hands back without ever
reading it. A call is reported as many times as the harness likes -- typically
``running`` then ``finished`` or ``failed`` on the same ``call`` number.

Three things this adapter is answerable for:

* **A tool nobody has called yet is a KNOWN tool that is IDLE, not an absence.**
  A declaration emits a step per tool at ``idle``, so the declared board exists
  on the stream with no calls at all; that is what the idle screen draws.
* **A malformed line is reported with its line number and the run continues** --
  the same bargain the generic adapter makes, for the same reason.
* **A stream that ENDED is not a stream that STALLED.** An agent thinking for a
  minute and an agent that died look identical on a page.
"""
from __future__ import annotations

import json
import sys
import time
from typing import Any, Iterator, TextIO, cast

from vista.adapters.jsonl import ENDED, READING, STALLED, LineReader
from vista.agentrun import (
    FAILED,
    IDLE,
    RUNNING,
    STATUS_NUMBER,
    LineRejected,
    RunState,
    read_line,
)
from vista.step import Step

#: How a tool's state is pointed at. The engine never parses a ref; this
#: adapter made it, so this adapter is the only thing that reads it.
PREFIX = "agent:"


class agent:  # noqa: N801 - an adapter is named for what it watches
    """An agent's tool calls, read from its JSON lines.

    ``source`` is a path, or ``-`` for standard input, or an already-open text
    stream (which is how the tests hand it a pipe).
    """

    #: The run is a graph of servers and their tools with a status each, which
    #: is the view that already draws exactly that.
    view = "pipeline"

    def __init__(
        self,
        source: str | TextIO = "-",
        *,
        stall_after: float = 5.0,
        keep_notes: int = 200,
    ) -> None:
        self.source = source
        self.stall_after = float(stall_after)
        self.keep_notes = int(keep_notes)
        self.stage = "agent · run"
        self.status = READING
        self.state = RunState()
        #: Line numbers that were refused, and why. Never silently dropped.
        self.refused: list[dict[str, Any]] = []
        self.lines_read = 0
        self.steps_emitted = 0
        self.last_line_at: float | None = None
        self._notes: list[dict[str, Any]] = []

    def _name(self) -> str:
        if isinstance(self.source, str):
            return "<stdin>" if self.source == "-" else self.source
        return getattr(self.source, "name", "<stream>") or "<stream>"

    # ------------------------------------------------------------- the shape

    def shape(self) -> dict[str, Any]:
        """The board: every known server, its tools and each tool's state.

        Unlike a pipeline's graph this one *grows* -- an agent may declare a
        server halfway through a run -- so it is served on request rather than
        once. It is answerable with no calls at all, which is the whole point:
        the fixed frame of the screen is drawn from this before the agent does
        anything.
        """
        return {
            "stream": self._name(),
            "status": self.status,
            "servers": self.state.servers(),
            "calls": self.state.calls,
            "counts": self.state.counts(),
        }

    def describe(self, ref: str) -> dict[str, Any]:
        """What is known about one tool, handed back from its own ref.

        Only what the emitter said. A failed call keeps the reason it gave, so
        a failure reads as failed and not as a stall.
        """
        key = self._key(ref)
        state = self.state.get(key)
        if state is None:
            raise ValueError(f"no tool known as {key!r} on this run")
        return state.as_dict()

    def _key(self, ref: str) -> str:
        if not ref.startswith(PREFIX):
            raise ValueError(f"not an agent reference: {ref!r}")
        return ref[len(PREFIX):].split("#", 1)[0]

    # --------------------------------------------------------------- the log

    def _note(self, status: str, text: str, line: int | None = None) -> None:
        self._notes.append({
            "at": time.strftime("%H:%M:%S"),
            "line": line,
            "status": status,
            "text": text,
        })
        del self._notes[:-self.keep_notes]

    def log(self, limit: int = 40) -> dict[str, Any]:
        """What the run has done: refusals by line number, and the stream's state."""
        counts = self.state.counts()
        return {
            "lines": self._notes[-int(limit):],
            "status": self.status,
            "stream": self._name(),
            "lines_read": self.lines_read,
            "steps": self.steps_emitted,
            "refused": len(self.refused),
            "calls": self.state.calls,
            "idle": counts[IDLE],
            "running": counts[RUNNING],
            "failed": counts[FAILED],
            "quiet_seconds": (
                None if self.last_line_at is None else round(time.time() - self.last_line_at, 1)
            ),
            "held": False,
        }

    # ------------------------------------------------------------- the steps

    def _open(self) -> tuple[TextIO, bool]:
        if not isinstance(self.source, str):
            return self.source, False
        if self.source == "-":
            return sys.stdin, False
        return open(self.source, "r", encoding="utf-8"), True

    def _readable(self, stream: LineReader) -> bool:
        """True when a read will not block. False means: nothing yet.

        A blocking ``readline`` cannot tell a quiet pipe from a closed one, so
        the wait happens here instead, with a timeout. The reader is asked what
        it already holds before the OS is asked anything: a burst of lines taken
        off the pipe in one read is not a quiet agent.
        """
        return stream.wait(self.stall_after)

    def _refuse(self, number: int, why: str, text: str) -> None:
        self.refused.append({"line": number, "error": why, "text": text[:200]})
        self._note("malformed", f"line {number}: {why}", line=number)

    def _apply(self, text: str, number: int) -> list[str]:
        """One line folded into the run. Returns the tool keys that moved."""
        try:
            message = json.loads(text)
        except json.JSONDecodeError as exc:
            self._refuse(number, f"not JSON: {exc.msg}", text)
            return []
        try:
            record = read_line(message)
        except LineRejected as exc:
            self._refuse(number, str(exc), text)
            return []
        return self.state.apply(record)

    def _step(self, key: str) -> Step:
        """One tool's current state as one step, numbered by Vista alone.

        The agent numbers its CALLS; the step number is the position on Vista's
        own stream, and the two are deliberately different -- a call reported
        three times is three steps about one call.
        """
        state = self.state.get(key)
        assert state is not None  # only ever called with a key that just moved
        ref = f"{PREFIX}{key}" + ("" if state.order is None else f"#{state.order}")
        # A number the emitter did not give is null, never a helpful zero --
        # the step contract allows that, as the ping example already relies on.
        # (Its type hint says `float`; see the note in parent_changes_needed.)
        values = cast("dict[str, float]", {"progress": state.progress})
        carried = cast("dict[str, float]", {
            "status": STATUS_NUMBER[state.status],
            # `call` is None until something calls it: idle is not call 0.
            "call": None if state.order is None else float(state.order),
            "calls": float(state.calls),
            "declared": 1.0 if state.declared else 0.0,
        })
        step = Step(
            stage=self.stage,
            step=self.steps_emitted,
            # The emitter's own time, or its own word for *never called*.
            t=state.at or ("declared" if state.order is None else str(state.order)),
            item=key,
            values=values,
            state=carried,
            view=self.view,
            ref=ref,
        )
        self.steps_emitted += 1
        return step

    def steps(self) -> Iterator[Step]:
        stream, mine = self._open()
        reader = LineReader(stream)
        self.last_line_at = time.time()
        try:
            number = 0
            while True:
                if not self._readable(reader):
                    # Open, and silent. An agent thinking is NOT an agent that
                    # died: say so and keep waiting.
                    if self.status != STALLED:
                        self.status = STALLED
                        self._note(
                            STALLED,
                            f"nothing read for {self.stall_after:g}s; the run is still open",
                        )
                    continue
                line = reader.readline()
                if line == "":
                    self.status = ENDED
                    self._note(ENDED, f"the run ended after {number} lines")
                    return
                number += 1
                self.lines_read = number
                self.last_line_at = time.time()
                if self.status != READING:
                    self.status = READING
                    self._note(READING, f"reading again at line {number}")
                text = line.strip()
                if not text:
                    continue
                for key in self._apply(text, number):
                    yield self._step(key)
        finally:
            if mine:
                stream.close()
