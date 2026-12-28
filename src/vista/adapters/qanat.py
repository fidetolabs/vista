"""The Qanat adapter: values that know which filing they came from.

Qanat does its work in its own process and writes what it found down. Vista
reaches it through **Qanat's own reading surface** -- `qanat.reading`, the
functions its MCP tools wrap -- and never through its store files, so Vista does
not break when the storage changes.

Vista computes nothing here either: every value is a row Qanat wrote, and every
character of text comes back from `read_section`.
"""
from __future__ import annotations

import threading
from typing import Any, Iterator, cast

from vista.adapters.jsonl import ENDED, READING
from vista.agentrun import (
    FAILED,
    FINISHED,
    IDLE,
    RUNNING,
    STATUS_NUMBER,
    Call,
    Declaration,
    RunState,
)
from vista.step import Step

#: How one definition of one project is pointed at. The engine never parses a
#: ref; this module made it, so this module is the only thing that reads it --
#: and the pipeline view already points at a definition this way.
PREFIX = "qanat:definition:"

#: **Opening a Qanat store alters its catalog, so two panels must not do it at
#: once.** A workspace points three widgets at one project, each on its own
#: thread; opening the store declares the project's views, and two of those
#: landing together made DuckDB refuse one of them outright --
#: ``TransactionException: Catalog write-write conflict on alter`` -- which
#: killed that panel for good. Reading is fine concurrently; it is the opening
#: that is exclusive, so every ``Store(...)`` in this module goes through here.
_OPENING = threading.Lock()


def _open(url: str):
    from qanat.store import Store

    with _OPENING:
        return Store(url)


def read_log(store_url: str, limit: int = 40) -> dict[str, Any]:
    """Qanat's execution log, read by **a child process that then exits**.

    The run log is a DuckDB file that takes one holder, and a watcher that
    attaches it in its own process never lets go -- so the next real pass is
    refused. :mod:`vista.adapters.qanat_log` attaches, reads, prints and dies;
    the lock dies with it. Everything in this module that wants the log comes
    through here, so there is one place that rule can be regressed from.

    ``{"held": True, "error": ...}`` when the log could not be read -- which is
    the expected answer while a pass is running, and is reported rather than
    being drawn as an empty log.
    """
    import json
    import subprocess
    import sys

    try:
        done = subprocess.run(
            [sys.executable, "-m", "vista.adapters.qanat_log", store_url, str(int(limit))],
            capture_output=True, text=True, timeout=30,
        )
        answer = json.loads(done.stdout or "{}")
    except Exception as exc:  # noqa: BLE001 - every failure is reported the same way
        return {"held": True, "error": f"{type(exc).__name__}: {exc}"}
    if answer.get("error"):
        # Busy is the expected one while a pass runs; everything else is
        # reported the same way rather than pretending the log is empty.
        return {"held": True, "error": answer["error"]}
    return answer


