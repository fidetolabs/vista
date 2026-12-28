#!/usr/bin/env python3
"""A harness that emits: real Lemma calls, real Vela calls, one line each.

Paste-able as it stands. Run it beside a Vista pointed at the same sink::

    uv run vista run --agent /tmp/vista-run.jsonl --port 8797   # one terminal
    uv run python examples/emit-lemma-vela.py /tmp/vista-run.jsonl

With no sink named at all, it does exactly the same work and writes nothing
anywhere -- the instrument switched off, and one argument is the whole switch:

    uv run python examples/emit-lemma-vela.py

**Nothing here is a demo of Vista.** Every line on the screen comes off a call
that actually happened in this process: Lemma's own MCP tools over the real
annual flow of the Nile in ``data/nile.csv``, and Vela's own chart tools drawing
the result. The failure is real too -- Lemma refuses a fit with no two distinct
x values, and the screen carries the reason Lemma gave, in Lemma's words.
"""
from __future__ import annotations

import asyncio
import csv
import sys
from pathlib import Path

from vista.emit import Emitter
from vista.servers import declare_lemma, declare_vela

ROOT = Path(__file__).resolve().parent.parent


def call(server, name: str, arguments: dict):
    """One MCP tool, called for real, synchronously: the server's own code."""
    return asyncio.run(server._tool_manager.call_tool(name, arguments))


def nile() -> tuple[list[str], list[float]]:
    with (ROOT / "data" / "nile.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return [row["time"] for row in rows], [float(row["value"]) for row in rows]


def main(sink: str | None, svg_path: str = "/tmp/nile.svg") -> int:
    from lemma.server import mcp as lemma
    from vela.server import create_mcp
    from vela.state import Store

    vela = create_mcp(Store("http://127.0.0.1:8765"))

    # One emitter, one sink. `sink=None` is the instrument switched off, and it
    # is the only line of this harness that knows Vista exists.
    emit = Emitter(sink)

    # Both servers declare themselves FROM themselves: the tool names are read
    # out of each server's own MCP registry, never typed here.
    declare_lemma(emit)
    declare_vela(emit)

    labels, values = nile()

    # --- analysis ---------------------------------------------------------
    with emit.call("lemma", "kalman_filter") as c:
        filtered = call(lemma, "kalman_filter", {
            "observations": values,
            "process_variance": 1469.1,
            "measurement_variance": 15099.0,
            "initial_mean": values[0],
            "initial_variance": 15099.0,
        })
        means = filtered.filtered_means
        c.produced(f"lemma:kalman/{len(means)}")

    with emit.call("lemma", "detect_mean_shifts") as c:
        shifts = call(lemma, "detect_mean_shifts", {
            "values": values, "penalty": 20000.0, "min_segment_length": 5,
        })
        c.produced(f"lemma:segments/{len(shifts.segments)}")

    # A real failure, with the server's own reason: Lemma raises it, the
    # emitter writes the text Lemma used, and the caller's exception is
    # re-raised for the harness to decide what it costs.
    try:
        with emit.call("lemma", "theil_sen_fit"):
            call(lemma, "theil_sen_fit", {"x": [5.0] * 4, "y": values[:4]})
    except Exception as exc:
        print(f"lemma refused the fit: {exc}")

    # --- charts -----------------------------------------------------------
    with emit.call("vela", "create_dashboard") as c:
        dashboard = call(vela, "create_dashboard", {"title": "the Nile, filtered"})
        c.produced(f"vela:dashboard/{dashboard.dashboard_id}")

    with emit.call("vela", "create_chart") as c:
        chart = call(vela, "create_chart", {
            "dashboard_id": dashboard.dashboard_id,
            "title": "annual flow at Aswan",
            "kind": "line",
            "unit": "10^8 m^3",
            "labels": labels,
            "series": [{"name": "observed", "values": values}],
        })
        c.produced(f"vela:chart/{chart.chart_id}")

    with emit.call("vela", "add_series") as c:
        added = call(vela, "add_series", {
            "dashboard_id": dashboard.dashboard_id,
            "chart_id": chart.chart_id,
            "name": "filtered mean",
            "values": means,
        })
        c.produced(f"vela:revision/{added.revision}")

    with emit.call("vela", "export_image") as c:
        svg = call(vela, "export_image", {
            "dashboard_id": dashboard.dashboard_id,
            "chart_id": chart.chart_id,
            "path": svg_path,
        })
        c.produced(f"vela:svg/{svg.bytes}")

    emit.close()
    print(f"work done: {len(means)} filtered means, {len(shifts.segments)} segments, "
          f"{svg.bytes} bytes of chart at {svg.path}")
    print(f"emitted: {emit.stats()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(
        sys.argv[1] if len(sys.argv) > 1 else None,
        sys.argv[2] if len(sys.argv) > 2 else "/tmp/nile.svg",
    ))
