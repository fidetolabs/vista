"""A third provider: the same Codex, kept warm, so the prose arrives as it is written.

**The transport was never the thing that was slow; the provider's mouth was.**
``vista chat --provider codex`` spawns ``codex exec --json`` for the turn, and
that command reports COMPLETED ITEMS -- a finished command, a finished message.
Measured on a trivial question it emitted four events, first at 0.80s and the
last at 7.70s, which means the answer lands in one lump however good the SSE
between here and the browser is. ``codex app-server`` speaks the same work over
newline-delimited JSON-RPC and emits ``item/agentMessage/delta``, which is the
token stream itself, so a reader watches the sentence being written instead of
watching a spinner and then reading a paragraph.

Why a delta is not a turn
-------------------------

This module adds exactly one event to the vocabulary the chat already speaks:
``{"kind": "delta", "text": ...}``. **A delta is for the reader's eye and for
nothing else.** What is STORED is still the completed ``text`` of the finished
``agentMessage`` item, which arrives after the last delta and replaces the
preview the deltas drew -- so the record and a replayed thread are byte-for-byte
what they were before this file existed, and a turn read back tomorrow is the
answer rather than a pile of fragments. The screen accumulates deltas; the store
never sees one.

Why one process is kept alive, and what that costs
--------------------------------------------------

**Vista executes nothing and supervises nothing except the one provider process
it was already spawning per turn.** That rule is what makes an observability
tool trustworthy -- a thing that watches other processes must not become a thing
that needs watching -- so keeping a process warm is only allowed because it is
the SAME one process, not a new kind of dependency:

* It is started lazily by the first turn, which means **no reading surface ever
  starts it.** A page, a replay, a dashboard and all six API reads touch nothing
  here; the record opens and draws with this module never imported.
* It dies with the chat server. Its stdin is the chat process's pipe, so the
  moment this process goes -- cleanly or by signal -- the child reads EOF and
  exits on its own. :func:`atexit` asks it politely first. Nothing polls it,
  nothing restarts it on a schedule, and there is no supervisor.
* It is restarted only when a turn finds it dead, and the death is reported in
  **the provider's own words**: whatever ``codex app-server`` wrote on stderr
  goes back as a refusal, because a sentence Vista made up about why another
  tool failed is exactly the invention this product exists to refuse.
* One turn at a time. A second question waits on :data:`_TURN` rather than
  racing the first down one pipe, which is the same discipline ``codex exec``
  had when one turn was one child.

What the protocol is, since the field names are not guessable
-------------------------------------------------------------

``initialize`` then the ``initialized`` notification, then ``thread/start``
(``sandbox`` is hyphenated -- ``read-only``, ``workspace-write``,
``danger-full-access``; ``readOnly`` is rejected as an unknown variant) and
``turn/start`` with the thread the server minted. Everything after that is a
server notification. The authority for every field name is the server's own
schema, ``codex app-server generate-json-schema``, and this module follows it
rather than the shape of the ``codex exec`` JSONL, which is a different wire.

The thread id is still the record's, not this module's. ``provider_session``
comes out of the turn it was minted in, exactly as in :mod:`vista.chat.codex`;
what the warm process additionally remembers is only which threads it has
already LOADED, which is a fact about a live pipe rather than a second opinion
about which thread a Vista session is.

The reader's own MCP servers, and what this module does with them
-----------------------------------------------------------------

``thread/start`` takes a free-form ``config`` in the same shape
``~/.codex/config.toml`` holds, so the servers a reader declared to
``vista chat`` (see :mod:`vista.chat.tools`) are handed over as
``config.mcp_servers`` and the provider starts them. **Vista starts none of
them**: they are the provider's children, the provider is this module's one
child, and a chat process that died would take the whole tree with it.

Two things this module then does, and neither is optional:

* it asks ``mcpServerStatus/list`` once the thread has actually run, and yields
  what came back, so a server that was declared and did not come up is reported
  **in the server's own sentence** rather than silently missing from the agent's
  hands. The answer also carries each server's own tool catalog, which is what
  the chat declares into the record.

  **The timing of that read is load-bearing and was got wrong once.** Asked
  between ``thread/start`` and ``turn/start`` it races the thread's own
  connections and the provider starts a SECOND copy of each server -- which is
  free for a server that is pure computation and fatal for one that owns a port:
  Vela binds its browser port before it speaks MCP, so the second copy died with
  ``Cannot serve on 127.0.0.1:8768 -- Address already in use`` and the status
  then reported Vela unreachable while the thread's own Vela was serving
  perfectly. Asked after the turn, the read reuses the connection the thread
  already has, and the answer is about the server the agent actually called.
  Once per thread, because the second asking is the same race again;
* it reports an ``mcpToolCall`` item as a call and a result, the way it already
  does a ``commandExecution``, and carries the item's own ``server``, ``tool``,
  ``arguments``, ``result`` and ``error`` fields beside them so the chat process
  can append the call to the record. **The field names are the schema's**
  (``codex app-server generate-json-schema``, ``v2/ItemStartedNotification.json``
  → ``ThreadItem`` → ``McpToolCallThreadItem``), not guesses: ``status`` is one
  of ``inProgress``, ``completed``, ``failed``; a failure carries
  ``error.message``; a result carries ``content`` and ``structuredContent``.

One boundary stated rather than implied: **the provider reads the reader's own
``~/.codex/config.toml`` and merges Vista's declarations into it**, so the
servers it reports are a superset of the servers Vista was told about. Vista
cannot un-declare what the reader configured for his own Codex, and pretending
otherwise would be a safety claim that is not true. What Vista does enforce is
narrower and is enforced: only the declared servers are declared into the
record, and a call naming any other server is refused by name and never
appended as this reading session's work.

Recording is deliberately NOT done here. An adapter reports; the chat process
writes. That keeps the one thing in Vista that appends to the record in the one
place that already appends to anything, and it means a second provider that
learns to call MCP servers needs no second copy of the recorder.
"""
from __future__ import annotations