class metric:  # noqa: N801 - an adapter is named for what it watches
    """One metric table, in the order the filings were published.

    Each step carries a ``ref`` naming the filing the value came from, which is
    what lets a point be asked where it came from.
    """

    view = "line_band"

    def __init__(self, project_path: str, metric: str = "filing_tone", subject: str | None = None):
        from qanat.project import load

        self.project, self.root = load(project_path)
        self.store = _open(self.project.store_url(self.root))
        self.metric = metric
        self.subject = subject
        self.stage = f"qanat · {metric}"

    def _rows(self):
        where, params = "", []
        if self.subject:
            where, params = "subject = ?", [self.subject]
        frame = self.store.rows(
            f"metrics.{self.metric}",
            where=where, params=params, order_by="date, subject",
        )
        if frame.empty:
            raise ValueError(
                f"metrics.{self.metric} holds no rows"
                + (f" for subject {self.subject}" if self.subject else "")
            )
        return frame

    def steps(self) -> Iterator[Step]:
        for n, row in enumerate(self._rows().itertuples(index=False)):
            document = str(getattr(row, "document", "") or "")
            yield Step(
                stage=self.stage,
                step=n,
                t=str(row.date)[:10],
                values={"observation": float(row.value)},
                state={},
                view=self.view,
                ref=f"qanat:{document}" if document else None,
            )

    def describe(self, ref: str) -> dict[str, Any]:
        """A filing's sections, their lengths and how each boundary was found.

        **Lengths and never bodies.** The second layer of the drill-down exists
        so a reader can see what a click will cost before paying it.
        """
        from qanat.reading import list_sections

        document = self._document(ref)
        found = list_sections(self.store, self.project, document)
        return {
            "document": document,
            "sections": [
                {
                    "section": s["section"],
                    "chars": s["chars"],
                    "pages": s["pages"],
                    "rule": s["rule"],
                }
                for s in found["sections"]
            ],
        }

    def _document(self, ref: str) -> str:
        if not ref.startswith("qanat:"):
            raise ValueError(f"not a Qanat reference: {ref!r}")
        return ref[len("qanat:"):]

    def resolve(self, ref: str, section: str | None = None) -> dict[str, Any]:
        """Hand a point's ref back and get the filing text it came from.

        The engine never parses a ref; this is the only place that knows the
        shape of one, and it belongs to the adapter that produced it.
        """
        from qanat.reading import list_sections, read_section

        document = self._document(ref)
        found = list_sections(self.store, self.project, document)
        sections = found.get("sections") or []
        if not sections:
            return {"document": document, "sections": [], "section": None, "text": ""}
        # **No default section when one was not asked for.** A per-filing value
        # points at no section in particular, and silently opening the first one
        # made every point in the book look as though it meant Item 1.
        if section is None:
            raise ValueError(
                f"{document} has {len(sections)} sections and this value points at no one of them; "
                "ask for a section by name"
            )
        page = read_section(self.store, self.project, document, section)
        return {
            "document": document,
            "sections": [s["section"] for s in sections],
            "section": page["section"],
            "rule": page.get("rule"),
            # Where this page sits inside the section, and inside the filing it
            # came from. Qanat records both; the panel shows the filing's own.
            "chars": page["chars"],
            "document_chars": page["document_chars"],
            "page": page.get("page"),
            "of_pages": page.get("pages"),
            "text": page["text"],
        }


class progress:  # noqa: N801 - an adapter is named for what it watches
    """Work items moving through Qanat's stages, while Qanat is doing the work.

    Qanat ingests in its own process and writes down how far each filing got.
    This polls **its own reading surface** and emits a step whenever something
    moved -- so a watcher sees the corpus fill rather than a spinner.

    A filing that stops in place is not the same as one that finished, and the
    view must be able to tell them apart, so every step carries the filing's
    four counts rather than a percentage.
    """

    view = "progress"

    #: held -> sections found -> facts derived -> metrics built.
    STAGES = ("held", "sections", "facts", "metrics")

    def __init__(self, project_path: str, filer: str | None = None, poll: float = 1.0,
                 rounds: int = 600):
        from qanat.project import load

        self.project, self.root = load(project_path)
        self.store = _open(self.project.store_url(self.root))
        self.filer = filer
        self.poll = float(poll)
        self.rounds = int(rounds)
        self.stage = f"qanat · ingesting{f' · {filer}' if filer else ''}"

    def _snapshot(self) -> dict[str, dict[str, float]]:
        """Every held filing and how far it got, through Qanat's own tools.

        **The store is reopened every round.** A connection opened while the
        project was empty went on reporting an empty project after the ingest
        had landed four filings -- a watcher that cannot see the work it was
        pointed at is worse than no watcher.
        """
        from qanat.catalog import progress as filing_progress
        from qanat.reading import list_companies

        # **A round that cannot open the store is a round with nothing to say,
        # not a dead panel.** Opening alters the catalog, so a Qanat process
        # writing at that instant can make DuckDB refuse this reader; the next
        # round is a second away and usually succeeds. Only a broken project --
        # which `load()` already refused in __init__ -- is worth failing for.
        try:
            self.store = _open(self.project.store_url(self.root))
        except Exception:
            return {}

        if self.filer:
            filers = [self.filer]
        else:
            # An empty project has no companies table yet. Nothing to watch is a
            # state to sit in, not an error -- the first filing to land answers.
            try:
                filers = [c["ticker"] or c["cik"]
                          for c in list_companies(self.store, self.project)["companies"]]
            except Exception:
                filers = []
        out: dict[str, dict[str, float]] = {}
        for who in filers:
            try:
                found = filing_progress(self.store, self.project, who)
            except Exception:
                continue
            for filing in found["filings"]:
                out[filing["document"]] = {
                    "held": 1.0 if filing.get("raw") else 0.0,
                    "sections": float(filing.get("sections") or 0),
                    "facts": float(filing.get("facts") or 0),
                    "metrics": float(len(filing.get("metrics") or [])),
                }
        return out

    def steps(self):
        import time

        seen: dict[str, dict[str, float]] = {}
        n = 0
        for _ in range(self.rounds):
            now = self._snapshot()
            for document, counts in now.items():
                if seen.get(document) == counts:
                    continue
                seen[document] = counts
                yield Step(
                    stage=self.stage,
                    step=n,
                    t=time.strftime("%H:%M:%S"),
                    values={"items": float(len(now))},
                    state=counts,
                    view=self.view,
                    ref=f"qanat:{document}",
                    item=document,
                )
                n += 1
            time.sleep(self.poll)

    def describe(self, ref: str) -> dict:
        return metric.describe(self, ref)  # same corpus, same two layers

    def resolve(self, ref: str, section: str | None = None) -> dict:
        return metric.resolve(self, ref, section)

    def _document(self, ref: str) -> str:
        return metric._document(self, ref)


