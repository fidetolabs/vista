"""The agent's own calls in the record, and how a reader tells them from a batch.

The author calls his tools through Vista's agent now, so the agent's calls are
appended where anyone can cite them. Three claims hold that honest, and each is
checked from the outside -- by reading the record back, never by asking the
recorder what it thinks it did:

* **a chat-made call is distinguishable from a batch run's call**, and without
  taking an address apart to notice;
* **nothing is ever updated or deleted.** A call reports twice and a failure is
  an appended failure; the earlier rows are byte-identical afterwards;
* **an undeclared server cannot be called**, at the record and at the gate.
"""
from __future__ import annotations

import ast
import inspect
import json
import textwrap

import pytest

from vista.chat import live, recording
from vista.chat.tools import Servers, read as read_declarations
from vista.core.ingest import Ingest
from vista.core.record import Record

HANDLE = ("vela://127.0.0.1:8768/v/tok/c/5M566AmnBB3YHglVOCbmrkaN")
DREW = {"content": [{"type": "text", "text": "{}"}],
        "structuredContent": {"chart_id": "5M566AmnBB3YHglVOCbmrkaN",
                              "revision": 1, "embed_url": HANDLE}}


@pytest.fixture()
def record(tmp_path):
    held = Record(tmp_path / "record.sqlite3")
    yield held
    held.close()


def declared():
    return read_declarations(flags=["vela=uv run vela", "lemma=uv run lemma"])


def rows(record, **narrow):
    return [(e.seq, str(e.subject), e.kind, e.fields)
            for e in record.read(0, **narrow)]


# ------------------------------------------ a reading session is not a batch


def test_a_chat_made_call_is_told_from_a_batch_run_without_parsing_anything(record):
    """The question a reader actually asks, answered by a FIELD.

    A batch run says ``named_by: operator``; a reading session says
    ``named_by: chat`` and carries the session it was asked in. Neither answer
    requires anybody to read a slash.
    """
    Ingest(record, run="nightly")           # the author's own batch
    reading = recording.Reading(record, "sess-1", declared())
    reading.call("vela", "create_chart", {"title": "pe"})

    runs = {str(e.subject): e.fields
            for e in record.read(0, prefix="vista:run/") if e.kind == "run"}
    assert runs["vista:run/nightly"]["named_by"] == "operator"
    assert runs["vista:run/chat-sess-1"]["named_by"] == recording.NAMED_BY
    assert runs["vista:run/chat-sess-1"]["reading_session"] == "sess-1"
    # And the one extra thing a reading session's run knows: which conversation.
    assert "reading_session" not in runs["vista:run/nightly"]


def test_the_sessions_calls_all_hang_under_its_own_run(record):
    reading = recording.Reading(record, "sess-2", declared())
    reading.call("vela", "create_dashboard", {})
    reading.call("lemma", "kalman_filter", {})
    mine = rows(record, prefix=reading.prefix)
    assert [r[1] for r in mine] == [
        "vista:call/chat-sess-2/vela/create_dashboard/1",
        "vista:call/chat-sess-2/lemma/kalman_filter/2",
    ]
    # The run states `ran` to each of them, so *everything the chat did* is one
    # walk from the run rather than a guess about a name.
    ran = record.relations_of(reading.run, edge="ran")
    assert sorted(a for _, a in ran) == sorted(r[1] for r in mine)


def test_a_restarted_chat_does_not_mint_an_address_a_call_already_holds(record):
    first = recording.Reading(record, "sess-3", declared())
    first.call("vela", "create_chart", {})
    first.answered("vela", "create_chart", 1, status="completed", said=DREW)
    again = recording.Reading(record, "sess-3", declared())
    assert again.call("vela", "create_chart", {}) == 2


# --------------------------------------------------- nothing is ever changed


def test_the_recorder_holds_no_update_and_no_delete_in_its_own_source():
    """Read out of the module itself, so the claim cannot rot in a comment."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(recording)))
    spoken = " ".join(
        node.value.lower() for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    )
    assert "update " not in spoken and "delete " not in spoken.replace(
        "update and never delete", "")


def test_a_call_that_failed_is_an_appended_failure_carrying_the_servers_words(record):
    reading = recording.Reading(record, "sess-4", declared())
    reading.call("vela", "export_image", {"path": "/tmp/x.png"})
    before = rows(record)
    reading.answered("vela", "export_image", 1, status="failed",
                     error="path must end in .svg")

    after = rows(record)
    # Every earlier row is byte-identical; the failure is a NEW row.
    assert after[:len(before)] == before
    assert len(after) == len(before) + 1

    running, failed = [r for r in after if "export_image" in r[1]]
    assert running[2] == "running" and failed[2] == "failed"
    assert failed[3]["error"] == "path must end in .svg"
    # The sentence is the server's, word for word -- Vista added nothing.
    assert "Vista" not in failed[3]["error"]


def test_a_second_report_never_touches_the_first(record):
    reading = recording.Reading(record, "sess-5", declared())
    reading.call("vela", "create_chart", {"title": "pe"})
    first = rows(record)
    reading.answered("vela", "create_chart", 1, status="completed", said=DREW)
    after = rows(record)
    assert after[:len(first)] == first
    assert [r[2] for r in after if "create_chart" in r[1]] == ["running", "finished"]


# ------------------------------------- an undeclared server cannot be called


def test_an_undeclared_server_is_refused_and_nothing_is_written(record):
    reading = recording.Reading(record, "sess-6", declared())
    before = rows(record)
    assert reading.call("node_repl", "run", {"code": "1"}) is None
    assert reading.answered("node_repl", "run", 1, status="completed",
                            said={"ok": True}) == []
    assert rows(record) == before


def test_an_undeclared_servers_tools_are_never_declared_into_the_record(record):
    """The provider holds this machine's own servers too; they are not ours."""
    reading = recording.Reading(record, "sess-7", declared())
    told = reading.declare([
        {"name": "vela", "tools": {"create_chart": {
            "name": "create_chart", "description": "Create a live chart.",
            "inputSchema": {"properties": {"title": {"type": "string"}},
                            "required": ["title"]}}}},
        {"name": "node_repl", "tools": {"js": {"name": "js",
                                               "inputSchema": {}}}},
    ])
    named = {r[1] for r in rows(record)}
    assert "vista:server/vela" in named
    assert "vista:tool/vela/create_chart" in named
    assert not any("node_repl" in one for one in named)
    # Said out loud once, though: a reader is owed the difference between what
    # he declared and what the provider turned out to hold.
    assert any("node_repl" in sentence for sentence in told)


