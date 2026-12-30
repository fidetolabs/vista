"""The Qanat source: a project's own graph, read through Qanat's own surface.

This is where the author's second question gets its facts. Qanat already knows
which definition writes which table, which table feeds which, how many rows each
holds and when each last ran -- so Vista **asks it**, through
:func:`qanat.graph.build_graph`, the same function Qanat's own tools call.

Three rules it is answerable for:

* **Not a file is opened.** Vista reads Qanat through Qanat, so a change to
  Qanat's storage does not break Vista. The one store handle it takes goes
  through :func:`vista.adapters.qanat._open`, which serialises *opening* because
  two panels opening one store at once made DuckDB refuse an alter outright.
* **Nothing is computed.** Every row count, status word and timestamp here is
  the one Qanat reported. A table Qanat calls ``orphan`` is an orphan; Vista
  has no opinion.
* **The run log is not touched, and that is a constraint on what lineage may
  say.** Reading a live project must never take the lock a real pass needs --
  see ``qanat-development``. Anything that reports a *status* or a *last run*
  attaches Qanat's meta database, which the author's own MCP server holds for
  as long as it lives, so lineage asks for none of it. Structure here; status
  through the emitter.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable

from vista.core.address import mint
from vista.core.record import FEEDS, PRODUCES, USED, Event, Record

#: What a structural statement is called when the source reported no status.
#: It is deliberately the agent contract's own word for *this exists and nobody
#: has run it*, so a definition read from a project and a tool declared by a
#: server land on the board the same way -- idle, which is what they both are.
DECLARED = "declared"


def read_graph(project_path: str) -> dict[str, Any]:
    """Qanat's own picture of one project, through Qanat's own code.

    **It asks only the questions that do not need the run log.** The obvious
    call here is :func:`qanat.graph.build_graph`, and it was the first one
    written -- it fails against the author's live project with ``StoreBusy``,
    because it asks for each definition's last execution and that attaches the
    meta database, which his long-lived MCP server already holds. A child
    process does not help: the holder is a server that never lets go.

    So lineage is read from the project and the catalog, which take no lock:
    the definitions and what each reads and writes, the tables and their row
    counts, and the edges Qanat itself derives. **Lineage therefore carries no
    status and no last-run time at all** -- those live in the log, they belong
    to activity, and they reach Vista through the emitter instead.
    """
    from qanat.graph import graph_edges
    from qanat.project import load

    from vista.adapters.qanat import _open

    project, root = load(str(project_path))
    store = _open(project.store_url(root))

    tables = []
    for ref in project.tables():
        info = store.table_info(ref)
        tables.append({
            "ref": ref,
            "stage": ref.split(".")[0],
            "rows": info.rows if info else None,
            "columns": [{"name": c, "type": t} for c, t in (info.columns if info else [])],
            "producer": (project.writers().get(ref) or [None])[0],
            "updated_at": info.updated_at if info else None,
        })

    ingestion = {j.id for j in project.ingestion_job_definitions}
    return {
        "project": project.name,
        # Where it is on disk, because a project NAME cannot be opened. Every
        # later read -- a section's text, a table's rows -- starts by loading
        # the project again, and nothing but this reading knows where it was.
        "root": str(root),
        "store": project.store,
        "stages": [{"id": s.id, "kind": s.kind} for s in project.stages],
        "jobs": [
            {
                "id": j.id,
                "kind": "ingestion" if j.id in ingestion else "transform",
                "connector": getattr(j, "connector", None),
                "script": getattr(j, "script", None),
                # Which Lemma algorithms this transform calls, read out of the
                # script itself. The author's ruling: processing stays in
                # Qanat and the transform imports lemma, so this is where
                # "which algorithm made this metric" is actually written down.
                "algorithms": algorithms_in(
                    os.path.join(str(root), str(getattr(j, "script", "") or ""))
                ) if getattr(j, "script", None) else [],
                "from": list(j.reads),
                "to": list(j.writes),
            }
            for j in project.definitions
        ],
        "tables": tables,
        "edges": [{"from": a, "to": b, "definition": d} for a, b, d in graph_edges(project)],
    }


#: How a transform says it is using an algorithm, in Python or in SQL. A
#: script that merely mentions the word in prose is not a use, so the pattern
#: requires the call or the import.
_USES = re.compile(
    r"(?:from\s+lemma(?:\.[a-z_]+)?\s+import\s+([a-z_][a-z_0-9]*)"
    r"|import\s+lemma\.([a-z_][a-z_0-9]*)"
    r"|lemma\.(?:[a-z_]+\.)?([a-z_][a-z_0-9]*)\s*\()",
    re.IGNORECASE,
)


def algorithms_in(script_path: str) -> list[str]:
    """Which Lemma algorithms a transform's own script calls.

    **The script is the evidence, not a guess.** The author's ruling of
    2026-12-30 is that processing stays declared in Qanat and a transform
    imports `lemma` as a library -- so the fact *this metric was made with this
    algorithm* is written in the transform, and reading it is reading the
    owner's own artifact rather than inventing a relation.

    A script that cannot be read states nothing. Silence is not an empty list
    of uses dressed up as a fact; it is simply no statement at all, and the
    caller records no edge.
    """
    try:
        with open(script_path, encoding="utf-8") as script:
            text = script.read()
    except OSError:
        return []
    names: list[str] = []
    for match in _USES.finditer(text):
        name = next(g for g in match.groups() if g)
        if name not in names:
            names.append(name)
    return names


def _definition_title(job: dict[str, Any]) -> str:
    """What a definition does, in the project's own words.

    A title is COMPOSED from stated fields, never invented and never written by
    hand: the reader needs a sentence and the owner has already said every part
    of it. A definition with nothing stated but its id keeps its id.
    """
    name = str(job.get("id") or "")
    reads = [str(r) for r in (job.get("from") or [])]
    writes = [str(w) for w in (job.get("to") or [])]
    if reads and writes:
        return f"{name} \u00b7 {', '.join(reads)} \u2192 {', '.join(writes)}"
    if writes:
        return f"{name} \u00b7 writes {', '.join(writes)}"
    return name


def _said(source: dict[str, Any], **named: str) -> dict[str, Any]:
    """Copy only the keys the source actually has.

    A key the source never mentioned must not appear carrying ``None``: absent
    and *reported as nothing* are different facts, and a field invented here is
    a field no later fold can tell from a real one.
    """
    return {to: source[frm] for to, frm in named.items() if frm in source}


def events(graph: dict[str, Any]) -> list[Event]:
    """One project graph, as events. Pure: no store, no clock, no network.

    Kept separate from :func:`read_graph` so the shape can be tested against a
    graph written by hand, and so a graph Qanat produced can be recorded
    without Vista being the thing that fetched it.
    """
    project = graph.get("project")
    if not project:
        raise ValueError("a Qanat graph with no project name names nothing")

    out: list[Event] = [
        Event(
            "qanat",
            mint("project", project=project),
            "project",
            {
                "title": f"{project} \u00b7 a qanat project",
                "store": graph.get("store"),
                "project_path": graph.get("root"),
                "stages": [s.get("id") for s in graph.get("stages", [])],
                "run_order": list(graph.get("run_order", [])),
                "health": graph.get("health", {}),
            },
        )
    ]

    for job in graph.get("jobs", []):
        writes = [
            str(mint("table", project=project, name=ref)) for ref in job.get("to", [])
        ]
        out.append(
            Event(
                "qanat",
                mint("definition", project=project, name=job["id"]),
                job.get("status") or DECLARED,
                {
                    "title": _definition_title(job),
                    "project": project,
                    "definition": job["id"],
                    "reads": list(job.get("from", [])),
                    "writes": list(job.get("to", [])),
                }
                | _said(job, kind="kind", connector="connector", script="script",
                        last_execution="last_execution"),
                tuple((PRODUCES, ref) for ref in writes)
                # ...and the algorithms it used to produce them, as addresses,
                # so a metric can be asked what made it and an algorithm can be
                # asked what it was used for. Both ends come free from one
                # stated edge.
                + tuple(
                    (USED, str(mint("tool", server="lemma", tool=name)))
                    for name in job.get("algorithms", [])
                ),
            )
        )

    for table in graph.get("tables", []):
        out.append(
            Event(
                "qanat",
                mint("table", project=project, name=table["ref"]),
                table.get("status") or DECLARED,
                {"title": str(table["ref"]), "project": project, "table": table["ref"]}
                | _said(graph, project_path="root")
                | _said(table, stage="stage", rows="rows", columns="columns",
                        producer="producer", stale="stale", updated_at="updated_at"),
            )
        )

    # A table feeds a table *through* a definition. Qanat states the pair; Vista
    # records it as stated, with the definition that joins them kept as a word
    # rather than as a third node on the edge.
    for edge in graph.get("edges", []):
        source = edge.get("from")
        target = edge.get("to")
        if not source or not target:
            continue
        out.append(
            Event(
                "qanat",
                mint("table", project=project, name=source),
                DECLARED,
                # The project path rides on every statement about a table, not
                # only the first: the artifacts fold keeps the LATEST fields for
                # a thing, so an edge stated afterwards would otherwise drop
                # where the project lives and the table would stop opening.
                {"project": project, "through": edge.get("definition")}
                | _said(graph, project_path="root"),
                ((FEEDS, str(mint("table", project=project, name=target))),),
            )
        )
    return out


def record_project(
    record: Record,
    project_path: str,
    *,
    read: Callable[[str], dict[str, Any]] | None = None,
) -> int:
    """Read one project's graph and append it. Returns how many events landed.

    Appends, like everything else: a project read twice is two readings of it
    in the record, and the projections fold the later one over the earlier.
    """
    graph = (read or read_graph)(str(project_path))
    written = 0
    for event in events(graph):
        record.append(event)
        written += 1
    return written

# --------------------------------------------------------- the filers

def read_filers(project_path: str, *, filings_per_company: int = 40) -> dict[str, Any]:
    """Who filed, and what they filed, in Qanat's own words.

    **The research chain needs a beginning.** Until this existed a filing
    entered the record only as an opaque ``ref`` on a call -- no form, no
    period, no filer -- so the one kind whose address is unreadable
    (``qanat:filing/0000320193-26-000020``) was the one kind with nothing to
    make a sentence out of, and a backwards walk ended on an accession number
    rather than on Apple.

    Nothing new had to be asked of Qanat: ``list_companies`` and
    ``read_company`` are its own reading surface and they answer with the
    filer's name, ticker and CIK, and with each filing's form, filing date,
    period end, fact count and section list. Like the graph read, this touches
    the catalog and the data store only -- never the run log a live MCP server
    holds.
    """
    from qanat.project import load
    from qanat.reading import list_companies, read_company

    from vista.adapters.qanat import _open

    project, root = load(str(project_path))
    store = _open(project.store_url(root))

    companies = []
    for row in (list_companies(store, project).get("companies") or []):
        filer = row.get("cik")
        if not filer:
            continue
        one = dict(row)
        answer = read_company(store, project, filer, limit=filings_per_company)
        one["filings_held"] = [
            _said(f, document="document", form="form", filed="filed",
                  period_end="period_end")
            | {"facts": (f.get("facts") or {}).get("total"),
               "sections": [s.get("section") for s in (f.get("sections") or [])]}
            for f in (answer.get("filings") or [])
        ]
        companies.append(one)
    # Where the filings themselves landed, so the chain does not break between
    # "Apple filed this" and the tables everything downstream is computed from.
    # Qanat names that table itself; Vista does not guess which one it is.
    documents = None
    try:
        from qanat.reading import _table

        documents = _table(project, "documents")
    except Exception:  # noqa: BLE001 - a project without one simply has none
        documents = None

    return {"project": project.name, "root": str(root), "companies": companies,
            "documents_table": documents}


def _filing_title(company: dict[str, Any], filing: dict[str, Any]) -> str:
    """A sentence a reader can scan, built only from the owner's own words.

    No part of this is invented: the name is EDGAR's, the form is EDGAR's, the
    period is EDGAR's. A field the source did not send is simply left out of
    the sentence rather than filled with a placeholder.
    """
    bits = [company.get("name") or company.get("ticker") or company.get("cik")]
    if filing.get("form"):
        bits.append(str(filing["form"]))
    period = filing.get("period_end") or filing.get("filed")
    if period:
        bits.append(f"period ending {period}" if filing.get("period_end")
                    else f"filed {period}")
    return " \u00b7 ".join(str(b) for b in bits if b)


def filer_events(filers: dict[str, Any]) -> list[Event]:
    """Companies and their filings as events. Pure: no store, no network."""
    out: list[Event] = []
    project = filers.get("project")
    for company in filers.get("companies", []):
        cik = company.get("cik")
        if not cik:
            continue
        at = mint("company", cik=cik)
        title = company.get("name") or company.get("ticker") or cik
        filings = company.get("filings_held") or []
        out.append(
            Event(
                "qanat", str(at), DECLARED,
                {"title": title, "cik": cik}
                | _said(company, ticker="ticker", name="name", forms="forms",
                        first_filed="first_filed", last_filed="last_filed",
                        filings="filings")
                | ({"project": project} if project else {})
                | _said(filers, project_path="root"),
                tuple(
                    (PRODUCES, str(mint("filing", accession=f["document"])))
                    for f in filings if f.get("document")
                ),
            )
        )
        for filing in filings:
            accession = filing.get("document")
            if not accession:
                continue
            out.extend(
                Event(
                    "qanat", str(mint("section", accession=accession, section=name)),
                    DECLARED,
                    {"title": f"{accession} \u00b7 {name}", "section": name,
                     "accession": accession}
                    | ({"project": project} if project else {})
                    | _said(filers, project_path="root"),
                )
                for name in (filing.get("sections") or []) if name
            )
            documents = filers.get("documents_table")
            lands_in: tuple[tuple[str, str], ...] = (
                ((FEEDS, str(mint("table", project=project, name=documents))),)
                if documents and project else ()
            )
            # Its own sections, as things. A page may not build an address, so
            # a filing that cannot hand its sections over as addresses cannot
            # be read section by section at all -- and reading the filing is
            # the whole point of holding it.
            lands_in = lands_in + tuple(
                (PRODUCES, str(mint("section", accession=accession, section=name)))
                for name in (filing.get("sections") or []) if name
            )
            out.append(
                Event(
                    "qanat", str(mint("filing", accession=accession)), DECLARED,
                    {"title": _filing_title(company, filing),
                     "filer": cik, "accession": accession}
                    | _said(filing, form="form", filed="filed",
                            period_end="period_end", facts="facts",
                            sections="sections")
                    | ({"project": project} if project else {})
                    | _said(filers, project_path="root"),
                    lands_in,
                )
            )
    return out


def record_filers(
    record: Record,
    project_path: str,
    *,
    read: Callable[[str], dict[str, Any]] | None = None,
) -> int:
    """Read one project's filers and append them. Returns how many landed."""
    filers = (read or read_filers)(str(project_path))
    written = 0
    for event in filer_events(filers):
        record.append(event)
        written += 1
    return written

