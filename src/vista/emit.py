"""The other side of the pipe: a harness prints its own tool calls, in a few lines.

Vista reads two line shapes (:mod:`vista.agentrun`); **this module is the only
thing in the package that writes them**, and it is the half that lives in the
harness, not in Vista. Nothing here imports the web app, opens a port, starts a
process or supervises one -- per
``no-mcp-tool-starts-or-supervises-a-process`` the emitter is a printer, and a
screen pointed at nothing is an idle screen rather than an error.

What it is answerable for
-------------------------

* **Every field written is the caller's own.** The server it called, the tool
  it called, the order it called them in, its own clock, its own progress, its
  own error text. The emitter derives nothing and invents nothing: a progress
  number nobody gave is *absent*, not a helpful ``0``, and an agent's narration
  is never written -- only what the call did.
* **A missing reader must never break the caller's work.** A sink that does not
  exist, a FIFO with no reader, a reader that goes away mid-run: every one of
  those drops the line and counts it. The caller's exception is its own and is
  re-raised untouched; the emitter raises none of its own.
* **It never blocks.** A FIFO is opened non-blocking, so a pipe nobody reads
  costs a dropped line rather than a stalled research run.
* **One line, one flush.** A line that is still in a buffer is a call Vista
  cannot see, which defeats the whole instrument -- so each line is flushed as
  it is written.

Pure standard library, importable without starting anything.

A harness, in full::

    from vista.emit import Emitter

    emit = Emitter("/tmp/vista-run.jsonl")
    emit.declare("lemma", tools=["kalman_filter"], phase="analysis")
    with emit.call("lemma", "kalman_filter") as call:
        result = kalman_filter(values, process_variance=1469.1,
                              measurement_variance=15099.0)
        call.produced(f"lemma:kalman/{len(result['filtered_means'])}")
"""
from __future__ import annotations

import errno
import json
import os
import stat
import sys
import time
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, TextIO

__all__ = [
    "Emitter",
    "CallHandle",
    "Sink",
    "open_sink",
    "RUNNING",
    "FINISHED",
    "FAILED",
]

#: The three statuses a call line may carry. A call cannot be idle: it
#: happened. Kept here as literals rather than imported from
#: :mod:`vista.agentrun` so a harness can vendor this one file.
RUNNING = "running"
FINISHED = "finished"
FAILED = "failed"


# --------------------------------------------------------------------- sinks


class Sink:
    """Somewhere lines go, which is allowed to not be there.

    Three kinds, told apart by what it was handed: an already-open text stream,
    ``-`` for standard output, or a path -- a regular file to append to, or a
    FIFO to open non-blocking. A path whose directory does not exist is a sink
    that is simply unavailable; **nothing is created outside it and nothing is
    raised**.
    """

    def __init__(self, target: str | TextIO | None, *, retry_after: float = 0.5) -> None:
        self.target = target
        self.retry_after = float(retry_after)
        #: Lines that went nowhere, and the reason the operating system gave
        #: for the latest one. A harness that wants to know can ask.
        self.dropped = 0
        self.written = 0
        self.reason: str | None = None
        self._stream: TextIO | None = None
        self._fd: int | None = None
        self._owned = False
        self._last_try = 0.0
        if target is None:
            self.reason = "no sink was named"
        elif not isinstance(target, str):
            # An already-open stream: the caller owns it, including closing it.
            self._stream = target

    # -- naming ------------------------------------------------------------

    @property
    def name(self) -> str:
        if self.target is None:
            return "<none>"
        if isinstance(self.target, str):
            return "<stdout>" if self.target == "-" else self.target
        return getattr(self.target, "name", "<stream>") or "<stream>"

    @property
    def available(self) -> bool:
        """True when a line written right now would land somewhere."""
        if self.target is None:
            return False
        if self._stream is not None or self._fd is not None:
            return True
        return self._attach()

    # -- attaching ---------------------------------------------------------

    def _attach(self) -> bool:
        """Get hold of the sink, without waiting for anybody.

        Called lazily: a harness that emits nothing opens nothing. A failure is
        remembered with its reason and retried no more often than
        ``retry_after`` seconds, because a FIFO's reader may arrive late and an
        absent directory never will.
        """
        if self._stream is not None or self._fd is not None:
            return True
        if not isinstance(self.target, str):
            return False
        now = time.monotonic()
        if self.reason is not None and now - self._last_try < self.retry_after:
            return False
        self._last_try = now
        if self.target == "-":
            self._stream = sys.stdout
            self.reason = None
            return True
        try:
            if self._is_fifo(self.target):
                # O_NONBLOCK on the write end: no reader raises ENXIO here
                # instead of parking the caller's research run in open().
                self._fd = os.open(self.target, os.O_WRONLY | os.O_NONBLOCK)
            else:
                self._stream = open(self.target, "a", encoding="utf-8")
            self._owned = True
        except OSError as exc:
            self.reason = _why(exc)
            return False
        self.reason = None
        return True

    @staticmethod
    def _is_fifo(path: str) -> bool:
        try:
            return stat.S_ISFIFO(os.stat(path).st_mode)
        except OSError:
            return False

    # -- writing -----------------------------------------------------------

    def write(self, line: str) -> bool:
        """One line, flushed. False means it went nowhere, and nothing raised.

        The flush is not an optimisation to tune away: an unflushed line is a
        call the screen does not have.
        """
        if not self._attach():
            self.dropped += 1
            return False
        payload = line if line.endswith("\n") else line + "\n"
        try:
            if self._fd is not None:
                os.write(self._fd, payload.encode("utf-8"))
            else:
                assert self._stream is not None
                self._stream.write(payload)
                self._stream.flush()
        except (OSError, ValueError) as exc:
            # The reader went away, or the pipe is full and we will not wait on
            # it. Either way the caller's work is not ours to interrupt.
            self.reason = _why(exc)
            self._release()
            self.dropped += 1
            return False
        self.written += 1
        return True

    def _release(self) -> None:
        if self._fd is not None:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
        if self._stream is not None and self._owned:
            try:
                self._stream.close()
            except (OSError, ValueError):
                pass
        if self._owned:
            self._stream = None

    def close(self) -> None:
        """Let go of whatever this opened. A stream it was handed stays open."""
        self._release()


