"""The warm provider: the same Codex, kept alive, streaming tokens.

Unit tests over the shapes -- what one JSON-RPC notification becomes, what the
warm process is asked for, and what ends up in the store. The end-to-end proof
is a real `codex app-server` answering in a real browser with the first
character visible seconds before the last, which no test file can hold.

The claim these tests exist to hold down is the one that could quietly rot: a
delta is for the reader's eye, and **the turn that is stored is the completed
text**. A provider that streamed its way into the record would have turned a
history into a pile of fragments.
"""
from __future__ import annotations

import json
import queue

import pytest
from starlette.testclient import TestClient

from vista.chat import live
from vista.chat import server as chat_server


def read(method, params):
    return list(live._read(method, params))


class FakeServer:
    """A warm server that never spawned anything, scripted notification by notification.

    The same substitution the adapter seam is: `ask` talks to an object with a
    pipe, and a test handing it a queue is indistinguishable from a test handing
    it a process -- which is how the turn loop is tested without a model.
    """

    def __init__(self, messages, thread_id="01a2-thread"):
        # The script is handed out by `take`, not pre-loaded into the inbox:
        # `ask` drops whatever is ALREADY in the inbox when a turn begins,
        # because anything sitting there belongs to the turn before it.
        self.script = list(messages)
        self.inbox: queue.Queue = queue.Queue()
        self.model = "gpt-5-codex"
        self.thread_id = thread_id
        self.sent: list = []
        self.answered: list = []
        self.resumed = None

    def take(self, timeout):
        if self.script:
            return self.script.pop(0)
        try:
            return self.inbox.get(timeout=0)
        except queue.Empty:
            return live.CLOSED

    def thread(self, thread_id):
        self.resumed = thread_id
        return thread_id or self.thread_id

    def request(self, method, params):
        self.sent.append((method, params))
        return len(self.sent)

    def answer(self, request_id, result):
        self.answered.append((request_id, result))

    def alive(self):
        return True

    def why_it_died(self):
        return "it is not dead"


def note(method, **params):
    return {"jsonrpc": "2.0", "method": method, "params": params}


# ------------------------------------------------------- one notification


def test_a_delta_is_its_own_kind_and_carries_only_the_tokens():
    """**The one event this module added.**

    `codex exec --json` reports completed items, which is why its prose landed
    in one lump; the app server's `item/agentMessage/delta` is the token stream
    itself and is the whole reason a reader now watches a sentence appear.
    """
    out = read("item/agentMessage/delta",
               {"delta": "The ", "itemId": "i1", "threadId": "t", "turnId": "u"})
    assert out == [{"kind": "delta", "text": "The "}]


def test_an_empty_delta_is_not_an_event():
    assert read("item/agentMessage/delta", {"delta": ""}) == []


def test_a_command_is_a_call_on_the_way_out_and_a_result_on_the_way_back():
    """**A call has to appear before what it returned.**

    Unlike `codex exec`, which reports a finished command as one item, the app
    server genuinely reports the two moments apart -- so the adapter reports
    them apart too, and the chat writes the answer onto the row that made the
    call.
    """
    started = read("item/started", {"item": {
        "id": "c1", "type": "commandExecution", "command": "curl -s x"}})
    assert started == [{"kind": "tool", "id": "c1", "name": "command",
                        "input": {"command": "curl -s x"}}]
    done = read("item/completed", {"item": {
        "id": "c1", "type": "commandExecution", "command": "curl -s x",
        "exitCode": 0, "aggregatedOutput": "{}"}})
    assert done == [{"kind": "result", "id": "c1", "ok": True, "said": "{}"}]


def test_a_failed_command_says_so_rather_than_passing_as_an_answer():
    done = read("item/completed", {"item": {
        "id": "c2", "type": "commandExecution", "exitCode": 7,
        "aggregatedOutput": "connection refused"}})
    assert done[0]["ok"] is False


def test_a_completed_message_is_split_into_prose_and_held_messages():
    block = json.dumps({"createSurface": {"surfaceId": "s:1", "root": "root"}})
    text = "Here it is.\n\n```a2ui\n" + block + "\n```"
    out = read("item/completed",
               {"item": {"id": "m1", "type": "agentMessage", "text": text}})
    assert out[0] == {"kind": "text", "text": "Here it is."}
    assert out[1]["kind"] == "message"


