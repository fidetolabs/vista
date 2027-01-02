"""A reading session's own tool calls, appended to the record everyone cites.

**The author's ruling, today: he calls his own tools through Vista's agent now,
so the agent's calls go into the same append-only record the screens read --
attributed to the reading session, never dressed up as one of his batch runs.**
Until now the chat wrote only beside the record (``sessions.sqlite3``,
``boards.sqlite3``) and the record held what OTHER agents said. That division
was right while the chat could only read. It stops being right the moment the
agent can draw a chart, because the chart then exists and nothing in the record
says who asked for it.

Why a reading session needs its own run id, and why it is this shape
--------------------------------------------------------------------

One run address per chat session: ``vista:run/chat-<session id>``, with the run
event stating ``named_by: chat`` and ``reading_session: <session id>``.

**A reader must be able to tell a chat-made call from one of the author's batch
runs, and must be able to tell it WITHOUT parsing the address.** The two facts
are about different things and deserve different weight: a batch run is the
estate doing its work, and a chat-made call is a reader poking at the estate
while looking at it. Reading a chart's provenance as *this was drawn because
somebody asked a question on Tuesday* is a different sentence from *this was
drawn by the nightly run*, and a product whose whole claim is that the screen
shows what actually happened may not blur them.

So the distinction is stated in three independent places, on purpose:

* the run's own event says ``named_by: chat`` -- the field a reader's eye lands
  on, and the one no page has to take an address apart to see. ``operator`` and
  ``vista`` were the only two answers while every run was a batch;
* the run event also carries ``reading_session``, which is the session id, so a
  chat-made call can be walked back to the conversation it was asked in;
* every call of the session hangs under that run address, and the run states
  ``ran`` to each of them, so *everything the chat did* is one walk from the run
  rather than a guess about a name.

The ``chat-`` prefix on the run name is a convenience for a human reading the
log with his eyes, and nothing in Vista may depend on it: it is a name, and a
name is not a field.

What this module will not do
----------------------------

* **It never updates and never deletes.** A call reports at least twice --
  running, then finished or failed -- and the later report is a later event on
  the same address, exactly as a batch harness's reports are. A failure is an
  appended failure carrying the server's own error sentence; a correction is
  another append.
* **It derives nothing and summarises nothing.** What the tool returned goes in
  whole, under ``said``, in the tool's own words. The status word is the
  provider's own (``completed`` and ``failed`` arrive as the contract's
  ``finished`` and ``failed``, which is a rename of two words and not a
  judgement). No duration is computed, no success inferred from an empty error.
* **It mints no identifier out of a field nobody sent.** A call that returned
  one of Vela's own chart handles gets ``vela:chart/<chart id>`` stated as a
  thing it made -- and only when the tool's own answer carried the chart id
  beside the handle. When it did not, the handle stays a field and no address
  is invented, because two charts quietly sharing one address is the one
  failure a reader cannot see.
* **It records nothing for a server the reader did not declare.** The provider
  is handed the declared servers and no others, so an undeclared server has
  nothing to connect to; a call naming one anyway is refused here by name, so
  the record never gains a call that the reader's own declaration cannot
  explain.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Iterable

from vista.chat.tools import Servers
from vista.core.address import AddressRefused, mint
from vista.core.ingest import Ingest
from vista.core.record import Event, Record
from vista.core.sources import servers as server_source
from vista.embed import embedded_chart

#: What the run's ``named_by`` says when the chat named it. The third value
#: beside ``operator`` and ``vista``, and the field a reader reads to tell a
#: reading session from a batch.
NAMED_BY = "chat"

#: The word that starts a reading session's run name. For a human's eye only --
#: see the module docstring: nothing in Vista may branch on it.
RUN_PREFIX = "chat-"

#: The provider's status words, as the agent contract's. Two renames, no
#: judgement: `inProgress` is the contract's `running`, `completed` is its
#: `finished`, and a status the provider invents later is passed through as
#: itself and refused by the contract rather than quietly mapped to something.
STATUS = {"inProgress": "running", "completed": "finished", "failed": "failed"}


def run_name(session_id: str) -> str:
    """The run name for one reading session. Derived, never invented."""
    return f"{RUN_PREFIX}{session_id}"


def _now() -> str:
    """Vista's own clock, and it is Vista's statement being timed.

    The provider reports a ``durationMs`` and no wall clock, so the only honest
    timestamp on a chat-made call is the moment this process heard about it --
    which is what ``received_at`` already means. It is stated as ``at`` as well
    because the chat IS the emitter here: the agent runs in this process, so
    this process's clock is the emitter's clock rather than a substitute for
    one.
    """
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Reading:
    """One chat session's calls, as a run in the record.

    Built lazily, by a turn and by nothing else. A reading surface that
    constructed one would put a run in the record for a page being opened.
    """

    def __init__(self, record: Record, session_id: str,
                 allowed: Servers | None = None) -> None:
        self.record = record
        self.session_id = str(session_id)
        self.allowed = allowed or Servers()
        self.ingest = Ingest(
            record,
            run=run_name(self.session_id),
            named_by=NAMED_BY,
            about={"reading_session": self.session_id,
                   "title": f"reading session {self.session_id}"},
        )
        #: The next call's order. Seeded from the record rather than from zero,
        #: because a chat process restarted onto the same session would
        #: otherwise mint an address a previous call already holds -- and two
        #: calls sharing one address is the failure the address book exists to
        #: refuse.
        self._order = self._orders_already_used()
        #: Which tool declarations have been read into the record in this
        #: session, so the same list is not appended on every turn.
        self._declared: set[str] = set()

    # ---------------------------------------------------------------- run

    @property
    def run(self) -> str:
        return str(self.ingest.run)

    @property
    def prefix(self) -> str:
        """The address prefix every call of this session shares."""
        return f"vista:call/{self.ingest.run.parts[0]}/"

    def _orders_already_used(self) -> int:
        highest = 0
        for event in self.record.read(0, prefix=self.prefix):
            order = event.fields.get("order")
            if isinstance(order, int) and order > highest:
                highest = order
        return highest

    # ------------------------------------------------------- declarations

    def declare(self, reported: Iterable[dict[str, Any]]) -> list[str]:
        """Put the connected servers and their own tool words into the record.

        ``reported`` is what the provider answered for ``mcpServerStatus/list``:
        one entry per server, each carrying the server's own name, its own tool
        catalog and -- when discovery failed -- its own sentence about why.

        **Only the servers the reader declared are recorded.** The provider
        merges Vista's declarations into the reader's own Codex configuration,
        so it reports his editor's servers too; those are nothing this reading
        session asked for, and a record that listed them would be claiming the
        chat had been given tools a reader never handed it. They are still said
        out loud once, as a sentence, because a reader is owed the difference
        between what he declared and what the provider turned out to hold.

        The tool declarations go through :mod:`vista.core.sources.servers`,
        which already knows how to turn a server's own words into
        ``vista:tool/<server>/<name>`` events. It is reused rather than copied
        so the mcp dashboard lists the agent's tools beside every other
        server's, with one piece of code deciding what a declaration is.

        Returns the sentences a reader is owed -- which is what an unreachable
        server comes back as. **A server declared and not reachable is said out
        loud in the server's own words**: a chat that quietly answered without
        the tool it was told to use is a chat whose answers cannot be explained.
        """
        told: list[str] = []
        others: list[str] = []
        for status in reported:
            name = str(status.get("name") or "").strip()
            if not name:
                continue
            if not self.allowed.allows(name):
                others.append(name)
                continue
            tools = status.get("tools") or {}
            failed = status.get("toolsError") or status.get("error")
            runtime = status.get("runtimeStatus")

            if name not in self._declared:
                # The board first: a server with tools and a server without
                # them are both on it, and a tool nobody called is an idle row
                # rather than an absence. Fed as the agent contract's own
                # declaration line so that one adapter decides what that means.
                self.ingest.feed(json.dumps({
                    "server": name, "tools": sorted(tools),
                    "phase": "the reader's own tools",
                }))
                if tools:
                    server_source.record_tools(
                        self.record, name, _Catalog(tools),
                    )
                self._declared.add(name)
            if failed or runtime in ("failed", "authenticationRequired",
                                     "cancelled", "disabled"):
                # The server's own sentence, appended as a fact about the
                # server rather than raised away. `runtimeStatus` is the
                # provider's word and is kept as the provider's word.
                said = str(failed or f"the provider reports it {runtime}")
                self.record.append(Event(
                    name, mint("server", server=name), "failed",
                    {"server": name, "error": said,
                     "runtime_status": runtime,
                     "title": f"{name} \u00b7 server"},
                    at=_now(),
                ))
                told.append(f"{name}: {said}")
        if others:
            told.append(
                "the provider also holds " + ", ".join(sorted(others))
                + " from this machine's own Codex configuration. They are not "
                "this chat's and nothing they do is recorded as this reading "
                "session's; a call on one of them is refused by name."
            )
        return told

    # -------------------------------------------------------------- calls

    def call(self, server: str, tool: str, arguments: Any) -> int | None:
        """A call on its way out. Returns the order it was given, or ``None``.

        ``None`` means refused: the server is not one the reader declared, so
        nothing is written. The refusal is the caller's to report -- it is the
        reader's sentence, not a field.
        """
        if not self.allowed.allows(server):
            return None
        self._order += 1
        order = self._order
        self.ingest.feed(json.dumps({
            "server": str(server), "tool": str(tool), "call": order,
            "status": "running", "at": _now(),
            "asked": _plain(arguments),
        }, default=str))
        return order

    def answered(
        self,
        server: str,
        tool: str,
        order: int,
        *,
        status: str,
        said: Any = None,
        error: str | None = None,
    ) -> list[str]:
        """A call on its way back, as an appended report. Returns what it made.

        Two things land: the call's own later statement -- its status, the
        tool's own returned words under ``said``, and the server's own error
        sentence under ``error`` when there is one -- and, for every thing the
        answer named that Vista can address, the OWNER's statement of what that
        thing is and where it lives. The second is what makes a chart drawn
        mid-conversation appear at its own address through the ordinary
        ``resolve`` read with no widget changed.
        """
        if not self.allowed.allows(server):
            return []
        made: list[str] = []
        for address, fields in _things_made(said):
            made.append(address)
            # **The owner states what its own thing is.** Vela returned the
            # handle and the revision; Vista swaps `vela://` for `http://`
            # through its existing embed module, which is resolution rather
            # than drawing, and states nothing else. No title is invented: a
            # chart whose owner titled nothing shows its address.
            self.record.append(Event(server, address, "drawn", fields,
                                     at=_now()))
        line: dict[str, Any] = {
            "server": str(server), "tool": str(tool), "call": int(order),
            "status": STATUS.get(str(status), str(status)),
            "at": _now(),
        }
        if said is not None:
            line["said"] = _plain(said)
        if error:
            line["error"] = str(error)
        if made:
            line["made"] = made
        self.ingest.feed(json.dumps(line, default=str))
        return made


class _Catalog:
    """What :func:`vista.core.sources.servers.read_tools` asks a server for.

    The provider has already asked the reader's servers for their tool
    catalogs, so asking them again would start three processes to learn what
    one warm process already knows. This is the shape that function reads --
    a ``list_tools()`` answering objects with ``name``, ``description`` and
    ``inputSchema`` -- over the catalog the provider handed back, so the
    declaration that lands is the server's own words either way and there is
    one piece of code that knows what a declaration is.
    """

    def __init__(self, tools: dict[str, Any]) -> None:
        self._tools = tools

    def list_tools(self) -> list[Any]:
        return [_Tool(name, spec) for name, spec in sorted(self._tools.items())]


class _Tool:
    def __init__(self, name: str, spec: Any) -> None:
        spec = spec if isinstance(spec, dict) else {}
        self.name = str(spec.get("name") or name)
        self.description = spec.get("description")
        self.inputSchema = spec.get("inputSchema")  # noqa: N815 - the MCP name


def _plain(value: Any) -> Any:
    """Whatever the tool or the caller wrote, in something JSON will hold.

    Kept whole. Trimming it here would make the record's copy of a tool's
    answer a summary of that answer, which is the one thing it may not be.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return str(value)
    return value


