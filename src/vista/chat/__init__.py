"""The chat process: the thing that runs, kept out of the thing that reads.

Vista's core is six reads over an append-only record and it executes nothing.
A conversation needs something to execute -- a model has to be spawned, a
question answered, messages streamed -- so that living happens **here**, in a
separate process with its own store, exactly as the simulator belongs to Lemma
rather than to Vista. ``vista api`` keeps its six reads and gains no seventh and
no write route; ``vista chat`` owns every side effect in the system.

Four modules, and the split between them is the safety argument:

``store``     the sessions, append-only, beside the agent and never in the record
``provider``  one function: question in, messages out. The Claude Code CLI, per turn
``binding``   addresses in the agent's message, values fetched by Vista afterwards
``server``    the sessions API the renderer talks to, and the SSE stream of a turn

The one thing to keep hold of while reading them: **the agent names addresses
and Vista fetches the numbers.** ``provider`` never sees a bound value on its
way out, ``binding`` never invents one, and ``store`` keeps whatever was bound
so a reopened turn says what it said then.
"""
from __future__ import annotations

from vista.chat.binding import Binder, BindingRefused
from vista.chat.store import Session, Store, Turn

__all__ = ["Binder", "BindingRefused", "Session", "Store", "Turn"]
