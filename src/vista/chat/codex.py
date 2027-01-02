"""A second provider: the Codex CLI, behind the same one function.

**The adapter seam was a claim until a second adapter was written against it.**
``vista chat`` always said a provider is one function -- question in, chunks
out -- and that another provider touches nothing else. This file is that
sentence tested: it shares the prompt, the fence reading and the catalog hold
with the Claude adapter, and differs only where the two CLIs genuinely differ.

Where they differ, and why each difference is handled the way it is
--------------------------------------------------------------------

* **The stream is JSONL of `item.*` events, not Anthropic message blocks.**
  Codex reports a completed item (`command_execution`, `agent_message`) rather
  than content blocks, so a tool call and its result arrive as one item. The
  chat still wants them as two, in order, because the whole point of the live
  row is that a call shows up *before* what it returned -- so one item is
  yielded as a ``tool`` immediately followed by its ``result``.

* **Codex names the thread, Vista does not.** ``claude`` accepts a client-chosen
  ``--session-id``, so a Vista session id can simply BE the provider session.
  Codex mints its own ``thread_id`` and resumes by that, which means the thread
  id has to be learned from the first turn and handed back on the next. It is
  carried in the turn's own record (``about.provider_session``) rather than in
  a map this module keeps, because a file this module invented would be state
  nobody can see and nothing replays.

* **Approval prompts have to be refused up front.** ``codex exec`` will ask to
  run a command and then block on an answer nobody is there to give; a chat
  turn that hangs forever is worse than one that refuses. The sandbox is set to
  read-only and approvals to never, which also happens to be exactly the
  permission this agent should have: it reads Vista and composes, and a
  provider that can edit the machine to answer a question about a chart has
  misunderstood the question.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from typing import Any, Iterator

from vista.chat.provider import PROMPT, ProviderFailed, _extract, _short, tool_sentence
from vista.core import catalog

#: The executable, by the name it installs itself under.
CODEX = "codex"

#: What the sandbox is allowed to be, and the one surprise in it.
#:
#: **Codex's read-only sandbox blocks the loopback network too**, so an agent
#: told to read Vista over curl got `exit 7, connection refused` on every read
#: and then composed widgets for things it had not been able to look up. The
#: narrowest setting that lets it read Vista is `workspace-write` with network
#: on, which is a real trade and is made honestly: the workspace it may write
#: in is a scratch directory the chat process hands it (``cwd``), not the
#: project and not the record, and the record has no write door at all.
#:
#: Approvals are never asked because nobody is there to answer: `codex exec`
#: blocks on the prompt and the turn hangs forever, which is worse than a
#: refusal a reader can see.
SANDBOX = ("--sandbox", "workspace-write")
NETWORK = ("--config", "sandbox_workspace_write.network_access=true")
NO_ASKING = ("--config", 'approval_policy="never"')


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
    """Ask Codex one question and stream what comes back.

    The same signature as :func:`vista.chat.provider.ask` and the same chunks,
    with one addition this CLI forces: ``provider_session`` is the thread id
    Codex minted last time. When it is missing, ``resume`` cannot be honoured
    and a new thread is started -- said out loud as a ``noise`` chunk rather
    than silently, because a reader whose thread quietly forgot its own context
    would have no way to find out why.
    """
    binary = executable or shutil.which(CODEX)
    if not binary:
        raise ProviderFailed(
            f"the {CODEX!r} CLI is not on PATH; point `vista chat --codex` at it"
        )

    prompt = PROMPT.format(api=api, surface=surface, catalog=catalog.as_json(),
                           # Spawned per turn and handed no MCP servers: the
                           # reader's servers belong to the warm provider, which
                           # is the one process that holds them open.
                           tools=tool_sentence(None))
    # Codex has no append-system-prompt, so the instructions ride with the
    # question. They are separated by a rule the model can see rather than
    # concatenated, so the reader's own words stay identifiable as theirs.
    asked = f"{prompt}\n\n---\n\nThe reader asks:\n\n{question}"

    argv = [binary, "exec", "--json", "--skip-git-repo-check",
            *SANDBOX, *NETWORK, *NO_ASKING]
    lost_thread = None
    if resume:
        if provider_session:
            argv += ["resume", provider_session]
        else:
            lost_thread = (
                "this thread has turns but no Codex thread id was kept, so "
                "Codex is being asked fresh and will not remember the earlier "
                "turns. The turns themselves are Vista's and are unaffected."
            )
    argv.append(asked)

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

    if lost_thread:
        yield {"kind": "noise", "line": lost_thread}

    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                # Not JSON means the CLI is talking to a human -- a warning, a
                # login notice. Reported rather than swallowed: a silent
                # provider is the failure nobody can debug.
                yield {"kind": "noise", "line": line}
                continue
            yield from _read(event)
    finally:
        # Spawn, stream, exit. Nothing is kept alive, whether the stream ended,
        # the reader disconnected, or this generator was closed.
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
            f"{CODEX} exited {proc.returncode}: {stderr.strip() or 'it said nothing'}"
        )


def _read(event: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """One line of Codex's stream, as the chat's own events.

    Read defensively, like the Claude adapter: an item type this has not met is
    passed over rather than raised on, because a CLI that added an event should
    not take the chat down.
    """
    kind = event.get("type")

    if kind == "thread.started":
        # **The thread id is the session, and it is the provider's to name.**
        # It is yielded as `session` so the chat can keep it with the turn and
        # hand it back next time; nothing here writes it down.
        yield {"kind": "started", "session": event.get("thread_id"),
               "model": event.get("model"), "tools": []}
        return

    if kind in ("item.started", "item.completed"):
        item = event.get("item") or {}
        itype = item.get("type")
        done = kind == "item.completed"

        if itype == "command_execution":
            # One item carries both halves, so it is reported as both -- the
            # call first, then what it said. A chat that showed only the result
            # would be a transcript, which is the thing this is not.
            yield {"kind": "tool", "id": item.get("id"), "name": "command",
                   "input": {"command": item.get("command")}}
            if done:
                yield {"kind": "result", "id": item.get("id"),
                       "ok": (item.get("exit_code") in (0, None)),
                       "said": _short(item.get("aggregated_output")
                                      or item.get("output"))}
            return

        if itype in ("file_search", "web_search", "mcp_tool_call"):
            yield {"kind": "tool", "id": item.get("id"), "name": itype,
                   "input": {k: v for k, v in item.items()
                             if k not in ("id", "type")}}
            return

        if itype == "agent_message" and done:
            text = item.get("text") or ""
            prose, found = _extract(text)
            if prose.strip():
                yield {"kind": "text", "text": prose.strip()}
            yield from found
            return

        if itype == "error" and done:
            yield {"kind": "refusal",
                   "why": str(item.get("message") or "Codex reported an error")}
        return

    if kind == "turn.failed":
        error = event.get("error") or {}
        yield {"kind": "refusal",
               "why": str(error.get("message") or "the Codex turn failed")}
        return

    if kind == "turn.completed":
        usage = event.get("usage") or {}
        yield {"kind": "done", "subtype": "success",
               "tokens": usage.get("output_tokens")}
