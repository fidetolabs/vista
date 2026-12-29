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

from typing import Any, Callable

from vista.core.address import mint
from vista.core.record import FEEDS, PRODUCES, Event, Record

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
                "from": list(j.reads),
                "to": list(j.writes),
            }
            for j in project.definitions
        ],
        "tables": tables,
        "edges": [{"from": a, "to": b, "definition": d} for a, b, d in graph_edges(project)],
    }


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
                    "project": project,
                    "definition": job["id"],
                    "reads": list(job.get("from", [])),
                    "writes": list(job.get("to", [])),
                }
                | _said(job, kind="kind", connector="connector", script="script",
                        last_execution="last_execution"),
                tuple((PRODUCES, ref) for ref in writes),
            )
        )

    for table in graph.get("tables", []):
        out.append(
            Event(
                "qanat",
                mint("table", project=project, name=table["ref"]),
                table.get("status") or DECLARED,
                {"project": project, "table": table["ref"]}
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
