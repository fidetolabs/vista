"""The chat process: it serves the conversation, and it is the thing that runs.

Vista's own API answers six reads and writes nothing. Everything with a side
effect in this system lives here instead: this process spawns the provider,
binds what the provider composed, appends the turn to its own store, and -- as
of the reader calling his own tools through this agent -- appends **the agent's
own tool calls** to Vista's record, attributed to the reading session. That
division is the point rather than a convenience: ``vista api`` can be read by a
reader with the chat stopped, and the chat can be killed mid-answer without
anything in the record being half-written.

**What goes in the record and what goes beside it has one test, and the new
writes pass it.** The record holds what tools said about their work; the
session store holds what a reader typed and what was shown back. A call the
agent made on Vela is a tool doing something, at an address, which anyone
reading a screen has to be able to cite -- so it belongs in the record. A
question, a pin and a tile's geometry are nobody's work but the reader's -- so
they stay beside it. See :mod:`vista.chat.recording` for the run id a reading
session gets and why a reader must be able to tell its calls from a batch's.

The routes, and why each one exists:

===========================================  ==================================
``GET  /chat/sessions``                      the sidebar: every thread, newest first
``POST /chat/sessions``                      start a thread, and get its id
``GET  /chat/sessions/{id}``                 reopen one: every turn as first seen
``POST /chat/sessions/{id}/ask``             ask, and stream the turn back as SSE
``POST /chat/sessions/{id}/mark``            drop a thread, keep it, or pin it
``GET  /chat/api/...``                       the same six reads, on this origin
===========================================  ==================================

The last row is the one that makes this **one web app**: the four pages and a
thing's own view are drawn in the chat now, a page binds itself through the six
reads (so that it still draws with the chat stopped), and a reader on another
machine should need one port open rather than two. They are the very handlers
from :func:`vista.core.api.routes` -- see :func:`read_routes` -- so Vista's API
still answers exactly six reads and there is no second opinion about any of
them.

They are under ``/chat`` and not ``/api`` deliberately. A reader looking at the
two servers should be able to tell which one is answering from the path alone,
and a route that *does* something must never be confusable with one of the six.

**The shell is served by this process, not by Vista's API**, and that is the
same division again rather than a second one. The chat is what runs; its screen
is part of it, so ``GET /`` here is the conversation and ``GET /`` on the API
is still the pages. The shared half -- the renderer, the widgets, the parts and
the catalog -- is handed over by the API module's own asset handler, so there
is one allow-list of what may be served and one copy of each file. An asset is
not a read: a document describing the screen to itself says nothing about the
record, which is why serving it here adds no seventh read there.

**Reopening a session fetches nothing.** The turns come back with the data
model they were bound to, so a session replays with the provider stopped and
the network to Qanat and Lemma cut -- which is the acceptance for frozen
history and is also simply what a history is.
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import threading
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Iterator

from starlette.applications import Starlette
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.routing import Route

from vista.chat import codex as codex_module
from vista.chat import dashboards
from vista.chat import live as live_module
from vista.chat import provider as provider_module
from vista.chat import tools as tools_module
from vista.chat.binding import Binder, BindingRefused
from vista.chat.recording import Reading
from vista.chat.store import SessionRefused, Store
from vista.core import api as core_api
from vista.core import catalog
from vista.core.gateway import Gateway
from vista.core.projections.activity import Activity
from vista.core.projections.artifacts import Artifacts
from vista.core.projections.lineage import Lineage
from vista.core.record import Record
from vista.core.resolver import Resolver

def surface_id(session_id: str, ordinal: int) -> str:
    """How a turn's surface is named: one surface per turn, by session and ordinal.

    **Naming it after the turn is what keeps a replayed session apart from a
    live one.** Two surfaces called ``main`` would collide the moment a reader
    reopened a thread while another was answering, and a widget pinned out of a
    turn would have nothing to say about which turn it came from.
    """
    return f"{session_id}:{ordinal}"


#: The providers this process can spawn, by the name of the CLI behind each.
#:
#: **Two entries is what makes the seam real.** One provider and a sentence
#: claiming others would fit is an assertion; a second one that shares the
#: prompt, the fence reading and the catalog hold, and differs only where the
#: two CLIs differ, is the assertion tested. A reader picks with --provider and
#: nothing else in the process changes.
#:
#: ``live`` is the same Codex over ``codex app-server``, kept warm, which is the
#: only one that streams tokens rather than finished items. It is an ADDITION:
#: ``codex`` still spawns ``codex exec`` per turn and a reader who wants a
#: provider that keeps nothing alive can still have one, which is why the old
#: entry stays rather than being quietly upgraded underneath them.
PROVIDERS: dict[str, Callable[..., Iterator[dict[str, Any]]]] = {
    "claude": provider_module.ask,
    "codex": codex_module.ask,
    "live": live_module.ask,
}


def _scratch() -> Path:
    """An empty directory the provider may treat as its workspace.

    Beside the chat's own files rather than in the project, because the one
    thing a reader must be able to say about an agent this process spawns is
    *it did not touch my work*.
    """
    home = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    where = Path(home) / "vista" / "agent-workspace"
    where.mkdir(parents=True, exist_ok=True)
    return where


class Chat:
    """The chat process's state: its sessions, its binder, and its provider.

    The provider is injected rather than imported at the call site so a test
    can hand in a fake. It is still **one function** -- that is the adapter
    seam, and a test substituting it is the same substitution another provider
    would be.
    """

    def __init__(
        self,
        store: Store,
        binder: Binder,
        *,
        ask: Callable[..., Iterator[dict[str, Any]]] | None = None,
        api: str = "http://127.0.0.1:8771",
        reads: str | None = None,
        cwd: str | None = None,
        executable: str | None = None,
        record: Record | None = None,
        mcp: tools_module.Servers | None = None,
    ) -> None:
        self.store = store
        self.binder = binder
        self.ask = ask or provider_module.ask
        # **Two addresses for the same service, because two different machines
        # resolve them.** `api` is what the READER's browser opens when it
        # follows a widget's live view, so over a tailnet it must be the public
        # name; `reads` is what the AGENT curls, and the agent runs here, so
        # loopback is both correct and faster. Collapsing them into one sent a
        # remote reader's browser to 127.0.0.1 -- their own laptop.
        self.api = api
        self.reads = reads or api
        self.cwd = cwd
        self.executable = executable
        # **The record, for the one thing this process now writes to it.** The
        # chat's own agent calls the reader's tools, and those calls are the
        # record's business rather than the session store's: they are things a
        # tool did, which is exactly what the record holds, and a reader has to
        # be able to cite them at an address. Nothing else here writes -- the
        # turns, the pins and the layouts still live beside it, because a
        # question a reader typed is not something a tool said.
        self.record = record
        #: The servers the reader declared, which is also the only set the
        #: agent may call. Empty means a chat that reads Vista and nothing else,
        #: exactly as before.
        self.mcp = mcp or tools_module.Servers()
        #: One reading session per chat session, built by a TURN and never by a
        #: reading surface -- a page that built one would put a run in the
        #: record for somebody opening a screen.
        self._reading: dict[str, Reading] = {}

    def reading(self, session_id: str) -> Reading | None:
        """This session as a run in the record, made on first use.

        ``None`` when there is nothing to record into or nothing that could be
        called: a chat with no declared servers makes no run, so a record read
        by somebody who never connected a tool looks exactly as it did.
        """
        if self.record is None or not self.mcp:
            return None
        held = self._reading.get(session_id)
        if held is None:
            held = self._reading[session_id] = Reading(
                self.record, session_id, self.mcp)
        return held

    # ------------------------------------------------------------- a turn

    def turn(self, session_id: str, question: str) -> Iterator[dict[str, Any]]:
        """Run one turn and yield every chunk of it, the bound ones included.

        A generator rather than a coroutine because the thing underneath is a
        subprocess reading lines: the honest shape of *stream until the child
        exits* is an iterator, and the HTTP layer bridges it to a thread.

        The turn is appended **once, at the end**, with everything that was
        shown. Appending as it went would leave a half-turn in the history for
        any answer that failed mid-stream, and a history with half-answers in
        it is one a reader cannot trust at a glance.
        """
        session = self.store.session(session_id)
        if session is None:
            raise SessionRefused(f"no session {session_id!r} is open")
        turns = self.store.turns(session_id)
        ordinal = len(turns) + 1
        surface = surface_id(session_id, ordinal)
        # **What the provider called this thread last time, if it named it
        # itself.** `claude` accepts the id Vista chose; `codex` mints its own
        # and resumes by that, so the id has to come back out of the record
        # rather than out of a map a provider module keeps -- state nobody can
        # see is state nothing replays.
        provider_session = None
        for past in reversed(turns):
            named = (past.about or {}).get("provider_session")
            if named:
                provider_session = named
                break

        composed: list[dict[str, Any]] = []
        shown: list[dict[str, Any]] = []
        model: dict[str, Any] = {}
        refusals: list[str] = []
        calls: list[dict[str, Any]] = []
        prose: list[str] = []

        chunks = self.ask(
            question,
            session_id=session_id,
            # **The store decides whether this is a resume**: a thread with
            # turns in it is one the provider already has, and asking it to
            # start an id it already holds is an error rather than a new thread.
            resume=session.turns > 0,
            provider_session=provider_session,
            surface=surface,
            api=self.reads,
            cwd=self.cwd,
            executable=self.executable,
            mcp=self.mcp,
        )
        joined: str | None = None
        # **Where the agent's own calls go into the record.** Built on the
        # first call of the turn and not before: a turn that called nothing
        # leaves no run, which is what keeps *a reader opened a screen* and
        # *a reader asked for a chart* different facts.
        reading = None
        #: The provider's own item ids, against the order each call was given
        #: in the record, so a result is appended to the call it belongs to
        #: rather than to the latest one. The provider reports them out of
        #: order often enough that the latest is the wrong guess.
        orders: dict[str, tuple[str, str, int]] = {}
        for chunk in chunks:
            kind = chunk.get("kind")
            if kind == "started":
                joined = chunk.get("session") or None
            if kind == "servers":
                # The connected servers declare themselves into the record in
                # their own words, and any that did not come up is said out
                # loud in the server's own sentence rather than dropped.
                reading = reading or self.reading(session_id)
                if reading is not None:
                    for unreachable in reading.declare(chunk.get("servers") or []):
                        yield {"kind": "noise", "line": unreachable}
                yield chunk
                continue
            if kind == "tool":
                calls.append(chunk)
                about = chunk.get("mcp")
                if about:
                    reading = reading or self.reading(session_id)
                    order = None if reading is None else reading.call(
                        str(about.get("server")), str(about.get("tool")),
                        about.get("arguments"))
                    if order is None:
                        # **The agent may call the declared servers and nothing
                        # else.** The provider holds only those, so this is the
                        # alarm rather than the gate -- and a call Vista cannot
                        # explain is reported, never recorded as though the
                        # reader had asked for it.
                        yield {"kind": "refusal",
                               "why": f"{about.get('server')} is not a server "
                                      f"this chat was given; it may call "
                                      f"{', '.join(self.mcp.names) or 'nothing'}"}
                    elif chunk.get("id"):
                        orders[str(chunk["id"])] = (
                            str(about.get("server")), str(about.get("tool")), order)
                yield chunk
                continue
            if kind == "result":
                about = chunk.get("mcp")
                held = orders.pop(str(chunk.get("id")), None)
                if about and held and reading is not None:
                    server, tool, order = held
                    # The later report of the same call, appended. Never an
                    # update: a failure is an appended failure carrying the
                    # server's own error sentence, and a correction would be a
                    # further append.
                    for address in reading.answered(
                        server, tool, order,
                        status=str(about.get("status") or ""),
                        said=about.get("result"),
                        error=about.get("error"),
                    ):
                        yield {"kind": "made", "address": address,
                               "run": reading.run}
                yield chunk
                continue
            if kind == "message":
                composed.append(chunk["message"])
                try:
                    bound, filled = self.binder.bind([chunk["message"]])
                except (BindingRefused, catalog.CatalogRefused) as refused:
                    # A refusal at the binder is the same event as a refusal at
                    # the catalog and goes back the same way, so the agent has
                    # one thing to learn rather than two.
                    refusals.append(str(refused))
                    yield {"kind": "refusal", "why": str(refused)}
                    continue
                model.update(filled)
                shown.extend(bound)
                for message in bound:
                    yield {"kind": "surface", "message": message}
                continue
            if kind == "refusal":
                refusals.append(str(chunk.get("why")))
            if kind == "text":
                prose.append(str(chunk.get("text") or ""))
            # A `delta` falls through to the yield below and is never collected.
            # **What is stored is the completed text, not the tokens it arrived
            # in.** A warm provider streams the sentence as it is written, and
            # the reader watches that; the turn appended at the end is the same
            # finished prose a per-turn provider produces, so a replayed thread
            # is byte-for-byte what it was before any provider streamed.
            yield chunk

        turn = self.store.append_turn(
            session_id,
            question,
            shown,
            model,
            about={
                "surface": surface,
                "composed": composed,
                "refusals": refusals,
                "calls": [{"name": c.get("name"), "input": c.get("input")}
                          for c in calls],
                "said": [p for p in prose if p],
                "provider_session": joined,
            },
        )
        yield {"kind": "turn", "turn": turn.as_dict()}


# ------------------------------------------------------------------ routes


def routes(chat: Chat) -> list[Route]:
    async def sessions(request: Request) -> Response:
        if request.method == "POST":
            body = await _body(request)
            title = str(body.get("title") or body.get("question") or "").strip()
            if not title:
                return JSONResponse(
                    {"error": "a session needs a title; the first question is one"},
                    status_code=400,
                )
            try:
                opened = chat.store.open_session(
                    title, session_id=body.get("id") or None
                )
            except SessionRefused as exc:
                return JSONResponse({"error": str(exc)}, status_code=400)
            return JSONResponse(_session(opened), status_code=201)
        return JSONResponse(
            {"sessions": [_session(s) for s in chat.store.sessions()],
             # **Where the live view lives.** A widget's link to
             # ``#/thing/<address>`` is a page on the OTHER process, so the
             # href has to be absolute -- and this process is the only one
             # holding that address. Telling the shell beats the shell
             # guessing, which would be the shell knowing a deployment.
             "api": chat.api}
        )

    async def mark(request: Request) -> Response:
        """Say something about a whole thread: drop it, keep it, pin it.

        **Dropping is appended, never deleted.** What the agent answered is
        history; a reader may stop being offered a thread and may not make it
        never have happened. Opening the thread's own address still replays it
        exactly as before, which is also how an accidental drop costs nothing.
        """
        sid = request.path_params["session"]
        body = await _body(request)
        said = str(body.get("mark") or "").strip()
        try:
            at = chat.store.append_mark(sid, said)
        except SessionRefused as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse({"session": sid, "mark": said, "at": at},
                            status_code=201)

    async def session(request: Request) -> Response:
        """One thread, replayed. **No fetch and no provider.**"""
        sid = request.path_params["session"]
        found = chat.store.session(sid)
        if found is None:
            return JSONResponse({"error": f"no session {sid!r}"}, status_code=404)
        return JSONResponse({
            "session": _session(found),
            "turns": [t.as_dict() for t in chat.store.turns(sid)],
            "api": chat.api,
        })

    async def ask(request: Request) -> Response:
        sid = request.path_params["session"]
        body = await _body(request)
        question = str(body.get("question") or "").strip()
        if not question:
            return JSONResponse({"error": "ask something"}, status_code=400)
        if chat.store.session(sid) is None:
            return JSONResponse({"error": f"no session {sid!r}"}, status_code=404)
        return StreamingResponse(
            _stream(chat, sid, question, request),
            media_type="text/event-stream",
            headers={"cache-control": "no-store", "x-accel-buffering": "no"},
        )

    return [
        Route("/chat/sessions", sessions, methods=["GET", "POST"]),
        Route("/chat/sessions/{session}", session),
        Route("/chat/sessions/{session}/ask", ask, methods=["POST"]),
        Route("/chat/sessions/{session}/mark", mark, methods=["POST"]),
        # The screen this process is the back of. Last, so a path under
        # ``/chat`` can never be shadowed by an asset name.
        Route("/", _shell),
        Route("/static/chat/{asset}", _shell),
        Route("/static/core/{asset}", core_api.asset),
    ]


def read_routes(
    record: Record, resolver: Resolver, gateway: Gateway
) -> list[Route]:
    """The same six reads, mounted where the one app can reach them.

    **Not a second implementation and not a proxy: the very handlers from**
    :func:`vista.core.api.routes`, re-pathed under ``/chat/api/``. Vista's API
    still answers exactly six reads and no route here writes anything; what has
    changed is that the chat is now the whole web app --
    the four pages and a thing's own view are drawn in it -- and a page binds
    through the six reads by a recorded decision, because a page that needed
    the chat's binder could not be drawn with the chat stopped.

    Why they are re-served here rather than fetched from the API's own port:
    the author reads this over a tailnet from another machine, and a screen
    whose values come from a second origin needs that second port reachable
    and CORS-opened on a read-only API. One app, one origin. The standalone
    pages app is untouched and answers the same six at ``/api/`` with this
    process stopped.
    """
    return [
        Route(f"/chat{route.path}", route.endpoint, methods=["GET"])
        for route in core_api.routes(record, resolver, gateway)
    ]


#: The shell's own files, named one by one. **Never a directory.**
#: Serving the folder would make every file that ever lands beside the script a
#: public one, and the first mistake that makes is the day a note or a fixture
#: is dropped there. A document, its chrome, the logic that turns a stream into
#: a turn, and the arithmetic of the board's grid -- which is its own file
#: because a layout that can be checked by `node` without a browser is a layout
#: whose reflow can be checked at all.
SHELL = {
    "chat.html": "text/html",
    "chat.css": "text/css",
    "chat.js": "text/javascript",
    "grid.js": "text/javascript",
}


def _shell(request: Request) -> Response:
    """The chat's own document, its stylesheet and its script.

    Only the three the shell is made of. Everything shared with the pages --
    the renderer, the widgets, the parts, the catalog -- is served by the API
    module's asset handler against its own allow-list, so the two processes
    hand a reader the same bytes and there is one list saying what exists.
    """
    name = request.path_params.get("asset") or "chat.html"
    kind = SHELL.get(name)
    if kind is None:
        return Response("no such asset", status_code=404)
    path = Path(__file__).resolve().parent.parent / "static" / "chat" / name
    return Response(path.read_text(encoding="utf-8"),
                    media_type=f"{kind}; charset=utf-8")


async def _stream(
    chat: Chat, session_id: str, question: str, request: Request
) -> AsyncIterator[bytes]:
    """Bridge the provider's blocking stream onto the response, chunk by chunk.

    The provider reads lines from a child process, which blocks; the server is
    asynchronous. A thread and a queue is the whole bridge -- deliberately not
    an executor pool, because one turn is one child and a pool would invite a
    second one to be running when the first has not finished.
    """
    loop = asyncio.get_running_loop()
    hopper: queue.Queue[Any] = queue.Queue()
    END = object()

    def pump() -> None:
        try:
            for chunk in chat.turn(session_id, question):
                hopper.put(chunk)
        except Exception as exc:  # noqa: BLE001 - reported, never swallowed
            hopper.put({"kind": "failed", "why": str(exc)})
        finally:
            hopper.put(END)

    worker = threading.Thread(target=pump, name=f"turn-{session_id}", daemon=True)
    worker.start()
    yield _sse("open", {"session": session_id, "asked": question})
    while True:
        chunk = await loop.run_in_executor(None, hopper.get)
        if chunk is END:
            break
        yield _sse(str(chunk.get("kind") or "chunk"), chunk)
        if await request.is_disconnected():
            # The reader left. The child is waited for by the provider's own
            # `finally`, so nothing is orphaned -- but nothing is written to
            # the socket either.
            break


def _sse(name: str, payload: dict[str, Any]) -> bytes:
    return f"event: {name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n".encode()


async def _body(request: Request) -> dict[str, Any]:
    try:
        got = await request.json()
    except Exception:  # noqa: BLE001 - a bad body is a 400, not a traceback
        return {}
    return got if isinstance(got, dict) else {}


def _session(session: Any) -> dict[str, Any]:
    return {"id": session.id, "title": session.title,
            "opened_at": session.opened_at, "turns": session.turns,
            # What the reader said about the thread itself, so the rail can
            # draw the pinned ones at the top without asking a second time.
            "pinned": bool(getattr(session, "pinned", False))}


# -------------------------------------------------------------------- app


def build(
    *,
    record_path: str | None = None,
    sessions_path: str | None = None,
    dashboards_path: str | None = None,
    api: str = "http://127.0.0.1:8771",
    reads: str | None = None,
    allowed_hosts: list[str] | None = None,
    cwd: str | None = None,
    executable: str | None = None,
    ask: Callable[..., Iterator[dict[str, Any]]] | None = None,
    provider: str = "claude",
    mcp: tools_module.Servers | None = None,
) -> Starlette:
    """The chat process, over one record and one session file.

    It opens Vista's record **to read it**: the binder needs the six reads and
    the honest way to have them is the classes that implement them. The ONE
    thing it writes is the agent's own tool calls -- see
    :mod:`vista.chat.recording` -- and that is an append to the same log the
    screens read, attributed to the reading session. Vista's API still answers
    six reads and has no write route; the record is still append-only, with no
    UPDATE and no DELETE anywhere in the path a turn takes.
    """
    record = Record(record_path)
    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    resolver.refresh()
    gateway = Gateway(artifacts)
    chat = Chat(
        Store(sessions_path),
        Binder(record, resolver, gateway),
        ask=ask or PROVIDERS[provider],
        # **Where the agent is allowed to put its feet.** A provider that can
        # write in its working directory must not be handed the project: the
        # default is an empty scratch directory, so "workspace-write" means a
        # workspace with nothing of anyone's in it. The record is not reachable
        # from there, and has no write door in any case.
        cwd=cwd or str(_scratch()),
        api=api,
        reads=reads,
        executable=executable,
        # The same record object the binder reads through, so a chart appended
        # mid-turn is resolvable by the binder in the same turn. Two
        # connections would have been two opinions about how far the record
        # has got.
        record=record,
        mcp=mcp,
    )
    # **The boards live beside the sessions, for the same reason.** A pinned
    # composition is this process's own note about what a reader wants watched;
    # it is not something a tool said about its work, so it is not the record's.
    boards = dashboards.Store(dashboards_path)
    app = Starlette(routes=[
        *read_routes(record, resolver, gateway),
        *routes(chat),
        *dashboards.routes(boards, chat.binder),
    ])
    app.state.chat = chat
    app.state.boards = boards
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts)
    return app
