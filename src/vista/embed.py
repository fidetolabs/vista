"""Where a finished chart is, when somebody else drew it.

**Vista draws no chart.** The author's ruling, 2026-12-28: *"vela own how to
draw a chart. the design. and Vista can use this with mcp."* So when a watched
call produced a chart, this module's whole job is to turn the emitter's own
opaque ``ref`` into **an address**, and the screen frames that address. Not one
number is read out of it, nothing is re-plotted, and nothing here imports
``vela``.

The two open questions T-13 names, settled here
-----------------------------------------------

**One chart, not the whole dashboard.** The work surface shows what the ONE
selected call produced; a dashboard holds the charts of every call, so framing
a dashboard would answer a question the surface is not asking. Vela therefore
mints a handle per chart and the surface frames exactly one.

**Vista learns the address from the call's own ``ref``.** Nothing else on the
screen could carry it honestly: the emitter already writes ``ref`` for *what
this call produced*, Vista stores it untouched and hands it back untouched, and
a chart is a thing a call produced. Vela returns ``embed_url`` from
``create_chart``, ``update_chart`` and ``add_series``; the harness emits it as
the ref; Vista recognises the scheme and frames it. A widget naming a URL in
the layout would have meant a human typing an address Vela already knows.

A handle looks like::

    vela://127.0.0.1:8799/v/<token>/c/<chart>

...and the only thing this module does to it is swap the scheme for ``http``,
which is resolution, not drawing. **The scheme is load-bearing**: it is how a
ref that names a chart is told from a ref that names a row count, and Vela is
the only thing that mints one.

And on a cold restart (A16)
---------------------------

**The handle is kept, and Vela is never asked to re-serve.** It is already
kept: ``ref`` is a column of ``status_events``, so a chart's address survives a
restart with no new storage at all, and the screen repaints the frame from the
record. Asking Vela to re-serve would mean Vista starting or driving Vela,
which `no-mcp-tool-starts-or-supervises-a-process` forbids, and copying the
numbers out would make Vista the one holding the chart. So what A16 promises
here is exactly this: the chart is still **on** the screen after the agent has
gone -- and if the Vela that drew it has gone too, the screen says so in words
rather than showing a dead frame. Vela's chart state stays Vela's; Vista keeps
the address and nothing else.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

#: The scheme Vela mints its per-chart handles under.
VELA_SCHEME = "vela"

#: Who drew it. Said on the screen, so a reader is never left guessing which of
#: the two programs is answerable for what they are looking at.
DRAWN_BY = "vela"

#: What the embedder asks to find out whether Vela is still serving this chart.
#: A frame cannot be asked across origins whether it loaded; this can.
ALIVE = "alive"

__all__ = ["ALIVE", "DRAWN_BY", "VELA_SCHEME", "embedded_chart"]


def _is_loopback(host: str | None) -> bool:
    """Whether this host is THIS machine, which is the only place http is safe."""
    return host in {"127.0.0.1", "localhost", "::1", "0.0.0.0"}  # noqa: S104 - compared, never bound


def embedded_chart(ref: str | None) -> dict[str, Any] | None:
    """The address of a chart somebody else drew, out of a call's own ref.

    ``None`` for every ref that is not one of Vela's handles -- which is most
    of them, and not a failure: ``lemma:kalman/100`` names a result that is not
    a chart, and a screen that guessed otherwise would frame nothing.
    """
    if not isinstance(ref, str) or not ref.strip():
        return None
    parts = urlsplit(ref.strip())
    if parts.scheme != VELA_SCHEME:
        return None
    # A handle is an address and nothing else: a host, a path, no credentials,
    # no query. Anything else is refused rather than half-read.
    if not parts.hostname or not parts.path or parts.username or parts.password:
        return None
    if parts.query or parts.fragment:
        return None
    # **A reader on another machine reaches a chart over TLS, and a page served
    # over https may not frame a page served over http.** The scheme in the
    # handle is Vela's marker for "this ref is a chart", not a statement about
    # transport, so the transport is read from the port Vela was told to
    # publish itself on: a handle minted against loopback stays http, and one
    # minted against the name a remote reader uses is https. Guessing the other
    # way round shows the author a blank box and no error anywhere.
    scheme = "http" if _is_loopback(parts.hostname) else "https"
    url = f"{scheme}://{parts.netloc}{parts.path}"
    return {
        # The emitter's own word, carried through untouched for the log and
        # for anybody asking what Vista was told.
        "handle": ref.strip(),
        "drawn_by": DRAWN_BY,
        # What the screen frames...
        "url": url,
        # ...and what it asks first, so "not running" can be said in words.
        "probe": f"{url.rstrip('/')}/{ALIVE}",
        "origin": f"{scheme}://{parts.netloc}",
    }
