"""The page and the stream.

Vista holds one long-lived connection open **per stream** and pushes one message
per step down it. The browser draws that step on top of what the panel already
has: no polling, no reload.

One page or many panels is the same code here: every route below is answered for
*a widget*, and the two apps differ only in how a request names which one. The
single-view page names it by having exactly one; a workspace names it in the
path. A status panel or an embedded Vela chart is another widget with another
view, and needs no new route.

Nothing here computes anything. The page plots the numbers it was sent.
"""
from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Callable

from vista.clock import ControlRejected
from vista.run import ComposeRejected, Run, ResetRejected
from vista.session import Session
from vista.workspace import UnknownWidget, Widget, WidgetSpec, Workspace

from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.routing import Route

STATIC = Path(__file__).resolve().parent / "static"


def _serve(name: str) -> Callable[[Request], Response]:
    def page(_: Request) -> Response:
        return FileResponse(STATIC / name, media_type="text/html")
    return page


def _asset(request: Request) -> Response:
    name = request.path_params["name"]
    path = (STATIC / name).resolve()
    if path.parent != STATIC or not path.is_file():
        return Response("no such asset", status_code=404)
    kind = {".js": "text/javascript", ".css": "text/css"}.get(path.suffix, "text/plain")
    return FileResponse(path, media_type=kind)


# --------------------------------------------------------------- one widget's routes
# `pick` answers the question "which widget is this request about". Everything
# below is written once and serves both the single page and the workspace.


def _widget_routes(prefix: str, pick: Callable[[Request], Widget]) -> list[Route]:
    """The seven doors a widget opens, under whatever prefix names it."""

    async def events(request: Request) -> Response:
        # **The adapter runs in a thread, not on the event loop** (see Clock).
        # An adapter that polls a tool sleeps between rounds, and a sleeping
        # generator on the loop holds every other request -- the page itself
        # included, which looks like a server that accepted and died.
        try:
            widget = pick(request)
        except UnknownWidget as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        clock = widget.clock
        # **Each widget's producer is its own task.** A Qanat round that takes
        # a second is a second this widget waits and no other one does.
        clock.ensure_producer()
        queue, snapshot = clock.subscribe()

        async def body():
            try:
                for name, payload in snapshot:
                    yield _event(name, payload)
                if snapshot[-1][0] in ("done", "failed"):
                    return
                while True:
                    name, payload = await queue.get()
                    if await request.is_disconnected():
                        break
                    yield _event(name, payload)
                    if name in ("done", "failed"):
                        # The stream ends so a finished run does not hold a
                        # connection open; a control that restarts it reopens.
                        # The panel does NOT disappear: its result is what it
                        # already drew, and a reload gets it from the ring.
                        break
            finally:
                clock.unsubscribe(queue)

        return StreamingResponse(
            body(),
            media_type="text/event-stream",
            headers={"cache-control": "no-store", "x-accel-buffering": "no"},
        )

    def _door(name: str, missing: str, call):
        """One of the source's optional doors, or a 404 that says it has none."""

        def handler(request: Request) -> Response:
            try:
                widget = pick(request)
            except UnknownWidget as exc:
                return JSONResponse({"error": str(exc)}, status_code=404)
            hook = getattr(widget, name)
            if hook is None:
                return JSONResponse({"error": missing}, status_code=404)
            try:
                return JSONResponse(call(hook, request))
            except Exception as exc:
                return JSONResponse(
                    {"error": f"{type(exc).__name__}: {exc}"}, status_code=400
                )

        return handler

    def _needs_ref(call):
        def inner(hook, request: Request):
            ref = request.query_params.get("ref")
            if not ref:
                raise ValueError("no ref given")
            return call(hook, ref, request)
        return inner

    # Ask a point where it came from. The engine does not parse the ref -- it
    # hands it back to the adapter that produced it, which is the only thing
    # that knows what one means.
    source = _door(
        "resolve",
        "this source cannot say where its values came from",
        _needs_ref(lambda hook, ref, request: hook(ref, request.query_params.get("section"))),
    )
    # Layer two: what is inside one filing, as lengths and never bodies.
    inside = _door(
        "describe",
        "this source has nothing inside its points",
        _needs_ref(lambda hook, ref, request: hook(ref)),
    )
    # The graph a pipeline view draws, asked for once. A shape is not a step:
    # it does not change while a run goes on, and the engine does not read it.
    shape = _door("shape", "this source has no graph to draw", lambda hook, request: hook())
    # The orchestrator log, read from the source rather than the stream.
    log = _door(
        "log",
        "this source keeps no log",
        lambda hook, request: hook(int(request.query_params.get("limit") or 40)),
    )

    def state(request: Request) -> Response:
        try:
            return JSONResponse(pick(request).state())
        except UnknownWidget as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)

    async def control(request: Request) -> Response:
        """One posted intent, aimed at ONE widget. The clock decides.

        The page never advances itself off a control: it waits for the next
        message, which is the only way two browsers can agree on a step -- and
        a pause posted to one panel leaves every other panel running.
        """
        try:
            widget = pick(request)
        except UnknownWidget as exc:
            return JSONResponse({"error": str(exc)}, status_code=404)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse({"error": "the control must be a JSON object"}, status_code=400)
        if not isinstance(body, dict) or not body.get("action"):
            return JSONResponse({"error": "no action given"}, status_code=400)
        action = body.pop("action")
        try:
            return JSONResponse(widget.clock.apply(action, **body))
        except ControlRejected as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    return [
        Route(f"{prefix}/state", state),
        Route(f"{prefix}/shape", shape),
        Route(f"{prefix}/log", log),
        Route(f"{prefix}/control", control, methods=["POST"]),
        Route(f"{prefix}/inside", inside),
        Route(f"{prefix}/events", events),
        Route(f"{prefix}/source", source),
    ]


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
    widget = Widget.around(
        make_session,
        tick=tick,
        rebuild=rebuild,
        resolve=resolve,
        describe=describe,
        shape=shape,
        log=log,
    )
    app = Starlette(routes=[
        Route("/", _serve("index.html")),
        Route("/static/{name}", _asset),
        *_widget_routes("", lambda _: widget),
    ])
    app.state.widget = widget
    return _guard(app, allowed_hosts)


