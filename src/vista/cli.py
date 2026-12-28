"""The command line. Vista is started here and nowhere else.

No MCP tool starts, stops or supervises this process -- a clock is somebody's
deployment, not a tool call.
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Callable

from vista.adapters import fit, kalman, projection, segments
from vista.series import read_csv, read_table
from vista.session import Session

METHODS = ("kalman_filter", "detect_mean_shifts", "pca_project", "theil_sen_fit")

#: The sources a widget may name. Declared once, because a layout file is the
#: same vocabulary saved: `--source qanat-progress` and `source: qanat-progress`
#: must mean the same thing, and a second list of names would drift.
SOURCES = ("lemma", "jsonl", "qanat", "qanat-progress", "qanat-pipeline")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vista", description="Watch a data pipeline while it runs.")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="watch a method work, in a browser")
    serve.add_argument(
        "stream",
        nargs="?",
        default=None,
        metavar="STREAM",
        help="with --source jsonl: a file of JSON lines, or - for standard input",
    )
    serve.add_argument("--data", default=None, help="a CSV of a real recorded series")
    serve.add_argument("--value", default="value", help="the column holding the observations")
    serve.add_argument("--label", default=None, help="the column holding each observation's date")
    serve.add_argument("--method", default="kalman_filter", choices=METHODS)
    serve.add_argument("--source", default="lemma", choices=SOURCES)
    serve.add_argument(
        "--stall-after",
        type=float,
        default=5.0,
        help="seconds of silence after which a JSON-lines stream reads as stalled, not ended",
    )
    serve.add_argument("--filer", default=None, help="watch one filer's filings only")
    serve.add_argument("--project", default=None, help="a Qanat project directory")
    serve.add_argument("--metric", default="filing_tone", help="which Qanat metric table to watch")
    serve.add_argument("--subject", default=None, help="one filer, or every filer")
    serve.add_argument("--columns", default=None, help="the numeric columns a cloud is drawn from")
    serve.add_argument("--x", default=None, help="the column a fitted line runs along")
    serve.add_argument("--y", default=None, help="the column a fitted line predicts")
    serve.add_argument("--components", type=int, default=3, help="how many principal axes")
    serve.add_argument("--penalty", type=float, default=50000.0, help="the cost of one boundary")
    serve.add_argument("--min-segment-length", type=int, default=5)
    serve.add_argument("--process-variance", type=float, default=1469.1)
    serve.add_argument("--measurement-variance", type=float, default=15099.0)
    serve.add_argument("--tick", type=float, default=0.2, help="seconds between observations")
    serve.add_argument("--port", type=int, default=8770)
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help="the ONE interface to bind. Remote viewing is opt-in; never 0.0.0.0",
    )
    serve.add_argument(
        "--allow-host",
        action="append",
        default=None,
        metavar="NAME",
        help="an extra Host header to accept; the bound address is always accepted",
    )

    screen = sub.add_parser(
        "workspace", help="several widgets on one screen, each watching its own thing"
    )
    screen.add_argument(
        "layout",
        nargs="?",
        default=None,
        metavar="LAYOUT",
        help="a saved layout (research.yaml): the screen that comes back tomorrow",
    )
    screen.add_argument(
        "--watch",
        action="append",
        default=None,
        metavar="SPEC",
        help=(
            "one widget, as key=value pairs: "
            "source=lemma,method=kalman_filter,data=data/nile.csv. "
            "Repeatable -- this is the one-off screen, a layout file is the kept one"
        ),
    )
    screen.add_argument(
        "--project", default=None,
        help=(
            "a Qanat project. With no layout and no --watch, this is the DEFAULT "
            "screen: where Qanat's data stands, in three panels"
        ),
    )
    screen.add_argument("--metric", default="filing_tone", help="which Qanat metric to watch")
    screen.add_argument("--filer", default=None, help="watch one filer's filings only")
    screen.add_argument("--title", default=None, help="what this screen is called")
    screen.add_argument("--tick", type=float, default=0.2, help="seconds between observations")
    screen.add_argument("--port", type=int, default=8770)
    screen.add_argument(
        "--host",
        default="127.0.0.1",
        help="the ONE interface to bind. Remote viewing is opt-in; never 0.0.0.0",
    )
    screen.add_argument(
        "--allow-host", action="append", default=None, metavar="NAME",
        help="an extra Host header to accept; the bound address is always accepted",
    )
    return parser


def build_workspace(args):
    """The screen named on the command line: a saved layout, or `--watch` flags.

    Both at once is allowed and ordered the way it reads: the saved layout
    first, then whatever was added to it for today.
    """
    from vista.workspace import (
        LayoutRejected,
        Workspace,
        qanat_status,
        read_layout,
        specify_flag,
    )

    title, specs = (args.title or "workspace"), []
    try:
        if args.layout:
            title, specs = read_layout(args.layout)
            if args.title:
                title = args.title
        for n, text in enumerate(args.watch or []):
            specs.append(specify_flag(text, at=f"--watch {n + 1}"))
        if not specs and args.project:
            # Nothing was named, so show what Qanat holds. Qanat is the data;
            # Lemma and Vela are what is done to it, and a screen with nothing
            # said about it should open on where the data stands.
            title = args.title or f"qanat · {args.project}"
            specs = qanat_status(args.project, metric=args.metric, filer=args.filer)
        if not specs:
            raise LayoutRejected(
                "a workspace needs widgets: give a layout file, or --project for "
                "Qanat's own status, or one or more --watch source=...,option=... flags"
            )
        # Two widgets may watch the same source; two may not answer to the same
        # name, so an unnamed second one is numbered rather than refused.
        seen: dict[str, int] = {}
        numbered = []
        for spec in specs:
            seen[spec.id] = seen.get(spec.id, 0) + 1
            if seen[spec.id] > 1:
                from dataclasses import replace

                spec = replace(spec, id=f"{spec.id}-{seen[spec.id]}")
            numbered.append(spec)
        return Workspace.build(title, numbered, tick=args.tick)
    except LayoutRejected as exc:
        raise SystemExit(f"vista: {exc}") from None


def build_source(args):
    """One adapter object. It is built once: opening a Qanat project is not free."""
    if args.source == "jsonl":
        from vista.adapters.jsonl import jsonl

        if not args.stream:
            raise SystemExit(
                "vista: --source jsonl needs a stream: a file of JSON lines, or - for stdin"
            )
        return jsonl(args.stream, stall_after=args.stall_after)

    if args.source == "qanat-pipeline":
        from vista.adapters.qanat import pipeline

        if not args.project:
            raise SystemExit("vista: --source qanat-pipeline needs --project")
        return pipeline(args.project)

    if args.source == "qanat-progress":
        from vista.adapters.qanat import progress

        if not args.project:
            raise SystemExit("vista: --source qanat-progress needs --project")
        return progress(args.project, filer=args.filer)

    if args.source == "qanat":
        from vista.adapters.qanat import metric as qanat_metric

        if not args.project:
            raise SystemExit("vista: --source qanat needs --project <a qanat project directory>")
        return qanat_metric(args.project, metric=args.metric, subject=args.subject)

    if not args.data:
        raise SystemExit("vista: --source lemma needs --data <a CSV of a real recorded series>")

    if args.method in ("pca_project", "theil_sen_fit"):
        columns = [name.strip() for name in args.columns.split(",")] if args.columns else None
        table = read_table(args.data, columns=columns, label=args.label)
        if args.method == "pca_project":
            return projection(table, components=args.components)
        return fit(table, x=args.x, y=args.y)

    series = read_csv(args.data, value=args.value, label=args.label)
    if args.method == "detect_mean_shifts":
        return segments(
            series,
            penalty=args.penalty,
            min_segment_length=args.min_segment_length,
        )
    return kalman(
        series,
        process_variance=args.process_variance,
        measurement_variance=args.measurement_variance,
    )


def make_session_factory(source) -> Callable[[], Session]:
    def factory() -> Session:
        return Session(source, capacity=20_000)
    return factory


def make_rebuild(source) -> Callable[[dict], Session] | None:
    """How a moved dial becomes a new run, or None when the source has no dials.

    The engine never learns what a parameter means: the adapter rebuilds itself
    and the clock only knows it got a fresh session.
    """
    rebuild = getattr(source, "rebuild", None)
    if rebuild is None:
        return None

    def again(parameters: dict) -> Session:
        return Session(rebuild(parameters), capacity=20_000)

    return again


def allowed_hosts(args) -> list[str]:
    """Strict by default: the address it was told to serve, and nothing else."""
    hosts = {args.host, f"{args.host}:{args.port}", "localhost", f"localhost:{args.port}"}
    hosts.update(args.allow_host or [])
    return sorted(hosts)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.host == "0.0.0.0":  # noqa: S104 - refusing it is the point
        print(
            "vista: refusing 0.0.0.0 -- that exposes this to every network this machine joins,\n"
            "       including a cafe wifi. Bind the one private address you reach it on.",
            file=sys.stderr,
        )
        return 2

    import threading

    import uvicorn

    from vista import reachable
    from vista.web import build_app

    if args.command == "workspace":
        from vista.web import build_workspace_app

        screen = build_workspace(args)
        app = build_workspace_app(screen, allowed_hosts=allowed_hosts(args))
        print(f"vista: http://{args.host}:{args.port}  ({screen.title})")
        for widget in screen.widgets.values():
            print(f"  {widget.id}: watching {widget.watching}")
    else:
        source = build_source(args)
        app = build_app(
            make_session_factory(source),
            tick=args.tick,
            allowed_hosts=allowed_hosts(args),
            resolve=getattr(source, "resolve", None),
            describe=getattr(source, "describe", None),
            rebuild=make_rebuild(source),
            shape=getattr(source, "shape", None),
            log=getattr(source, "log", None),
        )
        print(f"vista: http://{args.host}:{args.port}  ({source.stage})")

    if not reachable.is_loopback(args.host):
        def check() -> None:
            time.sleep(1.5)
            error = reachable.probe(args.host, args.port)
            if error:
                print(reachable.hint(args.host, args.port, error), file=sys.stderr)
            else:
                print(f"vista: {args.host}:{args.port} answered its own request; it is reachable.")

        threading.Thread(target=check, daemon=True).start()

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
