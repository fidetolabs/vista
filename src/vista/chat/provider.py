"""The provider: one function, question in, messages out.

**The adapter seam is one function and the implementation is the Claude Code
CLI.** No daemon, no gateway, no runtime a reader has to install and patch
before the chat opens once: ``claude -p`` is spawned for the turn, streams,
answers and exits. A tool whose job is watching other processes must not add a
process that needs watching, and that rules out every provider that is a
server -- including the Hermes gateway, which is where the word *gateway* in
this plan came from and why it was retired.

Two properties of that command carry two tasks on their own.
``--output-format stream-json`` reports the agent's tool calls **as they
happen**, so the chat shows what it is calling while it calls it. ``--resume
<session-id>`` makes one Vista session one Claude Code session: a thread is a
session, resumed by its id, and not one context forever.

How the agent emits A2UI, and why this way
------------------------------------------

The system prompt carries the catalog, and the agent answers with **fenced
``a2ui`` blocks of JSON messages** which this adapter extracts and validates
through :func:`vista.core.catalog.check`. That is the simplest honest route and
it was chosen over the two alternatives for reasons worth stating:

* A *tool* the agent calls to emit a surface would need something listening for
  the call -- an MCP server, which is a process, which is the thing this design
  refuses.
* *Structured output* on the final message would hold the whole answer back
  until the turn ended, which throws away the streaming that T-10 is built on.

A fenced block costs one regular expression and keeps both properties: the
agent streams, and every message it emits is held against the catalog before
anything reaches a renderer.

**A refusal is handed back verbatim.** When a composed component is not in the
catalog, or is missing a property, the catalog's own sentence goes back to the
agent -- a model told *which* property it got wrong fixes it on the next
message, and one told "invalid" guesses again. The refused message is not
rendered: a surface that drops the one widget it could not place is a screen
answering a different question.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any, Iterator, Sequence

from vista.core import catalog
from vista.chat.binding import MESSAGES, UPDATE_COMPONENTS

#: The executable, by the name it installs itself under.
CLAUDE = "claude"

#: Fenced blocks the adapter reads as A2UI. ``a2ui`` is the one to prompt for;
#: ``json`` is accepted because a model that has just been handed a JSON
#: catalog will sometimes reach for it, and refusing on the fence rather than
#: on the content would be refusing the right answer for the wrong reason.
FENCE = re.compile(r"```(a2ui|json)\s*\n(.*?)```", re.DOTALL)

#: What the agent is told it may run. Narrow on purpose: the agent's job is to
#: *read* Vista and compose from the catalog, and a provider that can edit the
#: machine to answer a question about a chart has misunderstood the question.
ALLOWED_TOOLS: tuple[str, ...] = ("Bash(curl:*)", "WebFetch", "Read", "Grep", "Glob")

PROMPT = """\
You are the composer behind Vista's chat. A reader asks a question and you
answer by arranging WIDGETS Vista already knows how to draw. You do not draw
them and you do not fill them in.

The rules, and they are mechanical -- a message that breaks one is refused at
the boundary and handed back to you:

1. Compose only from the catalog below. A component Vista does not advertise is
   refused with the list of the ones it does.
2. A widget names an ADDRESS. Vista fetches what the address holds, server-side,
   after your message leaves you. Never put a value you read into a widget.
3. Prose goes in a `Note` and carries no numbers. Say what you looked at and
   what you make of it; a value belongs in a widget that fetched it.

You read Vista through its API at {api}, which has exactly six reads:

  GET /api/resolve/<address>   one thing, with its relations
  GET /api/graph?root=&depth=  what feeds a thing and what it feeds
  GET /api/search?q=&kind=     addresses whose text matches (empty q is all)
  GET /api/content/<address>   an artifact's bytes, from the tool that owns it
  GET /api/log?prefix=&limit=  a raw slice of the record
  GET /api/live                the record as it arrives

Reading is how you find out WHICH addresses to compose with. Use curl.