def _why(exc: BaseException) -> str:
    """The operating system's own words for why a line went nowhere."""
    code = getattr(exc, "errno", None)
    if code == errno.ENXIO:
        return "nothing is reading this FIFO"
    if code == errno.EAGAIN or isinstance(exc, BlockingIOError):
        return "the pipe is full and the emitter will not wait"
    if isinstance(exc, BrokenPipeError):
        return "the reader went away"
    text = str(exc)
    return text or exc.__class__.__name__


def open_sink(target: str | TextIO | None, *, retry_after: float = 0.5) -> Sink:
    """A sink from a path, a FIFO, ``-``, an open stream, or nothing at all."""
    if isinstance(target, Sink):  # type: ignore[unreachable]
        return target  # type: ignore[unreachable]
    return Sink(target, retry_after=retry_after)


# ----------------------------------------------------------------- the clock


def _local_clock() -> str:
    """This process's own local time, to the millisecond, as an ISO instant.

    A default, not a rule: ``at`` is a string and the emitter writes whatever
    the caller's clock returns. Vista reads an ISO instant and a plain
    ``14:02:11`` alike, and subtracts two of them to show a duration -- which
    is why the default carries milliseconds and an offset. A call that takes
    four milliseconds took four milliseconds, and rounding that to a whole
    second would be Vista's invention rather than the caller's measurement.
    """
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


# ------------------------------------------------------------------ emitting


class CallHandle:
    """One call in flight, and the only thing a harness holds onto.

    Obtained from :meth:`Emitter.call` or :meth:`Emitter.start`. Its ``order``
    is the position in the caller's own sequence of calls -- the emitter counts
    the caller's calls, it does not reorder, rename or retime them.
    """

    def __init__(self, emitter: "Emitter", server: str, tool: str, order: int) -> None:
        self.emitter = emitter
        self.server = server
        self.tool = tool
        self.order = order
        self.ref: str | None = None
        self.status: str | None = None

    # The three transitions, each one line.

    def progress(self, fraction: float, *, at: str | None = None,
                 ref: str | None = None) -> bool:
        """Still running, this far along -- the caller's own number."""
        return self.emitter.line(
            self.server, self.tool, self.order, RUNNING,
            at=at, progress=fraction, ref=ref if ref is not None else self.ref,
        )

    def produced(self, ref: str) -> "CallHandle":
        """Name what the call produced. Opaque: Vista hands it back, unread."""
        self.ref = ref
        return self

    def finish(self, *, progress: float | None = None, ref: str | None = None,
               at: str | None = None) -> bool:
        self.status = FINISHED
        return self.emitter.line(
            self.server, self.tool, self.order, FINISHED,
            at=at, progress=progress, ref=ref if ref is not None else self.ref,
        )

    def fail(self, error: str, *, progress: float | None = None,
             ref: str | None = None, at: str | None = None) -> bool:
        """Failed, with the reason the server gave -- not a reason we invented."""
        self.status = FAILED
        return self.emitter.line(
            self.server, self.tool, self.order, FAILED,
            at=at, progress=progress, error=error,
            ref=ref if ref is not None else self.ref,
        )

    # Used as a context manager, which is the two-line form.

    def __enter__(self) -> "CallHandle":
        return self

    def __exit__(self, kind, value, traceback) -> bool:
        if self.status is not None:
            # The caller already said how it ended; that word stands.
            return False
        if value is None:
            self.finish()
        else:
            # The exception's own text, from the server that raised it. The
            # caller's exception is re-raised untouched -- returning False.
            self.fail(_error_text(value))
        return False


