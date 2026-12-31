"""The provider: a real child process, streamed, with the CLI faked.

The fake is a **real executable** -- a Python script written to the tmp dir and
marked runnable -- rather than a patched ``subprocess``. That is deliberate: the
thing this adapter is answerable for is reading another program's stream line by
line and exiting cleanly, and a mocked Popen would test neither. What is faked
is only which program runs; everything else here is a spawn, a pipe and a wait.

The stream it emits is the Claude Code CLI's own shape, copied from what the
real one prints: a ``system/init`` line, ``assistant`` messages carrying
``tool_use`` and ``text`` blocks, ``user`` messages carrying ``tool_result``,
partial ``stream_event`` deltas, and a final ``result``.
"""
from __future__ import annotations

import json
import os
import stat
import sys

import pytest

from vista.chat.provider import ProviderFailed, ask

SESSION = "11111111-2222-3333-4444-555555555555"
SURFACE = f"{SESSION}:1"

#: What the fake prints, in order. One list, so a test can say "the third thing
#: the agent did was emit a surface" and mean it.
STREAM = [
    {"type": "system", "subtype": "init", "session_id": SESSION,
     "model": "claude-opus-5", "tools": ["Bash", "WebFetch"]},
    {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "t1", "name": "Bash",
         "input": {"command": "curl -s localhost:8771/api/search?kind=metric"}},
    ]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1",
         "content": [{"type": "text", "text": '{"found": [{"address": "qanat:metric/apple-run/gross_margin"}]}'}]},
    ]}},
    {"type": "stream_event", "event": {
        "type": "content_block_delta",
        "delta": {"type": "text_delta", "text": "looking at the margin"}}},
    {"type": "assistant", "message": {"content": [
        {"type": "text", "text":
            "One metric, and where it came from.\n\n"
            "```a2ui\n" + json.dumps([
                {"createSurface": {"surfaceId": SURFACE, "root": "root"}},
                {"updateComponents": {"surfaceId": SURFACE, "components": [
                    {"id": "root", "component": "Column",
                     "children": ["note", "thing"]},
                    {"id": "note", "component": "Note",
                     "properties": {"text": "keyed to one filing"}},
                    {"id": "thing", "component": "Thing",
                     "properties": {
                         "address": "qanat:metric/apple-run/gross_margin"}},
                ]}},
            ]) + "\n```\n"},
    ]}},
    {"type": "result", "subtype": "success", "session_id": SESSION,
     "num_turns": 2, "total_cost_usd": 0.01, "result": "done"},
]