class pipeline:  # noqa: N801 - an adapter is named for what it watches
    """The project's own definition graph, and what each one last did.

    **The graph is Qanat's, not Vista's.** The nodes are the definitions the
    project declares and the edges are their own `reads`/`writes`; a node Vista
    invented would be a drawing of a drawing. The numbers are rows out of
    Qanat's execution log -- Vista counts nothing and times nothing.
    """

    view = "pipeline"

    #: What a status means as a number, because `state` carries numbers.
    STATUS = {"ok": 1.0, "failed": -1.0, "skipped": 0.0, "running": 2.0}

    def __init__(self, project_path: str, poll: float = 1.0, rounds: int = 1200):
        from qanat.project import load

        self.project, self.root = load(project_path)
        self.store = _open(self.project.store_url(self.root))
        self.poll = float(poll)
        self.rounds = int(rounds)
        self.stage = "qanat · pipeline"

    # ------------------------------------------------------------- the shape

    def shape(self) -> dict[str, Any]:
        """The graph, served once. A shape is not a step: it does not change
        while a run goes on, and sending it per step would be a lie about what
        moved."""
        stages = [{"id": s.id, "kind": s.kind} for s in self.project.stages]
        nodes = []
        for definition in self.project.definitions:
            writes = list(getattr(definition, "writes", []) or [])
            reads = list(getattr(definition, "reads", []) or [])
            connector = getattr(definition, "connector", None)
            nodes.append({
                "id": definition.id,
                "kind": "ingestion" if connector else "transform",
                "connector": connector,
                "script": getattr(definition, "script", None),
                "reads": reads,
                "writes": writes,
                "stage": writes[0].split(".")[0] if writes else "raw",
            })
        return {
            "project": str(self.root),
            "stages": stages,
            "nodes": nodes,
            # An edge is one definition's output feeding another's input. Both
            # ends are the project's own words.
            "edges": [
                {"from": a["id"], "to": b["id"], "table": table}
                for a in nodes for b in nodes
                for table in a["writes"] if table in b["reads"]
            ],
        }

    # --------------------------------------------------------------- the log

    def log(self, limit: int = 40) -> dict[str, Any]:
        """The orchestrator log, as Qanat wrote it.

        Text is never a view here, so this is a door the page opens -- the same
        shape as the source panel -- rather than something squeezed into steps.

        **Read in a child process that then exits** (`qanat_log`): the run log
        is a DuckDB file that takes one holder, and a watcher that attaches it
        in its own process never lets go, so the next real pass is refused.
        """
        answer = self._read_log(int(limit))
        if answer.get("held"):
            return {"lines": [], "held": True,
                    "note": "the run log is held by the pass that is running; it fills when that ends"}
        lines = []
        for row in answer.get("executions", []):
            lines.append({
                "at": str(row.get("ended_at") or row.get("started_at") or "")[-8:],
                "definition": row.get("definition_id"),
                "status": row.get("status"),
                "rows": int(row.get("rows_out") or 0),
                "seconds": _seconds(row),
                "targets": row.get("targets"),
                "error": row.get("error"),
            })
        return {"lines": lines, "held": False}

    def _read_log(self, limit: int = 40) -> dict[str, Any]:
        """One short-lived child, so the lock it takes dies with it."""
        return read_log(self.project.store_url(self.root), limit)

    # ------------------------------------------------------------- the steps

    def _counts(self, store) -> dict[str, int]:
        """How many rows each declared table holds, right now.

        **Counted off the tables, not the run log.** The log takes one writer
        and the writer is the pass being watched -- a watcher that reads it
        every second holds the lock and stops the work it came to see. The
        tables take as many readers as ask, which is what makes this live.
        """
        out: dict[str, int] = {}
        for ref in self.project.tables():
            try:
                # `1=1` rather than an empty string: an empty predicate builds
                # `... WHERE ` and the parser refuses it. Swallowed, that bug
                # read as "every table is empty" through a whole real ingest.
                out[ref] = int(store.count_where(ref, "1=1"))
            except Exception:
                out[ref] = 0        # not written yet; that is a count of none
        return out

    def steps(self) -> Iterator[Step]:
        import time

        from qanat.store import StoreBusy

        seen: dict[str, tuple] = {}
        emitted = 0
        definitions = {d.id: list(getattr(d, "writes", []) or []) for d in self.project.definitions}
        previous: dict[str, int] = {}
        known: dict[str, float] = {}      # the last status the run log reported
        quiet = 0
        for _ in range(self.rounds):
            # The store is reopened every round, for the reason the progress
            # adapter learned it: a connection opened over an empty project
            # goes on reporting an empty project after the work has landed.
            # A round that cannot open it waits for the next one rather than
            # taking the panel down with it.
            try:
                store = _open(self.project.store_url(self.root))
            except Exception:
                time.sleep(self.poll)
                continue
            counts = self._counts(store)
            quiet = quiet + 1 if counts == previous else 0
            previous = counts
            last: dict[str, Any] = {}
            if quiet >= 3 and quiet % 10 == 3:
                # **Only when nothing has moved for three rounds.** Attaching
                # the run log takes the one writer slot, and a pass that wants
                # it next is REFUSED -- this watcher killed a real ingest that
                # way. So the statuses are picked up once the pass has gone
                # quiet, and never while rows are still landing. Retried every
                # ten rounds, because the first attempt after a pass can still
                # be refused -- and a status read once and given up on would
                # leave a failure drawn as "waiting" forever.
                last = self._read_log(60).get("last") or {}
            for definition_id, writes in sorted(definitions.items()):
                rows = float(sum(counts.get(ref, 0) for ref in writes))
                reported = last.get(definition_id) or {}
                status = self.STATUS.get(str(reported.get("status")), None)
                if status is not None:
                    known[definition_id] = status
                elif definition_id in known:
                    # **An absence must not undo what the log already said.**
                    # Reading the log is rare by design, so on every other round
                    # a known failure would otherwise be redrawn as "waiting" --
                    # the node flickered red, grey, red, grey once.
                    status = known[definition_id]
                else:
                    # Nothing has ever been read: a table with rows in it has
                    # run, one without has not. Never guess a failure.
                    status = 1.0 if rows else 0.0
                mark = (rows, status)
                if seen.get(definition_id) == mark:
                    continue
                seen[definition_id] = mark
                yield Step(
                    stage=self.stage,
                    step=emitted,
                    t=str(reported.get("ended_at") or time.strftime("%H:%M:%S"))[-8:],
                    item=definition_id,
                    values={"rows": rows},
                    state={
                        "status": status,
                        "seconds": _seconds(reported) if reported else 0.0,
                        "attempt": float(reported.get("attempt") or 1),
                    },
                    view=self.view,
                    ref=f"qanat:definition:{definition_id}",
                )
                emitted += 1
            try:
                store.close()
            except Exception:
                pass
            time.sleep(self.poll)


