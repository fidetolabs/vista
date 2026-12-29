#!/usr/bin/env python3
"""A live check of the core backend: a real server, a real FIFO, real counters.

A green suite does not prove the pipe path. A regular file refills on every
read, so a burst down a pipe can sit in a buffer while every file-backed test
stays green -- which is the bug this script exists to catch. It:

1. starts ``vista api`` as a real process, ingesting a real FIFO;
2. writes a declaration and a burst of calls into that FIFO in single writes;
3. asks the six reads for what they now hold;
4. compares *lines written* against *events the record holds*, and walks a call
   to the chart it produced using only the relations the API handed back.

Run it from the repo: ``uv run python scripts/live_core_check.py``
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

PORT = 8793
BASE = f"http://127.0.0.1:{PORT}"


def get(path: str) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=10) as answer:
        return json.loads(answer.read())


def main() -> int:
    work = tempfile.mkdtemp(prefix="vista-live-")
    record = os.path.join(work, "record.sqlite3")
    fifo = os.path.join(work, "run.fifo")
    chart = os.path.join(work, "chart-7.svg")
    os.mkfifo(fifo)
    with open(chart, "w") as drawn:
        drawn.write("<svg><!-- drawn by vela --></svg>")

    server = subprocess.Popen(
        [sys.executable, "-m", "vista.cli", "api", "--record", record,
         "--agent", fifo, "--run", "live-check", "--port", str(PORT)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    try:
        # The ingest thread opens the FIFO for reading; opening it for writing
        # blocks until it does, which is the handshake.
        writer = open(fifo, "w")
        lines = [{"server": "lemma", "phase": "analysis",
                  "tools": ["kalman_filter", "pca_project"]}]
        writer.write(json.dumps(lines[0]) + "\n")
        writer.flush()

        burst = [
            {"server": "lemma", "tool": "kalman_filter", "call": n,
             "status": "finished", "at": f"09:31:{n:02d}",
             "ref": "vela:chart/7" if n == 1 else None}
            for n in range(1, 17)
        ]
        # One write, sixteen lines: the shape that broke the old transport.
        writer.write("".join(json.dumps(b) + "\n" for b in burst))
        writer.flush()
        writer.close()
        lines += burst

        for _ in range(40):
            time.sleep(0.25)
            try:
                log = get("/api/log?prefix=vista:call&limit=100")
            except (urllib.error.URLError, ConnectionError):
                continue
            if len(log["events"]) >= 16:
                break
        else:
            print("FAIL: the record never caught up with the burst")
            return 1

        problems: list[str] = []

        calls = {e["subject"] for e in log["events"]}
        if len(calls) != 16:
            problems.append(f"16 calls written, {len(calls)} distinct in the record")

        shape = get("/api/resolve/vista:call/live-check/lemma/kalman_filter/1")
        if shape["status"] != "finished":
            problems.append(f"status came back {shape['status']!r}, not the emitter's word")
        produced = [r for r in shape["relations"] if r["edge"] == "produced"]
        if not produced:
            problems.append("the call did not report the chart it produced")
        else:
            onward = get("/api/resolve/" + produced[0]["address"])
            if onward["kind"] != "chart":
                problems.append("following the relation did not reach a chart")

        idle = get("/api/resolve/vista:tool/lemma/pca_project")
        if idle["status"] != "idle":
            problems.append(f"a declared, uncalled tool reads {idle['status']!r}, not idle")

        graph = get("/api/graph?root=vela:chart/7&depth=1")
        if not graph["edges"]:
            problems.append("the chart has no edge back to the call")

        found = get("/api/search?q=kalman")["found"]
        if not found or "address" not in found[0]:
            problems.append("search returned no addresses")

        print(f"lines written : {len(lines)}")
        print(f"events held   : {get('/api/log?limit=1')['count']}")
        print(f"calls distinct: {len(calls)}")
        print(f"relations     : {[r['edge'] for r in shape['relations']]}")
        if problems:
            for p in problems:
                print("FAIL:", p)
            return 1
        print("OK: the pipe path, the six reads and the walk all hold.")
        return 0
    finally:
        server.terminate()
        try:
            out, _ = server.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            out = ""
        if out:
            print("--- server said ---")
            print(out.strip())


if __name__ == "__main__":
    raise SystemExit(main())
