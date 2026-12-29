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

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "src"))

CHART = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 220" width="520" height="220">
  <rect width="520" height="220" fill="#ffffff"/>
  <polyline fill="none" stroke="#2d6a4f" stroke-width="2"
    points="20,180 80,150 140,160 200,110 260,120 320,70 380,85 440,40 500,55"/>
  <text x="20" y="28" font-family="monospace" font-size="12" fill="#333">
    EPS, annual — drawn by vela</text>
</svg>"""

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
    with open(svg, "w") as drawn:
        drawn.write(CHART)

    record = Record(record_path)

    project = os.path.expanduser(args.project)
    if os.path.isdir(project):
        try:
            written = qanat_source.record_project(record, project)
            print(f"qanat graph: {written} events from {project}")
        except Exception as exc:  # noqa: BLE001
            print(f"qanat graph: not read -- {exc}")

    ingest = Ingest(record, run="2026-12-29-eps")
    for line in RUN:
        ingest.feed(json.dumps(line))
    print(f"agent run: {ingest.lines_read} lines, {ingest.events_written} events, "
          f"{len(ingest.refused)} refused")

    # Where Vela wrote it. Nothing in the agent contract can say this -- a `ref`
    # is one opaque string -- so until a Vela source exists, something has to
    # state it, and that something is honest about being outside the contract.
    record.append(Event("vela", mint("chart", chart="eps-annual"), "drawn", {"path": svg}))
    print(f"vela chart: stated at {svg}")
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