import atexit
import json
import queue
import shutil
import subprocess
import threading
import time
from typing import Any, Iterator

from vista.chat.provider import PROMPT, ProviderFailed, _extract, _short, tool_sentence
from vista.core import catalog

#: The executable, by the name it installs itself under, and the one subcommand
#: this module speaks to. ``exec`` is the other provider's and stays there.
CODEX = "codex"
APP_SERVER = "app-server"

#: What the sandbox is allowed to be, and why it is this rather than read-only.
#:
#: **Codex's read-only sandbox blocks the loopback network too**, which the
#: other provider found the hard way: an agent told to read Vista over curl got
#: `exit 7, connection refused` on every read and then composed widgets for
#: things it had not looked up. The narrowest setting that lets it read Vista is
#: `workspace-write` with network on, and the workspace it may write in is the
#: scratch directory the chat process hands it, not the project and not the
#: record -- which has no write door in any case.
SANDBOX = "workspace-write"
NETWORK = {"sandbox_workspace_write": {"network_access": True}}

#: What the provider is told to do about approvals, and this is the one place
#: the reader's declaration turns into permission.
#:
#: **`never` is not "no approvals", it is "refuse anything that needs one".**
#: Codex asks before running an MCP tool that is not marked read-only, and under
#: `never` it refuses the call outright -- Vela's own `create_dashboard` came
#: back `MCP tool call requires approval, but approval policy is never` and the
#: agent honestly reported that it could not draw. `on-request` makes the
#: provider ASK, over `mcpServer/elicitation/request`, naming the server and the
#: tool; and that question has an answer Vista already holds, because
#: `--mcp vela=...` IS the reader saying *this server may run*.
#:
#: So the elicitation is answered here from the declared set and nowhere else:
#: **accepted for a server the reader declared, declined by name for any other.**
#: That is what makes "the agent may call the declared servers and nothing else"
#: a gate rather than a report -- the provider merges this machine's own Codex
#: configuration and holds servers Vista was never told about, and a call on one
#: of those is stopped here before it runs.
#:
#: Everything that is not an MCP tool call is still declined, for the original
#: reason: nobody is here to answer it.
ASK_SO_VISTA_CAN_ANSWER = "on-request"
NO_ASKING = "never"

