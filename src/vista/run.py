"""The run: one screen whose subject is the agent's work, start to finish.

**This is not a grid of panels.** The author, 2026-12-28: *"i did not intent
each purpose of visualization should be set as widget... the point of it is just
showing the work of agent."* So the screen has one subject -- THE RUN -- and
four regions that are four readings of it:

1. the **stage rail**: the phases the emitter declared, in order, each with its
   tool-call count and its worst status;
2. the **call list**: every call in the pinned stage -- server, tool, order,
   the emitter's own times, status -- and every declared tool nobody called,
   listed as ``idle`` rather than hidden;
3. the **work surface**: what the ONE selected call produced;
4. the **log**: one line per tool result, in the emitter's own words.

Everything above is answerable **with nothing running**, which is the rule that
shaped this module: the record in :mod:`vista.store` is read at first paint, so
a cold open with no agent connected still names every server, every tool and
the last thing each was reported to be doing.

Two things this file is answerable for:

* **Vista computes nothing of its own.** Every status, timestamp, percentage
  and failure reason below was copied out of the emitter's own line. The one
  arithmetic here is :func:`elapsed_seconds`, which subtracts two timestamps the
  emitter itself reported and says whose clock they came from; a call with one
  timestamp, or none, reads as unknown rather than as zero.
* **A run appends.** :class:`recording` writes each moved call to the store as
  it passes, and the only thing that empties anything is :meth:`Run.reset`,
  which does nothing but call the store's own named reset methods.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Iterator

from vista.agentrun import FAILED, FINISHED, IDLE, RUNNING, Declaration
from vista.embed import embedded_chart
from vista.store import CURRENT, LAYOUT, Store, call_from_state
from vista.workspace import LayoutRejected, Widget, WidgetSpec, specify

#: Which status a stage shows when its tools disagree: the worst one. A stage
#: holding one failure is a stage with a failure in it, whatever else went well.
STATUS_RANK = {IDLE: 0, FINISHED: 1, RUNNING: 2, FAILED: 3}

#: What a stage is called when the emitter declared a server without a phase.
#: Named rather than hidden: the screen says *the emitter did not say*, which is
#: a fact about the run, not a gap in the screen.
NO_PHASE = "no phase declared"

#: The scopes a watcher may reset, mapped to the store's OWN named methods.
#: Nothing else in Vista clears anything -- this table is the whole of it.
RESETS = {
    "all": "reset_all",
    "status": "reset_status",
    "results": "reset_results",
    "layout": "reset_layouts",
}

#: How many of each thing travels in one document. A screen is one screen.
LOG_LINES = 160
REPORTS_PER_CALL = 200


#: What a posted screen may say, and nothing else. **Named, so refusing a key
#: can say what the knowable ones are** -- an agent writing this document has
#: no schema in front of it, and a silently ignored key is a screen that did
#: not change for no stated reason.
WATCH_KEYS = ("watch", "widgets", "streams")
COMPOSE_KEYS = {"title", "replace", *WATCH_KEYS}

#: Keys that would make a posted screen **carry values rather than name
#: sources**, which is the one thing the door exists to refuse. A layout that
#: could hold numbers is a way for an agent to draw something no tool computed,
#: and Vista's whole claim is that every figure on it came out of a tool's own
#: shipped code. ``data`` is NOT here: it names a file a source reads, which is
#: a source, not a number.
VALUE_KEYS = (
    "values", "value_of", "series", "points", "data_points", "observations",
    "rows", "result", "results", "numbers", "table", "chart", "chart_data",
    "figures", "band", "segments",
)


class ResetRejected(ValueError):
    """A reset asked for in words the store has no method for."""


class ComposeRejected(LayoutRejected):
    """A posted screen that cannot be built, refused in words that name why.

    **A refusal is a sentence, never an invention.** An agent that names a
    source this build does not have is told the name it used and the names that
    exist; it is never given a panel that silently shows nothing, and Vista
    never guesses which source it meant. It inherits
    :class:`~vista.workspace.LayoutRejected` so the command line's own refusal
    path covers a saved screen that stopped being buildable.
    """


def worst(statuses: Iterable[str]) -> str:
    """The status a group of tools shows, which is the worst one in it."""
    found = list(statuses)
    if not found:
        return IDLE
    return max(found, key=lambda s: STATUS_RANK.get(s, 0))


def _moment(text: str | None) -> datetime | None:
    """One of the emitter's timestamps as a time, or None if it is not one.

    The emitter writes what it likes -- ``14:02:11`` in the example stream, an
    ISO instant from a harness that has one. Anything else is left alone and
    read as *not a time*, which is why this returns None rather than guessing.
    """
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass
    for shape in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(text, shape)
        except ValueError:
            continue
    return None


def elapsed_seconds(first: str | None, last: str | None) -> float | None:
    """How long the EMITTER'S OWN timestamps say one call took.

    Vista times nothing: both ends of this subtraction were reported by the
    emitter, and the screen labels the number as coming from its clock. One
    timestamp, or a format this cannot read, answers None -- a duration Vista
    does not know is not a zero.
    """
    a, b = _moment(first), _moment(last)
    if a is None or b is None:
        return None
    seconds = (b - a).total_seconds()
    return None if seconds < 0 else seconds


# --------------------------------------------------------------- recording
#
# The bridge between a live run and the record. It renames nothing and derives
# nothing: the adapter has already folded the line, and this hands that fold to
# the store under the names the store writes.


class recording:  # noqa: N801 - it is named for what it does to a source
    """A source, plus the store it writes each moved call to as it passes.

    It wraps rather than replaces, so the adapter keeps every door it opened --
    ``shape``, ``describe``, ``log``, ``status`` -- and the clock cannot tell
    the difference. ``steps()`` is the only method with a body.
    """

    def __init__(self, source: Any, store: Store, run: str) -> None:
        self._source = source
        self._store = store
        self._run = run

    def __getattr__(self, name: str) -> Any:
        # Everything this does not define is the wrapped source's own.
        return getattr(self._source, name)

    def steps(self) -> Iterator:
        for step in self._source.steps():
            self._keep(step)
            yield step

    def _already(self, store: Store, call: Any) -> bool:
        """Has this exact report been appended before?

        Only asked of a source that says it is ``idempotent`` -- one that
        re-reads a record somebody else owns, such as a Qanat project reading
        its own execution log. An agent reports what just happened and is never
        asked, so nothing an agent says is ever dropped as a repeat.
        """
        if not getattr(self._source, "idempotent", False):
            return False
        return store.knows_call(call, run=self._run)

    def _keep(self, step: Any) -> None:
        """Append what just moved. A failure to write must not kill the run."""
        state = getattr(self._source, "state", None)
        if state is None or not step.item:
            return
        tool = state.get(step.item)
        if tool is None:
            return
        phase = next(
            (s["phase"] for s in state.servers() if s["server"] == tool.server), None
        )
        try:
            store = self._store
            if tool.declared:
                store.record_declaration(
                    Declaration(server=tool.server, tools=(tool.tool,), phase=phase),
                    run=self._run,
                )
            call = call_from_state(tool)
            if call is not None and not self._already(store, call):
                store.record_call(
                    call, run=self._run, source=getattr(self._source, "stage", None)
                )
        except Exception:  # noqa: BLE001 - the screen outranks the record
            # A store that cannot be written is a worse screen, not a dead run.
            pass


# ------------------------------------------------------ the posted screen
#
# The write door's grammar, kept out of the web layer on purpose: what an agent
# may say about a screen is a fact about Vista, not about HTTP, and it is
# testable without a server.


def read_composition(document: Any) -> tuple[str | None, list[dict], bool]:
    """One posted screen, checked for shape and nothing else yet.

    Answers *(title, entries, replace)*. A document with a title and no streams
    is legal -- **renaming the screen is one of the things an agent composes**
    -- and so is one with streams and no title.
    """
    if not isinstance(document, dict):
        raise ComposeRejected(
            "a posted screen must be a JSON object such as "
            '{"title": "...", "watch": [{"source": "lemma", ...}]}; got '
            f"{type(document).__name__}"
        )
    unknown = sorted(set(document) - COMPOSE_KEYS)
    if unknown:
        raise ComposeRejected(
            f"the posted screen has unknown key(s) {', '.join(unknown)}; "
            f"a screen says {', '.join(sorted(COMPOSE_KEYS))}, and each stream's "
            "own keys go inside the watch list"
        )
    named = [key for key in WATCH_KEYS if key in document]
    if len(named) > 1:
        raise ComposeRejected(
            f"the posted screen lists streams twice, under {' and '.join(named)}; "
            "give one list"
        )
    entries = document.get(named[0]) if named else []
    if entries is None:
        entries = []
    if not isinstance(entries, list):
        raise ComposeRejected(
            f"{named[0] if named else 'watch'} must be a list of streams, "
            f"got {type(entries).__name__}"
        )
    title = document.get("title")
    if title is not None and not isinstance(title, str):
        raise ComposeRejected(
            f"title must be the screen's name as text, got {type(title).__name__}"
        )
    if title is not None and not title.strip():
        raise ComposeRejected("title is empty; a screen's name is what it is called")
    replace = document.get("replace", False)
    if not isinstance(replace, bool):
        raise ComposeRejected(
            f"replace must be true or false, got {replace!r}; true drops the "
            "streams this screen already has, false adds to them"
        )
    if title is None and not entries:
        raise ComposeRejected(
            "this posted screen says nothing: give a title, or a watch list of "
            "streams, or both"
        )
    return title, entries, replace


def specify_posted(entry: Any, *, at: str) -> WidgetSpec:
    """One posted stream into one spec, refusing values and unknown names.

    Two refusals in order, because they are different mistakes:

    * **a stream carrying numbers** -- refused first, and told what to do
      instead, since an agent that posts values is asking Vista to draw
      something no tool computed;
    * **a name this build does not have** -- handed to the same checker a saved
      layout goes through, so the posted vocabulary and the written-down one
      cannot drift apart, and the refusal names the source it was given and the
      sources that exist.
    """
    if not isinstance(entry, dict):
        raise ComposeRejected(
            f"{at}: a stream must be an object naming a source, "
            f"got {type(entry).__name__}"
        )
    carried = sorted(key for key in entry if key in VALUE_KEYS)
    if carried:
        raise ComposeRejected(
            f"{at}: carries {', '.join(carried)}. A posted screen NAMES SOURCES "
            "and never carries values -- every number on this screen came out "
            "of a tool's own code. Name the source that produced them instead "
            '(for example {"source": "lemma", "method": "kalman_filter", '
            '"data": "data/nile.csv", "tool": "lemma/kalman_filter"}), and the '
            "tool will report its own figures."
        )
    try:
        return specify(entry, at=at)
    except LayoutRejected as exc:
        raise ComposeRejected(str(exc)) from None


def entry_of(spec: WidgetSpec) -> dict[str, Any]:
    """One stream written back out as the document that would rebuild it.

    What is read back and what is stored is the agent's own vocabulary, so the
    screen in force can be re-posted verbatim and a cold start rebuilds it
    through exactly the checks the post went through.
    """
    entry: dict[str, Any] = {"id": spec.id, "source": spec.source}
    for key, value in (("title", spec.title), ("kind", spec.kind),
                       ("stage", spec.stage), ("tool", spec.tool)):
        if value:
            entry[key] = value
    if spec.tick is not None:
        entry["tick"] = spec.tick
    entry.update(spec.options)
    return entry


def _source_names() -> tuple[str, ...]:
    """The sources this build can watch, so a refusal can list them."""
    from vista.workspace import source_names

    return source_names()


def default_build(specs: Iterable[WidgetSpec], *, tick: float = 0.2) -> list[Widget]:
    """Streams for the specs, built the one way Vista builds streams.

    **Nothing here starts a process.** A source is an object that reads a file,
    a store or a stream somebody else is already writing; building one opens no
    program, and a Vista with no agent attached stays a Vista with no agent
    attached.
    """
    from vista.workspace import Workspace

    return list(Workspace.build("composed", specs, tick=tick).widgets.values())


def composed_specs(store: Store | None) -> tuple[str | None, list[WidgetSpec]]:
    """The screen an agent composed, read back out of the record.

    This is the cold-restart half of A16: the layout was persisted the moment
    it was posted, and a brand new process rebuilds it from the record rather
    than from anything the agent is still around to say.
    """
    row = store.get_layout() if store is not None else None
    if row is None:
        return None, []
    title, entries, _ = read_composition(row["body"])
    return title, [
        specify_posted(entry, at=f"the composed screen, stream {n + 1}")
        for n, entry in enumerate(entries)
    ]


# -------------------------------------------------------------------- the run


class Run:
    """One screen's subject: the record, the live stream, and the surfaces.

    ``widgets`` are the per-stream plumbing kept from the workspace -- a source
    each, a clock each, a presence each, a failure contained to each. What
    changed is the framing above them: they are not co-equal panels any more.
    One of them may be the agent's own stream, and it is the one the rail, the
    call list and the log are read from; the others are *surfaces*, each able to
    draw what one call produced.
    """

    def __init__(
        self,
        title: str,
        widgets: Iterable[Widget] = (),
        *,
        store: Store | None = None,
        run_id: str | None = None,
        build: Any = None,
        tick: float = 0.2,
    ) -> None:
        self.title = title
        self.widgets: dict[str, Widget] = {w.id: w for w in widgets}
        self.store = store
        self.run_id = run_id
        self.tick = tick
        #: How a posted stream becomes a built one. The command line passes its
        #: own builder, so a composed stream is recorded exactly as a stream
        #: named on the command line is; it is a function, never a process.
        self.build = build or (lambda specs: default_build(specs, tick=tick))
        #: Streams a post replaced, waiting for their clocks to be stopped by
        #: whoever has an event loop. Kept rather than dropped so that stopping
        #: them is something the caller does on purpose.
        self._retired: list[Widget] = []

    # ------------------------------------------------------------- the parts

    def widget(self, widget_id: str) -> Widget:
        from vista.workspace import UnknownWidget

        try:
            return self.widgets[widget_id]
        except KeyError:
            known = ", ".join(self.widgets) or "no streams"
            raise UnknownWidget(
                f"no stream named {widget_id!r}; this screen has {known}"
            ) from None

    @property
    def agent(self) -> Widget | None:
        """The stream this screen's rail, call list and log are read from.

        Usually the agent's own run. **But a run source need not be an agent**:
        a Qanat project declares its own stages, definitions and executions in
        the same two line shapes, and a source that says ``run_source`` is
        asking to be read as the run itself. That is what fills this screen
        when ``vista run --project P`` is started with no agent attached.
        """
        for widget in self.widgets.values():
            if widget.spec.source == "agent":
                return widget
        for widget in self.widgets.values():
            if getattr(widget.source, "run_source", False):
                return widget
        return None

    def surfaces(self) -> list[dict[str, Any]]:
        """Every stream on this screen, as the page needs it before any step."""
        return [w.describe_self() for w in self.widgets.values()]

    # -------------------------------------------------------- the document

    def document(self) -> dict[str, Any]:
        """The whole screen in one read, with or without an agent connected.

        The record comes first and the live stream is laid over it, which is the
        order that makes a cold open work: with nothing running this is the
        store's last known state, and with an agent connected it is that state
        with the moment's own status on top.
        """
        board = self.store.board() if self.store else None
        rows = self.store.statuses() if self.store else []
        live = self._live()
        tools = self._tools(board, live)
        calls = self._calls(rows, tools)
        stages = self._stages(tools, calls)
        agent = self.agent
        return {
            "title": self.title,
            "store": None if board is None else {
                "path": board["store"],
                "runs": board["runs"],
                "reports": board["reports"],
                "tools": board["tools"],
            },
            "run": self.run_id,
            "stream": self._stream(agent, live),
            "stages": stages,
            "tools": tools,
            "calls": calls,
            "log": self._log(rows),
            "notes": self._notes(agent),
            "surfaces": self.surfaces(),
            "chart": self._latest_chart(calls),
            "counts": self._counts(tools, calls),
            "resets": sorted(RESETS),
            # The screen an agent composed, carried on every read so a watcher
            # can see what was posted and whether it will outlive the process.
            "composition": self.composed(),
        }

    def _live(self) -> dict[str, Any] | None:
        """The agent's own board as it stands now, or None with no agent."""
        agent = self.agent
        source = getattr(agent, "source", None) if agent else None
        shape = getattr(source, "shape", None)
        if shape is None:
            return None
        try:
            return shape()
        except Exception:  # noqa: BLE001 - a broken source marks itself, below
            return None

    def _stream(self, agent: Widget | None, live: dict | None) -> dict[str, Any]:
        """What the connection itself is doing -- and whether there is one.

        ``stalled`` and ``ended`` are opposite facts about an identical picture,
        so the source's own word travels here rather than being inferred.
        """
        if agent is None:
            return {
                "connected": False,
                "name": None,
                "status": None,
                "presence": None,
                "failed": None,
                # Said in words, because a reader of an idle screen has to know
                # WHY it is idle: nothing is wired to this Vista yet.
                "why": "no agent stream is wired to this Vista; "
                       "what is on this screen is the record",
            }
        described = agent.describe_self()
        return {
            "connected": True,
            "id": agent.id,
            "name": (live or {}).get("stream"),
            "status": described["source_status"],
            "presence": described["presence"],
            "failed": described["failed"],
            "why": None,
        }

    # ------------------------------------------------------------- the tools

    def _tools(self, board: dict | None, live: dict | None) -> list[dict[str, Any]]:
        """Every known server/tool pair, the record first, the moment on top.

        **A declared tool nobody called is a row.** That is the whole reason
        this is built from declarations rather than from traffic: an idle screen
        with no rows has nothing to name.
        """
        out: dict[str, dict[str, Any]] = {}
        for server in (board or {}).get("servers", []):
            for tool in server["tools"]:
                key = f"{tool['server']}/{tool['tool']}"
                out[key] = {
                    "key": key,
                    "server": tool["server"],
                    "tool": tool["tool"],
                    "phase": server["phase"] or NO_PHASE,
                    "declared": tool["declared"],
                    "status": tool["status"],
                    "call": tool["call"],
                    "at": tool["at"],
                    "progress": tool["progress"],
                    "error": tool["error"],
                    "ref": tool["ref"],
                    "calls": tool["calls"],
                    "received_at": tool["received_at"],
                    "origin": "record",
                }
        for server in (live or {}).get("servers", []):
            for tool in server["tools"]:
                key = f"{tool['server']}/{tool['tool']}"
                known = out.get(key, {})
                out[key] = {
                    **known,
                    "key": key,
                    "server": tool["server"],
                    "tool": tool["tool"],
                    "phase": server["phase"] or known.get("phase") or NO_PHASE,
                    "declared": tool["declared"] or known.get("declared", False),
                    "status": tool["status"],
                    "call": tool["call"],
                    "at": tool["at"],
                    "progress": tool["progress"],
                    "error": tool["error"],
                    "ref": tool["ref"],
                    "calls": tool["calls"],
                    "received_at": known.get("received_at"),
                    "origin": "live",
                }
        return list(out.values())

    # ------------------------------------------------------------- the calls

    def _calls(self, rows: list[dict], tools: list[dict]) -> list[dict[str, Any]]:
        """One row per call, plus one per declared tool nobody has called.

        A call is ``(run, server, tool, call order)`` -- which is why two runs of
        one tool are two rows here and not one overwritten one. Each row carries
        the emitter's first and last timestamps for that call and, when both are
        readable, how far apart they are.
        """
        grouped: dict[tuple, dict[str, Any]] = {}
        for row in rows:
            key = (row["run"], row["server"], row["tool"], row["call_order"])
            call = grouped.get(key)
            if call is None:
                call = grouped[key] = {
                    "key": f"{row['server']}/{row['tool']}",
                    "server": row["server"],
                    "tool": row["tool"],
                    "order": row["call_order"],
                    "run": row["run"],
                    "status": row["status"],
                    "started_at": row["reported_at"],
                    "last_at": row["reported_at"],
                    "progress": row["progress"],
                    "error": row["error"],
                    "ref": row["ref"],
                    "source": row["source"],
                    "received_at": row["received_at"],
                    "reports": 0,
                    # Where this call sits in ARRIVAL order, which is not call
                    # order: a screen following the work has to look at what
                    # moved last, and a second run of call 0 moves after call 6.
                    "seen": 0,
                    "told": [],
                }
            call["status"] = row["status"]
            call["reports"] += 1
            call["seen"] = max(call["seen"], int(row["id"]))
            call["received_at"] = row["received_at"]
            if row["reported_at"] is not None:
                if call["started_at"] is None:
                    call["started_at"] = row["reported_at"]
                call["last_at"] = row["reported_at"]
            for field in ("progress", "error", "ref", "source"):
                if row[field] is not None:
                    call[field] = row[field]
            # What the emitter said, report by report. The work surface draws
            # this: a call's reported progress IS motion, over its own clock.
            call["told"].append({
                "at": row["reported_at"],
                "status": row["status"],
                "progress": row["progress"],
                "error": row["error"],
                "ref": row["ref"],
            })
            del call["told"][:-REPORTS_PER_CALL]

        calls = list(grouped.values())
        seen = {(c["server"], c["tool"]) for c in calls}
        live_only = [
            t for t in tools
            if t["origin"] == "live" and t["call"] is not None
            and (t["server"], t["tool"]) not in seen
        ]
        for tool in live_only:
            # No store, or a call the record has not been told about: the live
            # fold knows its latest report and nothing earlier.
            calls.append({
                "key": tool["key"],
                "server": tool["server"],
                "tool": tool["tool"],
                "order": tool["call"],
                "run": self.run_id,
                "status": tool["status"],
                "started_at": None,
                "last_at": tool["at"],
                "progress": tool["progress"],
                "error": tool["error"],
                "ref": tool["ref"],
                "source": "live",
                "received_at": None,
                "reports": 0,
                "seen": 0,
                "told": [],
            })
        # The moment on top of the record: the newest call of a tool shows the
        # live fold's status, because that is the fresher of the two.
        latest = {t["key"]: t for t in tools if t["origin"] == "live"}
        for call in calls:
            tool = latest.get(call["key"])
            if tool is not None and tool["call"] == call["order"]:
                call["status"] = tool["status"]
                if tool["error"] is not None:
                    call["error"] = tool["error"]
                if tool["ref"] is not None:
                    call["ref"] = tool["ref"]
                if tool["progress"] is not None:
                    call["progress"] = tool["progress"]
                if tool["at"] is not None:
                    call["last_at"] = tool["at"]
                    if call["started_at"] is None:
                        call["started_at"] = tool["at"]
        for call in calls:
            call["elapsed"] = elapsed_seconds(call["started_at"], call["last_at"])
            call["phase"] = next(
                (t["phase"] for t in tools if t["key"] == call["key"]), NO_PHASE
            )
            call["id"] = f"{call['run']}#{call['order']}#{call['key']}"
            # Did this call produce a chart? The ref is the emitter's own word
            # for what the call produced, and a chart is one of the things it
            # can name. Vista reads an ADDRESS out of it and nothing else --
            # the drawing is Vela's, and stays Vela's.
            call["chart"] = embedded_chart(call["ref"])
        calls.sort(key=lambda c: (c["order"] if c["order"] is not None else 1 << 30,))

        # ...and the tools nobody has called. Known, idle, and listed.
        never = [t for t in tools if not any(
            c["server"] == t["server"] and c["tool"] == t["tool"] for c in calls
        )]
        for tool in never:
            calls.append({
                "id": f"idle#{tool['key']}",
                "key": tool["key"],
                "server": tool["server"],
                "tool": tool["tool"],
                "phase": tool["phase"],
                "order": None,
                "run": None,
                "status": IDLE,
                "started_at": None,
                "last_at": None,
                "elapsed": None,
                "progress": None,
                "error": None,
                "ref": None,
                "source": None,
                "received_at": tool["received_at"],
                "reports": 0,
                "seen": 0,
                "told": [],
                # Nothing was called, so nothing was produced, so there is no
                # chart to show. Said as a field rather than a missing key.
                "chart": None,
                # Vista's own word for the absence of any call, which is what
                # the emitter's silence about a declared tool means.
                "idle": True,
            })
        return calls

    # ------------------------------------------------------------ the chart

    def _latest_chart(self, calls: list[dict]) -> dict[str, Any] | None:
        """The most recent chart this run produced, whichever call made it.

        **So a live view and a finished chart are on the screen at once**,
        which is what A14 asks for: the surface is free to follow whatever call
        is moving while the last chart drawn stays where it was put. It is the
        newest by ARRIVAL, not by call number -- a chart redrawn in a second
        run of call 3 is newer than one from call 9 of the first.
        """
        charted = [c for c in calls if c.get("chart")]
        if not charted:
            return None
        newest = max(charted, key=lambda c: (c.get("seen") or 0, c["order"] or 0))
        return {
            **newest["chart"],
            # Which call produced it, said plainly: a chart with no provenance
            # on this screen would be the one unattributed thing on it.
            "call": newest["id"],
            "server": newest["server"],
            "tool": newest["tool"],
            "order": newest["order"],
            "at": newest["last_at"],
            "run": newest["run"],
        }

    # ------------------------------------------------------------ the stages

    def _stages(self, tools: list[dict], calls: list[dict]) -> list[dict[str, Any]]:
        """The rail: the emitter's own phases, in the order it declared them."""
        stages: list[dict[str, Any]] = []
        for tool in tools:
            found = next((s for s in stages if s["stage"] == tool["phase"]), None)
            if found is None:
                found = {
                    "stage": tool["phase"],
                    "servers": [],
                    "tools": 0,
                    "calls": 0,
                    "status": IDLE,
                    "counts": {IDLE: 0, RUNNING: 0, FINISHED: 0, FAILED: 0},
                }
                stages.append(found)
            if tool["server"] not in found["servers"]:
                found["servers"].append(tool["server"])
            found["tools"] += 1
            found["counts"][tool["status"]] = found["counts"].get(tool["status"], 0) + 1
        for stage in stages:
            mine = [c for c in calls if c["phase"] == stage["stage"]]
            stage["calls"] = sum(1 for c in mine if c["order"] is not None)
            stage["idle_tools"] = sum(1 for c in mine if c["order"] is None)
            stage["status"] = worst(c["status"] for c in mine)
        return stages

    # --------------------------------------------------------------- the log

    def _log(self, rows: list[dict]) -> list[dict[str, Any]]:
        """One line per tool result, in the emitter's own words.

        Not narration. Every field below was reported; the only thing Vista
        contributes is which clock each timestamp came from, because a receipt
        time read as an emitter time is a lie about when work happened.
        """
        lines = []
        for row in rows[-LOG_LINES:]:
            lines.append({
                "at": row["reported_at"] or row["received_at"],
                "clock": "emitter" if row["reported_at"] else "vista",
                "server": row["server"],
                "tool": row["tool"],
                "order": row["call_order"],
                "status": row["status"],
                "error": row["error"],
                "ref": row["ref"],
                "progress": row["progress"],
                "run": row["run"],
            })
        return lines

    def _notes(self, agent: Widget | None) -> list[dict[str, Any]]:
        """The stream's own notes: a refused line, a silence, an end.

        These are about the PIPE, not about a tool result, so they are kept out
        of the log and said next to it -- a malformed line still has to be seen.
        """
        log = getattr(agent, "log", None) if agent else None
        if log is None:
            return []
        try:
            return list(log(12).get("lines", []))
        except Exception:  # noqa: BLE001
            return []

    def _counts(self, tools: list[dict], calls: list[dict]) -> dict[str, int]:
        counted = {IDLE: 0, RUNNING: 0, FINISHED: 0, FAILED: 0}
        for tool in tools:
            counted[tool["status"]] = counted.get(tool["status"], 0) + 1
        return {
            **counted,
            "servers": len({t["server"] for t in tools}),
            "tools": len(tools),
            "calls": sum(1 for c in calls if c["order"] is not None),
            "never_called": sum(1 for c in calls if c["order"] is None),
            # How many calls produced a chart Vela is holding for this screen.
            "charts": sum(1 for c in calls if c.get("chart")),
        }

    # ------------------------------------------------------- the write door
    #
    # **The door an agent writes the screen through, and the only one.** It is
    # a plain HTTP endpoint on a Vista somebody already started: an agent may
    # add to this screen, shape what it watches and say what it is called, and
    # an agent that finds nothing listening is told so and starts nothing --
    # see no-mcp-tool-starts-or-supervises-a-process. Nothing below spawns,
    # forks or supervises anything; it builds reader objects and writes a row.

    def composition(self) -> dict[str, Any]:
        """The screen in force, in the vocabulary it was posted in."""
        return {
            "title": self.title,
            "watch": [entry_of(w.spec) for w in self.widgets.values()],
        }

    def composed(self) -> dict[str, Any]:
        """The screen in force, and whether it will survive a restart.

        Said out loud rather than assumed: a Vista started with ``--no-store``
        will take a posted screen and lose it on restart, and an agent that
        composed one is entitled to know that before the restart, not after.
        """
        row = self.store.get_blob(LAYOUT, CURRENT) if self.store is not None else None
        return {
            "composition": self.composition(),
            "persisted": row is not None,
            "revision": None if row is None else row["revision"],
            "received_at": None if row is None else row["received_at"],
            "store": None if self.store is None else str(self.store.path),
            "sources": list(_source_names()),
            "why": None if self.store is not None else (
                "this Vista was started with --no-store, so a screen posted to "
                "it lasts until it stops; drop --no-store to have it come back"
            ),
        }

    def compose(self, document: Any, *, persist: bool = True) -> dict[str, Any]:
        """Take one posted screen, or refuse it in words. Starts nothing.

        What arriving changes: which streams this screen watches, what each
        surface draws, and what the screen is called. What it does not change:
        anything in the record. **A stream that is mid-run and unchanged is not
        thrown away** -- an identical spec keeps the clock, the session and the
        result it already has, so composing beside a running ingest does not
        restart it.

        ``replace: true`` drops the streams the screen already has; the default
        adds to them, which is what *the agent adds to the run screen* means.
        """
        title, entries, replace = read_composition(document)
        specs: list[WidgetSpec] = []
        for n, entry in enumerate(entries):
            spec = specify_posted(entry, at=f"posted screen, stream {n + 1}")
            if any(spec.id == seen.id for seen in specs):
                raise ComposeRejected(
                    f"posted screen, stream {n + 1}: two streams are both called "
                    f"{spec.id!r}; a stream's id is how the page asks for it"
                )
            specs.append(spec)

        kept: dict[str, Widget] = {}
        fresh: list[WidgetSpec] = []
        for spec in specs:
            standing = self.widgets.get(spec.id)
            if standing is not None and standing.spec == spec:
                # Mid-run and unchanged: untouched, clock and all.
                kept[spec.id] = standing
            else:
                fresh.append(spec)
        built: dict[str, Widget] = {}
        if fresh:
            try:
                built = {w.id: w for w in self.build(fresh)}
            except LayoutRejected as exc:
                raise ComposeRejected(str(exc)) from None
            except SystemExit as exc:          # a builder's own refusal, re-aimed
                raise ComposeRejected(f"posted screen: {exc}") from None

        posted = {s.id for s in specs}
        untouched = {k: w for k, w in self.widgets.items() if k not in posted}
        widgets: dict[str, Widget] = {}
        if replace:
            self._retired.extend(untouched.values())
        else:
            widgets.update(untouched)
        for spec in specs:
            widgets[spec.id] = kept.get(spec.id) or built[spec.id]
        # A stream whose spec changed is a different stream under one name: the
        # old one's clock is stopped rather than left running unwatched.
        self._retired.extend(
            w for k, w in self.widgets.items()
            if k in widgets and widgets[k] is not w
        )
        self.widgets = widgets
        if title is not None:
            self.title = title

        revision = self._persist() if persist else None
        return {
            **self.document(),
            "composed": [s.id for s in specs],
            "kept": sorted(kept),
            "retired": sorted({w.id for w in self._retired}),
            "replaced": replace,
            "persisted": revision is not None,
            "revision": revision,
        }

    def _persist(self) -> int | None:
        """Keep the posted screen, per A16. Only a reset ever removes it."""
        if self.store is None:
            return None
        return self.store.put_layout(
            self.composition(), source="composed", run=self.run_id
        )

    async def retire(self) -> None:
        """Stop the clocks of streams a post replaced. Nothing else."""
        retired, self._retired = self._retired, []
        for widget in retired:
            await widget.clock.stop()

    # ------------------------------------------------------------- the reset

    def reset(self, scope: str) -> dict[str, Any]:
        """Empty what the watcher asked for, and nothing else, ever.

        **Mapped only to the store's own named reset methods.** No run, no
        restart and no reconnect reaches any of them; this is the one door, and
        it is opened by a person.
        """
        if self.store is None:
            raise ResetRejected(
                "this Vista was started with --no-store, so there is no record to reset"
            )
        method = RESETS.get(scope)
        if method is None:
            raise ResetRejected(
                f"unknown reset {scope!r}; the watcher may reset "
                f"{', '.join(sorted(RESETS))}"
            )
        getattr(self.store, method)()
        return {"reset": scope, "by": method, **self.document()}

    async def stop(self) -> None:
        for widget in self.widgets.values():
            await widget.clock.stop()


__all__ = ["COMPOSE_KEYS", "NO_PHASE", "RESETS", "VALUE_KEYS", "ComposeRejected",
           "Run", "ResetRejected", "composed_specs", "default_build",
           "elapsed_seconds", "entry_of", "read_composition", "recording",
           "specify_posted", "worst"]