def fake_cli(tmp_path, stream=None, *, exit_code=0, stderr=""):
    """A real executable that prints a stream and exits. Writes its argv out.

    The argv file is how the tests check the command: the flags this provider
    depends on -- ``--output-format stream-json``, ``--include-partial-messages``
    and the session discipline -- are a contract with another program, and a
    contract nobody checks is a comment.
    """
    lines = STREAM if stream is None else stream
    script = tmp_path / "fake-claude"
    argv_at = tmp_path / "argv.json"
    script.write_text(
        "#!" + sys.executable + "\n"
        "import json, sys, time\n"
        f"open({str(argv_at)!r}, 'w').write(json.dumps(sys.argv))\n"
        f"for line in {json.dumps([json.dumps(one) for one in lines])}:\n"
        "    print(line, flush=True)\n"
        f"sys.stderr.write({stderr!r})\n"
        f"sys.exit({int(exit_code)})\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
    return str(script), argv_at


def run(tmp_path, stream=None, *, resume=False, **kw):
    script, argv_at = fake_cli(tmp_path, stream, **kw)
    chunks = list(ask("why did the margin move", session_id=SESSION,
                      resume=resume, surface=SURFACE, executable=script))
    return chunks, json.loads(argv_at.read_text())


# ----------------------------------------------------------- the command


def test_the_command_is_the_one_the_plan_names(tmp_path):
    _, argv = run(tmp_path)
    assert "-p" in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    # The CLI refuses stream-json under --print without it, and stream-json is
    # what reports the tool calls as they happen.
    assert "--verbose" in argv
    assert "--include-partial-messages" in argv
    assert argv[argv.index("-p") + 1] == "why did the margin move"


def test_the_question_comes_before_the_variadic_flag_that_would_eat_it(tmp_path):
    """``--allowed-tools`` is variadic, and the real CLI proved it.

    Whatever non-flag argument follows it is read as another tool name, so a
    prompt written at the end makes the CLI exit saying the question was not a
    tool. The argv is read back here because this is a contract with another
    program, and a contract nobody checks is a comment.
    """
    _, argv = run(tmp_path)
    assert argv.index("-p") + 1 < argv.index("--allowed-tools")
    assert argv[argv.index("--allowed-tools") + 1] == (
        "Bash(curl:*),WebFetch,Read,Grep,Glob")
    assert argv[-1] == "Bash(curl:*),WebFetch,Read,Grep,Glob"


def test_a_first_turn_names_the_session_and_a_later_one_resumes_it(tmp_path):
    """One Vista session is one provider session, and the store says which.

    ``--session-id`` on the first turn and ``--resume`` after it is the whole
    of 'a thread is a session, not one context forever'.
    """
    _, first = run(tmp_path, resume=False)
    assert first[first.index("--session-id") + 1] == SESSION
    assert "--resume" not in first

    _, later = run(tmp_path, resume=True)
    assert later[later.index("--resume") + 1] == SESSION
    assert "--session-id" not in later


def test_the_catalog_travels_in_the_system_prompt(tmp_path):
    """The agent is told what may be drawn, by the one document that says so."""
    _, argv = run(tmp_path)
    prompt = argv[argv.index("--append-system-prompt") + 1]
    assert "MetricChart" in prompt and "FilingSection" in prompt
    assert SURFACE in prompt
    # And it is told the six reads, by their routes, because finding WHICH
    # address to compose with is the only reason it reads at all.
    for route in ("/api/resolve/", "/api/graph", "/api/search", "/api/content/",
                  "/api/log", "/api/live"):
        assert route in prompt


def test_nothing_is_kept_alive(tmp_path):
    """Spawn, stream, exit. The child is waited for inside the generator."""
    import subprocess

    before = subprocess.run(["pgrep", "-f", "fake-claude"], capture_output=True)
    run(tmp_path)
    after = subprocess.run(["pgrep", "-f", "fake-claude"], capture_output=True)
    assert after.stdout == before.stdout


# ------------------------------------------------------------ the stream


def test_tool_calls_stream_as_they_arrive(tmp_path):
    """T-10's half of the command: what it is calling, while it calls it.

    The order is the assertion. The tool call must be yielded *before* the
    surface, because that is the difference between watching the agent work and
    being shown a transcript afterwards.
    """
    chunks, _ = run(tmp_path)
    kinds = [c["kind"] for c in chunks]
    assert kinds.index("tool") < kinds.index("message")
    call = next(c for c in chunks if c["kind"] == "tool")
    assert call["name"] == "Bash"
    assert "api/search" in call["input"]["command"]

    answered = next(c for c in chunks if c["kind"] == "result")
    assert answered["id"] == "t1" and answered["ok"]
    assert "gross_margin" in answered["said"]


def test_partial_text_arrives_before_the_whole_message(tmp_path):
    chunks, _ = run(tmp_path)
    kinds = [c["kind"] for c in chunks]
    assert "partial" in kinds
    assert kinds.index("partial") < kinds.index("message")
    assert next(c for c in chunks if c["kind"] == "partial")["text"] == (
        "looking at the margin")


def test_a2ui_messages_are_extracted_and_held_against_the_catalog(tmp_path):
    chunks, _ = run(tmp_path)
    messages = [c["message"] for c in chunks if c["kind"] == "message"]
    assert len(messages) == 2
    assert messages[0]["createSurface"]["surfaceId"] == SURFACE
    components = messages[1]["updateComponents"]["components"]
    assert [c["component"] for c in components] == ["Column", "Note", "Thing"]
    # The prose comes back with the fence taken out of it, so the chat shows
    # the sentence and the widget and not the JSON that made the widget.
    prose = [c["text"] for c in chunks if c["kind"] == "text"]
    assert prose == ["One metric, and where it came from."]
    assert "```" not in prose[0] and "updateComponents" not in prose[0]


def test_a_refused_component_is_handed_back_in_the_catalogs_own_sentence(tmp_path):
    """A2: refused at the boundary and reported, not rendered half-way.

    The sentence is the catalog's, word for word, because it is written for the
    model that caused it -- one told WHICH property it got wrong fixes it on the
    next message, and one told 'invalid' guesses again.
    """
    bad = list(STREAM)
    bad[4] = {"type": "assistant", "message": {"content": [{"type": "text", "text":
        "```a2ui\n" + json.dumps({"updateComponents": {
            "surfaceId": SURFACE, "components": [
                {"id": "x", "component": "PieOfEverything", "properties": {}}]}})
        + "\n```"}]}}
    chunks, _ = run(tmp_path, bad)

    refusals = [c for c in chunks if c["kind"] == "refusal"]
    assert len(refusals) == 1
    said = refusals[0]["why"]
    assert said.startswith("Vista has no widget called 'PieOfEverything'")
    assert "MetricChart" in said  # it says what DOES exist
    assert refusals[0]["component"] == "x"
    # And nothing was rendered half-way: the refused message is not passed on.
    assert not [c for c in chunks if c["kind"] == "message"]


def test_a_missing_property_is_refused_with_what_the_property_means(tmp_path):
    bad = list(STREAM)
    bad[4] = {"type": "assistant", "message": {"content": [{"type": "text", "text":
        "```a2ui\n" + json.dumps({"updateComponents": {
            "surfaceId": SURFACE, "components": [
                {"id": "x", "component": "Thing", "properties": {}}]}})
        + "\n```"}]}}
    chunks, _ = run(tmp_path, bad)
    said = [c["why"] for c in chunks if c["kind"] == "refusal"]
    assert said == ["Thing needs 'address' -- the thing to show"]


def test_a_block_that_is_not_json_is_refused_rather_than_ignored(tmp_path):
    bad = list(STREAM)
    bad[4] = {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "```a2ui\n{not json at all,}\n```"}]}}
    chunks, _ = run(tmp_path, bad)
    assert any("not JSON" in c.get("why", "") for c in chunks
               if c["kind"] == "refusal")