#: How the provider marks an elicitation that is really a tool-call approval,
#: and the names it carries. Read from the wire rather than guessed: the
#: schema's `_meta` is free-form and these are the keys Codex fills in.
APPROVAL_KIND = "codex_approval_kind"
TOOL_CALL_APPROVAL = "mcp_tool_call"
ACCEPT = {"action": "accept", "content": {}}
DECLINE = {"action": "decline"}

#: The request that asks the provider which of the declared MCP servers came up,
#: what each offers in its own words, and whose did not. ``detail`` is narrowed
#: to the two things Vista has any use for -- the tool catalog, which becomes the
#: declarations in the record, and the auth state, which is half of why a server
#: is unreachable. Resources and prompts are not asked for, because Vista has
#: nowhere to say them.
MCP_STATUS = "mcpServerStatus/list"
MCP_DETAIL = "toolsAndAuthOnly"
MCP_STATUS_TIMEOUT = 60.0

#: How long a handshake, a thread and a turn may take before this gives up.
#: A turn is generous because a turn is a model thinking; a handshake is not,
#: because a handshake that has not answered in ten seconds is a broken binary
#: and saying so beats waiting for it.
HANDSHAKE_TIMEOUT = 10.0
THREAD_TIMEOUT = 60.0
TURN_TIMEOUT = 900.0

#: Requests the server may send back, and the answer each gets. Every one of
#: them is a question for a human who is not here, so each is declined with the
#: narrowest honest answer its schema allows.
#:
#: ``mcpServer/elicitation/request`` is deliberately NOT here: it is the one
#: question the reader has already answered, on the command line, and it is
#: answered against the declared set in :func:`_approve`.
DECLINED: dict[str, dict[str, Any]] = {
    "item/commandExecution/requestApproval": {"decision": "decline"},
    "item/fileChange/requestApproval": {"decision": "decline"},
    "applyPatchApproval": {"decision": "decline"},
    "execCommandApproval": {"decision": "decline"},
    "item/permissions/requestApproval": {"permissions": {}, "scope": "turn"},
}

#: The elicitation the provider raises before running an MCP tool.
ELICITATION = "mcpServer/elicitation/request"

#: One turn at a time over one pipe. Two turns interleaved on a single stdio
#: stream would hand each other's deltas to the wrong reader.
_TURN = threading.Lock()

#: The one warm process, and the lock that makes "get it or start it" one step.
_WARM: "Warm | None" = None
_WARM_LOCK = threading.Lock()

#: Read off the pipe when it closes. A sentinel rather than ``None`` so an
#: actual JSON ``null`` could never be mistaken for the end of the provider.
CLOSED = object()