def _things_made(said: Any) -> list[tuple[str, dict[str, Any]]]:
    """Addressable things the tool's own answer named, with the owner's fields.

    Today that is Vela's chart handle, and the recognition is by its SCHEME --
    ``vela://`` -- which is :mod:`vista.embed`'s existing rule and the reason
    a ref naming a chart can be told from a ref naming a row count. Nothing
    here knows a tool's name or a server's: a handle is a handle whoever
    returned it.

    A handle whose answer did not also carry the chart's own id yields nothing.
    The address needs a part nobody sent, and a minted placeholder is how two
    charts come to share one name.
    """
    out: list[tuple[str, dict[str, Any]]] = []
    for holder in _objects(said):
        for value in holder.values():
            framed = embedded_chart(value) if isinstance(value, str) else None
            if framed is None:
                continue
            named = holder.get("chart_id") or holder.get("chartId")
            if not named:
                continue
            try:
                address = str(mint("chart", chart=str(named)))
            except AddressRefused:
                continue
            fields: dict[str, Any] = {
                "handle": framed["handle"],
                "drawn_by": framed["drawn_by"],
                # The two generic fields a page frames. The reader's own
                # browser fetches them; Vista never opens either.
                "live": framed["url"],
                "live_probe": framed["probe"],
            }
            if holder.get("revision") is not None:
                fields["revision"] = holder["revision"]
            if (address, fields) not in out:
                out.append((address, fields))
    return out


def _objects(value: Any) -> list[dict[str, Any]]:
    """Every object inside a tool's answer, however deeply it was nested.

    A tool answers with content blocks, a structured body, or a string holding
    JSON, and which of the three is the server's business rather than Vista's --
    so all three are walked and none is required.
    """
    found: list[dict[str, Any]] = []
    stack: list[Any] = [value]
    while stack:
        one = stack.pop()
        if isinstance(one, dict):
            found.append(one)
            stack.extend(one.values())
        elif isinstance(one, (list, tuple)):
            stack.extend(one)
        elif isinstance(one, str) and one.strip().startswith(("{", "[")):
            try:
                stack.append(json.loads(one))
            except ValueError:
                continue
    return found
