"""The clock, and the controls that move it.

**The clock lives here, in the server, not in the page.** Two browsers watching
one Vista see the same step number because neither of them decides when a step
is released: a control posts an intent, the clock re-decides, and the next
message on every stream reflects it.

Nothing here computes a statistic. The clock decides *when* the adapter is
asked for its next step; the adapter -- and the library behind it -- decides
what that step says.
"""
from __future__ import annotations

import asyncio
from typing import Callable, Iterator

from vista.session import Session
from vista.step import Step


class _Done:
    """What ``_advance`` returns when the adapter has nothing left."""


#: The one instance of it.
DONE = _Done()


class ControlRejected(ValueError):
    """A control that cannot be honoured, refused in words the page can show."""


class Clock:
    """One shared run, replayable by controls the watcher posts.

    ``make_session`` builds the run the server starts with. ``rebuild`` takes a
    parameter mapping and returns a *fresh* session for those values: moving a
    dial re-runs from the first observation, because mixing two parameter
    values in one drawing is the worst defect this product could ship.
    """

    def __init__(
        self,
        make_session: Callable[[], Session],
        *,
        tick: float = 0.2,
        rebuild: Callable[[dict], Session] | None = None,
    ) -> None:
        self._make_session = make_session
        self._rebuild = rebuild
        self.tick = float(tick)
        self.session = make_session()
        self.parameters: dict[str, float] = {
            name: float(value)
            for name, value in (getattr(self.session.adapter, "parameters", {}) or {}).items()
        }
        self.playing = True
        self.speed = 1.0
        self.generation = 0
        self.finished = False
        #: Why this run stopped early, when it stopped by raising.
        #:
        #: **A source that throws must mark its own widget and nothing else.**
        #: In a workspace the producer task is per widget, so an unhandled
        #: exception used to end that task silently: the panel kept saying
        #: "live" with a stream that would never send again. Caught here, the
        #: widget says what happened and the other widgets never notice.
        self.failed: str | None = None
        self.note: str | None = None
        self._pending = 0
        self._iterator: Iterator | None = None
        self._changed = asyncio.Event()
        self._subscribers: set[asyncio.Queue] = set()
        self._producer: asyncio.Task | None = None

    # ------------------------------------------------------------- the state

    def state(self) -> dict:
        """Everything the page needs to show what the clock is doing.

        The parameter values travel with it: a dial with no readout cannot be
        reported back in words.
        """
        adapter = self.session.adapter
        return {
            "stage": getattr(adapter, "stage", "unknown"),
            "view": getattr(adapter, "view", "line_band"),
            "playing": self.playing,
            "speed": self.speed,
            "tick": self.tick,
            "step": len(self.session.steps),
            "generation": self.generation,
            "finished": self.finished,
            "failed": self.failed,
            # What the source itself says it is doing, when it says anything.
            # "stalled" and "ended" are opposite facts that look identical on a
            # page, and only the adapter can tell them apart.
            "source_status": getattr(adapter, "status", None),
            "parameters": dict(self.parameters),
            "adjustable": self._rebuild is not None and bool(self.parameters),
            "note": self.note,
        }

    # ---------------------------------------------------------- the controls

    def apply(self, action: str, **kw) -> dict:
        """Act on one posted intent and return the state it produced."""
        if action == "play":
            self.playing = True
        elif action == "pause":
            self.playing = False
        elif action == "step":
            # One observation, whatever the clock is doing. Stepping while
            # playing would race the tick, so it pauses first: stepping is how
            # you read a run, not how you nudge one along.
            self.playing = False
            self._pending += 1
        elif action == "speed":
            speed = _number(kw.get("value"), "speed")
            if not 0.05 <= speed <= 50:
                raise ControlRejected(f"speed must be between 0.05 and 50, got {speed}")
            self.speed = speed
        elif action == "parameter":
            self._set_parameter(kw.get("name"), kw.get("value"))
        elif action == "restart":
            self._restart("restarted from the first observation")
        else:
            raise ControlRejected(f"unknown control {action!r}")
        self._wake()
        return self.state()

    def _set_parameter(self, name, value) -> None:
        if self._rebuild is None or not self.parameters:
            raise ControlRejected("this source has no parameters to move")
        if name not in self.parameters:
            known = ", ".join(sorted(self.parameters))
            raise ControlRejected(f"unknown parameter {name!r}; this source has {known}")
        number = _number(value, name)
        if number == self.parameters[name]:
            return
        self.parameters[name] = number
        self._restart(f"{name} is now {number:g}; redrawing from the first observation")

    def _restart(self, note: str) -> None:
        """A new run, from step 0, and the page is TOLD that is what happened."""
        self.generation += 1
        self.session = self._rebuild(self.parameters) if self._rebuild else self._make_session()
        self._iterator = None
        self._pending = 0
        self.finished = False
        self.failed = None
        self.note = note
        # The whole state, not just the note: a restart must not make the page
        # guess whether the new run is playing. It is still paused if it was.
        self._emit("reset", self.state())

    # ------------------------------------------------------- the subscribers

    def subscribe(self) -> tuple[asyncio.Queue, list[tuple[str, dict]]]:
        """Join the run already under way, with its beginning.

        The snapshot and the registration happen in one synchronous block, so a
        step cannot slip between them and reach nobody.
        """
        queue: asyncio.Queue = asyncio.Queue()
        self._subscribers.add(queue)
        snapshot: list[tuple[str, dict]] = [("open", self.state())]
        for step in self.session.steps:
            snapshot.append(("step", {**step.as_message(), "generation": self.generation}))
        if self.failed:
            snapshot.append(("failed", {
                "error": self.failed,
                "steps": len(self.session.steps),
                "generation": self.generation,
            }))
        elif self.finished:
            snapshot.append(("done", self._ending(self.generation)))
        return queue, snapshot

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers.discard(queue)

    def _ending(self, generation: int) -> dict:
        """What a run's last message says. The source's own word travels with
        it: "ended" and "stalled" are opposite facts about an identical
        picture, and only the adapter can tell them apart."""
        return {
            "steps": len(self.session.steps),
            "generation": generation,
            "source_status": getattr(self.session.adapter, "status", None),
        }

    def _emit(self, name: str, payload: dict) -> None:
        for queue in list(self._subscribers):
            queue.put_nowait((name, payload))

    # ---------------------------------------------------------- the producer

    def ensure_producer(self) -> None:
        if self._producer is None or self._producer.done():
            self._producer = asyncio.get_running_loop().create_task(self._produce())

    async def stop(self) -> None:
        if self._producer is not None:
            self._producer.cancel()
            try:
                await self._producer
            except asyncio.CancelledError:
                pass
            self._producer = None

    def _wake(self) -> None:
        self._changed.set()

    async def _wait_change(self) -> None:
        self._changed.clear()
        await self._changed.wait()

    def _advance(self) -> Step | _Done:
        """Pull one step, on a thread: an adapter that polls a tool sleeps."""
        if self._iterator is None:
            self._iterator = self.session.run()
        return next(self._iterator, DONE)

    async def _permit(self) -> bool:
        """Wait until one step may be released. False means: decide again.

        **Pause is instant because the wait is interruptible.** A control sets
        the event, this returns False, and the loop re-reads the state instead
        of emitting the step the old state had allowed -- at one observation
        every two seconds, a pause that waits for the tick feels broken.
        """
        if self._pending > 0:
            self._pending -= 1
            return True
        if not self.playing:
            await self._wait_change()
            return False
        delay = self.tick / self.speed if self.speed else self.tick
        if delay <= 0:
            return True
        self._changed.clear()
        try:
            await asyncio.wait_for(self._changed.wait(), timeout=delay)
        except asyncio.TimeoutError:
            return True
        return False

    async def _produce(self) -> None:
        while True:
            if self.finished:
                await self._wait_change()
                continue
            if not await self._permit():
                continue
            generation = self.generation
            try:
                step = await asyncio.to_thread(self._advance)
            except Exception as exc:
                # The source broke. One widget stops and SAYS SO; the loop
                # stays alive so a restart can still be posted to it.
                self.finished = True
                self.failed = f"{type(exc).__name__}: {exc}"
                self._emit("failed", {
                    "error": self.failed,
                    "steps": len(self.session.steps),
                    "generation": generation,
                })
                continue
            if generation != self.generation:
                continue          # a restart landed while the adapter worked
            if isinstance(step, _Done):
                self.finished = True
                self._emit("done", self._ending(generation))
                continue
            self._emit("step", {**step.as_message(), "generation": generation})


def _number(value, what: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ControlRejected(f"{what} must be a number, got {value!r}") from None