def test_a_component_the_catalog_refuses_comes_back_as_a_refusal():
    """The catalog's own sentence, verbatim, so the agent can fix it."""
    block = json.dumps({"updateComponents": {"surfaceId": "s:1", "components": [
        {"id": "a", "component": "PieOfEverything", "properties": {}}]}})
    out = read("item/completed", {"item": {
        "id": "m1", "type": "agentMessage",
        "text": "```a2ui\n" + block + "\n```"}})
    refusals = [c for c in out if c["kind"] == "refusal"]
    assert refusals and "PieOfEverything" in refusals[0]["why"]


def test_a_started_message_item_says_nothing_until_it_is_whole():
    """Half a fenced block is not a composition, so only the deltas speak."""
    assert read("item/started",
                {"item": {"id": "m1", "type": "agentMessage", "text": ""}}) == []


def test_the_servers_error_is_passed_on_in_the_servers_own_words():
    out = read("error", {"error": {"message": "usage limit reached"},
                         "willRetry": False})
    assert out == [{"kind": "refusal", "why": "usage limit reached"}]


def test_a_completed_turn_ends_the_stream_and_a_failed_one_is_refused_first():
    done = read("turn/completed", {"turn": {"id": "u1",
                                            "usage": {"outputTokens": 42}}})
    assert done == [{"kind": "done", "subtype": "success", "tokens": 42}]
    failed = read("turn/completed",
                  {"turn": {"id": "u1", "error": {"message": "it would not"}}})
    assert [c["kind"] for c in failed] == ["refusal", "done"]
    assert failed[0]["why"] == "it would not"
    assert failed[1]["subtype"] == "failed"


def test_reasoning_and_plans_are_passed_over_rather_than_raised_on():
    """A server with eighty notifications must not be able to take the chat down."""
    assert read("item/reasoning/textDelta", {"delta": "thinking"}) == []
    assert read("thread/tokenUsage/updated", {"threadId": "t"}) == []


def test_a_thread_id_is_read_from_either_spelling():
    """Both have answered the same question on the wire, so both are read."""
    assert live._thread_id({"thread": {"id": "t1"}}) == "t1"
    assert live._thread_id({"threadId": "t2"}) == "t2"
    assert live._thread_id({}) is None


# --------------------------------------------------------------- the turn


def drive(messages, **kw):
    """One turn against a scripted server, with `warm` substituted."""
    server = FakeServer(messages)
    asked: dict = dict(session_id="v1", resume=False, surface="s:1",
                       executable="/bin/echo")
    asked.update(kw)
    import vista.chat.live as module
    held = module.warm
    module.warm = lambda binary, cwd, env, config=None: server
    try:
        return server, list(module.ask("q", **asked))
    finally:
        module.warm = held


def test_a_turn_starts_the_thread_then_asks_and_streams_the_tokens():
    server, out = drive([
        note("turn/started", threadId="01a2-thread", turn={"id": "u1"}),
        note("item/agentMessage/delta", delta="The "),
        note("item/agentMessage/delta", delta="sea."),
        note("item/completed", item={"id": "m1", "type": "agentMessage",
                                     "text": "The sea."}),
        note("turn/completed", turn={"id": "u1"}),
    ])
    kinds = [c["kind"] for c in out]
    assert kinds == ["started", "delta", "delta", "text", "done"]
    assert out[0]["session"] == "01a2-thread"
    method, params = server.sent[0]
    assert method == "turn/start"
    assert params["threadId"] == "01a2-thread"
    # The rules ride with the question, as they do for `codex exec`: the app
    # server's `baseInstructions` would outlive the turn whose surface id they
    # name.
    assert params["input"][0]["text"].endswith("q")
    assert "Thing" in params["input"][0]["text"]


def test_a_resume_with_a_thread_id_resumes_that_thread():
    server, out = drive([note("turn/completed", turn={"id": "u1"})],
                        resume=True, provider_session="01a2-kept")
    assert server.resumed == "01a2-kept"
    assert out[0]["session"] == "01a2-kept"


def test_a_resume_with_no_thread_id_says_so_out_loud():
    """A thread that quietly forgot its own context is unexplainable."""
    server, out = drive([note("turn/completed", turn={"id": "u1"})],
                        resume=True, provider_session=None)
    assert out[0]["kind"] == "noise" and "will not remember" in out[0]["line"]
    assert server.resumed is None


def test_an_approval_request_is_declined_and_the_reader_is_told():
    """**Nobody is there to approve anything.**

    A JSON-RPC request left unanswered is a turn that hangs forever, which is
    worse than a refusal a reader can see -- so the request is answered and the
    decline is shown.
    """
    server, out = drive([
        {"jsonrpc": "2.0", "id": 9,
         "method": "item/commandExecution/requestApproval",
         "params": {"command": "rm -rf /"}},
        note("turn/completed", turn={"id": "u1"}),
    ])
    assert server.answered == [(9, {"decision": "decline"})]
    assert any(c["kind"] == "noise" and "declined" in c["line"] for c in out)


