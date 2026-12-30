"""Activity: who is alive, what already ran, and what has never been called.

The fold that answers the author's first question -- *what is the agent doing
right now* -- and the one that makes an untouched Vista still teach the
pipeline:

**A declared-but-uncalled tool is an idle row, not an absence.** ``idle`` is
Vista's own word, and it means exactly *known and never called*. The other
status words are never Vista's: ``running``, ``finished``, ``failed`` and
anything else a source invents are repeated from the source's own line, because
a status Vista decided is a status nobody reported.

The one piece of arithmetic allowed anywhere in Vista lives here: **subtracting
two timestamps the emitter itself supplied**, reported as ``elapsed`` beside
``elapsed_by`` naming whose clock it was. One timestamp, or a pair Vista cannot
read, is *not reported* -- never zero.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from vista.core.address import mint, parse
from vista.core.projections import Projection
from vista.core.record import Event

#: Vista's one status word, and its whole meaning: declared, never called.
IDLE = "idle"


@dataclass
class Row:
    """What is known about one addressed thing right now."""

    address: str
    kind: str
    status: str = IDLE
    #: Who last said something about it, in its own name for itself.
    source: str | None = None
    #: The emitter's own clock on the last statement, or ``None``.
    at: str | None = None
    #: How many statements have been made about it.
    reports: int = 0
    #: How many calls have been made against it (tools and servers only).
    calls: int = 0
    #: The emitter's own words from its last statement, minus the bookkeeping.
    fields: dict[str, Any] = field(default_factory=dict)
    #: First and last clock the emitter supplied, for the one subtraction.
    first_at: str | None = None
    #: Seconds between them, by the emitter's clock. ``None`` means not reported.
    elapsed: float | None = None
    elapsed_by: str | None = None

    def as_dict(self) -> dict[str, Any]:
        out = {
            "address": self.address,
            "kind": self.kind,
            "status": self.status,
            "source": self.source,
            "at": self.at,
            "reports": self.reports,
            "calls": self.calls,
            "fields": dict(self.fields),
        }
        # Absent means absent: a duration nobody's clock supports is not here
        # at all rather than present and null-looking.
        if self.elapsed is not None:
            out["elapsed"] = self.elapsed
            out["elapsed_by"] = self.elapsed_by
        return out


def _clock(text: str | None) -> datetime | None:
    """The emitter's timestamp as a time, or ``None`` if Vista cannot read it.

    Deliberately narrow: ISO, and plain wall-clock as the agent contract's
    example writes it. Anything else is unreadable *to Vista*, which is a fact
    about Vista and is reported as *not reported* rather than guessed at.
    """
    if not text:
        return None
    raw = text.strip()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        pass
    for shape in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(raw, shape)
        except ValueError:
            continue
    return None


class Activity(Projection):
    """Current status per address, and the counts behind it."""

    def clear(self) -> None:
        self.rows: dict[str, Row] = {}

    # -- the fold ----------------------------------------------------------

    def apply(self, event: Event) -> None:
        address = str(event.subject)
        # `parse` reads owner and kind and nothing further; no code outside the
        # address book may read a part for meaning.
        kind = parse(address).kind
        row = self.rows.get(address)
        if row is None:
            row = self.rows[address] = Row(address=address, kind=kind)

        row.reports += 1
        row.source = event.source
        if event.at:
            row.at = event.at
            if row.first_at is None:
                row.first_at = event.at

        # **Latest value per KEY, not the latest dict.** Two sources describe
        # one thing with different words -- Lemma states what an algorithm is,
        # and the run states which phase it belongs to -- and replacing the
        # whole dict meant whichever spoke last erased the other. The author
        # found it the obvious way: a tool page with no algorithm on it. A key
        # nobody has restated keeps its last stated value, which is true of an
        # append-only record: nothing was retracted.
        # `server` and `tool` STAY. They were stripped as duplicates of the
        # address, which left a page no way to know which server a tool belongs
        # to without taking its address apart -- and taking an address apart is
        # the one thing a page may not do. They are the emitter's own words
        # either way.
        bookkeeping = {"run", "order", "status"}
        row.fields.update(
            {k: v for k, v in event.fields.items() if k not in bookkeeping}
        )

        # The status is the source's own word. `declared` is the one event kind
        # that says nothing about running, so it leaves a row idle.
        if event.kind == "declared":
            row.status = IDLE if row.status == IDLE else row.status
        elif event.kind == "run":
            row.status = event.fields.get("status", "open")
        else:
            row.status = event.kind

        self._elapsed(row)
        if kind == "call":
            self._count_the_call(event)

    def _elapsed(self, row: Row) -> None:
        start, end = _clock(row.first_at), _clock(row.at)
        if start is None or end is None or start == end:
            return
        seconds = (end - start).total_seconds()
        if seconds < 0:
            return  # two clocks that disagree are not a duration
        row.elapsed = seconds
        row.elapsed_by = row.source

    def _count_the_call(self, event: Event) -> None:
        """A call reported against a tool is a call on that tool, and on its server.

        Read from the event's own ``server``/``tool`` fields -- the emitter's
        words -- and never by taking the address apart. Nothing downstream of
        the address book parses an address for meaning.
        """
        server = event.fields.get("server")
        tool = event.fields.get("tool")
        if not server or not tool:
            return
        for named, kind in (
            (mint("tool", server=server, tool=tool), "tool"),
            (mint("server", server=server), "server"),
        ):
            address = str(named)
            row = self.rows.get(address)
            if row is None:
                # A call against a tool nobody declared. The call is still a
                # fact, so the row exists -- with the source's status, not a
                # pretend declaration.
                row = self.rows[address] = Row(address=address, kind=kind)
            row.calls += 1
            row.status = event.kind
            if event.at:
                row.at = event.at

    # -- reading it --------------------------------------------------------

    def of(self, address: str) -> Row | None:
        return self.rows.get(str(address))

    def all(self, prefix: str = "") -> list[Row]:
        """Every row, in first-seen order, optionally narrowed by prefix."""
        return [r for a, r in self.rows.items() if a.startswith(prefix)]

    def idle(self) -> list[Row]:
        """Everything known and never called -- the board an untouched Vista shows."""
        return [r for r in self.rows.values() if r.status == IDLE]

    def counts(self) -> dict[str, int]:
        """How many of each status, which is what a status strip draws."""
        out: dict[str, int] = {}
        for row in self.rows.values():
            out[row.status] = out.get(row.status, 0) + 1
        return out