# ------------------------------------------- the project, declaring itself
#
# The author, 2026-12-28: *"I hope the vista show current status of qanat
# basically. qanat has all data we need, and other mcp servers like lemma and
# vela is for about processing, visualizing."* The run screen is built from
# DECLARATIONS AND CALLS -- and nothing says those have to come from an agent.
# A Qanat project can say them about itself, which is what the rest of this
# module is: the project's own stages as the rail, its own definitions as the
# tools, and its own execution log as the calls.
#
# Everything below is a field Qanat wrote. Nothing here counts rows, times
# anything, or decides that something succeeded.


#: Qanat's own execution words, said in the three a *call* may carry. ``ok`` is
#: Qanat's word for a finished execution and ``finished`` is Vista's; that
#: rename is the only translation in this file, and Qanat's own word travels on
#: through in the call's ``ref`` so the screen prints it verbatim. Anything else
#: Qanat may write -- ``interrupted`` is the one in the wild -- is a call that
#: did not finish, and Qanat's own reason for it is already in ``error``.
EXECUTION_STATUS = {"ok": FINISHED, "running": RUNNING, "failed": FAILED}


def stage_of(definition: Any) -> str | None:
    """Which of Qanat's stages a definition sits in: the one it writes into.

    ``writes`` is the project's own ``to:``, and a table ref is
    ``<stage>.<table>``, so the stage word is Qanat's with nothing inferred. A
    definition that writes nothing sits in no stage, and says so with ``None``
    rather than being filed under a guess.
    """
    writes = list(getattr(definition, "writes", []) or [])
    return writes[0].split(".")[0] if writes else None


