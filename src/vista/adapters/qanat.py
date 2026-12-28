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
from typing import Any, Iterator

from vista.step import Step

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
        import json
        import subprocess
        import sys

        try:
            done = subprocess.run(
                [sys.executable, "-m", "vista.adapters.qanat_log",
                 self.project.store_url(self.root), str(limit)],
                capture_output=True, text=True, timeout=30,
            )
            answer = json.loads(done.stdout or "{}")
        except Exception as exc:
            return {"held": True, "error": f"{type(exc).__name__}: {exc}"}
        if answer.get("error"):
            # Busy is the expected one while a pass runs; everything else is
            # reported the same way rather than pretending the log is empty.
            return {"held": True, "error": answer["error"]}
        return answer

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