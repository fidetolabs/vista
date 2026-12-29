"""The projections: answers kept ready, each one a fold over the record.

A projection is **not a cache**. A cache remembers an answer somebody already
asked for; a projection is the only place an answer exists in queryable form,
because the record itself cannot answer *what is running* without being read
end to end every time.

Three of them, because the author asked three different questions of one pile
of facts:

* :mod:`vista.core.projections.activity` -- what is alive, and what already ran
* :mod:`vista.core.projections.lineage` -- what is connected to what
* :mod:`vista.core.projections.artifacts` -- where the content of a thing lives

The rule that keeps them honest, and the one every test here is really
checking: **a projection owns no facts.** Delete all three, fold again, and the
answers come back identical. A rebuild that differs means something is keeping
state outside the record, which is the bug this whole design exists to make
visible.
"""
from __future__ import annotations

from typing import Iterable

from vista.core.record import Event, Record


class Projection:
    """A fold over the record, resumable and rebuildable.

    Subclasses implement :meth:`apply` for one event and :meth:`clear` for
    *forget everything folded so far*. Everything else -- resuming from where
    it stopped, rebuilding from scratch -- is the same for all three.
    """

    def __init__(self, record: Record) -> None:
        self.record = record
        #: The last ``seq`` this projection has folded. A reader comparing it
        #: against ``record.last_seq()`` can say how far behind the answer is,
        #: which is the honest version of "live".
        self.seen = 0
        self.clear()

    # -- to implement ------------------------------------------------------

    def clear(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def apply(self, event: Event) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    # -- the fold ----------------------------------------------------------

    def refresh(self) -> int:
        """Fold every event since the last one seen. Returns how many."""
        folded = 0
        for event in self.record.stream(self.seen):
            self.apply(event)
            self.seen = event.seq or self.seen
            folded += 1
        return folded

    def rebuild(self) -> int:
        """Forget everything and fold the record from the beginning.

        The test of the design, and cheap enough to be the recovery procedure:
        a projection that cannot be thrown away is a projection holding a fact
        the record does not have.
        """
        self.clear()
        self.seen = 0
        return self.refresh()

    def behind(self) -> int:
        """How many events the record holds that this answer has not folded."""
        return max(0, self.record.last_seq() - self.seen)


def rebuild_all(*projections: Projection) -> dict[str, int]:
    """Rebuild each, returning how many events each one folded.

    Used by the recovery path and by the test that proves the record is the
    only state.
    """
    return {type(p).__name__.lower(): p.rebuild() for p in projections}