def server_of(project: str, stage: str | None) -> str:
    """What one of this project's stages is called as a server.

    **One server per stage, every one named from the project.** A server
    carries one phase -- that is how the record is keyed -- and a Qanat
    project's definitions sit in several of its stages, so the project
    declares itself once per stage it owns. Both halves of the name are the
    project's own words: its ``project:`` and its ``stages:``.
    """
    return f"{project}.{stage}" if stage else project


def declarations(project: Any) -> list[Declaration]:
    """The project declaring itself: one declaration per stage, in its order.

    The order is the order in ``qanat.yaml``, which Qanat itself calls the
    order of the pipeline (`"Order in the file is order in the pipeline"`), so
    the rail is Qanat's stages in Qanat's own order.

    **A definition that has never run is in here.** That is the whole point: a
    declaration is what puts a tool on the board at ``idle``, so the idle board
    the author asked for is every definition the project declares, whether or
    not Qanat has ever executed it.
    """
    name = str(getattr(project, "name", "") or "qanat")
    out: list[Declaration] = []
    for stage in project.stages:
        out.append(Declaration(
            server=server_of(name, stage.id),
            tools=tuple(d.id for d in project.definitions if stage_of(d) == stage.id),
            phase=stage.id,
        ))
    loose = tuple(d.id for d in project.definitions if stage_of(d) is None)
    if loose:
        # Declared by the project and writing no table, so Qanat puts it in no
        # stage. Listed under the project itself with no phase, which the
        # screen already has a word for, rather than hidden.
        out.append(Declaration(server=server_of(name, None), tools=loose, phase=None))
    return out


