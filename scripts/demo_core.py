#!/usr/bin/env python3
"""Fill a record with one realistic run and serve the pages, for looking at.

Not a test and not a fixture: this is the thing the author opens. It makes a
record in a temp directory, reads his own Qanat project's graph into it, plays
an agent run down a real FIFO, states where Vela wrote its chart, and then
serves `vista api` on that record so every page has something to draw.

    uv run python scripts/demo_core.py [--port 8794] [--keep]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from typing import Any

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "src"))

def draw_with_vela(project_path: str, svg_path: str) -> str | None:
    """Draw the chart with **Vela**, from real rows, and keep Vela's own design.

    The first version of this script hand-wrote an SVG, and it showed: no axes,
    the wrong colours, nothing Vela would ever draw. Vista's job is to show
    what the tool produced, so a demo that fakes the tool's output is testing
    the wrong thing. Vela's renderer is imported and used exactly as the MCP
    server uses it -- same `Store`, same `dashboard_svg` -- so what Vista
    borrows here is the same picture `export_image` would hand to anyone else.
    """
    try:
        from vela.render import dashboard_svg
        from vela.state import Series, Store
    except ImportError:
        return None

    labels, values = [], []
    try:
        from qanat.project import load

        from vista.adapters.qanat import _open

        project, root = load(project_path)
        store = _open(project.store_url(root))
        frame = store.read("metrics.eps_annual", limit=200)
        frame = frame[frame["subject"] == frame["subject"].iloc[0]].sort_values("date")
        labels = [str(d)[:10] for d in frame["date"]]
        values = [None if v != v else float(v) for v in frame["value"]]
    except Exception:  # noqa: BLE001 - a demo may run where the project does not
        labels, values = [], []
    if not labels:
        labels = ["2022", "2023", "2024", "2025"]
        values = [5.89, 6.13, 6.08, 6.57]

    vela = Store(base_url="http://127.0.0.1:0")
    made = vela.create_dashboard("Vista demo")
    chart = vela.create_chart(made["dashboard_id"], "EPS, annual diluted", kind="line",
                              unit="USD per share", labels=labels,
                              series=[Series(name="eps_annual", values=values)])
    state = vela.dashboard_state(made["dashboard_id"])
    with open(svg_path, "w") as drawn:
        drawn.write(dashboard_svg(state, chart_id=chart["chart_id"]))
    return f"{len(labels)} points, drawn by vela"

RUN = [
    {"server": "qanat", "phase": "ingestion", "tools": ["find_filings", "ingest_filings", "read_section"]},
    {"server": "lemma", "phase": "analysis", "tools": ["kalman_filter", "theil_sen_fit", "pca_project"]},
    {"server": "vela", "phase": "charts", "tools": ["create_chart", "add_series", "export_image"]},
    {"server": "qanat", "tool": "find_filings", "call": 1, "status": "running", "at": "09:30:01"},
    {"server": "qanat", "tool": "find_filings", "call": 1, "status": "finished", "at": "09:30:04"},
    {"server": "qanat", "tool": "read_section", "call": 2, "status": "running", "at": "09:30:06"},
    {"server": "qanat", "tool": "read_section", "call": 2, "status": "finished", "at": "09:30:09",
     "ref": "qanat:table/check/metrics.eps_annual"},
    {"server": "lemma", "tool": "theil_sen_fit", "call": 3, "status": "running",
     "at": "09:31:02", "progress": 0.5},
    {"server": "lemma", "tool": "theil_sen_fit", "call": 3, "status": "finished", "at": "09:31:08"},
    {"server": "lemma", "tool": "kalman_filter", "call": 4, "status": "failed", "at": "09:31:11",
     "error": "measurement_variance must be positive; got 0"},
    {"server": "vela", "tool": "create_chart", "call": 5, "status": "finished", "at": "09:31:20",
     "ref": "vela:chart/eps-annual"},
]


def _lemma() -> Any:
    try:
        from lemma.server import mcp
    except ImportError:
        return None
    return mcp


def _vela() -> Any:
    try:
        from vela.server import create_mcp
        from vela.state import Store
    except ImportError:
        return None
    # A URL it never calls: create_mcp only reads it to put an address in a
    # result. No port is bound and no process starts.
    return create_mcp(Store("http://127.0.0.1:0"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8794)
    ap.add_argument("--project", default="~/fidetolabs/qanat-check")
    ap.add_argument("--allow-host", action="append", default=None, metavar="NAME",
                    help="a Host: the app will answer to, for a tailnet proxy")
    ap.add_argument("--keep", action="store_true", help="leave the server running and exit")
    args = ap.parse_args()

    from vista.core.address import mint
    from vista.core.ingest import Ingest
    from vista.core.record import Event, Record
    from vista.core.sources import qanat as qanat_source

    work = tempfile.mkdtemp(prefix="vista-demo-")
    record_path = os.path.join(work, "record.sqlite3")
    svg = os.path.join(work, "eps-annual.svg")

    record = Record(record_path)

    project = os.path.expanduser(args.project)
    if os.path.isdir(project):
        try:
            written = qanat_source.record_project(record, project)
            written += qanat_source.record_filers(record, project)
            print(f"qanat graph: {written} events from {project}")
        except Exception as exc:  # noqa: BLE001
            print(f"qanat graph: not read -- {exc}")

    # What each algorithm IS, in the words of whoever wrote it. Recorded before
    # the run, so the calls below land on tools that already explain themselves.
    from vista.core.sources import servers as server_source

    for name, build in (("lemma", _lemma), ("vela", _vela)):
        server = build()
        if server is None:
            print(f"{name} tools: not importable here")
            continue
        print(f"{name} tools: {server_source.record_tools(record, name, server)} declared")

    ingest = Ingest(record, run="2026-12-29-eps")
    for line in RUN:
        ingest.feed(json.dumps(line))
    print(f"agent run: {ingest.lines_read} lines, {ingest.events_written} events, "
          f"{len(ingest.refused)} refused")

    # Where Vela wrote it. Nothing in the agent contract can say this -- a `ref`
    # is one opaque string -- so until a Vela source exists, something has to
    # state it, and that something is honest about being outside the contract.
    drew = draw_with_vela(project, svg)
    if drew:
        record.append(Event("vela", mint("chart", chart="eps-annual"), "drawn", {"path": svg}))
        print(f"vela chart: {drew}, at {svg}")
    else:
        print("vela chart: not drawn -- vela is not installed in this environment")
    print(f"record: {record_path}  ({record.count()} events)")
    record.close()

    serve = [sys.executable, "-m", "vista.cli", "api", "--record", record_path,
             "--port", str(args.port)]
    for name in args.allow_host or []:
        serve += ["--allow-host", name]
    if args.keep:
        subprocess.Popen(serve, stdout=open(os.path.join(work, "server.log"), "w"),
                         stderr=subprocess.STDOUT)
        time.sleep(1.5)
        print(f"serving http://127.0.0.1:{args.port}  (log: {work}/server.log)")
        return 0
    os.execv(serve[0], serve)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
