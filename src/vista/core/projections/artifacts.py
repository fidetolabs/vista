"""Artifacts: where a thing's content lives, and who owns it. Never the content.

The fold that answers the author's third question -- *what did it actually
produce* -- and it answers only half of it on purpose. This index says *this
address has content, its owner is Qanat, and here is what the owner needs to be
asked for it*. The bytes themselves are fetched by
:mod:`vista.core.gateway` from that owner, every time.

Why the split is not fussiness: a copy is a second truth. A filing Qanat has
since corrected, a chart Vela has redrawn, a method result recomputed on better
data -- each would sit in Vista's copy looking exactly as authoritative as the
real one. Borrowing means Vista is wrong for as long as it takes to re-read,
and never longer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from vista.core.address import parse
from vista.core.projections import Projection
from vista.core.record import Event

#: Which kinds have content a reader can be shown, and who is asked for it.
#: A kind absent from here has nothing to open -- a server is not a document.
OWNS: dict[str, str] = {
    "filing": "qanat",
    "section": "qanat",
    "table": "qanat",
    "metric": "qanat",
    "result": "lemma",
    "chart": "vela",
}


@dataclass
class Artifact:
    """One openable thing: its owner, and what that owner needs to find it."""

    address: str
    kind: str
    owner: str
    #: The parts the owner itself named, which is what the fetch is built from.
    parts: tuple[str, ...] = ()
    #: Who last mentioned it, and in which run -- so a reader can get back to
    #: the work that touched it.
    mentioned_by: list[str] = field(default_factory=list)
    #: The source's own words about it, where it said any.
    fields: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "address": self.address,
            "kind": self.kind,
            "owner": self.owner,
            "parts": list(self.parts),
            "mentioned_by": list(self.mentioned_by),
            "fields": dict(self.fields),
        }


class Artifacts(Projection):
    """Address -> where its content lives. Holds no content."""

    def clear(self) -> None:
        self.index: dict[str, Artifact] = {}

    def apply(self, event: Event) -> None:
        # A thing is openable whether it was the subject of a statement or the
        # far end of one. A chart mentioned only as "this call produced it" is
        # exactly the chart a reader wants to open.
        self._note(str(event.subject), event, mentioned=False)
        for _, dst in event.relations:
            self._note(str(dst), event, mentioned=True)

    def _note(self, address: str, event: Event, *, mentioned: bool) -> None:
        at = parse(address)
        if at.kind not in OWNS:
            return
        entry = self.index.get(address)
        if entry is None:
            entry = self.index[address] = Artifact(
                address=address, kind=at.kind, owner=OWNS[at.kind], parts=at.parts
            )
        if mentioned:
            if str(event.subject) not in entry.mentioned_by:
                entry.mentioned_by.append(str(event.subject))
        elif event.fields:
            entry.fields = dict(event.fields)

    # -- reading it --------------------------------------------------------

    def of(self, address: str) -> Artifact | None:
        return self.index.get(str(address))

    def all(self, kind: str | None = None) -> list[Artifact]:
        return [a for a in self.index.values() if kind is None or a.kind == kind]

    def owners(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for entry in self.index.values():
            out[entry.owner] = out.get(entry.owner, 0) + 1
        return out