def calls_of(row: dict[str, Any], server: str) -> list[Call]:
    """One execution of one definition, as the calls Qanat's log reports.

    ``call`` is Qanat's own ``execution_id``: the attempt's own primary key, so
    three attempts at one definition are three calls here and not one
    overwritten one, and re-reading the log cannot turn one execution into two.

    **Two reports when Qanat timed it, one when it did not.** Qanat writes an
    execution row twice -- *"Every execution writes a row before it starts and
    after it ends"* -- so an execution with both timestamps was running at its
    ``started_at`` and reached its ``status`` at its ``ended_at``. Those are the
    two reports, with Qanat's own instants on them, and they are what lets the
    screen say how long a call took from the emitter's own clock. An execution
    Qanat gave one timestamp for gets one report: a duration Vista does not
    know is not a zero.
    """
    definition = str(row.get("definition_id") or "")
    order = row.get("execution_id")
    if not definition or order is None:
        return []
    said = str(row.get("status") or "")
    status = EXECUTION_STATUS.get(said, FAILED)
    started, ended = _stamp(row.get("started_at")), _stamp(row.get("ended_at"))
    error = row.get("error")
    if error is None and said not in EXECUTION_STATUS:
        # Qanat has a word for this that a call has no room for; the screen
        # must still be able to print the word Qanat used.
        error = f"qanat reported this execution as {said!r}"
    # **An execution Qanat recorded no error for says so, out loud.** A tool's
    # reason survives the report that gave it -- an agent's failure must not be
    # erased by the next step -- so a missing reason here would leave an
    # earlier attempt's traceback hanging on a later clean execution of the
    # same definition. Qanat wrote no error; this says that, and says nothing.
    said_error = str(error) if error is not None else ""
    final = Call(
        server=server,
        tool=definition,
        order=int(order),
        status=status,
        at=ended or started,
        # What the execution produced, in Qanat's own words: its status word,
        # its own row count and the tables it names as its targets.
        ref=_produced(row),
        error=said_error,
    )
    if status == RUNNING or not started or not ended or started == ended:
        return [final]
    return [
        Call(server=server, tool=definition, order=int(order), status=RUNNING,
             at=started, error=""),
        final,
    ]


def _stamp(value: Any) -> str | None:
    """One of Qanat's timestamps as text, or None where it wrote none."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _produced(row: dict[str, Any]) -> str:
    """Qanat's own account of what one execution produced. No count of ours."""
    parts = [str(row.get("status") or "")]
    rows_out = row.get("rows_out")
    if rows_out is not None:
        parts.append(f"{int(rows_out)} rows")
    said = " · ".join(p for p in parts if p)
    targets = row.get("targets")
    return f"{said} → {targets}" if targets else said