class Warm:
    """One live ``codex app-server``, its reader thread, and its threads.

    A thin object on purpose: it owns a pipe and a parsing loop, and every
    decision about what a message MEANS is made in :func:`_read`, where it can
    be tested without a subprocess.
    """

    def __init__(self, binary: str, cwd: str | None, env: dict[str, str] | None,
                 config: dict[str, Any] | None = None):
        self.binary = binary
        self.cwd = cwd
        #: The reader's own declarations, in the provider's own config shape.
        #: Merged into every ``thread/start``, never written to a file: a
        #: configuration Vista wrote onto disk would outlive the process that
        #: meant it and would then be a setting nobody chose.
        self.config = dict(config or {})
        self.inbox: queue.Queue[Any] = queue.Queue()
        self.model: str | None = None
        #: Thread ids this process has already loaded. Liveness, not identity:
        #: the id itself came out of the record and goes back into it.
        self.loaded: set[str] = set()
        #: Threads whose MCP servers have already been asked about. Asking twice
        #: restarts the race the module docstring describes.
        self.asked_about_mcp: set[str] = set()
        self.said: list[str] = []
        self._next_id = 0
        try:
            self.proc = subprocess.Popen(  # noqa: S603 - argv is built here
                [binary, APP_SERVER],
                cwd=cwd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise ProviderFailed(f"{binary} {APP_SERVER} would not start: {exc}") from exc
        threading.Thread(target=self._pump, name="codex-app-server",
                         daemon=True).start()
        threading.Thread(target=self._listen, name="codex-app-server-said",
                         daemon=True).start()

    # ------------------------------------------------------------ the pipe

    def _pump(self) -> None:
        """Every line the server writes, parsed, in order, into one queue.

        One queue and not a router keyed by request id, because only one turn
        runs at a time: the caller reads responses and notifications in the
        order the server actually produced them, which is the order a reader
        sees on screen.
        """
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                self.inbox.put(json.loads(line))
            except json.JSONDecodeError:
                # Not JSON means the binary is talking to a human. Kept as the
                # provider's own words so a failure can be reported in them.
                self.remember(line)
        self.inbox.put(CLOSED)

    def _listen(self) -> None:
        """Keep what the server wrote on stderr, so a death can be quoted.

        Drained rather than left in the pipe: a full stderr buffer is a provider
        that stops for a reason nobody can see.
        """
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self.remember(line.strip())

    def remember(self, line: str) -> None:
        if not line:
            return
        self.said.append(line)
        del self.said[:-20]

    def alive(self) -> bool:
        return self.proc.poll() is None

    def send(self, obj: dict[str, Any]) -> None:
        if self.proc.stdin is None or not self.alive():
            raise ProviderFailed(self.why_it_died())
        try:
            self.proc.stdin.write(json.dumps(obj) + "\n")
            self.proc.stdin.flush()
        except (BrokenPipeError, ValueError) as exc:
            raise ProviderFailed(f"{self.why_it_died()} ({exc})") from exc

    def request(self, method: str, params: dict[str, Any]) -> int:
        self._next_id += 1
        self.send({"jsonrpc": "2.0", "id": self._next_id,
                   "method": method, "params": params})
        return self._next_id

    def take(self, timeout: float) -> Any:
        try:
            return self.inbox.get(timeout=timeout)
        except queue.Empty:
            return CLOSED

    def why_it_died(self) -> str:
        """Why the provider is gone, **in the provider's own words.**

        Vista does not write a diagnosis. The exit status is the server's and
        the sentence is the server's; when it said nothing, that is what is
        reported, because "it said nothing" is true and a guess is not.
        """
        code = self.proc.poll()
        said = " · ".join(self.said[-5:]).strip()
        return (f"{CODEX} {APP_SERVER} exited {code}: "
                f"{said or 'it said nothing'}")

    def answer(self, request_id: Any, result: dict[str, Any]) -> None:
        self.send({"jsonrpc": "2.0", "id": request_id, "result": result})

    def close(self) -> None:
        """Ask it to go, then make sure it went.

        Closing stdin is the part that matters and the part that works without
        this being called at all: the server reads EOF and exits. The terminate
        is for the case where it is mid-answer and would rather keep writing.
        """
        if self.proc.poll() is not None:
            return
        try:
            if self.proc.stdin:
                self.proc.stdin.close()
        except Exception:  # noqa: BLE001 - a closed pipe is the goal, not an error
            pass
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    # ------------------------------------------------------- the handshake

    def hello(self) -> None:
        """``initialize``, then the ``initialized`` notification. Once, ever.

        The server answers nothing else until this has happened, which is why it
        is part of starting rather than part of a turn.
        """
        asked = self.request("initialize", {"clientInfo": {
            "name": "vista", "title": "Vista", "version": "0"}})
        while True:
            message = self.take(HANDSHAKE_TIMEOUT)
            if message is CLOSED:
                raise ProviderFailed(self.why_it_died())
            if message.get("id") != asked:
                continue
            if "error" in message:
                raise ProviderFailed(
                    f"{CODEX} {APP_SERVER} refused the handshake: "
                    f"{_why(message['error'])}")
            self.send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
            return

    def thread(self, thread_id: str | None) -> str:
        """The thread this turn runs in, started or resumed, and its id.

        A thread this process has already loaded is used as it stands: the
        resume is what costs a second, and paying it again for a thread already
        open in this very process would be the warm process pretending to be a
        cold one.
        """
        if thread_id and thread_id in self.loaded:
            return thread_id
        params: dict[str, Any] = {
            # **Ask rather than refuse, but only when there is something to ask
            # about.** A chat with no declared servers keeps the old policy
            # exactly, so nothing about a turn that calls no tool changes.
            "approvalPolicy": (ASK_SO_VISTA_CAN_ANSWER if self.config.get("mcp_servers")
                               else NO_ASKING),
            "sandbox": SANDBOX,
            "config": NETWORK | self.config}
        if self.cwd:
            params["cwd"] = self.cwd
        if thread_id:
            params["threadId"] = thread_id
        asked = self.request("thread/resume" if thread_id else "thread/start",
                             params)
        while True:
            message = self.take(THREAD_TIMEOUT)
            if message is CLOSED:
                raise ProviderFailed(self.why_it_died())
            if message.get("id") != asked:
                continue
            if "error" in message:
                raise ProviderFailed(
                    f"{CODEX} {APP_SERVER} would not open the thread: "
                    f"{_why(message['error'])}")
            result = message.get("result") or {}
            self.model = result.get("model") or self.model
            named = _thread_id(result)
            if not named:
                raise ProviderFailed(
                    f"{CODEX} {APP_SERVER} opened a thread without naming it")
            self.loaded.add(named)
            return named

    def mcp_status(self, thread_id: str) -> list[dict[str, Any]]:
        """What the provider says about each declared MCP server, in its words.

        Asked **after** the thread has run, so the read reuses the connections
        the thread already holds rather than starting a second copy of every
        server -- see the module docstring for the port collision that taught
        this -- and asked once per thread for the same reason.

        A provider that does not answer this at all comes back empty rather
        than raising: an older app-server is a provider with no opinion about
        MCP servers, and that is not a reason to fail a turn.
        """
        if thread_id in self.asked_about_mcp:
            return []
        self.asked_about_mcp.add(thread_id)
        asked = self.request(MCP_STATUS, {"threadId": thread_id,
                                          "detail": MCP_DETAIL})
        while True:
            message = self.take(MCP_STATUS_TIMEOUT)
            if message is CLOSED:
                return []
            if message.get("id") != asked:
                # A notification that arrived while waiting. Put it back: it
                # belongs to the turn and dropping it would lose a delta.
                self.inbox.put(message)
                continue
            if "error" in message:
                return []
            return list((message.get("result") or {}).get("data") or [])


def _thread_id(result: dict[str, Any]) -> str | None:
    """The id out of a ``thread/start`` or ``thread/resume`` result.

    Both spellings are read because both have been seen on the wire: the schema
    nests the thread under ``thread``, and a flat ``threadId`` answered the same
    question when the handshake was proven by hand.
    """
    nested = result.get("thread")
    if isinstance(nested, dict) and nested.get("id"):
        return str(nested["id"])
    return str(result["threadId"]) if result.get("threadId") else None


def _why(error: Any) -> str:
    """A JSON-RPC error as one sentence, and it is the server's sentence."""
    if isinstance(error, dict):
        said = str(error.get("message") or "")
        data = error.get("data")
        if data:
            said = f"{said} ({json.dumps(data)[:200]})" if said else json.dumps(data)[:200]
        return said or json.dumps(error)[:200]
    return str(error)


def _approve(params: dict[str, Any], mcp: Any) -> tuple[dict[str, Any], str]:
    """Answer one elicitation, and say in one sentence why it was answered so.

    **The reader's ``--mcp`` declaration is the approval.** An elicitation whose
    ``_meta.codex_approval_kind`` is ``mcp_tool_call`` names the server it is
    about; if the reader declared that server, this accepts, because accepting
    is the whole content of having declared it. If he did not -- and the
    provider holds this machine's own Codex servers besides Vista's -- it
    declines, and the sentence names the server so a reader can see what was
    stopped.

    Anything else a server elicits is a question for a person, and there is no
    person: it is declined, which is the narrowest honest answer.
    """
    said = params.get("_meta") or {}
    server = str(params.get("serverName") or "")
    tool = str(said.get("tool_name") or "")
    if said.get(APPROVAL_KIND) != TOOL_CALL_APPROVAL:
        return DECLINE, (f"{server} asked the reader something this chat has "
                         f"nobody to answer with, so it was declined: "
                         f"{params.get('message') or 'it did not say what'}")
    if mcp is not None and mcp.allows(server):
        return ACCEPT, f"{server} may run {tool}: you declared {server}"
    return DECLINE, (
        f"{server} is not a server this chat was given, so {tool or 'that call'} "
        f"was declined. It may call "
        f"{', '.join(getattr(mcp, 'names', None) or []) or 'nothing'}.")


def warm(binary: str, cwd: str | None, env: dict[str, str] | None,
         config: dict[str, Any] | None = None) -> Warm:
    """The one warm server, started if there is not one or if the one there died.

    **Started here and nowhere else**, which is how "no reading surface starts a
    process" stays true: this function is reachable only from :func:`ask`, and
    :func:`ask` is reachable only from a posted question.
    """
    global _WARM
    with _WARM_LOCK:
        if _WARM is not None and _WARM.alive():
            return _WARM
        if _WARM is not None:
            # It died between turns or during one. The sentence it left behind
            # is kept on the old object, so the caller can say what happened
            # with the words the provider used.
            _WARM = None
        fresh = Warm(binary, cwd, env, config)
        fresh.hello()
        _WARM = fresh
        return fresh


def stop() -> None:
    """Close the warm server, if there is one. Registered with :mod:`atexit`."""
    global _WARM
    with _WARM_LOCK:
        if _WARM is not None:
            _WARM.close()
            _WARM = None


atexit.register(stop)


def ask(
    question: str,
    *,
    session_id: str,
    resume: bool,
    surface: str,
    api: str = "http://127.0.0.1:8771",
    cwd: str | None = None,
    executable: str | None = None,
    provider_session: str | None = None,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    mcp: Any = None,
    **_ignored: Any,
) -> Iterator[dict[str, Any]]:
    """Ask the warm Codex one question and stream what comes back.

    The same signature and the same chunks as :func:`vista.chat.codex.ask`, with
    one kind added: ``delta``, the tokens as they are written. Everything the
    chat process stores still comes from the completed items, so a provider
    swapped in here changes what a reader WATCHES and nothing about what Vista
    keeps.

    ``provider_session`` is the Codex thread id this session was last answered
    in, read back out of the record by the caller. When a resume is asked for
    without one, a fresh thread is started and that is said out loud as
    ``noise``, because a thread that quietly forgot its own context is a thread
    nobody can explain.

    ``mcp`` is the reader's declared servers (:class:`vista.chat.tools.Servers`).
    They become ``config.mcp_servers`` on ``thread/start``, and once the thread
    is open the provider is asked what became of each -- which is yielded as
    ``{"kind": "servers"}`` for the caller to declare into the record and to
    report. Nothing is declared when nothing was declared: a chat with no
    servers sends the same handshake it sent before this existed.
    """
    binary = executable or shutil.which(CODEX)
    if not binary:
        raise ProviderFailed(
            f"the {CODEX!r} CLI is not on PATH; point `vista chat --codex` at it"
        )

    prompt = PROMPT.format(api=api, surface=surface, catalog=catalog.as_json(),
                           tools=tool_sentence(mcp))
    # The app server has `baseInstructions`, and the instructions are NOT put
    # there: they carry the surface id, which is this turn's and not the
    # thread's, and instructions set on a warm thread would outlive the turn
    # that needed them. They ride with the question, as they do for `codex
    # exec`, separated by a rule the model can see so the reader's own words
    # stay identifiable as theirs.
    asked = f"{prompt}\n\n---\n\nThe reader asks:\n\n{question}"

    lost_thread = None
    if resume and not provider_session:
        lost_thread = (
            "this thread has turns but no Codex thread id was kept, so Codex "
            "is being asked fresh and will not remember the earlier turns. "
            "The turns themselves are Vista's and are unaffected."
        )

    with _TURN:
        server = warm(binary, cwd, env,
                      mcp.config() if mcp is not None else None)
        if lost_thread:
            yield {"kind": "noise", "line": lost_thread}
        # Anything still in the queue belongs to a turn that is already over --
        # a late token count, a status change. It is dropped rather than shown,
        # because an event from the previous answer drawn into this one would be
        # the chat attributing a sentence to the wrong question.
        while not server.inbox.empty():
            if server.take(0) is CLOSED:
                raise ProviderFailed(server.why_it_died())

        thread_id = server.thread(provider_session if resume else None)
        yield {"kind": "started", "session": thread_id,
               "model": server.model, "tools": []}

        server.request("turn/start", {
            "threadId": thread_id,
            "input": [{"type": "text", "text": asked}],
        })

        deadline = time.monotonic() + (timeout if timeout is not None
                                       else TURN_TIMEOUT)
        while True:
            left = deadline - time.monotonic()
            message: Any = server.take(left) if left > 0 else CLOSED
            if message is CLOSED:
                if not server.alive():
                    # **The death is reported, never papered over.** The next
                    # turn starts a fresh server; this one is refused in the
                    # words the provider left behind.
                    raise ProviderFailed(server.why_it_died())
                raise ProviderFailed(
                    f"{CODEX} {APP_SERVER} said nothing for "
                    f"{timeout if timeout is not None else TURN_TIMEOUT:.0f}s")

            method = message.get("method")
            if method and message.get("id") is not None:
                if method == ELICITATION:
                    # **The one question the reader has already answered.**
                    # Answered against the declared set, and the answer is said
                    # out loud either way: a reader must be able to see both
                    # that a tool ran because he declared its server, and that
                    # one was stopped because he did not.
                    answered, why = _approve(message.get("params") or {}, mcp)
                    server.answer(message["id"], answered)
                    yield {"kind": "noise", "line": why}
                    continue
                # A question for a human who is not here. Declined, and the
                # decline is shown: a reader should know the agent asked.
                answer = DECLINED.get(method)
                if answer is not None:
                    server.answer(message["id"], answer)
                    yield {"kind": "noise",
                           "line": f"{method} was declined; this agent reads "
                                   f"Vista and composes, and nobody is here "
                                   f"to approve anything else"}
                continue
            if method is None:
                # A response to turn/start. Its own failure is the turn's.
                if "error" in message:
                    yield {"kind": "refusal", "why": _why(message["error"])}
                    return
                continue

            for chunk in _read(method, message.get("params") or {}):
                if chunk.get("kind") == "done":
                    if mcp:
                        # **What became of the servers the reader declared**,
                        # asked now that the thread's own connections exist.
                        # The chat turns it into declarations in the record and
                        # into a sentence for any that did not come up; neither
                        # is a thing a turn is allowed to end without.
                        status = server.mcp_status(thread_id)
                        if status:
                            yield {"kind": "servers", "declared": mcp.names,
                                   "servers": status}
                    yield chunk
                    return
                yield chunk


def _read(method: str, params: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """One server notification, as the chat's own events.

    Read defensively, like both other adapters: a notification this has not met
    is passed over rather than raised on, because a server that added an event
    should not take the chat down. The server has eighty of them and this reads
    the handful that are work a reader can see.
    """
    if method == "item/agentMessage/delta":
        # **The token stream, and the only reason this module exists.** It is
        # not kept and not stored: the completed item below is the answer.
        delta = params.get("delta")
        if delta:
            yield {"kind": "delta", "text": str(delta)}
        return

    if method in ("item/started", "item/completed"):
        item = params.get("item") or {}
        itype = item.get("type")
        done = method == "item/completed"

        if itype == "commandExecution":
            # The call on the way out, the result on the way back, which is
            # what lets the chat show a call BEFORE what it returned -- and
            # here, unlike `codex exec`, the server genuinely reports the two
            # moments separately.
            if not done:
                yield {"kind": "tool", "id": item.get("id"), "name": "command",
                       "input": {"command": item.get("command")}}
            else:
                yield {"kind": "result", "id": item.get("id"),
                       "ok": (item.get("exitCode") in (0, None)),
                       "said": _short(item.get("aggregatedOutput"))}
            return

        if itype == "mcpToolCall":
            # **One of the reader's own tools, which is the thing this chat
            # learned to do.** The field names are the app-server's schema's,
            # generated rather than guessed: `server`, `tool`, `arguments`,
            # `status` (inProgress | completed | failed), `result` (with
            # `content` and `structuredContent`) and `error.message`.
            #
            # The item's own fields ride along under `mcp` so the chat process
            # can append the call to the record. Nothing is summarised here:
            # `said` is the short form for the row on screen, and the whole
            # answer is handed over beside it for the record.
            name = f"{item.get('server')}/{item.get('tool')}"
            if not done:
                yield {"kind": "tool", "id": item.get("id"), "name": name,
                       "input": item.get("arguments"),
                       "mcp": {"server": item.get("server"),
                               "tool": item.get("tool"),
                               "arguments": item.get("arguments"),
                               "status": item.get("status")}}
            else:
                failed = item.get("error") or {}
                answer = item.get("result")
                yield {"kind": "result", "id": item.get("id"),
                       "ok": item.get("status") != "failed",
                       # The server's own sentence when it refused, and what it
                       # returned when it did not. Never Vista's words for
                       # either.
                       "said": _short(failed.get("message") if failed
                                      else (answer or item.get("status"))),
                       "mcp": {"server": item.get("server"),
                               "tool": item.get("tool"),
                               "arguments": item.get("arguments"),
                               "status": item.get("status"),
                               "result": answer,
                               "error": failed.get("message")}}
            return

        if itype in ("webSearch", "fileChange", "dynamicToolCall"):
            if not done:
                yield {"kind": "tool", "id": item.get("id"), "name": str(itype),
                       "input": {k: v for k, v in item.items()
                                 if k not in ("id", "type")}}
            else:
                yield {"kind": "result", "id": item.get("id"),
                       "ok": item.get("status") != "failed",
                       "said": _short(item.get("result") or item.get("status"))}
            return

        if itype == "agentMessage" and done:
            # **The completed text is the turn.** It arrives after the last
            # delta, carries the fenced composition the deltas were only a
            # preview of, and is what the store keeps.
            text = item.get("text") or ""
            prose, found = _extract(text)
            if prose.strip():
                yield {"kind": "text", "text": prose.strip()}
            yield from found
        return

    if method == "item/mcpToolCall/progress":
        # A tool saying how far it has got, in its own sentence. Shown and not
        # recorded: the record keeps what a call reported about itself, and a
        # progress message with no number in it is a word for the reader's eye.
        said = params.get("message")
        if said:
            yield {"kind": "noise", "line": str(said)}
        return

    if method == "mcpServer/startupStatus/updated":
        # A declared server coming up, or failing to. **Its own sentence**, and
        # the provider's own status word; Vista writes neither.
        name = params.get("name")
        status = params.get("status")
        failed = params.get("error")
        if failed:
            yield {"kind": "noise", "line": f"{name}: {failed}"}
        elif status in ("failed", "cancelled"):
            yield {"kind": "noise",
                   "line": f"{name}: the provider reports it {status}"}
        return

    if method == "error":
        error = params.get("error") or {}
        yield {"kind": "refusal",
               "why": str(error.get("message")
                          or "Codex reported an error without saying what")}
        return

    if method == "turn/completed":
        turn = params.get("turn") or {}
        failed = turn.get("error")
        if failed:
            yield {"kind": "refusal",
                   "why": str((failed or {}).get("message")
                              or "the Codex turn failed")}
        usage = turn.get("usage") or {}
        yield {"kind": "done", "subtype": "failed" if failed else "success",
               "tokens": usage.get("outputTokens")}