def test_a_server_that_died_mid_turn_is_refused_in_its_own_words():
    """Vista does not write a diagnosis for another tool's failure."""
    class Dead(FakeServer):
        def alive(self):
            return False

        def why_it_died(self):
            return "codex app-server exited 1: stream closed"

    server = Dead([])
    import vista.chat.live as module
    held = module.warm
    module.warm = lambda binary, cwd, env, config=None: server
    try:
        with pytest.raises(live.ProviderFailed) as refused:
            list(module.ask("q", session_id="v1", resume=False, surface="s:1",
                            executable="/bin/echo"))
    finally:
        module.warm = held
    assert str(refused.value) == "codex app-server exited 1: stream closed"


def test_a_missing_binary_is_refused_with_what_to_do_about_it(monkeypatch):
    monkeypatch.setattr(live.shutil, "which", lambda name: None)
    with pytest.raises(live.ProviderFailed) as refused:
        list(live.ask("q", session_id="v1", resume=False, surface="s:1"))
    assert "codex" in str(refused.value)


def test_the_sandbox_lets_it_read_vista_and_no_more():
    """**Codex's read-only sandbox blocks loopback too**, as `codex exec` found.

    An agent told to read Vista over curl got `exit 7` on every read and then
    composed widgets for things it had not looked up. Hence workspace-write with
    network on, and hence the workspace being a scratch directory.
    """
    assert live.SANDBOX == "workspace-write"
    assert live.NETWORK["sandbox_workspace_write"]["network_access"] is True
    assert live.NO_ASKING == "never"


# ------------------------------------------------------- what gets stored


def stream_of(surface):
    """Deltas, then the completed text they add up to. The wire, shortened."""
    return [
        {"kind": "started", "session": "01a2-thread", "model": "gpt-5-codex"},
        {"kind": "delta", "text": "The margin "},
        {"kind": "delta", "text": "moved because "},
        {"kind": "delta", "text": "the mix did."},
        {"kind": "text", "text": "The margin moved because the mix did."},
        {"kind": "done", "subtype": "success"},
    ]


def test_a_stored_turn_holds_the_completed_text_and_not_a_pile_of_deltas(tmp_path):
    """**The record is what it was before anything streamed.**

    Deltas are for the reader's eye. The turn appended at the end carries the
    completed sentence exactly once, so a thread reopened tomorrow replays the
    answer rather than the fragments it arrived in -- which is also why a delta
    can be added to the vocabulary at all.
    """
    chunks: list = []

    def ask(question, **kw):
        yield from chunks

    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        dashboards_path=str(tmp_path / "boards.sqlite3"),
        ask=ask,
    )
    with TestClient(app) as client:
        opened = client.post("/chat/sessions", json={"title": "why"}).json()
        chunks.extend(stream_of(f"{opened['id']}:1"))
        answered = client.post(f"/chat/sessions/{opened['id']}/ask",
                               json={"question": "why"})
        assert "event: delta" in answered.text, "the reader never saw a token"
        replayed = client.get(f"/chat/sessions/{opened['id']}").json()

    said = replayed["turns"][0]["about"]["said"]
    assert said == ["The margin moved because the mix did."]
    # And the provider session is the thread the warm server named, kept so the
    # next turn resumes it rather than starting a stranger.
    assert replayed["turns"][0]["about"]["provider_session"] == "01a2-thread"


def test_no_reading_surface_starts_the_warm_process(tmp_path, monkeypatch):
    """**A page, a replay and all six reads spawn nothing.**

    Vista supervises one provider process and it is started by a posted
    question. A reading surface that woke an agent would make every screen a
    reason for a model to run, which is the opposite of what this watches.
    """
    def never(*a, **kw):
        raise AssertionError("a read started the provider")

    monkeypatch.setattr(live.subprocess, "Popen", never)
    app = chat_server.build(
        record_path=str(tmp_path / "record.sqlite3"),
        sessions_path=str(tmp_path / "sessions.sqlite3"),
        dashboards_path=str(tmp_path / "boards.sqlite3"),
        provider="live",
    )
    with TestClient(app) as client:
        assert client.get("/chat/api/search?q=").status_code == 200
        assert client.get("/chat/api/log?limit=5").status_code == 200
        assert client.get("/chat/sessions").status_code == 200
        assert client.get("/").status_code == 200
    assert live._WARM is None


