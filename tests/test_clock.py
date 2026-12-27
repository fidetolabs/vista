"""The clock: what a posted control actually does to a running replay.

These are claims about timing and about what every watcher receives, so they
drive the real ``Clock`` on a real event loop rather than asserting against the
adapter. The browser pass for A3 is recorded in the task; this is the part a
suite can hold.
"""
import asyncio
import time

import pytest

from vista.clock import Clock, ControlRejected
from vista.session import Session
from vista.step import Step


class counting:  # noqa: N801 - an adapter is named for what it watches
    """A source with one dial, so a moved dial is visible in the numbers."""

    stage, view = "counting", "line_band"

    def __init__(self, offset: float = 0.0) -> None:
        self.parameters = {"offset": float(offset)}

    def steps(self):
        for n in range(50):
            yield Step(
                stage="counting",
                step=n,
                t=str(n),
                values={"observation": float(n) + self.parameters["offset"]},
            )

    def rebuild(self, parameters: dict) -> "counting":
        return counting(**parameters)


def make_clock(tick: float = 0.05, *, adjustable: bool = True) -> Clock:
    source = counting()

    def session() -> Session:
        return Session(source, capacity=200)

    rebuild = (lambda params: Session(source.rebuild(params), capacity=200)) if adjustable else None
    return Clock(session, tick=tick, rebuild=rebuild)


async def take(queue: asyncio.Queue, timeout: float = 2.0):
    return await asyncio.wait_for(queue.get(), timeout=timeout)


async def expect_nothing(queue: asyncio.Queue, seconds: float) -> None:
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(queue.get(), timeout=seconds)


def test_pause_stops_the_very_next_step_not_the_one_after():
    """A pause that waits out the tick feels broken at slow speeds."""

    async def run():
        clock = make_clock(tick=0.4)
        clock.ensure_producer()
        queue, _ = clock.subscribe()
        name, first = await take(queue)
        assert name == "step" and first["step"] == 0
        clock.apply("pause")
        # A sleep-then-emit producer would release step 1 when its tick ran out.
        await expect_nothing(queue, 1.0)
        assert clock.state()["playing"] is False
        await clock.stop()

    asyncio.run(run())


def test_step_releases_exactly_one_observation():
    async def run():
        clock = make_clock(tick=5.0)      # a tick nothing will wait out
        clock.apply("pause")
        clock.ensure_producer()
        queue, _ = clock.subscribe()
        await expect_nothing(queue, 0.2)

        clock.apply("step")
        name, one = await take(queue)
        assert name == "step" and one["step"] == 0
        await expect_nothing(queue, 0.4)

        clock.apply("step")
        name, two = await take(queue)
        assert two["step"] == 1
        await clock.stop()

    asyncio.run(run())


def test_speed_divides_the_tick():
    async def run():
        clock = make_clock(tick=0.4)
        clock.apply("speed", value=8)
        clock.ensure_producer()
        queue, _ = clock.subscribe()
        started = time.monotonic()
        for n in range(4):
            name, step = await take(queue)
            assert name == "step" and step["step"] == n
        assert time.monotonic() - started < 0.8, "the speed dial did not shorten the wait"
        await clock.stop()

    asyncio.run(run())


def test_moving_a_dial_redraws_from_the_first_observation_and_says_it_did():
    async def run():
        clock = make_clock(tick=0.02)
        clock.ensure_producer()
        queue, _ = clock.subscribe()
        for _ in range(3):
            await take(queue)

        clock.apply("parameter", name="offset", value=5)
        name, reset = await take(queue)
        assert name == "reset"
        assert reset["generation"] == 1
        assert reset["parameters"] == {"offset": 5.0}
        # The page is TOLD. A silent redraw mixing two dial values is the worst
        # defect this product could ship.
        assert "offset is now 5" in reset["note"]
        assert "first observation" in reset["note"]

        name, step = await take(queue)
        assert name == "step"
        assert step["step"] == 0, "the new run did not start at the beginning"
        assert step["values"]["observation"] == 5.0
        assert step["generation"] == 1
        await clock.stop()

    asyncio.run(run())


def test_two_watchers_of_one_clock_agree_on_the_step_number():
    async def run():
        clock = make_clock(tick=0.02)
        clock.ensure_producer()
        first, _ = clock.subscribe()
        second, _ = clock.subscribe()
        mine, yours = [], []
        for _ in range(6):
            mine.append((await take(first))[1]["step"])
            yours.append((await take(second))[1]["step"])
        assert mine == yours == list(range(6))
        await clock.stop()

    asyncio.run(run())


def test_a_watcher_joining_late_is_given_the_beginning():
    async def run():
        clock = make_clock(tick=0.01)
        clock.ensure_producer()
        early, _ = clock.subscribe()
        for _ in range(5):
            await take(early)
        clock.apply("pause")

        _, snapshot = clock.subscribe()
        assert snapshot[0][0] == "open"
        replayed = [payload["step"] for name, payload in snapshot if name == "step"]
        assert replayed == list(range(len(replayed))) and len(replayed) >= 5
        assert snapshot[0][1]["playing"] is False
        await clock.stop()

    asyncio.run(run())


def test_a_dial_that_does_not_exist_is_refused_by_name():
    clock = make_clock()
    with pytest.raises(ControlRejected) as refused:
        clock.apply("parameter", name="temperature", value=1)
    assert "temperature" in str(refused.value) and "offset" in str(refused.value)

    fixed = make_clock(adjustable=False)
    with pytest.raises(ControlRejected):
        fixed.apply("parameter", name="offset", value=1)
    assert fixed.state()["adjustable"] is False
