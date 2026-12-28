"""The generic adapter: JSON lines, from a program Vista has never heard of.

This is the adapter that decides whether Vista knows no tool. Everything else
in ``adapters/`` imports a library or polls one; this one imports nothing and
polls nothing. A program in any language prints one JSON object per step on its
standard output, and Vista draws it.

Nothing here is specific to any program. The only shape it knows is the step
contract in :mod:`vista.step`, which is Vista's own.

Two things a stream must be honest about, because a watcher cannot see the
other end of a pipe:

* **A malformed line is reported with its line number and the run continues.**
  One bad line out of ten thousand must not end a watch -- but it must not
  vanish either, or the page quietly draws nine thousand nine hundred and
  ninety-nine points and calls it ten thousand. The line number is what makes
  the complaint actionable against the program that wrote it.
* **A stream that ENDED is not a stream that STALLED.** Both look identical on
  a page -- no new point -- and they mean opposite things: one is a finished
  run, the other is a program wedged or waiting. So the adapter watches for
  readable data rather than blocking blind, and says which of the two it is.
"""
from __future__ import annotations

import json
import select
import sys
import time
from typing import Any, Iterator, TextIO

from vista.step import Step, StepRejected

#: What the stream is doing, as far as the adapter can tell.
READING = "reading"      # open, and data arrived recently
STALLED = "stalled"      # open, and nothing has arrived for `stall_after`
ENDED = "ended"          # closed at the far end: the run is over


class jsonl:  # noqa: N801 - an adapter is named for what it watches
    """Steps read from a stream of JSON lines, one object per step.

    ``source`` is a path, or ``-`` for standard input, or an already-open text
    stream (which is how the tests hand it a pipe).
    """

    view = "line_band"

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
        self.stage = f"jsonl · {self._name()}"
        self.status = READING
        #: Line numbers that were refused, and why. Never silently dropped.
        self.refused: list[dict[str, Any]] = []
        self.lines_read = 0
        self.steps_emitted = 0
        self.last_line_at: float | None = None
        self._notes: list[dict[str, Any]] = []
        self._last_step: int | None = None

    def _name(self) -> str:
        if isinstance(self.source, str):
            return "<stdin>" if self.source == "-" else self.source
        return getattr(self.source, "name", "<stream>") or "<stream>"

    # ------------------------------------------------------------ the notes

    def _note(self, status: str, text: str, line: int | None = None) -> None:
        """One entry in the stream's own record, which `/log` serves.

        Text is never a view (the view rule), so what went wrong travels the
        same way Qanat's orchestrator log does: a door the page opens, not
        something squeezed into a step.
        """
        self._notes.append({
            "at": time.strftime("%H:%M:%S"),
            "line": line,
            "status": status,
            "text": text,
        })
        del self._notes[:-self.keep_notes]

    def log(self, limit: int = 40) -> dict[str, Any]:
        """What the stream has done: refusals by line number, and its state."""
        return {
            "lines": self._notes[-int(limit):],
            "status": self.status,
            "stream": self._name(),
            "lines_read": self.lines_read,
            "steps": self.steps_emitted,
            "refused": len(self.refused),
            # The distinction, in one word the page can print, plus the seconds
            # that justify it. "quiet for 31s" and "ended" are different facts.
            "quiet_seconds": (
                None if self.last_line_at is None else round(time.time() - self.last_line_at, 1)
            ),
            "held": False,
        }

    # ------------------------------------------------------------ the steps

    def _open(self) -> tuple[TextIO, bool]:
        if not isinstance(self.source, str):
            return self.source, False
        if self.source == "-":
            return sys.stdin, False
        return open(self.source, "r", encoding="utf-8"), True

    def _readable(self, stream: TextIO) -> bool:
        """True when a read will not block. False means: nothing yet.

        A blocking ``readline`` cannot tell a quiet pipe from a closed one, so
        the wait happens here instead, with a timeout.
        """
        try:
            ready, _, _ = select.select([stream], [], [], self.stall_after)
        except (OSError, ValueError):
            # Not selectable -- a regular file on some platforms, or a stream
            # already closed. Read it and let EOF answer.
            return True
        return bool(ready)

    def _parse(self, text: str, number: int) -> Step | None:
        """One line into one step, or a refusal carrying its line number."""
        try:
            message = json.loads(text)
        except json.JSONDecodeError as exc:
            return self._refuse(number, f"not JSON: {exc.msg}", text)
        try:
            step = Step.from_message(message)
        except StepRejected as exc:
            return self._refuse(number, str(exc), text)
        if self._last_step is not None and step.step <= self._last_step:
            # The ring refuses a step number that did not increase, and it is
            # right to -- but a foreign program's numbering must not be able to
            # kill the watch. Refused here, with its line number, like any other
            # bad line.
            return self._refuse(
                number,
                f"step numbers must increase: {step.step} followed {self._last_step}",
                text,
            )
        self._last_step = step.step
        return step

    def _refuse(self, number: int, why: str, text: str) -> None:
        self.refused.append({"line": number, "error": why, "text": text[:200]})
        self._note("malformed", f"line {number}: {why}", line=number)

    def steps(self) -> Iterator[Step]:
        stream, mine = self._open()
        self.last_line_at = time.time()
        try:
            number = 0
            while True:
                if not self._readable(stream):
                    # Open, and silent. NOT over: say so and keep waiting.
                    if self.status != STALLED:
                        self.status = STALLED
                        self._note(
                            STALLED,
                            f"nothing read for {self.stall_after:g}s; the stream is still open",
                        )
                    continue
                line = stream.readline()
                if line == "":
                    self.status = ENDED
                    self._note(ENDED, f"the stream ended after {number} lines")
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
                step = self._parse(text, number)
                if step is None:
                    continue          # reported, and the run goes on
                # The program names its own stage and chooses its own view;
                # Vista adopts them rather than labelling the stream itself.
                self.stage = step.stage
                self.view = step.view
                self.steps_emitted += 1
                yield step
        finally:
            if mine:
                stream.close()
