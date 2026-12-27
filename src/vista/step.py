"""The step contract: the one message shape every source emits.

Vista knows no tool. A source plugs in by emitting steps; the engine never
learns what produced them, and never parses ``ref``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

#: Every view must show motion or state, or it belongs in Vela.
VIEWS = ("line_band", "segments", "cloud", "progress", "pipeline")


class StepRejected(ValueError):
    """A step that cannot be drawn, refused at the boundary rather than later."""


class StepRingFull(RuntimeError):
    """The ring is full. Vista refuses rather than silently losing the beginning."""


@dataclass(frozen=True)
class Step:
    """One observation and what the tool knew after it.

    ``values`` are the numbers that arrived. ``state`` is what the tool knows
    now -- an estimate, an uncertainty, a gain, a count. ``ref`` is opaque: the
    engine hands it back to the adapter that made it and never reads it.
    """

    stage: str
    step: int
    t: str
    values: dict[str, float] = field(default_factory=dict)
    state: dict[str, float] = field(default_factory=dict)
    view: str = "line_band"
    ref: str | None = None
    #: Which work item this step is about, when a source watches many at once.
    #: A progress view groups by it; a series view leaves it None.
    item: str | None = None
    #: Positions this step's method has DECIDED, as indexes into the run.
    #:
    #: The segments view needs the whole boundary set on every step, because a
    #: boundary that moves when a later observation arrives is the single most
    #: instructive thing a change detector does -- and a count cannot show it
    #: moving. ``state`` holds one number per name and cannot carry a set, so
    #: this is a contract change rather than a special case in one view: any
    #: source whose method decides *where* something happens emits ``marks``.
    marks: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not self.stage:
            raise StepRejected("a step needs a stage name")
        if self.step < 0:
            raise StepRejected(f"step must be nonnegative, got {self.step}")
        if self.view not in VIEWS:
            raise StepRejected(f"unknown view {self.view!r}; known views are {', '.join(VIEWS)}")
        for position in self.marks:
            if not isinstance(position, (int, float)):
                raise StepRejected(
                    f"marks must be numbers, got {type(position).__name__}"
                )
        for name, mapping in (("values", self.values), ("state", self.state)):
            for key, value in mapping.items():
                if value is not None and not isinstance(value, (int, float)):
                    raise StepRejected(f"{name}[{key!r}] must be a number or null, got {type(value).__name__}")

    def as_message(self) -> dict:
        """The wire form pushed to the browser, one per step."""
        return {
            "stage": self.stage,
            "step": self.step,
            "t": self.t,
            "values": dict(self.values),
            "state": dict(self.state),
            "view": self.view,
            "ref": self.ref,
            "item": self.item,
            "marks": list(self.marks),
        }

    @classmethod
    def from_message(cls, message: dict) -> "Step":
        """Read a step a foreign program printed. Used by the JSON-lines adapter."""
        if not isinstance(message, dict):
            raise StepRejected(f"a step must be an object, got {type(message).__name__}")
        unknown = set(message) - {
        "stage", "step", "t", "values", "state", "view", "ref", "item", "marks",
    }
        if unknown:
            raise StepRejected(f"unknown field(s): {', '.join(sorted(unknown))}")
        try:
            return cls(
                stage=message["stage"],
                step=int(message["step"]),
                t=str(message.get("t", message["step"])),
                values=dict(message.get("values") or {}),
                state=dict(message.get("state") or {}),
                view=message.get("view", "line_band"),
                ref=message.get("ref"),
                item=message.get("item"),
                marks=tuple(message.get("marks") or ()),
            )
        except KeyError as exc:
            raise StepRejected(f"a step needs {exc.args[0]!r}") from exc


class StepRing:
    """The last N steps, with a hard cap that refuses rather than forgets.

    Dropping the oldest step would quietly lose the beginning of a long run,
    which is the part a watcher most often wants to scroll back to.
    """

    def __init__(self, capacity: int = 4096) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self.capacity = capacity
        self._steps: list[Step] = []

    def append(self, step: Step) -> None:
        if len(self._steps) >= self.capacity:
            raise StepRingFull(
                f"the session has reached its cap of {self.capacity} steps; "
                "start a new session rather than losing the first one"
            )
        if self._steps and step.step <= self._steps[-1].step:
            raise StepRejected(
                f"step numbers must increase: {step.step} followed {self._steps[-1].step}"
            )
        self._steps.append(step)

    def __len__(self) -> int:
        return len(self._steps)

    def __iter__(self):
        return iter(self._steps)

    def __getitem__(self, index):
        return self._steps[index]
