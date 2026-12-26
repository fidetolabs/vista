"""The command line. Vista is started here and nowhere else.

No MCP tool starts, stops or supervises this process -- a clock is somebody's
deployment, not a tool call.
"""
from __future__ import annotations

import argparse
import sys
import time
from typing import Callable

from vista.adapters import kalman
from vista.series import read_csv
from vista.session import Session

METHODS = ("kalman_filter",)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vista", description="Watch a data pipeline while it runs.")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="watch a method work, in a browser")
    serve.add_argument("--data", required=True, help="a CSV of a real recorded series")
    serve.add_argument("--value", default="value", help="the column holding the observations")
    serve.add_argument("--label", default=None, help="the column holding each observation's date")
    serve.add_argument("--method", default="kalman_filter", choices=METHODS)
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
    return parser


def make_session_factory(args) -> Callable[[], Session]:
    series = read_csv(args.data, value=args.value, label=args.label)
    def factory() -> Session:
        return Session(
            kalman(
                series,
                process_variance=args.process_variance,
                measurement_variance=args.measurement_variance,
            ),
            capacity=max(len(series), 1),
        )
    return factory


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

    app = build_app(make_session_factory(args), tick=args.tick, allowed_hosts=allowed_hosts(args))
    print(f"vista: http://{args.host}:{args.port}  ({args.method} over {args.data})")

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
