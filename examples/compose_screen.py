#!/usr/bin/env python3
"""The agent's side of the write door: compose the screen of a running Vista.

This is what an agent does when, mid-question, it decides the person watching
should also see something -- *"i should have to show the progress not only for
ingestion, but also the model processing, and when each progress done, I have
to show up the result directly"*.

Two rules it keeps, and they are the point of the file:

1. **It starts nothing.** Vista is a command-line process the watcher started.
   If nothing is listening, this says so, in one sentence, with the command the
   person would run -- and exits. It does not spawn Vista, and no MCP tool may
   either (decisions/no-mcp-tool-starts-or-supervises-a-process.md).
2. **It posts names, never numbers.** The screen it composes says which source
   to watch and which tool a surface draws for. Every figure that appears comes
   out of the tool's own code, which is why `--carry-values` exists here: it
   posts a stream with values in it so you can watch the door refuse it.

    python examples/compose_screen.py --vista http://127.0.0.1:8805 \
        --project ~/projects/filings --metric filing_tone
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

#: What an agent is told when there is no Vista at the address. It names the
#: command the PERSON runs, because starting it is theirs to do.
NOT_LISTENING = (
    "nothing is listening at {base} — Vista is a command-line process the "
    "person watching it starts, and nothing here will start one. Ask them to "
    "run:  vista run --port {port} --agent -   (then post this screen again)."
)


class NothingListening(RuntimeError):
    """No Vista at the address. The agent stops here; it starts nothing."""


class Refused(RuntimeError):
    """Vista refused the screen, in a sentence this prints as it was given."""


def _port(base: str) -> str:
    tail = base.rstrip("/").rsplit(":", 1)[-1]
    return tail if tail.isdigit() else "8805"


def read(base: str) -> dict:
    """The screen in force on that Vista, or the refusal to find one."""
    try:
        with urllib.request.urlopen(f"{base.rstrip('/')}/compose", timeout=5) as answer:
            return json.loads(answer.read().decode())
    except urllib.error.URLError as exc:
        raise NothingListening(
            NOT_LISTENING.format(base=base, port=_port(base))
        ) from exc


def compose(base: str, document: dict) -> dict:
    """Post one screen to a Vista that is already running.

    Three outcomes, all of them sentences: it was taken, it was refused in
    words, or there is nothing there -- and in the last case this returns
    nothing and starts nothing.
    """
    request = urllib.request.Request(
        f"{base.rstrip('/')}/compose",
        data=json.dumps(document).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return json.loads(answer.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode()
        try:
            raise Refused(json.loads(body)["error"]) from None
        except (ValueError, KeyError):
            raise Refused(body or f"Vista answered {exc.code}") from None
    except urllib.error.URLError as exc:
        raise NothingListening(
            NOT_LISTENING.format(base=base, port=_port(base))
        ) from exc


def screen(project: str, metric: str, *, carry_values: bool = False) -> dict:
    """The screen this example composes: progress, and the result beside it.

    The agent has already asked Qanat to ingest, through Qanat's own tools.
    Vista is not told to ingest anything -- it is told what to watch.
    """
    result: dict = {
        "id": "result",
        "source": "qanat",
        "title": f"{metric}, as Qanat recorded it",
        "kind": "data",
        "stage": "facts and metrics",
        "tool": "qanat/read_metric_timeline",
        "project": project,
        "metric": metric,
    }
    if carry_values:
        # The thing the door must refuse: a screen drawing numbers of its own.
        result["values"] = [0.1, 0.4, 0.37]
    return {
        "title": "the filings, ingested and read",
        "watch": [
            {
                "id": "progress",
                "source": "qanat-progress",
                "title": "filings moving through their stages",
                "kind": "data",
                "stage": "ingestion",
                "tool": "qanat/ingest_filings",
                "project": project,
            },
            result,
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vista", default="http://127.0.0.1:8805",
                        help="a Vista somebody already started")
    parser.add_argument("--project", required=True, help="a Qanat project directory")
    parser.add_argument("--metric", default="filing_tone")
    parser.add_argument("--carry-values", action="store_true",
                        help="post numbers, to watch the door refuse them")
    parser.add_argument("--read", action="store_true",
                        help="read back the screen in force and stop")
    args = parser.parse_args(argv)

    try:
        if args.read:
            print(json.dumps(read(args.vista), indent=2))
            return 0
        answer = compose(
            args.vista,
            screen(args.project, args.metric, carry_values=args.carry_values),
        )
    except NothingListening as exc:
        print(exc, file=sys.stderr)
        return 3
    except Refused as exc:
        print(f"Vista refused this screen: {exc}", file=sys.stderr)
        return 4
    print(
        f"composed {', '.join(answer['composed'])} on “{answer['title']}”; "
        f"kept {', '.join(answer['kept']) or 'nothing already there'}; "
        f"persisted: {answer['persisted']}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