def test_a_message_that_is_not_an_a2ui_message_is_refused_by_name(tmp_path):
    bad = list(STREAM)
    bad[4] = {"type": "assistant", "message": {"content": [{"type": "text", "text":
        "```a2ui\n" + json.dumps({"drawChart": {"values": [1, 2, 3]}}) + "\n```"}]}}
    chunks, _ = run(tmp_path, bad)
    said = [c["why"] for c in chunks if c["kind"] == "refusal"]
    assert said and "drawChart" in said[0] and "createSurface" in said[0]


def test_the_turn_ends_with_the_providers_own_summary(tmp_path):
    chunks, _ = run(tmp_path)
    done = chunks[-1]
    assert done["kind"] == "done"
    assert done["session"] == SESSION and done["turns"] == 2


def test_a_line_that_is_not_json_is_reported_not_swallowed(tmp_path):
    """A silent provider is the failure nobody can debug."""
    noisy = tmp_path / "noisy-claude"
    noisy.write_text(
        "#!" + sys.executable + "\n"
        "import sys\n"
        "print('warning: logged in as somebody else', flush=True)\n"
        f"print({json.dumps(json.dumps(STREAM[-1]))}, flush=True)\n"
    )
    noisy.chmod(noisy.stat().st_mode | stat.S_IEXEC)
    chunks = list(ask("q", session_id=SESSION, resume=False, surface=SURFACE,
                      executable=str(noisy)))
    assert chunks[0] == {"kind": "noise",
                         "line": "warning: logged in as somebody else"}


def test_a_provider_that_dies_says_so_in_its_own_words(tmp_path):
    with pytest.raises(ProviderFailed) as failed:
        run(tmp_path, [STREAM[0]], exit_code=1, stderr="not logged in")
    assert "not logged in" in str(failed.value)


def test_a_provider_that_is_not_installed_is_named_rather_than_guessed_at():
    with pytest.raises(ProviderFailed) as failed:
        list(ask("q", session_id=SESSION, resume=False, surface=SURFACE,
                 executable=os.devnull + "/claude"))
    assert "would not start" in str(failed.value)
