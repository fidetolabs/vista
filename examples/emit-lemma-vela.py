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

**Vela runs as its own process here, and this harness is its MCP client.**
Lemma computes and answers; Vela also *serves* -- a chart is a live page at a
real address, and there is no address without a process listening. So Vela is
launched the way any MCP client launches its stdio server, and the chart's
address is reported as the call's ``ref``:

    uv run python examples/emit-lemma-vela.py /tmp/vista-run.jsonl --vela-port 8799 --hold 600

Vista never does this. It embeds what a running Vela serves and says so plainly
when nothing is listening; starting or supervising a process is not Vista's to
do (``no-mcp-tool-starts-or-supervises-a-process``). ``--hold`` is how long this
harness keeps its Vela alive afterwards, because the chart is Vela's and dies
with it -- which is itself one of the things worth watching on the screen.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

from vista.emit import Emitter
from vista.servers import declare_lemma, declare_vela

ROOT = Path(__file__).resolve().parent.parent


async def call(server, name: str, arguments: dict):
    """One MCP tool, called for real: the server's own code, in this process."""
    return await server._tool_manager.call_tool(name, arguments)


def nile() -> tuple[list[str], list[float]]:
    with (ROOT / "data" / "nile.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return [row["time"] for row in rows], [float(row["value"]) for row in rows]


async def analysis(emit: Emitter, lemma, values: list[float]) -> tuple[list[float], int]:
    """Lemma's half: the numbers, computed by Lemma's own shipped code."""
    with emit.call("lemma", "kalman_filter") as c:
        filtered = await call(lemma, "kalman_filter", {
            "observations": values,
            "process_variance": 1469.1,
            "measurement_variance": 15099.0,
            "initial_mean": values[0],
            "initial_variance": 15099.0,
        })
        means = filtered.filtered_means
        c.produced(f"lemma:kalman/{len(means)}")

    with emit.call("lemma", "detect_mean_shifts") as c:
        shifts = await call(lemma, "detect_mean_shifts", {
            "values": values, "penalty": 20000.0, "min_segment_length": 5,
        })
        c.produced(f"lemma:segments/{len(shifts.segments)}")

    # A real failure, with the server's own reason: Lemma raises it, the
    # emitter writes the text Lemma used, and the caller's exception is
    # re-raised for the harness to decide what it costs.
    try:
        with emit.call("lemma", "theil_sen_fit"):
            await call(lemma, "theil_sen_fit", {"x": [5.0] * 4, "y": values[:4]})
    except Exception as exc:
        print(f"lemma refused the fit: {exc}")
    return means, len(shifts.segments)


async def charts(emit: Emitter, tools, labels, values, means, svg_path: str):
    """Vela's half, against a Vela that is really serving.

    ``tools`` is a callable taking (name, arguments) -- Vela's own tools, over
    whichever transport the caller chose. Every ``ref`` written below is the
    server's own answer, and ``create_chart``'s is the chart's live address.
    """
    with emit.call("vela", "create_dashboard") as c:
        dashboard = await tools("create_dashboard", {"title": "the Nile, filtered"})
        c.produced(f"vela:dashboard/{dashboard['dashboard_id']}")

    with emit.call("vela", "create_chart") as c:
        chart = await tools("create_chart", {
            "dashboard_id": dashboard["dashboard_id"],
            "title": "annual flow at Aswan",
            "kind": "line",
            "unit": "10^8 m^3",
            "labels": labels,
            "series": [{"name": "observed", "values": values}],
        })
        # **Vela's own handle for this one chart**, minted by Vela and handed
        # back untouched: a screen that wants to show the finished chart frames
        # this address rather than re-plotting the numbers.
        c.produced(chart["embed_url"])

    with emit.call("vela", "add_series") as c:
        added = await tools("add_series", {
            "dashboard_id": dashboard["dashboard_id"],
            "chart_id": chart["chart_id"],
            "name": "filtered mean",
            "values": means,
        })
        c.produced(added["embed_url"])

    with emit.call("vela", "export_image") as c:
        svg = await tools("export_image", {
            "dashboard_id": dashboard["dashboard_id"],
            "chart_id": chart["chart_id"],
            "path": svg_path,
        })
        c.produced(f"vela:svg/{svg['bytes']}")
    return dashboard, chart, svg


async def run(args) -> int:
    from lemma.server import mcp as lemma

    # One emitter, one sink. `sink=None` is the instrument switched off, and it
    # is the only line of this harness that knows Vista exists.
    emit = Emitter(args.sink)

    # Both servers declare themselves FROM themselves: the tool names are read
    # out of each server's own MCP registry, never typed here.
    declare_lemma(emit)
    declare_vela(emit)

    labels, values = nile()
    means, segments = await analysis(emit, lemma, values)

    if args.vela_port is None:
        # Vela in this process: its tools are real, but nothing is listening,
        # so the chart has no address and the screen will say so.
        from vela.server import create_mcp
        from vela.state import Store

        vela = create_mcp(Store("http://127.0.0.1:8765"))

        async def tools(name, arguments):
            return (await call(vela, name, arguments)).model_dump()

        _d, _c, svg = await charts(emit, tools, labels, values, means, args.svg)
    else:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command="uv",
            args=["--directory", str(args.vela), "run", "vela", "--port", str(args.vela_port)],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def tools(name, arguments):
                    answer = await session.call_tool(name, arguments)
                    if answer.isError:
                        raise RuntimeError(
                            "".join(getattr(c, "text", "") for c in answer.content)
                            or f"vela refused {name}"
                        )
                    return answer.structuredContent

                dashboard, chart, svg = await charts(
                    emit, tools, labels, values, means, args.svg
                )
                print(f"vela is serving {dashboard['url']}")
                print(f"the chart itself: {chart['embed_url']}")
                if args.hold:
                    print(f"holding Vela for {args.hold}s — the chart lives in it", flush=True)
                    await asyncio.sleep(args.hold)

    emit.close()
    print(f"work done: {len(means)} filtered means, {segments} segments, "
          f"{svg['bytes']} bytes of chart at {svg['path']}")
    print(f"emitted: {emit.stats()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sink", nargs="?", default=None,
                        help="where the emitter writes; omit it to emit nothing")
    parser.add_argument("--svg", default="/tmp/nile.svg", help="where export_image writes")
    parser.add_argument("--vela-port", type=int, default=None,
                        help="launch Vela as a real stdio MCP server on this browser port, "
                             "so the chart has a live address Vista can frame")
    parser.add_argument("--vela", default=str(ROOT.parent / "vela"),
                        help="the Vela checkout to run")
    parser.add_argument("--hold", type=float, default=0.0,
                        help="seconds to keep that Vela alive after the work is done")
    args = parser.parse_args(argv)
    return asyncio.run(run(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
