"""A session: pull steps from one adapter, keep them, hand them on."""
from __future__ import annotations

from typing import Iterator, Protocol, runtime_checkable

from vista.step import Step, StepRing


@runtime_checkable
class Adapter(Protocol):
    """What a source must offer. Nothing here knows a tool's name."""

    stage: str
    view: str

    def steps(self) -> Iterator[Step]:
        """Yield steps in order, one per observation or per change."""
        ...


class Session:
    """One run of one adapter, replayable by a clock the watcher controls."""

    def __init__(self, adapter: Adapter, *, capacity: int = 4096) -> None:
        self.adapter = adapter
        self.ring = StepRing(capacity)

    @property
    def steps(self) -> StepRing:
        return self.ring

    def run(self) -> Iterator[Step]:
        """Advance the adapter, recording each step before handing it out."""
        for step in self.adapter.steps():
            self.ring.append(step)
            yield step
