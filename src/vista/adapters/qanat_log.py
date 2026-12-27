"""Read Qanat's run log in a process that then EXITS.

**A DuckDB file takes one holder, and attaching it from inside Vista never lets
go.** The store caches its connection per directory, so the first log read in a
long-lived watcher keeps the lock for as long as the page is open -- and the
next real pass is refused with `StoreBusy`. That is not a theory: it killed two
live ingests before this module existed.

So the log is read by this, run as a child process. It attaches, reads, prints
JSON, and dies; the lock dies with it.

    python -m vista.adapters.qanat_log <store-url> [limit]
"""
from __future__ import annotations

import json
import sys


def read(store_url: str, limit: int = 40) -> dict:
    from qanat.store import Store

    store = Store(store_url)
    try:
        rows = store.recent_executions(int(limit))
        last = store.last_execution_by_definition()
    finally:
        try:
            store.close()
        except Exception:
            pass
    return {"executions": rows, "last": last}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(json.dumps({"error": "usage: qanat_log <store-url> [limit]"}))
        return 2
    limit = int(argv[2]) if len(argv) > 2 else 40
    try:
        print(json.dumps(read(argv[1], limit), default=str))
    except Exception as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - a child process entry point
    raise SystemExit(main(sys.argv))
