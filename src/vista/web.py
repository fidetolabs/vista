"""The page and the stream.

Vista holds one long-lived connection open and pushes one message per step. The
browser draws that step on top of what it already has: no polling, no reload.

Nothing here computes anything. The page plots the numbers it was sent.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Callable

from vista.session import Session

from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

STATIC = Path(__file__).resolve().parent / "static"


def _page(_: Request) -> Response:
    return FileResponse(STATIC / "index.html", media_type="text/html")


def _asset(request: Request) -> Response:
    name = request.path_params["name"]
    path = (STATIC / name).resolve()
    if path.parent != STATIC or not path.is_file():
        return Response("no such asset", status_code=404)
    kind = {".js": "text/javascript", ".css": "text/css"}.get(path.suffix, "text/plain")
    return FileResponse(path, media_type=kind)


def build_app(
    make_session: Callable[[], Session],
    *,
    tick: float = 0.2,
    allowed_hosts: list[str] | None = None,
    resolve: Callable[[str, str | None], dict] | None = None,
    describe: Callable[[str], dict] | None = None,
) -> Starlette:
    """One page, one asset route, one stream.

    ``make_session`` is called once per connected watcher, so a reload restarts
    the replay rather than joining it half-way through with no beginning.
    """

    async def events(request: Request) -> Response:
        session = make_session()

        async def body():
            yield _event("open", {
                "stage": getattr(session.adapter, "stage", "unknown"),
                "view": getattr(session.adapter, "view", "line_band"),
            })
            # **The adapter runs in a thread, not on the event loop.** An adapter
            # that polls a tool sleeps between rounds, and a sleeping generator
            # on the loop holds every other request -- the page itself included,
            # which looks like a server that accepted the connection and died.
            run = session.run()
            done = object()

            def advance():
                return next(run, done)

            while True:
                step = await asyncio.to_thread(advance)
                if step is done or await request.is_disconnected():
                    break
                yield _event("step", step.as_message())
                await asyncio.sleep(tick)
            yield _event("done", {"steps": len(session.steps)})

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"cache-control": "no-store", "x-accel-buffering": "no"},
        )

    def source(request: Request) -> Response:
        """Ask a point where it came from.

        The engine does not parse the ref -- it hands it back to the adapter that
        produced it, which is the only thing that knows what one means.
        """
        ref = request.query_params.get("ref")
        if not ref:
            return JSONResponse({"error": "no ref given"}, status_code=400)
        if resolve is None:
            return JSONResponse(
                {"error": "this source cannot say where its values came from"},
                status_code=404,
            )
        try:
            return JSONResponse(resolve(ref, request.query_params.get("section")))
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)

    def describe_one(request: Request) -> Response:
        """Layer two: what is inside one filing, as lengths and never bodies."""
        ref = request.query_params.get("ref")
        if not ref:
            return JSONResponse({"error": "no ref given"}, status_code=400)
        if describe is None:
            return JSONResponse(
                {"error": "this source has nothing inside its points"}, status_code=404
            )
        try:
            return JSONResponse(describe(ref))
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)

    app = Starlette(routes=[
        Route("/", _page),
        Route("/inside", describe_one),
        Route("/static/{name}", _asset),
        Route("/events", events),
        Route("/source", source),
    ])
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    return app


def _event(name: str, payload: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode()
