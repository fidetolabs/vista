"""The read API: six reads, and a seventh is a design failure.

Every page the author named is a composition of these:

======================  ====================================================
``GET /api/live``       the record as it arrives, filtered by address prefix
``GET /api/resolve/A``  one thing, in the one shape, with its relations
``GET /api/graph``      nodes and edges around a root, to a depth
``GET /api/search``     addresses whose text matches
``GET /api/content/A``  an artifact's bytes, from the tool that owns them
``GET /api/log``        a raw slice of the record, for investigation
======================  ====================================================

The **catalog** of widgets is served beside the script, at
``/static/core/catalog.json``, for the same reason: it describes the page to
itself. A document saying what may be drawn is not a read of the record.

**No endpoint exists for a page.** That is the rule this module is answerable
for, and it is load-bearing rather than decorative: an endpoint shaped for one
page puts that page's knowledge in the backend, and the next page then needs
one of its own. Two endpoints for one subject is how two components for one
subject begin. When a page seems to need a seventh read, the thing to question
is the page.

The wrapper is served from the same app as **one document and one script for
every page** -- a static asset, which is not an endpoint for a page: a sixth
page adds no route here.

``/api/live`` is the one with a subtlety: it replays. A subscriber says which
``seq`` it last saw and gets everything since, so a reconnect is a replay and
not a gap -- and a second watcher joining mid-run sees the run from its start
rather than from the moment it arrived.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, AsyncIterator

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Route

from vista.core import catalog
from vista.core.address import AddressRefused, parse
from vista.core.gateway import Gateway, NotReachable
from vista.core.record import Record
from vista.core.resolver import Resolver

#: How often the live stream looks for new events. The record is a file, not a
#: socket, so this is a poll -- and it is Vista's own clock, not an emitter's.
TICK = 0.25


def _address_of(request: Request) -> str:
    """The address out of the path, whole.

    An address carries slashes and a colon, so it is one path parameter and is
    never taken apart here. The route reads it; only the address book parses it.
    """
    return request.path_params["address"]


def routes(record: Record, resolver: Resolver, gateway: Gateway) -> list[Route]:
    """The six reads, as routes, over one record."""

    async def live(request: Request) -> Response:
        after = int(request.query_params.get("after", resolver.record.last_seq()))
        prefix = request.query_params.get("prefix") or None

        async def events() -> AsyncIterator[bytes]:
            seq = after
            # The first message says where the reader is, so a client that
            # reconnects knows what it already has.
            yield _sse("open", {"after": seq, "prefix": prefix,
                                "last_seq": record.last_seq()})
            while True:
                if await request.is_disconnected():
                    return
                batch = record.read(seq, prefix=prefix, limit=200)
                for event in batch:
                    seq = event.seq or seq
                    yield _sse("event", _event_dict(event))
                if not batch:
                    yield b": tick\n\n"  # a comment: the connection is alive
                await asyncio.sleep(TICK)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"cache-control": "no-store"})

    async def resolve(request: Request) -> Response:
        resolver.refresh()
        return JSONResponse(resolver.resolve(_address_of(request)))

    async def graph(request: Request) -> Response:
        root = request.query_params.get("root")
        if not root:
            return JSONResponse({"error": "graph needs a root address"}, status_code=400)
        try:
            parse(root)
        except AddressRefused as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        depth = max(0, min(6, int(request.query_params.get("depth", 1))))
        resolver.refresh()
        return JSONResponse(resolver.lineage.graph(root, depth))

    async def search(request: Request) -> Response:
        resolver.refresh()
        query = request.query_params.get("q", "")
        limit = max(1, min(500, int(request.query_params.get("limit", 50))))
        kind = request.query_params.get("kind") or None
        return JSONResponse({
            "query": query, "kind": kind,
            "found": resolver.search(query, limit=limit, kind=kind),
        })

    async def content(request: Request) -> Response:
        resolver.refresh()
        address = _address_of(request)
        refresh = request.query_params.get("refresh") in ("1", "true", "yes")
        try:
            got = gateway.fetch(address, refresh=refresh)
        except NotReachable as exc:
            # *Not reachable* is a fact about the owner, not an empty document,
            # so it is said in the owner's own sentence and with a status that
            # is not 200.
            return JSONResponse({"address": address, "reachable": False,
                                 "why": str(exc)}, status_code=502)
        return JSONResponse(got.as_dict())

    async def log(request: Request) -> Response:
        after = int(request.query_params.get("after", 0))
        limit = max(1, min(1000, int(request.query_params.get("limit", 200))))
        events = record.read(
            after,
            prefix=request.query_params.get("prefix") or None,
            source=request.query_params.get("source") or None,
            subject=request.query_params.get("subject") or None,
            # The emitter's own fields, asked for by name. `server` and `tool`
            # are the pair that identifies one tool's calls, which no address
            # prefix can express.
            said={key: value for key, value in (
                ("server", request.query_params.get("server")),
                ("tool", request.query_params.get("tool")),
            ) if value},
            limit=limit,
        )
        return JSONResponse({
            "last_seq": record.last_seq(),
            "count": record.count(),
            "events": [_event_dict(e) for e in events],
        })

    return [
        Route("/api/live", live),
        Route("/api/resolve/{address:path}", resolve),
        Route("/api/graph", graph),
        Route("/api/search", search),
        Route("/api/content/{address:path}", content),
        Route("/api/log", log),
    ]


def _page(request: Request) -> Response:
    """The wrapper's one document. Not a data endpoint and not a page's endpoint.

    Every page is a hash route inside this one file, and it asks the six reads
    for everything it shows. Serving a static asset is not an endpoint for a
    page: there is one document and one script for all five pages, and adding a
    sixth page adds no route here.
    """
    name = request.path_params.get("asset") or "core.html"
    # The catalog is a document describing the page to itself, exactly as the
    # script is -- so it is an asset and not a seventh read. It is generated
    # rather than stored, because two copies of what exists is how a renderer
    # and a model come to disagree about it.
    if name == "catalog.json":
        return Response(catalog.as_json(), media_type="application/json; charset=utf-8")
    # **Named one by one, never a directory.** Serving the folder would make
    # every file that ever lands beside the script a public one, and the first
    # mistake that makes is the day a note or a fixture is dropped there. The
    # list is four scripts because the page is four scripts: the shell, the
    # components both the pages and the widgets draw from, the renderer, and
    # the widgets themselves.
    if name not in ("core.html", "core.css", "core.js", "parts.js", "a2ui.js",
                    "widgets.js"):
        return Response("no such asset", status_code=404)
    path = Path(__file__).resolve().parent.parent / "static" / "core" / name
    kind = {"html": "text/html", "css": "text/css", "js": "text/javascript"}[
        name.rsplit(".", 1)[1]
    ]
    return Response(path.read_text(encoding="utf-8"), media_type=f"{kind}; charset=utf-8")


#: The same handler under a name another process may say out loud.
#:
#: **One allow-list of what may be served, not two.** The chat process serves
#: its own three files and the renderer, the widgets, the parts and the catalog
#: beside them -- the same bytes, because the chat's widgets and the pages'
#: components are the same components and two copies of that list is how the
#: two screens come to disagree about what exists. It is still an asset rather
#: than an endpoint, so no read is added at either end.
asset = _page


def app(
    record: Record,
    resolver: Resolver,
    gateway: Gateway,
    *,
    allowed_hosts: list[str] | None = None,
    pages: bool = True,
) -> Starlette:
    """The read API on its own, with no page attached.

    Deliberately serveable alone: a backend that cannot be exercised without a
    browser is a backend nobody will check. ``allowed_hosts`` is the same
    strict guard the page app uses -- a ``Host`` it was not told to serve is a
    400, not a served answer.
    """
    served = list(routes(record, resolver, gateway))
    if pages:
        served += [
            Route("/", _page),
            Route("/static/core/{asset}", _page),
        ]
    made = Starlette(routes=served)
    if allowed_hosts:
        made.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    return made


# ------------------------------------------------------------------ shapes


def _event_dict(event: Any) -> dict[str, Any]:
    """One event as JSON, with the two clocks kept apart."""
    return {
        "seq": event.seq,
        "at": event.at,
        "source": event.source,
        "subject": str(event.subject),
        "kind": event.kind,
        "fields": event.fields,
        "relations": [{"edge": e, "address": a} for e, a in event.relations],
    }


def _sse(name: str, payload: dict[str, Any]) -> bytes:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode()
