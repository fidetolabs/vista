"""What Lemma and Vela actually offer, asked of Lemma and Vela.

A declaration says which tools a server has. **Typing that list here would make
the screen a drawing of a drawing** -- the names would be right the day they
were typed and wrong the day either server gained a tool. So each list is read
at runtime from the server's own MCP registry, in its own process, by importing
the module that builds it:

* **Lemma** builds its ``FastMCP`` at import time (``lemma.server.mcp``).
* **Vela** builds its own inside ``vela.server.create_mcp(store)``, which needs
  a :class:`vela.state.Store` -- a plain object holding a base URL. Building it
  starts no server, binds no port and spawns nothing, which is the only way
  this file is allowed to ask.

**And if a server cannot be read, the declaration carries an empty tool list.**
An honest *this server is here, I could not enumerate it* is a true statement; a
remembered list of names is not. Nothing here ever falls back to invented names.

The phases are the emitter's own word for where each server sits in the chain,
per the three-server decision: Lemma is ``analysis``, Vela is ``charts``.
"""
from __future__ import annotations

from typing import Any

from vista.emit import Emitter

#: Where each server sits in the chain. The harness's word, not Vista's.
LEMMA_PHASE = "analysis"
VELA_PHASE = "charts"


def _names(mcp: Any) -> tuple[str, ...]:
    """Tool names off a FastMCP object, in the order it registered them.

    ``list_tools`` is a coroutine on some versions of the MCP SDK and a plain
    method on the tool manager on all of them, so the manager is asked first.
    """
    manager = getattr(mcp, "_tool_manager", None)
    if manager is not None and hasattr(manager, "list_tools"):
        return tuple(tool.name for tool in manager.list_tools())
    raise AttributeError("no tool registry on this server object")


def lemma_tools() -> tuple[str, ...]:
    """Lemma's own tool names, or ``()`` when Lemma cannot be read here."""
    try:
        from lemma.server import mcp  # noqa: PLC0415 - asked at runtime, by design

        return _names(mcp)
    except Exception:  # noqa: BLE0001 - any failure means: declare nothing
        return ()


def vela_tools() -> tuple[str, ...]:
    """Vela's own tool names, or ``()`` when Vela is not installed here.

    The store is handed a URL it never calls: ``create_mcp`` only reads it to
    put a dashboard address in a result. No port is bound and no process starts.
    """
    try:
        from vela.server import create_mcp  # noqa: PLC0415 - asked at runtime
        from vela.state import Store  # noqa: PLC0415

        return _names(create_mcp(Store("http://127.0.0.1:0")))
    except Exception:  # noqa: BLE0001 - any failure means: declare nothing
        return ()


def declare_lemma(emitter: Emitter) -> tuple[str, ...]:
    """Declare Lemma from Lemma. Returns the tools it declared."""
    tools = lemma_tools()
    emitter.declare("lemma", tools, phase=LEMMA_PHASE)
    return tools


def declare_vela(emitter: Emitter) -> tuple[str, ...]:
    """Declare Vela from Vela. Returns the tools it declared."""
    tools = vela_tools()
    emitter.declare("vela", tools, phase=VELA_PHASE)
    return tools


def declare_all(emitter: Emitter) -> dict[str, tuple[str, ...]]:
    """Both halves this module owns, in chain order: analysis, then charts.

    Qanat declares itself through its own project adapter; it is not here.
    """
    return {"lemma": declare_lemma(emitter), "vela": declare_vela(emitter)}