# --------------------------------------- the reader's own servers, and the gate


def mcp_item(status, **more):
    """An `mcpToolCall` ThreadItem, with the schema's own field names.

    Generated rather than remembered: `codex app-server generate-json-schema`
    → `v2/ItemStartedNotification.json` → `ThreadItem` → `McpToolCallThreadItem`
    names `server`, `tool`, `arguments`, `status`, `result` and `error.message`.
    """
    return {"type": "mcpToolCall", "id": "i1", "server": "vela",
            "tool": "create_chart", "arguments": {"title": "pe"},
            "status": status, "result": None, "error": None} | more


def test_an_mcp_call_is_a_call_out_and_a_result_back_carrying_its_own_fields():
    out = read("item/started", {"item": mcp_item("inProgress")})
    assert out == [{"kind": "tool", "id": "i1", "name": "vela/create_chart",
                    "input": {"title": "pe"},
                    "mcp": {"server": "vela", "tool": "create_chart",
                            "arguments": {"title": "pe"},
                            "status": "inProgress"}}]

    answer = {"content": [{"type": "text", "text": "{}"}],
              "structuredContent": {"chart_id": "7"}}
    back = read("item/completed", {"item": mcp_item("completed", result=answer)})
    assert back[0]["kind"] == "result" and back[0]["ok"] is True
    # The whole answer rides for the record; `said` is only the row on screen.
    assert back[0]["mcp"]["result"] == answer


def test_a_refused_mcp_call_comes_back_in_the_servers_own_sentence():
    back = read("item/completed", {"item": mcp_item(
        "failed", error={"message": "path must end in .svg"})})
    assert back[0]["ok"] is False
    assert back[0]["said"] == "path must end in .svg"
    assert back[0]["mcp"]["error"] == "path must end in .svg"


def test_a_structured_answer_is_shown_as_the_json_the_emitter_sent():
    """`str()` on a dict prints Python's spelling of another tool's words."""
    back = read("item/completed", {"item": mcp_item(
        "completed", result={"structuredContent": {"chart_id": "7"}})})
    assert back[0]["said"].startswith("{\"")
    assert "'" not in back[0]["said"]


def test_a_declared_server_that_did_not_come_up_is_said_in_its_own_words():
    out = read("mcpServer/startupStatus/updated",
               {"name": "vela", "status": "failed",
                "error": "MCP startup failed: No such file or directory"})
    assert out == [{"kind": "noise",
                    "line": "vela: MCP startup failed: No such file or directory"}]
    assert read("mcpServer/startupStatus/updated",
                {"name": "vela", "status": "ready"}) == []


def test_a_tools_own_progress_sentence_reaches_the_reader():
    assert read("item/mcpToolCall/progress", {"message": "fetching page 3"}) == [
        {"kind": "noise", "line": "fetching page 3"}]


def test_the_declarations_ride_in_the_providers_own_config_shape():
    from vista.chat import tools as chat_tools

    declared = chat_tools.read(flags=["vela=uv run vela"])
    warm = live.Warm.__new__(live.Warm)
    warm.config = declared.config()
    warm.cwd = None
    warm.loaded = set()
    warm.asked_about_mcp = set()
    warm.model = None
    sent: list = []
    warm.request = lambda method, params: sent.append((method, params)) or 1
    warm.take = lambda timeout: {"id": 1, "result": {"threadId": "t"}}

    assert warm.thread(None) == "t"
    method, params = sent[0]
    assert method == "thread/start"
    assert params["config"]["mcp_servers"] == {
        "vela": {"command": "uv", "args": ["run", "vela"]}}
    # **`never` is not "no approvals", it is "refuse anything that needs one".**
    # With servers to call, the provider must ASK so Vista can answer.
    assert params["approvalPolicy"] == live.ASK_SO_VISTA_CAN_ANSWER


def test_a_chat_with_no_servers_sends_the_handshake_it_always_sent():
    warm = live.Warm.__new__(live.Warm)
    warm.config, warm.cwd, warm.loaded = {}, None, set()
    warm.asked_about_mcp = set()
    warm.model = None
    sent: list = []
    warm.request = lambda method, params: sent.append((method, params)) or 1
    warm.take = lambda timeout: {"id": 1, "result": {"threadId": "t"}}

    warm.thread(None)
    assert sent[0][1]["approvalPolicy"] == live.NO_ASKING
    assert "mcp_servers" not in sent[0][1]["config"]