class declares:  # noqa: N801 - an adapter is named for what it watches
    """A Qanat project declaring ITSELF onto the run screen, with no agent.

    The screen is one run, read four ways, and all four readings are built from
    two line shapes: a server declaring its tools, and one call on one of them.
    This says both shapes about a Qanat project:

    * the **servers** are the project's own stages, one each, named from the
      project -- so the rail is Qanat's stages in Qanat's order;
    * the **tools** are the project's own definitions, filed under the stage
      each one writes into. **A definition Qanat has never executed is a row at
      ``idle``, not an absence**;
    * a **call** is one execution as Qanat's log reports it: its status, its
      own timestamps, its own row count and targets, its own error text;
    * the **log** lines are those same execution rows.

    It holds a :class:`~vista.agentrun.RunState` under the attribute name the
    recorder already looks for, so the declarations and the calls reach the
    store down the same path an agent's do -- which is what makes a cold
    restart with nothing open still show the last known Qanat state.
    """

    #: The board is servers and tools with a status each, which is the view
    #: that already draws exactly that.
    view = "pipeline"

    #: This stream IS the run. The screen reads its rail, its call list and its
    #: log from here, the way it reads them from an agent's stream.
    run_source = True

    #: **The same executions are re-read on every start.** Qanat owns this
    #: record, not Vista, so the recorder must not append a second copy of an
    #: execution it already holds -- see :meth:`vista.store.Store.knows_call`.
    idempotent = True

    def __init__(
        self,
        project_path: str,
        *,
        poll: float = 10.0,
        rounds: int = 1_000_000,
        limit: int = 120,
        read: Any = None,
    ) -> None:
        from qanat.project import load

        project, root = load(project_path)
        self._setup(project, root, poll=poll, rounds=rounds, limit=limit, read=read)

    @classmethod
    def of(cls, project: Any, root: Any, **kw: Any) -> "declares":
        """One project that is already open. The command line loads a path.

        The seam exists because the fold -- stages into servers, definitions
        into tools, executions into calls -- is the part that has to be held to
        the record, and holding it to the record should not need a DuckDB file.
        """
        source = cls.__new__(cls)
        source._setup(project, root, **kw)
        return source

    def _setup(
        self,
        project: Any,
        root: Any,
        *,
        poll: float = 10.0,
        rounds: int = 1_000_000,
        limit: int = 120,
        read: Any = None,
    ) -> None:
        self.project, self.root = project, root
        self.name = str(getattr(self.project, "name", "") or "qanat")
        self.poll = float(poll)
        self.rounds = int(rounds)
        self.limit = int(limit)
        #: How the log is read. Injected only by the tests; the default is the
        #: child process, and that is not optional in a real run.
        self._read = read or (lambda n: read_log(self.project.store_url(self.root), n))
        self.stage = f"qanat · {self.name}"
        self.status = READING
        self.state = RunState()
        self.steps_emitted = 0
        self.executions_seen = 0
        self._notes: list[dict[str, Any]] = []
        self._servers: dict[str, str] = {}
        #: Every report already applied, as it was said. **The log is read
        #: whole on every round**, so without this the same execution would be
        #: applied again each time -- and an execution that finished would be
        #: put back to `running` by its own opening report, once a round,
        #: forever.
        self._applied: set[tuple] = set()
        # **The board exists before the log is read.** Every definition the
        # project declares is on it, at idle, so a project that has never run
        # anything still fills the rail and the call list.
        self.declare()

    # ------------------------------------------------------------ declaring

    def declare(self) -> list[str]:
        """Put the project's stages and definitions on the board."""
        moved: list[str] = []
        for declaration in declarations(self.project):
            moved += self.state.declare(declaration)
            for tool in declaration.tools:
                self._servers[tool] = declaration.server
        return moved

    def server_for(self, row: dict[str, Any]) -> str:
        """Which server one execution belongs to.

        A definition the project still declares keeps the stage it declared;
        one the project no longer has -- a renamed transform, a removal keyed
        by its table -- is filed under the stage ITS OWN ROW names in
        ``targets``. Either way the word is Qanat's.
        """
        definition = str(row.get("definition_id") or "")
        known = self._servers.get(definition)
        if known is not None:
            return known
        targets = str(row.get("targets") or "")
        stage = targets.split(".")[0] if "." in targets else None
        return server_of(self.name, stage)

    # ------------------------------------------------------------- the fold

    def walk(self, rows: list[dict[str, Any]]) -> Iterator[str]:
        """Qanat's execution rows into the board, one call at a time.

        Oldest first, because the board's word for a tool is the last thing it
        was told about it, and the last thing Qanat was told is its newest
        execution.

        **One call at a time, and yielded as it lands.** The recorder appends
        what the board says at the moment a step passes it, so folding the
        whole log before saying anything would keep only each definition's
        final state -- and Qanat's own *started at* would be lost, taking the
        duration with it.
        """
        ordered = sorted(rows, key=lambda r: (str(r.get("started_at") or ""),
                                              int(r.get("execution_id") or 0)))
        self.executions_seen = len(ordered)
        for row in ordered:
            for call in calls_of(row, self.server_for(row)):
                said = (call.server, call.tool, call.order, call.status,
                        call.at, call.ref, call.error)
                if said in self._applied:
                    continue        # Qanat has said this one already
                self._applied.add(said)
                yield from self.state.record(call)

    def fold(self, rows: list[dict[str, Any]]) -> list[str]:
        """Every key the rows moved. :meth:`walk`, with nothing watching."""
        return list(self.walk(rows))

    # ------------------------------------------------------------- the doors

    def shape(self) -> dict[str, Any]:
        """The board: every stage, its definitions, and each one's last state.

        Answerable with nothing having run, which is the point -- this is what
        the rail and the call list are painted from on a cold open.
        """
        return {
            "stream": f"qanat · {self.name} · {self.root}",
            "status": self.status,
            "servers": self.state.servers(),
            "calls": self.state.calls,
            "counts": self.state.counts(),
        }

    def describe(self, ref: str) -> dict[str, Any]:
        """One definition's last known state, handed back from its own ref."""
        key = self._key(ref)
        state = self.state.get(key)
        if state is None:
            raise ValueError(f"no definition known as {key!r} in this project")
        return state.as_dict()

    def _key(self, ref: str) -> str:
        if not ref.startswith(PREFIX):
            raise ValueError(f"not a Qanat definition reference: {ref!r}")
        return ref[len(PREFIX):].split("#", 1)[0]

    def log(self, limit: int = 40) -> dict[str, Any]:
        """What this reader has been doing -- including being refused.

        The execution rows themselves are the screen's log, through the record.
        This is the note beside it: whether Qanat's log could be read at all.
        """
        counts = self.state.counts()
        return {
            "lines": self._notes[-int(limit):],
            "status": self.status,
            "stream": str(self.root),
            "executions": self.executions_seen,
            "steps": self.steps_emitted,
            "definitions": len(self.state.tools()),
            "idle": counts[IDLE],
            "running": counts[RUNNING],
            "failed": counts[FAILED],
            "held": False,
        }

    def _note(self, status: str, text: str) -> None:
        import time

        self._notes.append({"at": time.strftime("%H:%M:%S"), "line": None,
                            "status": status, "text": text})
        del self._notes[:-200]

    def run_key(self) -> str:
        """The run these declarations and calls are recorded under.

        **The project's own handle, not a fresh one per start.** Qanat owns
        these executions and they do not become new ones because Vista was
        restarted; a new id per start would draw yesterday's executions again
        beside themselves.
        """
        return f"qanat:{self.name}:{self.project.store_url(self.root)}"

    # ------------------------------------------------------------- the steps

    def steps(self) -> Iterator[Step]:
        import time

        # The declared board first: every definition, at idle, before the log
        # has been read at all.
        for key in [t.key for t in self.state.tools()]:
            yield self._step(key)
        wait = self.poll
        for _ in range(self.rounds):
            answer = self._read(self.limit)
            if answer.get("held"):
                # Expected while a pass runs: the log takes one holder and the
                # pass is it. Said out loud, never drawn as an empty log.
                self._note("held", str(answer.get("error") or "the run log is held"))
            else:
                moved = 0
                for key in self.walk(list(answer.get("executions") or [])):
                    moved += 1
                    yield self._step(key)
                if moved:
                    wait = self.poll
                    self._note(
                        "reading",
                        f"{self.executions_seen} executions in qanat's log; "
                        f"{moved} report(s) moved",
                    )
            time.sleep(wait)
            # **Backed off when nothing moves.** Each read is a child process
            # taking the log's one holder slot for an instant, and a pass that
            # wants it at that instant is refused. A quiet project is therefore
            # asked rarely; anything that moves puts it back to `poll`.
            wait = min(wait * 2, max(self.poll, 30.0))
        self.status = ENDED

    def _step(self, key: str) -> Step:
        state = self.state.get(key)
        assert state is not None  # only ever called with a key on the board
        ref = f"{PREFIX}{key}" + ("" if state.order is None else f"#{state.order}")
        values = cast("dict[str, float]", {"progress": state.progress})
        carried = cast("dict[str, float]", {
            "status": STATUS_NUMBER[state.status],
            "call": None if state.order is None else float(state.order),
            "calls": float(state.calls),
            "declared": 1.0 if state.declared else 0.0,
        })
        step = Step(
            stage=self.stage,
            step=self.steps_emitted,
            # Qanat's own timestamp, or its own word for *never executed*.
            t=state.at or ("declared" if state.order is None else str(state.order)),
            item=key,
            values=values,
            state=carried,
            view=self.view,
            ref=ref,
        )
        self.steps_emitted += 1
        return step


def _seconds(row: dict[str, Any]) -> float:
    """How long one execution took, out of the two timestamps Qanat wrote."""
    from datetime import datetime

    started, ended = row.get("started_at"), row.get("ended_at")
    if not started or not ended:
        return 0.0
    try:
        a = datetime.fromisoformat(str(started))
        b = datetime.fromisoformat(str(ended))
    except ValueError:
        return 0.0
    return max((b - a).total_seconds(), 0.0)