{tools}
Say your answer in one or two plain sentences FIRST, before any fenced block.
Those sentences are what the reader watches arrive word by word while the rest
is still being written; a turn that opens with the fence shows him a blank page
until the whole composition has been typed. Then answer with one or more fenced
```a2ui blocks holding A2UI messages, as a JSON object or a list of them. The
messages you may send:

  {{"createSurface": {{"surfaceId": "<id>", "root": "<component id>"}}}}
  {{"updateComponents": {{"surfaceId": "<id>", "components": [
      {{"id": "root", "component": "Column", "children": ["a", "b"]}},
      {{"id": "a", "component": "Note", "properties": {{"text": "..."}}}},
      {{"id": "b", "component": "Thing", "properties": {{"address": "..."}}}}
  ]}}}}

Use surfaceId "{surface}" for this turn. Begin with createSurface, then one
updateComponents. Do not emit updateDataModel: the data model is Vista's to
fill, and anything you put in one would be a number you spoke.

The catalog, which is the whole of what may be drawn:

{catalog}
"""

#: What the agent is told when the reader declared no MCP servers. Said rather
#: than left out: an agent that has been handed no tools should know that, or
#: it will answer *no tool drew this* as though a tool had refused.
NO_TOOLS = """\
You have no tools beyond those reads. When a reader asks for something no tool
has made yet -- a chart of values nobody drew -- say so plainly and show what
the record does hold. Do not apologise for a missing widget: nothing drew it.
"""

#: What the agent is told when the reader HAS declared servers, filled in with
#: their names. The rule it adds is narrow on purpose -- call a tool when the
#: answer does not exist yet, and compose the address of what the tool made --
#: because the prose rule underneath it has not changed at all: a number reaches
#: the screen by binding, never by being typed.
SOME_TOOLS = """\
You can also CALL the reader's own tools, over MCP: {names}. Ask each what it
offers; their own descriptions are their own.

Call one when the question needs something that does not exist in the record
yet, and not otherwise. The clearest case is a chart: if a reader asks to see a
metric drawn and no tool has drawn it, read the values through the six reads,
draw them with vela, and then compose the chart address vela gives you back.
Composing an address is how a picture reaches the screen; describing one is not.

What calling a tool does NOT change:

* You still never state a number, a date or a count in prose. Values reach the
  screen by binding, not by typing -- that is as true of a value you just read
  out of a tool as of one you read out of the record.
* Everything you call is appended to the same record the screens read,
  attributed to this reading session. Call what the question needs and nothing
  else; there is no such thing as an off-the-record call here.
* You may call these servers and no others. A server nobody declared is not
  reachable, and asking for one is a refusal rather than a retry.
"""


def tool_sentence(mcp: Any = None) -> str:
    """The paragraph of the prompt that says what the agent may call.

    One function for all three providers, because the instruction is the
    product's and not any CLI's. A provider that cannot call tools at all is
    handed :data:`NO_TOOLS`, which is the honest sentence for it.
    """
    names = list(getattr(mcp, "names", None) or [])
    if not names:
        return NO_TOOLS
    return SOME_TOOLS.format(names=", ".join(names))


class ProviderFailed(RuntimeError):
    """The provider could not be run, or died. Never a half-answer passed on."""


def ask(
    question: str,
    *,
    session_id: str,
    resume: bool,
    surface: str,
    api: str = "http://127.0.0.1:8771",
    cwd: str | None = None,
    executable: str | None = None,
    allowed_tools: Sequence[str] = ALLOWED_TOOLS,
    env: dict[str, str] | None = None,
    timeout: float | None = None,
    # Accepted and unused: this CLI takes the id Vista chose, so it has no
    # thread of its own to be handed back. The keyword exists because the
    # seam is ONE signature, and a provider that needed a different one would
    # make the seam a promise rather than a fact.
    provider_session: str | None = None,
    **_ignored: Any,
) -> Iterator[dict[str, Any]]:
    """Ask the agent one question and stream what comes back.

    The one function the rest of the chat process knows about. Another provider
    is another function with this signature and touches nothing else -- but
    none is written until something asks for one.

    What is yielded, in the order it arrives:

    ``{"kind": "started"}``   the provider is up, with the session it joined
    ``{"kind": "tool"}``      a tool call, as it is made
    ``{"kind": "result"}``    what that call came back with
    ``{"kind": "text"}``      the agent's own words, with the fences stripped
    ``{"kind": "message"}``   one A2UI message, held against the catalog
    ``{"kind": "refusal"}``   a refused component, in the catalog's own sentence
    ``{"kind": "done"}``      the turn ended, with the provider's own summary

    ``resume`` is the whole of the session discipline. False means *start this
    id*, which the CLI takes as ``--session-id``; True means *continue it*,
    which is ``--resume``. The caller knows which because the store knows
    whether the thread has turns -- and getting it wrong is loud rather than
    quiet, which is why it is a required argument and not a guess made here.
    """
    binary = executable or shutil.which(CLAUDE)
    if not binary:
        raise ProviderFailed(
            f"the {CLAUDE!r} CLI is not on PATH; `vista chat` has one provider "
            "and that is it"
        )

    prompt = PROMPT.format(api=api, surface=surface, catalog=catalog.as_json(),
                           # This CLI is handed no MCP servers: the reader's
                           # servers are declared to the warm provider, which is
                           # the one that holds them. Saying *you have no tools*
                           # is the honest instruction here, not an omission.
                           tools=tool_sentence(None))
    argv = [
        binary,
        # **The question goes first, before any flag.** ``--allowed-tools`` is
        # variadic: whatever non-flag argument follows it is read as another
        # tool name, so a prompt at the end makes the CLI exit saying the
        # question was not a tool. Found by running it against the real
        # binary, which is why the test reads the argv back.
        "-p", question,
        "--output-format", "stream-json",
        # **``--verbose`` is not optional here.** The CLI refuses
        # ``stream-json`` under ``--print`` without it, which is the flag that
        # turns the stream into one JSON object per line rather than a summary
        # at the end -- and that per-line stream is what shows the agent's
        # tool calls as they happen.
        "--verbose",
        "--include-partial-messages",
        # One Vista session is one provider session. The first turn names the
        # id; every turn after it resumes that id, which is what makes a thread
        # a thread rather than a series of strangers.
        *(["--resume", session_id] if resume else ["--session-id", session_id]),
        "--append-system-prompt", prompt,
        "--allowed-tools", ",".join(allowed_tools),
    ]

    try:
        proc = subprocess.Popen(  # noqa: S603 - argv is built here, not passed in
            argv,
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        raise ProviderFailed(f"{binary} would not start: {exc}") from exc

    said: list[str] = []
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                # A line that is not JSON is the CLI talking to a human --
                # a warning, a login notice. It is reported rather than
                # swallowed, because a silent provider is the failure nobody
                # can debug.
                yield {"kind": "noise", "line": line}
                continue
            yield from _read(event, said)
    finally:
        # **Spawn, stream, exit.** Nothing is kept alive: the process is waited
        # for here whether the stream ended, the reader disconnected or the
        # generator was closed, so a turn can never leave a child behind.
        if proc.poll() is None:
            try:
                proc.wait(timeout=timeout if timeout is not None else 5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        stderr = proc.stderr.read() if proc.stderr else ""
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()

    if proc.returncode not in (0, None):
        raise ProviderFailed(
            f"{CLAUDE} exited {proc.returncode}: {stderr.strip() or 'it said nothing'}"
        )


def _read(event: dict[str, Any], said: list[str]) -> Iterator[dict[str, Any]]:
    """One line of the provider's stream, as the chat's own events.

    The shapes are the CLI's and are read defensively: a key this adapter has
    not met is passed over rather than raised on, because a provider that added
    a field should not take the chat down.
    """
    kind = event.get("type")

    if kind == "system" and event.get("subtype") == "init":
        yield {"kind": "started",
               "session": event.get("session_id"),
               "model": event.get("model"),
               "tools": event.get("tools", [])}
        return

    if kind == "stream_event":
        # Partial chunks: what makes the chat show the agent thinking rather
        # than a spinner. Only text deltas are forwarded; a partial tool call
        # is reported once it is whole, below, because half an argument list
        # is not something to put on a screen.
        inner = (event.get("event") or {})
        if inner.get("type") == "content_block_delta":
            delta = inner.get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                yield {"kind": "partial", "text": delta["text"]}
        return

    if kind == "assistant":
        for block in ((event.get("message") or {}).get("content") or []):
            if block.get("type") == "tool_use":
                yield {"kind": "tool", "id": block.get("id"),
                       "name": block.get("name"), "input": block.get("input")}
            elif block.get("type") == "text":
                text = block.get("text") or ""
                said.append(text)
                prose, found = _extract(text)
                if prose.strip():
                    yield {"kind": "text", "text": prose.strip()}
                yield from found
        return

    if kind == "user":
        for block in ((event.get("message") or {}).get("content") or []):
            if block.get("type") == "tool_result":
                yield {"kind": "result", "id": block.get("tool_use_id"),
                       "ok": not block.get("is_error"),
                       "said": _short(block.get("content"))}
        return

    if kind == "result":
        # The final text is read for fences too. An agent that put its
        # composition only in the summary has still composed, and refusing it
        # on where it was written would be refusing the right answer.
        text = event.get("result") or ""
        if text and text not in said:
            _, found = _extract(text)
            yield from found
        yield {"kind": "done", "subtype": event.get("subtype"),
               "session": event.get("session_id"),
               "turns": event.get("num_turns"),
               "cost": event.get("total_cost_usd")}


def _extract(text: str) -> tuple[str, list[dict[str, Any]]]:
    """The prose with its fences removed, and the A2UI messages they held.

    Returns refusals beside messages rather than instead of them: a turn that
    composed four widgets and got one wrong should show the three that were
    right and tell the agent about the fourth, which is what lets the next
    message be a correction instead of a retry.
    """
    out: list[dict[str, Any]] = []
    for fence, body in FENCE.findall(text):
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError as exc:
            if fence == "a2ui":
                out.append({"kind": "refusal",
                            "why": f"that a2ui block is not JSON: {exc}"})
            continue
        for message in _messages(parsed):
            out.append(_hold(message))
    return FENCE.sub("", text), out


def _messages(parsed: Any) -> list[dict[str, Any]]:
    """Whatever the agent wrote, as a list of messages.

    An object, a list of objects, or ``{"messages": [...]}`` -- all three are
    accepted because all three are what a model writes when told "one or more
    messages", and the shape of the container says nothing about whether the
    messages inside it are allowed.
    """
    if isinstance(parsed, dict):
        if "messages" in parsed and isinstance(parsed["messages"], list):
            return [m for m in parsed["messages"] if isinstance(m, dict)]
        return [parsed]
    if isinstance(parsed, list):
        return [m for m in parsed if isinstance(m, dict)]
    return []


def _hold(message: dict[str, Any]) -> dict[str, Any]:
    """One message, held against the catalog, as a chunk the caller can act on.

    The refusal sentence is the catalog's, word for word. It is written to be
    read by the model that caused it, so the adapter adds nothing to it and
    rewrites none of it.
    """
    named = [key for key in message if key in MESSAGES]
    if not named:
        return {"kind": "refusal",
                "why": f"no A2UI message here; one of {', '.join(MESSAGES)} "
                       f"was expected, this said {', '.join(message) or 'nothing'}"}
    if UPDATE_COMPONENTS in message:
        body = message[UPDATE_COMPONENTS] or {}
        for component in (body.get("components") or []):
            name = str(component.get("component") or "")
            props = dict(component.get("properties") or {})
            try:
                catalog.check(name, props)
            except catalog.CatalogRefused as refused:
                return {"kind": "refusal", "why": str(refused),
                        "component": component.get("id"), "was": name}
    return {"kind": "message", "message": message}


def _short(content: Any, limit: int = 400) -> str:
    """What a tool said, short enough to put beside the call that made it.

    Trimmed rather than dropped: the chat shows that a read answered and how it
    began, and the answer itself is on the widget the address was composed into.

    **A structured answer is shown as the JSON the emitter sent**, never as
    Python's repr of it -- `str()` on a dict prints single quotes and `None`,
    which is Vista putting its own spelling on another tool's words. The record
    keeps the whole structure; this is only the first 400 characters of it.
    """
    if isinstance(content, list):
        if all(isinstance(part, dict) and "text" in part for part in content):
            content = " ".join(str(part.get("text", "")) for part in content)
        else:
            content = json.dumps(content, ensure_ascii=False)
    elif isinstance(content, dict):
        content = json.dumps(content, ensure_ascii=False)
    text = str(content or "")
    return text if len(text) <= limit else text[:limit] + "…"