def test_the_gate_is_the_declaration_and_it_answers_the_providers_question():
    """``--mcp vela=...`` IS the approval; anything else is declined by name."""
    mine = declared()
    ask = {"serverName": "vela", "_meta": {
        live.APPROVAL_KIND: live.TOOL_CALL_APPROVAL, "tool_name": "create_chart"}}
    answer, why = live._approve(ask, mine)
    assert answer == live.ACCEPT and "you declared vela" in why

    theirs = dict(ask, serverName="node_repl")
    theirs["_meta"] = dict(ask["_meta"])
    answer, why = live._approve(theirs, mine)
    assert answer == live.DECLINE
    assert "not a server this chat was given" in why and "node_repl" in why


def test_an_elicitation_that_is_not_a_tool_call_has_nobody_to_answer_it():
    answer, why = live._approve(
        {"serverName": "vela", "message": "which account?", "_meta": {}},
        declared())
    assert answer == live.DECLINE and "nobody to answer" in why


# ------------------------------------------------- what the tool itself said


def test_what_the_tool_returned_is_kept_whole_and_the_chart_gets_its_address(record):
    reading = recording.Reading(record, "sess-8", declared())
    reading.call("vela", "create_chart", {"title": "pe"})
    made = reading.answered("vela", "create_chart", 1, status="completed",
                            said=DREW)

    assert made == ["vela:chart/5M566AmnBB3YHglVOCbmrkaN"]
    asked, call = [r for r in rows(record) if "create_chart" in r[1]]
    # The two halves of a call, on the two reports that knew them: what the
    # caller sent on the way out, what the tool sent on the way back. Nothing
    # summarised -- the tool's own answer, as it sent it.
    assert asked[3]["asked"] == {"title": "pe"}
    assert call[3]["said"] == DREW

    # The owner states what its own thing is, and where a reader frames it.
    chart = [r for r in rows(record)
             if r[1] == "vela:chart/5M566AmnBB3YHglVOCbmrkaN"][0]
    assert chart[3]["live"].startswith("http://127.0.0.1:8768/")
    assert chart[3]["live_probe"].endswith("/alive")
    assert chart[3]["handle"] == HANDLE
    # Vista titled nothing it was not told: an untitled chart shows its address.
    assert "title" not in chart[3]
    assert ("produced", "vela:chart/5M566AmnBB3YHglVOCbmrkaN") in \
        record.relations_of("vista:call/chat-sess-8/vela/create_chart/1")


def test_a_handle_with_no_chart_id_beside_it_mints_no_address(record):
    """An address built from a field nobody sent is how two charts share a name."""
    reading = recording.Reading(record, "sess-9", declared())
    reading.call("vela", "create_chart", {})
    made = reading.answered("vela", "create_chart", 1, status="completed",
                            said={"structuredContent": {"embed_url": HANDLE}})
    assert made == []
    assert not [r for r in rows(record) if r[1].startswith("vela:chart/")]


def test_a_handle_inside_a_json_string_is_found_because_a_tool_may_answer_that_way(record):
    reading = recording.Reading(record, "sess-10", declared())
    reading.call("vela", "create_chart", {})
    made = reading.answered(
        "vela", "create_chart", 1, status="completed",
        said={"content": [{"type": "text", "text": json.dumps(
            {"chart_id": "abc", "embed_url": HANDLE.replace(
                "5M566AmnBB3YHglVOCbmrkaN", "abc")})}]})
    assert made == ["vela:chart/abc"]


def test_a_result_that_names_no_chart_states_no_chart(record):
    reading = recording.Reading(record, "sess-11", declared())
    reading.call("lemma", "kalman_filter", {})
    assert reading.answered("lemma", "kalman_filter", 1, status="completed",
                            said={"structuredContent": {"rows": 500}}) == []


def test_an_unreachable_server_is_reported_in_its_own_words_and_appended(record):
    reading = recording.Reading(record, "sess-12", Servers())
    reading.allowed = declared()
    told = reading.declare([{"name": "vela", "tools": {},
                             "runtimeStatus": "failed",
                             "toolsError": "MCP startup failed: "
                                           "No such file or directory"}])
    assert told == ["vela: MCP startup failed: No such file or directory"]
    said = [r for r in rows(record) if r[1] == "vista:server/vela"
            and r[2] == "failed"][0]
    assert said[3]["error"] == "MCP startup failed: No such file or directory"
    assert said[3]["runtime_status"] == "failed"
