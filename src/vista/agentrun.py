"""An agent's run as state: the servers, their tools, and the calls made on them.

Pure. Nothing here opens a stream, reads a clock or imports an agent
framework -- it folds already-parsed lines into *what is known right now*, so
the same state can be tested without a pipe and served without a run.

The thing this module exists to keep straight:

* **A tool nobody has called yet is a KNOWN tool that is IDLE, not an absence.**
  A declaration puts a server's tools on the board at ``idle``; a call changes
  one of them. That is why :class:`RunState` can be asked for its tools before a
  single call has happened, which is what an idle screen is built from.
* **Vista times nothing and invents no status.** Every timestamp, every
  percentage and every failure reason here came off the emitter's own line. A
  tool with no reported progress carries ``None``, never a helpful ``0``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

#: What one tool is doing. ``idle`` is Vista's word for *declared, never
#: called*; the other three are the emitter's own and are never inferred.
IDLE = "idle"
RUNNING = "running"
FINISHED = "finished"
FAILED = "failed"

#: The only statuses a *call* line may carry. A call cannot be idle: it
#: happened.
CALL_STATUSES = (RUNNING, FINISHED, FAILED)

#: What a status means as a number, because a step's ``state`` carries numbers.
#: The same scale the pipeline view already reads: negative is a failure,
#: 2 is in flight.
STATUS_NUMBER = {IDLE: 0.0, FINISHED: 1.0, FAILED: -1.0, RUNNING: 2.0}


class LineRejected(ValueError):
    """A line that cannot be read, refused at the boundary rather than later."""


#: The two line shapes, and every field each one may carry. An unknown field is
#: refused rather than ignored: a typo'd ``porgress`` that is silently dropped
#: draws a call that never moves.
DECLARATION_FIELDS = {"server", "tools", "phase"}
CALL_FIELDS = {"server", "tool", "call", "status", "at", "progress", "error",
               "ref", "made", "asked", "said"}


@dataclass(frozen=True)
class Declaration:
    """A server and the tools it offers, whether or not any has been called."""

    server: str
    tools: tuple[str, ...] = ()
    #: Where in the chain the emitter puts this server -- ingestion, analysis,
    #: charts. The emitter's own word; Vista neither checks nor invents it, and
    #: it is what lets one screen hold the whole chain instead of one stage.
    phase: str | None = None


@dataclass(frozen=True)
class Call:
    """One tool call, as the emitter reported it at this moment."""

    server: str
    tool: str
    order: int
    status: str
    at: str | None = None
    progress: float | None = None
    error: str | None = None
    ref: str | None = None
    #: Everything this call made, as addresses. ``ref`` held exactly one
    #: opaque string, so a call that wrote a chart AND a result had nowhere to
    #: put the second -- and the record's whole claim is that it says what the
    #: agent did. The call states WHAT it made; the owner of each thing states
    #: what that thing is and where it lives, because Vista borrows content
    #: and never holds it.
    made: tuple[str, ...] = ()
    #: What the caller sent, and what the tool sent back -- the two halves of a
    #: call that the contract could not carry until an emitter had them in
    #: hand. A batch harness watches a call from outside and knows neither; an
    #: emitter that IS the caller (Vista's own chat agent, which calls the
    #: reader's MCP servers) holds both, and a record of a call that cannot say
    #: what was asked or what came back is a record of the fact that something
    #: happened. Both are opaque: whatever the tool wrote, kept whole, never
    #: summarised and never parsed for meaning.
    asked: Any | None = None
    said: Any | None = None


def read_line(message: Any) -> Declaration | Call:
    """One decoded JSON object into a declaration or a call.

    Which of the two it is comes from the object itself: ``tools`` (plural)
    declares, ``tool`` (singular) calls. Nothing is guessed from the shape of
    the rest.
    """
    if not isinstance(message, dict):
        raise LineRejected(f"a line must be an object, got {type(message).__name__}")
    if "tools" in message and "tool" in message:
        raise LineRejected(
            "a line declares tools or reports one call, not both: "
            "drop 'tool' to declare, or 'tools' to report a call"
        )
    if "tools" in message:
        return _declaration(message)
    if "tool" in message:
        return _call(message)
    raise LineRejected("a line needs 'tools' (a declaration) or 'tool' (a call)")


def _server(message: dict) -> str:
    server = message.get("server")
    if not isinstance(server, str) or not server.strip():
        raise LineRejected("a line needs 'server', the MCP server it was called on")
    return server


def _unknown(message: dict, allowed: set[str], kind: str) -> None:
    unknown = set(message) - allowed
    if unknown:
        raise LineRejected(
            f"unknown field(s) on a {kind}: {', '.join(sorted(unknown))}"
        )


def _declaration(message: dict) -> Declaration:
    _unknown(message, DECLARATION_FIELDS, "declaration")
    tools = message.get("tools") or []
    if not isinstance(tools, (list, tuple)):
        raise LineRejected(f"'tools' must be a list, got {type(tools).__name__}")
    for name in tools:
        if not isinstance(name, str) or not name.strip():
            raise LineRejected(f"every tool name must be a non-empty string, got {name!r}")
    phase = message.get("phase")
    if phase is not None and not isinstance(phase, str):
        raise LineRejected(f"'phase' must be a string, got {type(phase).__name__}")
    return Declaration(server=_server(message), tools=tuple(tools), phase=phase)


def _call(message: dict) -> Call:
    _unknown(message, CALL_FIELDS, "call")
    tool = message.get("tool")
    if not isinstance(tool, str) or not tool.strip():
        raise LineRejected("a call needs 'tool', the name of the tool that was called")
    status = message.get("status")
    if status not in CALL_STATUSES:
        raise LineRejected(
            f"a call's 'status' must be one of {', '.join(CALL_STATUSES)}; got {status!r}"
        )
    order = message.get("call")
    if isinstance(order, bool) or not isinstance(order, int):
        raise LineRejected("a call needs 'call', the integer order it was called in")
    if order < 0:
        raise LineRejected(f"'call' must be nonnegative, got {order}")
    progress = message.get("progress")
    if progress is not None:
        if isinstance(progress, bool) or not isinstance(progress, (int, float)):
            raise LineRejected(
                f"'progress' must be a number between 0 and 1, got {type(progress).__name__}"
            )
        if not 0.0 <= float(progress) <= 1.0:
            raise LineRejected(f"'progress' must be between 0 and 1, got {progress}")
        progress = float(progress)
    error = message.get("error")
    if error is not None and not isinstance(error, str):
        raise LineRejected(f"'error' must be a string, got {type(error).__name__}")
    at = message.get("at")
    if at is not None and not isinstance(at, str):
        raise LineRejected(f"'at' must be a string, got {type(at).__name__}")
    ref = message.get("ref")
    if ref is not None and not isinstance(ref, str):
        raise LineRejected(f"'ref' must be a string, got {type(ref).__name__}")
    made = message.get("made")
    if made is None:
        made = ()
    else:
        if isinstance(made, str) or not isinstance(made, (list, tuple)):
            raise LineRejected(
                "'made' is a list of addresses of the things this call made; "
                f"got {type(made).__name__}"
            )
        for one in made:
            if not isinstance(one, str) or not one.strip():
                raise LineRejected("every entry in 'made' must be a nonempty string")
        made = tuple(dict.fromkeys(str(one).strip() for one in made))
    # `asked` and `said` are whatever the caller and the tool wrote. Nothing is
    # checked about their shape beyond JSON's own -- a tool returning a string,
    # a list of content blocks or a structured object is all one fact, and a
    # check here would be Vista deciding what a tool is allowed to answer.
    return Call(
        server=_server(message),
        tool=tool,
        order=order,
        status=status,
        at=at,
        progress=progress,
        error=error,
        ref=ref,
        made=made,
        asked=message.get("asked"),
        said=message.get("said"),
    )


@dataclass
class ToolState:
    """One tool on one server, and the last thing known about it."""

    server: str
    tool: str
    #: Did a declaration put it on the board, or did Vista only learn of it
    #: because something called it? Both are known tools; only one was promised.
    declared: bool = False
    status: str = IDLE
    #: The order of the latest call on it. ``None`` until it is called -- which
    #: is the difference between idle and nothing.
    order: int | None = None
    at: str | None = None
    progress: float | None = None
    error: str | None = None
    ref: str | None = None
    calls: int = 0

    @property
    def key(self) -> str:
        return f"{self.server}/{self.tool}"

    def mark(self) -> tuple:
        """What a watcher would see. Change detection compares these."""
        return (self.declared, self.status, self.order, self.at,
                self.progress, self.error, self.ref, self.calls)

    def as_dict(self) -> dict[str, Any]:
        return {
            "server": self.server,
            "tool": self.tool,
            "declared": self.declared,
            "status": self.status,
            "call": self.order,
            "at": self.at,
            "progress": self.progress,
            "error": self.error,
            "ref": self.ref,
            "calls": self.calls,
        }


class RunState:
    """Everything known about one agent run, folded from its lines.

    Insertion-ordered throughout: servers in the order they became known, tools
    in the order they were declared, so the board does not reshuffle itself
    under a reader.
    """

    def __init__(self) -> None:
        self._servers: dict[str, str | None] = {}      # server -> phase
        self._tools: dict[str, ToolState] = {}         # "server/tool" -> state
        self.calls = 0

    # ------------------------------------------------------------- folding

    def declare(self, declaration: Declaration) -> list[str]:
        """Put a server and its tools on the board. Returns the keys that moved.

        **This is the idle half of the source.** Remove it and a tool nobody has
        called yet stops existing, which is exactly the absence the ticket
        refuses: the idle screen would have nothing to draw.
        """
        changed: list[str] = []
        if declaration.server not in self._servers:
            self._servers[declaration.server] = declaration.phase
        elif declaration.phase is not None:
            self._servers[declaration.server] = declaration.phase
        for name in declaration.tools:
            key = f"{declaration.server}/{name}"
            state = self._tools.get(key)
            if state is None:
                state = ToolState(server=declaration.server, tool=name, declared=True)
                self._tools[key] = state
                changed.append(key)
                continue
            # Already known because something called it first. Declaring it now
            # does not rewind its status; it only promises it exists.
            before = state.mark()
            state.declared = True
            if state.mark() != before:
                changed.append(key)
        return changed

    def record(self, call: Call) -> list[str]:
        """Apply one call event. Returns the keys that moved."""
        key = f"{call.server}/{call.tool}"
        state = self._tools.get(key)
        if state is None:
            # Called without ever being declared. It is known NOW, by having
            # happened -- refusing it would hide real work.
            state = ToolState(server=call.server, tool=call.tool, declared=False)
            self._tools[key] = state
        self._servers.setdefault(call.server, None)
        before = state.mark()
        first_sight = call.order != state.order
        state.status = call.status
        state.order = call.order
        if call.at is not None:
            state.at = call.at
        # Progress and the reason are the emitter's; absent means unchanged,
        # not zero. A failure's reason survives the step that reported it.
        if call.progress is not None:
            state.progress = call.progress
        if call.error is not None:
            state.error = call.error
        if call.ref is not None:
            state.ref = call.ref
        if first_sight:
            state.calls += 1
            self.calls += 1
        after = state.mark()
        return [key] if after != before else []

    def apply(self, record: Declaration | Call) -> list[str]:
        if isinstance(record, Declaration):
            return self.declare(record)
        return self.record(record)

    # ------------------------------------------------------------- reading

    def get(self, key: str) -> ToolState | None:
        return self._tools.get(key)

    def tools(self) -> list[ToolState]:
        return list(self._tools.values())

    def idle(self) -> list[ToolState]:
        """The known tools nobody has called. The idle screen, in one call."""
        return [t for t in self._tools.values() if t.status == IDLE]

    def servers(self) -> list[dict[str, Any]]:
        """The board: every known server, its phase, and all of its tools."""
        out = []
        for server, phase in self._servers.items():
            tools = [t.as_dict() for t in self._tools.values() if t.server == server]
            out.append({
                "server": server,
                "phase": phase,
                "tools": tools,
                "idle": sum(1 for t in tools if t["status"] == IDLE),
                "running": sum(1 for t in tools if t["status"] == RUNNING),
                "failed": sum(1 for t in tools if t["status"] == FAILED),
            })
        return out

    def counts(self) -> dict[str, int]:
        counted = {IDLE: 0, RUNNING: 0, FINISHED: 0, FAILED: 0}
        for state in self._tools.values():
            counted[state.status] = counted.get(state.status, 0) + 1
        return counted
