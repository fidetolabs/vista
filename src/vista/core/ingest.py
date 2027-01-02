"""The ingest edge: the only code in Vista that knows what a line looks like.

Two halves, and the separation is the point:

* a **transport** knows bytes and lines and nothing else. It is
  :class:`vista.adapters.jsonl.LineReader`, reused rather than rewritten,
  because the buffered-burst failure it exists to prevent -- sixteen lines
  written into a FIFO in one write, two of them read -- must not be solved
  twice;
* an **adapter** knows one source's line shape and turns it into
  :class:`~vista.core.record.Event` objects.

What an adapter may not do, and what every test here is really checking:
**it derives nothing.** No status is inferred, no duration subtracted, no
progress defaulted to zero, no total counted. It renames the source's words
into fields and mints addresses from them. Everything else in Vista is a fold
over what this edge wrote, so a derivation made here cannot be undone later --
it simply becomes a fact nobody said.

A line it cannot read is **dropped and counted, with its number and the
reason**, never swallowed: a malformed line that vanishes looks exactly like an
agent that stopped calling tools.

One carve-out, stated rather than hidden: **a run is Vista's own notion**, so
``vista:run/<name>`` is the single address Vista may name itself. The name
comes from the operator when there is one, and the run event says which --
``named_by: operator`` or ``named_by: vista`` -- so a reader can always tell.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, TextIO

from vista.adapters.jsonl import LineReader
from vista.agentrun import Call, Declaration, LineRejected, read_line
from vista.core.address import Address, AddressRefused, is_address, mint, parse
from vista.core.record import PRODUCED, RAN, READ, Event, Record

#: What a source is called when it did not name itself. The agent contract
#: names a server on every line, so this is only reached by a line shape that
#: carries no name at all.
UNNAMED = "unnamed"


def run_address(name: str | None = None) -> tuple[Address, str]:
    """The address for one run, and who named it.

    Returns ``(address, named_by)``. When the operator gave no name, Vista
    makes one from its own clock and a short random tail -- the one identifier
    it is allowed to invent, because a *run* is Vista's own grouping and no
    emitter has an opinion about where one ends.
    """
    if name and str(name).strip():
        return mint("run", run=str(name).strip()), "operator"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    return mint("run", run=f"{stamp}-{uuid.uuid4().hex[:6]}"), "vista"


# --------------------------------------------------------------- the adapter


def agent_events(obj: Any, run: Address) -> list[Event]:
    """One line of the agent contract, as events.

    The contract is :mod:`vista.agentrun`'s and is not restated here: ``tools``
    (plural) declares a server, ``tool`` (singular) reports a call. What this
    function adds is the addressing -- and nothing else.

    A declaration becomes one event for the server and **one event per tool**,
    which is what puts a declared-but-uncalled tool on the board as an idle
    row rather than as an absence.

    A call becomes one event per report, carrying the emitter's own status,
    clock, progress and error text. Its ``ref`` is opaque by contract: when it
    happens to read as an address, it is also recorded as a ``produced`` edge,
    and when it does not it stays a field. Vista does not parse it further.
    """
    line = read_line(obj)
    if isinstance(line, Declaration):
        server = mint("server", server=line.server)
        fields: dict[str, Any] = {"server": line.server, "tools": list(line.tools)}
        if line.phase is not None:
            fields["phase"] = line.phase
        fields = fields | {"title": f"{line.server} \u00b7 server"}
        events = [Event(line.server, server, "declared", fields)]
        for tool in line.tools:
            events.append(
                Event(
                    line.server,
                    mint("tool", server=line.server, tool=tool),
                    "declared",
                    {"server": line.server, "tool": tool}
                    | ({"phase": line.phase} if line.phase is not None else {}),
                )
            )
        return events

    call = mint(
        "call", run=run.parts[0], server=line.server, tool=line.tool, call=line.order
    )
    fields = {
        "run": run.parts[0],
        "server": line.server,
        "tool": line.tool,
        "order": line.order,
        "status": line.status,
        # A sentence instead of a serial number, composed from what the line
        # itself said. `title` is the one field every kind carries, because a
        # page may not build a label out of an address.
        "title": f"{line.tool} \u00b7 call {line.order} \u00b7 {line.server}",
    }
    # Absent means absent. A progress nobody reported is not a zero, and an
    # error nobody reported is not an empty string.
    if line.progress is not None:
        fields["progress"] = line.progress
    if line.error is not None:
        fields["error"] = line.error
    if line.ref is not None:
        fields["ref"] = line.ref
    if line.made:
        fields["made"] = list(line.made)
    # The caller's own arguments and the tool's own answer, carried through
    # untouched. `None` is absent here as everywhere: a tool that returned
    # nothing and a tool nobody asked are different facts.
    if line.asked is not None:
        fields["asked"] = line.asked
    if line.said is not None:
        fields["said"] = line.said

    relations: list[tuple[str, str]] = []
    # `ref` and `made` are read the same way, because they say the same kind of
    # thing: an address the call touched. `ref` holds one and is kept for every
    # emitter already written against it; `made` holds as many as the call
    # actually made, which is the point -- a call that wrote a chart and a
    # result had nowhere to put the second one.
    for stated in ((line.ref,) if line.ref is not None else ()) + tuple(line.made):
        if not is_address(stated):
            continue
        # Reading a filing is not making one. The kind decides, because the
        # emitter did not say which way round it was.
        edge = READ if parse(stated).kind in ("filing", "section", "table") else PRODUCED
        if (edge, stated) not in relations:
            relations.append((edge, stated))

    # A run and its calls were connected by nothing but the shape of their
    # addresses, so a run's page read "connected to 0" while sixteen calls
    # carried its name -- and a page is not allowed to take an address apart to
    # notice that. The adapter is the one that knows both, so the adapter says
    # it. Vista's own clock is right here: this is Vista's statement about its
    # own run, not the emitter's, and the emitter sent no time for it.
    return [
        Event("vista", str(run), "ran",
              {"run": run.parts[0], "title": f"run {run.parts[0]}"},
              ((RAN, str(call)),)),
        Event(line.server, call, line.status, fields, tuple(relations), at=line.at),
    ]


#: Every adapter, by the name an operator uses for it. One entry today; a
#: second source adds an entry here and changes nothing else in Vista.
ADAPTERS: dict[str, Callable[[Any, Address], list[Event]]] = {
    "agent": agent_events,
}


# ----------------------------------------------------------------- the edge


class Ingest:
    """One stream of lines into one record.

    Holds the counters a live check reads -- ``lines_read``, ``events_written``
    and ``refused`` -- because a check that cannot compare *lines in* against
    *events out* cannot tell a quiet agent from a broken pipe.
    """

    def __init__(
        self,
        record: Record,
        *,
        run: str | None = None,
        adapter: str = "agent",
        keep_refused: int = 200,
        named_by: str | None = None,
        about: dict[str, Any] | None = None,
    ) -> None:
        if adapter not in ADAPTERS:
            raise KeyError(f"no adapter {adapter!r}; Vista has {', '.join(ADAPTERS)}")
        self.record = record
        self.adapter = adapter
        self._read = ADAPTERS[adapter]
        self.run, minted_by = run_address(run)
        self.lines_read = 0
        self.events_written = 0
        #: Statements Vista made about its own run, so it makes each once.
        self._said: set[tuple[Any, ...]] = set()
        self.keep_refused = int(keep_refused)
        #: Line numbers that were refused, and why. Never silently dropped.
        self.refused: list[dict[str, Any]] = []
        self.record.append(
            Event(
                "vista",
                self.run,
                "run",
                # **Who named this run, and what kind of run it is.** The two
                # stated words were `operator` and `vista`, which were the only
                # two answers while every run was a batch somebody started. A
                # reading session is a third: Vista's own chat names the run
                # after the session a reader is sitting in, so a reader asking
                # *did I cause this or did a batch* has to be able to read the
                # answer rather than infer it from the shape of a name -- and
                # inferring it would be taking an address apart. The caller
                # states it; nothing here guesses.
                {"named_by": named_by or minted_by, "adapter": adapter}
                | dict(about or {}),
            )
        )

    # -- one line ----------------------------------------------------------

    def feed(self, text: str) -> list[int]:
        """Read one line and record what it said. Returns the ``seq`` written.

        An unreadable line costs a counted refusal and an empty list; it never
        raises at the caller, because the caller is a pipe and a pipe cannot
        handle an exception.
        """
        self.lines_read += 1
        stripped = text.strip()
        if not stripped:
            return []
        try:
            obj = json.loads(stripped)
        except ValueError as exc:
            return self._refuse(f"not JSON: {exc}", stripped)
        try:
            events = self._read(obj, self.run)
        except (LineRejected, AddressRefused, ValueError) as exc:
            return self._refuse(str(exc), stripped)

        written = []
        for event in events:
            # Vista's own statement about its own run is stated ONCE. The
            # adapter is a pure function of one line and so repeats "this run
            # ran this call" on every status change of that call; the edge is
            # already in the record and restating it would put four identical
            # rows in the log for one call that reported four times.
            if event.source == "vista":
                mark = (event.subject, event.kind, event.relations)
                if mark in self._said:
                    continue
                self._said.add(mark)
            written.append(self.record.append(event))
        self.events_written += len(written)
        return written

    def _refuse(self, reason: str, text: str) -> list[int]:
        note = {"line": self.lines_read, "reason": reason, "text": text[:200]}
        self.refused.append(note)
        del self.refused[: max(0, len(self.refused) - self.keep_refused)]
        return []

    # -- a whole stream ----------------------------------------------------

    def pump(self, stream: TextIO, *, timeout: float = 0.2) -> Iterator[int]:
        """Every line on ``stream`` until it ends, yielding each ``seq``.

        The transport is :class:`LineReader`, so a burst written into a FIFO in
        one write is read in full rather than two lines at a time.
        """
        reader = LineReader(stream)
        while True:
            if not reader.wait(timeout):
                continue
            line = reader.readline()
            if line == "":
                return
            for seq in self.feed(line):
                yield seq

    def drain(self, stream: TextIO, *, timeout: float = 0.2) -> int:
        """:meth:`pump` to the end, returning how many events were written."""
        return sum(1 for _ in self.pump(stream, timeout=timeout))
