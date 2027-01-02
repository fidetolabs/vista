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
SOURCES = ("lemma", "jsonl", "agent", "qanat", "qanat-progress", "qanat-pipeline",
           "qanat-run")


def add_store_flags(parser: argparse.ArgumentParser) -> None:
    """Where the record lives, and how to say *keep none*.

    The store is on by default and lives outside the checkout, because the
    claim it keeps is that **nothing leaves the screen until the watcher clears
    it** -- including a restart. ``--no-store`` is the opt-out, and it is a
    choice to forget rather than the default.
    """
    from vista.store import default_path

    parser.add_argument(
        "--store",
        default=None,
        metavar="PATH",
        help=f"the record of what Vista was told (default: {default_path()})",
    )
    parser.add_argument(
        "--no-store",
        dest="no_store",
        action="store_true",
        help="keep no record: the screen starts empty on every restart",
    )


def open_store(args):
    """The record this run writes to and paints from, or None if refused."""
    if getattr(args, "no_store", False):
        return None
    from vista.store import Store, StoreError, default_path

    try:
        return Store(getattr(args, "store", None) or default_path())
    except StoreError as exc:
        raise SystemExit(f"vista: {exc}") from None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vista", description="Watch a data pipeline while it runs.")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="watch a method work, in a browser")
    serve.add_argument(
        "stream",
        nargs="?",
        default=None,
        metavar="STREAM",
        help=(
            "with --source jsonl or --source agent: a file of JSON lines, "
            "or - for standard input"
        ),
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
    add_store_flags(serve)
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

    api = sub.add_parser(
        "api",
        help="the read API alone: six reads over the record, with no page attached",
    )
    api.add_argument(
        "--record",
        default=None,
        metavar="PATH",
        help="where the record lives (default: $VISTA_RECORD, else the XDG path)",
    )
    api.add_argument(
        "--agent",
        default=None,
        metavar="STREAM",
        help="a harness's JSON lines to ingest while serving -- a FIFO, a file, or - for stdin",
    )
    api.add_argument(
        "--run",
        default=None,
        metavar="NAME",
        help="what to call this run. Unnamed, Vista names it and the record says so",
    )
    api.add_argument(
        "--project",
        action="append",
        default=None,
        metavar="PATH",
        help="a Qanat project whose graph is read once at start-up, through Qanat's own code",
    )
    api.add_argument("--port", type=int, default=8771)
    api.add_argument("--host", default="127.0.0.1",
                     help="the ONE interface to bind. Never 0.0.0.0")
    api.add_argument("--allow-host", action="append", default=None, metavar="NAME",
                     help="an extra Host header to accept")

    chat = sub.add_parser(
        "chat",
        help="the chat process: ask Vista a question and get widgets back",
    )
    chat.add_argument(
        "--record",
        default=None,
        metavar="PATH",
        help="the record to bind widgets from (default: $VISTA_RECORD, else the XDG path)",
    )
    chat.add_argument(
        "--sessions",
        default=None,
        metavar="PATH",
        help="where this process keeps its conversations -- NOT the record "
             "(default: $VISTA_SESSIONS, else the XDG path)",
    )
    chat.add_argument(
        "--provider",
        default="claude",
        choices=("claude", "codex", "live"),
        metavar="NAME",
        help="which CLI answers: claude (Claude Code), codex (Codex CLI, "
             "spawned per turn) or live (the same Codex over a warm "
             "`codex app-server`, which streams tokens as they are written)",
    )
    chat.add_argument(
        "--reads",
        default=None,
        metavar="URL",
        help="where the AGENT reads Vista (default: whatever --api says). "
             "Set it when --api is a public name the agent need not go out to",
    )
    chat.add_argument(
        "--dashboards",
        default=None,
        metavar="PATH",
        help="where this process keeps its dashboards -- NOT the record "
             "(default: $VISTA_DASHBOARDS, else the XDG path)",
    )
    chat.add_argument(
        "--api",
        default=None,
        metavar="URL",
        help="the `vista api` the agent reads addresses out of "
             "(default: http://127.0.0.1:8771)",
    )
    chat.add_argument(
        "--claude",
        "--executable",
        dest="claude",
        default=None,
        metavar="PATH",
        help="the provider's executable, if it is not on PATH "
             "(--claude is the older name for it and still works)",
    )
    chat.add_argument(
        "--mcp",
        action="append",
        default=None,
        metavar="NAME=COMMAND",
        help="an MCP server the agent may call, as ONE quoted word holding the "
             "command you would type yourself: "
             "--mcp 'lemma=uv --directory ~/fidetolabs/lemma run lemma'. "
             "Repeatable. The quotes matter: an MCP server's own --flags would "
             "otherwise be read as flags of vista chat. A server declared here "
             "and not reachable is reported in its own words, never dropped",
    )
    chat.add_argument(
        "--mcp-config",
        action="append",
        default=None,
        metavar="PATH",
        help="a TOML or JSON file holding `mcp_servers` in Codex's own shape, "
             "for a reader who already keeps that table. --mcp wins where both "
             "name one server",
    )
    chat.add_argument("--port", type=int, default=8772)
    chat.add_argument("--host", default="127.0.0.1",
                      help="the ONE interface to bind. Never 0.0.0.0")
    chat.add_argument("--allow-host", action="append", default=None, metavar="NAME",
                      help="an extra Host header to accept")

    screen = sub.add_parser(
        "run",
        aliases=["workspace"],
        help="ONE screen whose subject is the agent's run, start to finish",
    )
    screen.add_argument(
        "layout",
        nargs="?",
        default=None,
        metavar="LAYOUT",
        help="a saved layout (research.yaml): the streams that come back tomorrow",
    )
    screen.add_argument(
        "--agent",
        default=None,
        metavar="STREAM",
        help=(
            "the agent's own JSON lines -- a file, or - for standard input. "
            "This is the stream the stage rail, the call list and the log are read from"
        ),
    )
    screen.add_argument(
        "--watch",
        action="append",
        default=None,
        metavar="SPEC",
        help=(
            "one more stream, as key=value pairs: "
            "source=lemma,method=kalman_filter,data=data/nile.csv,tool=lemma/kalman_filter. "
            "A stream that names a tool becomes the work surface for that tool's calls"
        ),
    )
    screen.add_argument(
        "--project", default=None,
        help=(
            "a Qanat project. With no layout and no --watch, this is the DEFAULT "
            "screen: the project declares ITSELF onto it -- its own stages, its "
            "own definitions and its own executions -- with no agent needed"
        ),
    )
    screen.add_argument("--metric", default="filing_tone", help="which Qanat metric to watch")
    screen.add_argument("--filer", default=None, help="watch one filer's filings only")
    screen.add_argument("--title", default=None, help="what this screen is called")
    screen.add_argument(
        "--stall-after",
        type=float,
        default=5.0,
        help="seconds of silence after which a stream reads as stalled, not ended",
    )
    add_store_flags(screen)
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


def build_run(args):
    """The screen named on the command line: the agent's run, and its surfaces.

    Order is the order it reads: a saved layout first, then ``--agent``, then
    whatever ``--watch`` added for today. **A screen with no streams at all is
    allowed when there is a record** -- that is the cold open the whole store
    exists for, and refusing it would be refusing to show what Vista was told.
    """
    from vista.run import Run, composed_specs, recording
    from vista.workspace import (
        LayoutRejected,
        WidgetSpec,
        Workspace,
        qanat_status,
        read_layout,
        specify_flag,
    )

    store = open_store(args)
    title, specs = (args.title or "the run"), []
    try:
        if args.layout:
            title, specs = read_layout(args.layout)
            if args.title:
                title = args.title
        if args.agent:
            specs.insert(0, WidgetSpec(
                id="agent",
                source="agent",
                title="the agent's own run",
                kind="status",
                stage="the agent's own run",
                options={"stream": args.agent, "stall_after": args.stall_after},
            ))
        for n, text in enumerate(args.watch or []):
            specs.append(specify_flag(text, at=f"--watch {n + 1}"))
        if not specs and args.project:
            # Nothing was named but a Qanat project: show where its data stands.
            title = args.title or f"qanat · {args.project}"
            specs = qanat_status(args.project, metric=args.metric, filer=args.filer)
        # **The screen an agent composed comes back** (A16): it was persisted
        # the moment it was posted, and a brand new process rebuilds it from
        # the record through the same checks the post went through. A stream
        # named on the command line today wins the id it shares.
        kept_title, kept = composed_specs(store)
        named = {spec.id for spec in specs}
        specs.extend(spec for spec in kept if spec.id not in named)
        if kept_title and not args.title:
            title = kept_title
        if not specs and store is None:
            raise LayoutRejected(
                "this screen has nothing to show and no record to show it from: "
                "give --agent with the agent's JSON lines, or a layout file, or "
                "--project for Qanat's own status, or drop --no-store so the last "
                "known state can be painted"
            )
        seen: dict[str, int] = {}
        numbered = []
        for spec in specs:
            seen[spec.id] = seen.get(spec.id, 0) + 1
            if seen[spec.id] > 1:
                from dataclasses import replace

                spec = replace(spec, id=f"{spec.id}-{seen[spec.id]}")
            numbered.append(spec)

        run_id = None
        if store is not None:
            run_id = store.start_run(source="cli", label=title)

        def wrap(spec, source):
            # A run source's declarations and calls are appended to the record
            # as they move; nothing else writes to it, and nothing at all
            # clears it.
            if store is None:
                return source
            own = getattr(source, "run_key", None)
            if own is not None:
                # **A source that re-reads somebody else's record keeps its own
                # run id.** Qanat's executions are Qanat's, and they do not
                # become a new run because Vista was restarted -- a fresh id
                # each start would draw yesterday's executions again, beside
                # themselves.
                return recording(
                    source, store,
                    store.start_run(source=spec.source, label=title, run=own()),
                )
            if spec.source != "agent" or run_id is None:
                return source
            return recording(source, store, run_id)

        screen = Workspace.build(title, numbered, tick=args.tick, wrap=wrap)

        def build(specs_posted):
            """How a posted stream is built: the same way a typed one is.

            **It builds reader objects and starts no process.** A composed
            stream is recorded exactly as a stream named on the command line
            is, which is why the record keeper is handed to it here.
            """
            return list(
                Workspace.build(title, specs_posted, tick=args.tick, wrap=wrap)
                .widgets.values()
            )

        return Run(title, screen.widgets.values(), store=store, run_id=run_id,
                   build=build, tick=args.tick)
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

    if args.source == "agent":
        from vista.adapters.agent import agent

        if not args.stream:
            raise SystemExit(
                "vista: --source agent needs the agent's own JSON lines: "
                "a file, or - for standard input"
            )
        return agent(args.stream, stall_after=args.stall_after)

    if args.source == "qanat-run":
        from vista.adapters.qanat import declares

        if not args.project:
            raise SystemExit("vista: --source qanat-run needs --project")
        return declares(args.project)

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


def build_api(args):
    """The six reads over one record, and the ingest that fills it.

    Serveable with no page on purpose: a backend that needs a browser to be
    exercised is a backend nobody will check. It starts no tool and no agent --
    it reads a stream a harness is already writing, per
    ``no-mcp-tool-starts-or-supervises-a-process``.
    """
    import threading

    from vista.core import api as core_api
    from vista.core.gateway import Gateway
    from vista.core.ingest import Ingest
    from vista.core.projections.activity import Activity
    from vista.core.projections.artifacts import Artifacts
    from vista.core.projections.lineage import Lineage
    from vista.core.record import Record
    from vista.core.resolver import Resolver

    record = Record(args.record)
    print(f"vista api: http://{args.host}:{args.port}")
    print(f"  record: {record.path}  ({record.count()} events already)")

    for path in args.project or []:
        from vista.core.sources import qanat as qanat_source

        try:
            written = qanat_source.record_project(record, path)
            print(f"  project {path}: {written} events")
        except Exception as exc:  # noqa: BLE001 - the owner's own sentence
            print(f"  project {path}: not read -- {exc}", file=sys.stderr)

    if args.agent:
        ingest = Ingest(record, run=args.run)
        print(f"  ingesting {args.agent} as {ingest.run}")

        def pump() -> None:
            stream = sys.stdin if args.agent == "-" else open(args.agent)
            try:
                ingest.drain(stream)
            finally:
                if stream is not sys.stdin:
                    stream.close()

        threading.Thread(target=pump, daemon=True).start()

    artifacts = Artifacts(record)
    resolver = Resolver(record, Activity(record), Lineage(record), artifacts)
    resolver.refresh()
    for route in ("live", "resolve/<address>", "graph?root=", "search?q=",
                  "content/<address>", "log"):
        print(f"  GET /api/{route}")
    return core_api.app(record, resolver, Gateway(artifacts),
                        allowed_hosts=allowed_hosts(args))


def build_chat(args):
    """The chat process: the one thing in Vista that runs something.

    It is a separate command and a separate port on purpose. `vista api` is six
    reads and no writes, and a reader must be able to stop the thing that
    spawns models without stopping the thing that answers reads -- which is
    also the acceptance: with this process down, every page route and every
    stored session is still served by the other one.
    """
    from vista.chat import server as chat_server
    from vista.chat import tools as chat_tools
    from vista.chat.dashboards import default_path as boards_path
    from vista.chat.store import default_path as sessions_path

    try:
        mcp = chat_tools.read(flags=args.mcp or (), files=args.mcp_config or ())
    except chat_tools.DeclarationRefused as refused:
        # A declaration that cannot be read stops the start-up rather than
        # being skipped. A reader who asked for three servers and got two
        # would have an agent that answers differently from the one he
        # described, with nothing on screen saying which two.
        print(f"vista chat: {refused}", file=sys.stderr)
        raise SystemExit(2) from refused

    api = args.api or "http://127.0.0.1:8771"
    app = chat_server.build(
        record_path=args.record,
        sessions_path=args.sessions,
        dashboards_path=args.dashboards,
        api=api,
        reads=args.reads,
        provider=args.provider,
        allowed_hosts=allowed_hosts(args),
        executable=args.claude,
        mcp=mcp,
    )
    print(f"vista chat: http://{args.host}:{args.port}")
    print(f"  sessions: {args.sessions or sessions_path()}  (beside the agent, "
          "never in the record)")
    print(f"  binding from: the record at {app.state.chat.binder.reads.path}")
    print(f"  the live view opens: {api}  (in the READER's browser)")
    print(f"  the agent reads: {args.reads or api}  (on THIS machine)")
    print(f"  provider: {args.provider}, "
          + ("one warm `codex app-server`, which dies with this process"
             if args.provider == "live"
             else "spawned per turn -- nothing kept alive"))
    if mcp:
        for name in mcp.names:
            one = mcp.declared[name]
            print(f"  mcp {name}: {one.command} {' '.join(one.args)}  "
                  "(the provider starts it; its calls are appended to the "
                  "record as this reading session's)")
        if args.provider != "live":
            print(f"  note: --provider {args.provider} holds no MCP servers. "
                  "The declared servers reach the agent only through "
                  "--provider live, which is the one warm provider.",
                  file=sys.stderr)
    else:
        print("  mcp: none declared -- the agent reads Vista and calls nothing")
    print(f"  dashboards: {args.dashboards or boards_path()}  (what a reader "
          "asked to keep watching)")
    for route in ("GET /chat/sessions", "POST /chat/sessions",
                  "GET /chat/sessions/<id>", "POST /chat/sessions/<id>/ask",
                  "GET /chat/dashboards", "POST /chat/dashboards/<id>/pins"):
        print(f"  {route}")
    return app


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

    if args.command == "api":
        app = build_api(args)
    elif args.command == "chat":
        app = build_chat(args)
    elif args.command in ("run", "workspace"):
        from vista.web import build_run_app

        screen = build_run(args)
        app = build_run_app(screen, allowed_hosts=allowed_hosts(args))
        print(f"vista: http://{args.host}:{args.port}  ({screen.title})")
        if screen.store is not None:
            print(f"  record: {screen.store.path}")
        else:
            print("  record: none -- this screen starts empty on every restart")
        # The write door, said out loud at start-up: this is the address an
        # agent composes the screen at, and the only thing that opens it is
        # the person reading this line.
        print(
            f"  compose: POST http://{args.host}:{args.port}/compose "
            "— an agent may add to this screen; it starts nothing"
        )
        for widget in screen.widgets.values():
            print(f"  {widget.id}: watching {widget.watching}")
        if not screen.widgets:
            print("  no stream is wired yet; this is the last known state")
    else:
        source = build_source(args)
        store = open_store(args)
        if store is not None and args.source == "agent":
            from vista.run import recording

            source = recording(source, store, store.start_run(source="serve"))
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