def _error_text(exc: BaseException) -> str:
    """A failure in the words of whatever raised it."""
    text = str(exc).strip()
    return text or exc.__class__.__name__


class Emitter:
    """Writes the two line shapes Vista reads, one line at a time.

    ``sink`` is a path, a FIFO, ``-`` for standard output, an open text stream,
    a :class:`Sink`, or ``None`` for an emitter that writes nowhere -- which is
    what switching the instrument off looks like, and it changes no other line
    of the harness.

    ``clock`` is the caller's own clock, called with no arguments and returning
    the string that goes in ``at``. It defaults to this process's local wall
    clock; pass your own and every timestamp on the screen is yours.
    """

    def __init__(
        self,
        sink: str | TextIO | Sink | None = None,
        *,
        clock: Callable[[], str] | None = None,
        retry_after: float = 0.5,
    ) -> None:
        self.sink = sink if isinstance(sink, Sink) else open_sink(sink, retry_after=retry_after)
        self.clock = clock or _local_clock
        #: How many calls this emitter has been asked to start. The next call's
        #: ``call`` number, and nothing more clever than that.
        self.calls = 0
        self.lines = 0

    # -- the two shapes ----------------------------------------------------

    def declare(
        self,
        server: str,
        tools: Iterable[str] = (),
        phase: str | None = None,
    ) -> bool:
        """A server and the tools it offers, whether or not any has been called.

        Repeatable and additive on Vista's side. ``tools`` may be empty -- an
        honest *this server is here and I could not read its tool list* beats a
        hand-typed list that drifts.
        """
        message: dict[str, Any] = {
            "server": server,
            "tools": [str(name) for name in tools],
        }
        if phase is not None:
            message["phase"] = phase
        return self._write(message)

    def line(
        self,
        server: str,
        tool: str,
        call: int,
        status: str,
        *,
        at: str | None = None,
        progress: float | None = None,
        error: str | None = None,
        ref: str | None = None,
    ) -> bool:
        """One call line, exactly as given. The field-for-field door.

        ``at`` defaults to the caller's own clock *read at this moment*; every
        other field is written only if the caller supplied it.
        """
        message: dict[str, Any] = {
            "server": server,
            "tool": tool,
            "call": int(call),
            "status": status,
            "at": self.clock() if at is None else at,
        }
        if progress is not None:
            message["progress"] = float(progress)
        if error is not None:
            message["error"] = error
        if ref is not None:
            message["ref"] = ref
        return self._write(message)

    # -- the calls ---------------------------------------------------------

    def start(
        self,
        server: str,
        tool: str,
        *,
        call: int | None = None,
        progress: float | None = None,
        at: str | None = None,
        ref: str | None = None,
    ) -> CallHandle:
        """Say a call began, and hand back the handle that ends it.

        ``call`` is the caller's own order and may be passed; left out, it is
        the count of calls this emitter has been asked to start, which is the
        same thing for a harness that calls one tool at a time.
        """
        order = self.calls if call is None else int(call)
        self.calls = max(self.calls, order) + 1
        handle = CallHandle(self, server, tool, order)
        if ref is not None:
            handle.ref = ref
        self.line(server, tool, order, RUNNING, at=at, progress=progress, ref=ref)
        return handle

    def call(
        self,
        server: str,
        tool: str,
        *,
        order: int | None = None,
        progress: float | None = None,
        at: str | None = None,
        ref: str | None = None,
    ) -> CallHandle:
        """``with emit.call(...)``: running on the way in, finished or failed on
        the way out, and the caller's exception re-raised either way."""
        return self.start(server, tool, call=order, progress=progress, at=at, ref=ref)

    # -- plumbing ----------------------------------------------------------

    def _write(self, message: Mapping[str, Any]) -> bool:
        landed = self.sink.write(json.dumps(message, separators=(",", ":")))
        if landed:
            self.lines += 1
        return landed

    def stats(self) -> dict[str, Any]:
        """What this emitter did, for a harness that wants to say so."""
        return {
            "sink": self.sink.name,
            "available": self.sink.available,
            "lines": self.lines,
            "dropped": self.sink.dropped,
            "calls": self.calls,
            "reason": self.sink.reason,
        }

    def close(self) -> None:
        self.sink.close()

    def __enter__(self) -> "Emitter":
        return self

    def __exit__(self, kind, value, traceback) -> bool:
        self.close()
        return False
