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

from vista.chat.provider import PROMPT, ProviderFailed, _extract, _short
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
#:
#: Approvals are never asked because nobody is there to answer. An approval
#: request that arrived anyway is declined below rather than ignored, because a
#: request left unanswered on a JSON-RPC pipe is a turn that hangs forever.
SANDBOX = "workspace-write"
NETWORK = {"sandbox_workspace_write": {"network_access": True}}
NO_ASKING = "never"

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
DECLINED: dict[str, dict[str, Any]] = {
    "item/commandExecution/requestApproval": {"decision": "decline"},
    "item/fileChange/requestApproval": {"decision": "decline"},
    "applyPatchApproval": {"decision": "decline"},
    "execCommandApproval": {"decision": "decline"},
    "item/permissions/requestApproval": {"permissions": {}, "scope": "turn"},
}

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

    def __init__(self, binary: str, cwd: str | None, env: dict[str, str] | None):
        self.binary = binary
        self.cwd = cwd
        self.inbox: queue.Queue[Any] = queue.Queue()
        self.model: str | None = None
        #: Thread ids this process has already loaded. Liveness, not identity:
        #: the id itself came out of the record and goes back into it.
        self.loaded: set[str] = set()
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
        params: dict[str, Any] = {"approvalPolicy": NO_ASKING,
                                  "sandbox": SANDBOX, "config": NETWORK}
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


def warm(binary: str, cwd: str | None, env: dict[str, str] | None) -> Warm:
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
        fresh = Warm(binary, cwd, env)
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
    """
    binary = executable or shutil.which(CODEX)
    if not binary:
        raise ProviderFailed(
            f"the {CODEX!r} CLI is not on PATH; point `vista chat --codex` at it"
        )

    prompt = PROMPT.format(api=api, surface=surface, catalog=catalog.as_json())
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
        server = warm(binary, cwd, env)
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

        if itype in ("webSearch", "mcpToolCall", "fileChange", "dynamicToolCall"):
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