def build_run_app(run: Run, *, allowed_hosts: list[str] | None = None) -> Starlette:
    """ONE screen whose subject is the run, and a stream per source behind it.

    ``/run`` is the whole screen in one read: the stages the emitter declared,
    every call and every declared-but-never-called tool, the log in the
    emitter's own words, and which streams can draw a surface. It is answerable
    with nothing running -- that is the point of it, and why it is read from the
    record before any stream is opened.

    The per-stream doors below are unchanged. A source per stream, a clock per
    stream and a failure contained to one stream is the plumbing this screen
    stands on; what went is the framing that made them co-equal panels.
    """

    def pick(request: Request) -> Widget:
        return run.widget(request.path_params["widget"])

    async def document(_: Request) -> Response:
        # `async` on purpose: the store's reads happen on the event loop
        # rather than on a worker thread the request was handed to.
        return JSONResponse(run.document())

    async def reset(request: Request) -> Response:
        """The ONE door that empties anything, and a person opens it.

        It maps to the store's own named reset methods and to nothing else: no
        run, no restart and no reconnect can reach them.
        """
        try:
            body = await request.json()
        except Exception:
            body = {}
        scope = (body or {}).get("scope", "all")
        try:
            return JSONResponse(run.reset(scope))
        except ResetRejected as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    async def compose(request: Request) -> Response:
        """**The write door**: an agent composes this screen over plain HTTP.

        It is addressed, never spawned. This Vista was started from a command
        line by the person watching it (A9,
        no-mcp-tool-starts-or-supervises-a-process); an agent that finds
        nothing listening here is told nothing is listening and starts nothing.
        A ``GET`` reads back the screen in force, a ``POST`` adds to or
        replaces it, and either way **no process is started, stopped or
        supervised on this path** -- a stream is a reader object and the one
        task it may own is this server's own event loop task, which the
        per-stream doors already create when a browser opens one.
        """
        if request.method == "GET":
            return JSONResponse(run.composed())
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                {"error": "the posted screen must be a JSON object such as "
                          '{"title": "...", "watch": [{"source": "lemma", ...}]}'},
                status_code=400,
            )
        try:
            answer = run.compose(body)
        except ComposeRejected as exc:
            # Refused in a sentence the agent can act on, naming what it said
            # and what this build has. Nothing is drawn and nothing is guessed.
            return JSONResponse({"error": str(exc)}, status_code=400)
        # The streams a post replaced are stopped, and the agent's own stream
        # is pulled whether or not a browser is open -- the same two things the
        # lifespan does, for the same reasons.
        await run.retire()
        for widget in run.widgets.values():
            if widget.spec.source == "agent":
                widget.clock.ensure_producer()
        return JSONResponse(answer)

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        # **The agent's run is recorded whether or not anybody is watching.**
        # Every other stream is pulled when a browser asks for it, but the run
        # itself must not depend on a page being open: a run that happened
        # while the tab was closed would otherwise be a run the record never
        # heard of. It is event-driven -- it blocks on the agent's own lines --
        # so starting it costs nothing until the agent says something.
        for widget in run.widgets.values():
            if widget.spec.source == "agent":
                widget.clock.ensure_producer()
        yield
        # Every stream's producer is cancelled on the way out. One task per
        # stream means one task per stream to stop.
        await run.stop()

    app = Starlette(
        routes=[
            Route("/", _serve("run.html")),
            Route("/run", document),
            Route("/reset", reset, methods=["POST"]),
            Route("/compose", compose, methods=["GET", "POST"]),
            Route("/static/{name}", _asset),
            *_widget_routes("/w/{widget}", pick),
        ],
        lifespan=lifespan,
    )
    app.state.run = run
    return _guard(app, allowed_hosts)


def _guard(app: Starlette, allowed_hosts: list[str] | None) -> Starlette:
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    return app


def _event(name: str, payload: dict) -> bytes:
    return f"event: {name}\ndata: {json.dumps(payload)}\n\n".encode()


__all__ = ["Run", "WidgetSpec", "Workspace", "build_app", "build_run_app"]
