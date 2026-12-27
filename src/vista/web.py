"""The page and the stream.

Vista holds one long-lived connection open and pushes one message per step. The
browser draws that step on top of what it already has: no polling, no reload.

Nothing here computes anything. The page plots the numbers it was sent.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from vista.clock import Clock, ControlRejected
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
    rebuild: Callable[[dict], Session] | None = None,
    shape: Callable[[], dict] | None = None,
    log: Callable[[int], dict] | None = None,
) -> Starlette:
    """One page, one asset route, one stream, and the controls.

    **One clock serves every watcher.** A reload joins the run already under
    way and is given its beginning out of the ring, rather than starting a
    private second replay that no control could ever agree with.
    """

    clock = Clock(make_session, tick=tick, rebuild=rebuild)

    async def events(request: Request) -> Response:
        # **The adapter runs in a thread, not on the event loop** (see Clock).
        # An adapter that polls a tool sleeps between rounds, and a sleeping
        # generator on the loop holds every other request -- the page itself
        # included, which looks like a server that accepted and died.
        clock.ensure_producer()
        queue, snapshot = clock.subscribe()

        async def body():
            try:
                for name, payload in snapshot:
                    yield _event(name, payload)
                if snapshot[-1][0] == "done":
                    return
                while True:
                    name, payload = await queue.get()
                    if await request.is_disconnected():
                        break
                    yield _event(name, payload)
                    if name == "done":
                        # The stream ends so a finished run does not hold a
                        # connection open; a control that restarts it reopens.
                        break
            finally:
                clock.unsubscribe(queue)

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

    def state(_: Request) -> Response:
        return JSONResponse(clock.state())

    def shape_of(_: Request) -> Response:
        """The graph a pipeline view draws, asked for once.

        A shape is not a step: it does not change while a run goes on, and the
        engine does not read it -- the adapter that declared it does.
        """
        if shape is None:
            return JSONResponse({"error": "this source has no graph to draw"}, status_code=404)
        try:
            return JSONResponse(shape())
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)

    def log_of(request: Request) -> Response:
        """The orchestrator log, read from the source rather than the stream."""
        if log is None:
            return JSONResponse({"error": "this source keeps no log"}, status_code=404)
        try:
            return JSONResponse(log(int(request.query_params.get("limit") or 40)))
        except Exception as exc:
            return JSONResponse({"error": f"{type(exc).__name__}: {exc}"}, status_code=400)

    async def control(request: Request) -> Response:
        """One posted intent. The clock decides; the stream reports.

        The page never advances itself off a control: it waits for the next
        message, which is the only way two browsers can agree on a step.
        """
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "the control must be a JSON object"}, status_code=400)
        if not isinstance(body, dict) or not body.get("action"):
            return JSONResponse({"error": "no action given"}, status_code=400)
        action = body.pop("action")
        try:
            return JSONResponse(clock.apply(action, **body))
        except ControlRejected as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    app = Starlette(routes=[
        Route("/", _page),
        Route("/state", state),
        Route("/shape", shape_of),
        Route("/log", log_of),
        Route("/control", control, methods=["POST"]),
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
