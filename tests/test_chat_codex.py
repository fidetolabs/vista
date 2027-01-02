"""The second provider, which is how the adapter seam stopped being a claim.

Unit tests over the shapes: what argv is built, and what one line of Codex's
stream becomes. The end-to-end proof is a real `codex exec` answering in a real
browser, which no test file can hold.
"""
from __future__ import annotations

import io
import json

import pytest

from vista.chat import codex
from vista.chat import server as chat_server


class FakeProc:
    """A provider that starts, says nothing and exits cleanly."""

    returncode = 0
    stderr = None

    def __init__(self):
        self.stdout = io.StringIO("")

    def poll(self):
        return 0


def spawned(monkeypatch):
    """Run `ask` against a process that does nothing, and return its argv."""
    seen = {}

    def fake_popen(argv, **kw):
        seen["argv"] = argv
        seen["cwd"] = kw.get("cwd")
        return FakeProc()

    monkeypatch.setattr(codex.subprocess, "Popen", fake_popen)
    return seen


def read(event):
    return list(codex._read(event))


def test_both_providers_are_offered_and_they_are_the_same_shape():
    """**One signature, or the seam is a promise rather than a fact.**

    The chat calls one function. A provider needing a different call would mean
    the chat knows which CLI it is talking to, which is the coupling the
    adapter exists to prevent.

    ``live`` joined them without changing any of that, and `codex` is still
    here beside it: a reader who wants a provider that keeps nothing alive
    between turns has one, which is why the warm one was added rather than
    swapped in underneath them.
    """
    assert set(chat_server.PROVIDERS) == {"claude", "codex", "live"}
    for ask in chat_server.PROVIDERS.values():
        assert callable(ask)


def test_a_started_thread_hands_back_the_id_codex_minted():
    """Codex names its own thread; Vista's id is not its id.

    What comes back here is kept with the turn and handed to the next one,
    which is the whole of how a Codex thread stays one thread.
    """
    out = read({"type": "thread.started", "thread_id": "01a2cf31-e1df"})
    assert out == [{"kind": "started", "session": "01a2cf31-e1df",
                    "model": None, "tools": []}]


def test_one_command_item_becomes_a_call_and_then_its_result():
    """**A call has to appear before what it returned.**

    Codex reports a finished command as ONE item, so an adapter passing it
    through unchanged would hand the reader a transcript. Two chunks, in order,
    is what makes the chat a view of work happening.
    """
    out = read({"type": "item.completed", "item": {
        "id": "c1", "type": "command_execution", "command": "curl -s x",
        "exit_code": 0, "aggregated_output": "{}"}})
    assert [c["kind"] for c in out] == ["tool", "result"]
    assert out[0]["input"] == {"command": "curl -s x"}
    assert out[1]["ok"] is True


def test_a_failed_command_says_so_rather_than_passing_as_an_answer():
    out = read({"type": "item.completed", "item": {
        "id": "c2", "type": "command_execution", "command": "curl -s x",
        "exit_code": 7, "aggregated_output": ""}})
    assert out[1]["ok"] is False


def test_an_agent_message_is_split_into_prose_and_held_messages():
    block = json.dumps({"createSurface": {"surfaceId": "s:1", "root": "root"}})
    text = "Here it is.\n\n```a2ui\n" + block + "\n```"
    out = read({"type": "item.completed",
                "item": {"type": "agent_message", "text": text}})
    assert out[0] == {"kind": "text", "text": "Here it is."}
    assert out[1]["kind"] == "message"


def test_a_component_the_catalog_refuses_comes_back_as_a_refusal():
    """The catalog's own sentence, verbatim, so the agent can fix it."""
    block = json.dumps({"updateComponents": {"surfaceId": "s:1", "components": [
        {"id": "a", "component": "PieOfEverything", "properties": {}}]}})
    out = read({"type": "item.completed",
                "item": {"type": "agent_message", "text": "```a2ui\n" + block + "\n```"}})
    refusals = [c for c in out if c["kind"] == "refusal"]
    assert refusals and "PieOfEverything" in refusals[0]["why"]


def test_a_failed_turn_is_reported_and_not_swallowed():
    out = read({"type": "turn.failed", "error": {"message": "it would not"}})
    assert out == [{"kind": "refusal", "why": "it would not"}]


def test_the_sandbox_lets_it_read_vista_and_no_more():
    """**Codex's read-only sandbox blocks loopback too.**

    An agent told to read Vista over curl got `exit 7` on every read and then
    composed widgets for things it had not looked up. Hence workspace-write
    with network on -- and hence the workspace being a scratch directory.
    """
    assert codex.SANDBOX == ("--sandbox", "workspace-write")
    assert codex.NETWORK[1].endswith("network_access=true")
    assert 'approval_policy="never"' in codex.NO_ASKING


def test_a_resume_with_no_thread_id_says_so_out_loud(monkeypatch):
    """A thread that quietly forgot its own context is unexplainable."""
    seen = spawned(monkeypatch)
    out = list(codex.ask("q", session_id="v1", resume=True, surface="s:1",
                         executable="/bin/echo", provider_session=None))
    assert out and out[0]["kind"] == "noise"
    assert "resume" not in seen["argv"]


def test_a_resume_with_a_thread_id_resumes_that_thread(monkeypatch):
    seen = spawned(monkeypatch)
    list(codex.ask("q", session_id="v1", resume=True, surface="s:1",
                   executable="/bin/echo", provider_session="01a2"))
    assert "resume" in seen["argv"] and "01a2" in seen["argv"]


def test_the_question_rides_last_and_carries_the_catalog_with_it(monkeypatch):
    """Codex has no append-system-prompt, so the rules travel with the ask."""
    seen = spawned(monkeypatch)
    list(codex.ask("what is the gross margin", session_id="v1", resume=False,
                   surface="s:1", executable="/bin/echo"))
    asked = seen["argv"][-1]
    assert asked.endswith("what is the gross margin")
    assert "Thing" in asked, "the catalog did not travel with the question"


def test_a_missing_binary_is_refused_with_what_to_do_about_it(monkeypatch):
    monkeypatch.setattr(codex.shutil, "which", lambda name: None)
    with pytest.raises(codex.ProviderFailed) as refused:
        list(codex.ask("q", session_id="v1", resume=False, surface="s:1"))
    assert "codex" in str(refused.value)
