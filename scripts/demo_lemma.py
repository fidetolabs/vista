#!/usr/bin/env python3
"""Run Lemma on real Qanat data, chart it with Vela, and record the lot.

This is the whole chain in one script, with nothing simulated except the agent
that would normally be making the calls:

    qanat  ->  a real metric, read from the author's own project
    lemma  ->  a real Kalman filter and a real Theil-Sen fit over that series
    vela   ->  a real chart of the observations against the filtered state
    vista  ->  every one of those stated as events, joined by address

The results are recorded as events so the pages can open them. The agent
contract has nowhere to put a result -- `ref` is one opaque string -- so the
RESULT itself is stated here, by the harness, which is honest about being
outside the contract and is why `lemma:result/...` can be opened at all.

    uv run --extra vela --extra qanat python scripts/demo_lemma.py --port 8795
"""
from __future__ import annotations

import argparse
import socket
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "src"))

RUN = "2026-12-29-pe-kalman"
SUBJECT = "0000320193"  # Apple, by the CIK EDGAR itself uses
METRIC = "metrics.pe"


def read_series(project_path: str, limit: int = 500):
    """Newest `limit` points. 500 is Vela's own cap on a series, not a choice
    made here -- a longer window would be refused by the chart, not truncated
    quietly."""
    from qanat.project import load

    from vista.adapters.qanat import _open

    project, root = load(project_path)
    store = _open(project.store_url(root))
    frame = store.read(METRIC, limit=20000)
    frame = frame[frame["subject"] == SUBJECT].sort_values("date")
    frame = frame.tail(limit)
    dates = [str(d)[:10] for d in frame["date"]]
    values = [None if v != v else float(v) for v in frame["value"]]
    return dates, values


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8795)
    ap.add_argument("--project", default="~/fidetolabs/qanat-check")
    ap.add_argument("--allow-host", action="append", default=None, metavar="NAME")
    # **A host name is not an origin.** The host guard asks "what name did this
    # request arrive with"; the embed policy asks "which ORIGIN may hold the
    # frame", and an origin carries a scheme AND a port. Reusing --allow-host
    # for both wrote `https://<name>` -- port 443 -- while Vista is read at
    # :8446, so every chart frame was refused and Chrome said only "<host>
    # refused to connect", which reads as a dead server rather than a policy.
    ap.add_argument("--framed-by", action="append", default=None, metavar="ORIGIN",
                    help="a full origin allowed to frame Vela's charts, "
                         "e.g. https://host.tailnet.ts.net:8446")
    ap.add_argument("--vela-port", type=int, default=8796,
                    help="where Vela serves its own live charts")
    ap.add_argument("--public-base", default=None, metavar="URL",
                    help="the address OTHER devices reach Vela at, e.g. "
                         "https://host.ts.net:8443 . A live frame is fetched by "
                         "the reader's browser, not by Vista, so a loopback "
                         "address here is a frame that only works on this Mac.")
    ap.add_argument("--simulator", default=None, metavar="URL",
                    help="where Lemma serves its own simulator, e.g. "
                         "http://127.0.0.1:8799 . Vista states it and frames "
                         "it; it never runs anything itself.")
    ap.add_argument("--replay", choices=("once", "loop"), default="once",
                    help="a real run happens ONCE and stops at its answer; "
                         "loop is for watching the shape of it repeatedly")
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()

    # **Refuse a taken port instead of serving yesterday on it.** `vista api`
    # is a CHILD of this script, so killing the script by name leaves it
    # listening -- and the next run's child quietly fails to bind while the old
    # one keeps answering. Every check then passes against stale code, which is
    # the worst possible failure: invisible. One bind attempt makes it loud.
    #
    # It ASKS rather than binds: a port the previous server just let go sits in
    # TIME_WAIT for a minute, where a bind fails although nothing is listening
    # -- a check that refuses a free port is worse than no check.
    for port, what in ((args.port, "the pages"), (args.vela_port, "Vela")):
        probe = socket.socket()
        probe.settimeout(0.4)
        try:
            answered = probe.connect_ex(("127.0.0.1", int(port))) == 0
        except OSError:
            answered = False
        finally:
            probe.close()
        if answered:
            print(f"port {port} is already serving something ({what} wants it).")
            print("An older run is probably still up -- its `vista api` child")
            print("outlives the script. Stop it first:")
            print("  pkill -f 'vista.cli api'; pkill -f demo_lemma")
            return 2

    from lemma.kalman import kalman_filter
    from lemma.regression import theil_sen_fit
    from vela.render import dashboard_svg
    from vela.state import Series, Store

    from vista.core.address import mint
    from vista.core.ingest import Ingest
    from vista.core.record import PRODUCED, Event, Record
    from vista.core.sources import qanat as qanat_source
    from vista.core.sources import servers as server_source

    project = os.path.expanduser(args.project)
    work = tempfile.mkdtemp(prefix="vista-lemma-")
    record_path = os.path.join(work, "record.sqlite3")
    record = Record(record_path)

    # -- what exists, and what each algorithm is ---------------------------
    print(f"qanat graph : {qanat_source.record_project(record, project)} events")
    print(f"qanat filers: {qanat_source.record_filers(record, project)} events")
    from lemma.server import mcp as lemma_mcp
    from vela.server import create_mcp
    print(f"lemma tools : "
          f"{server_source.record_tools(record, 'lemma', lemma_mcp, args.simulator)} declared"
          + (f", runnable at {args.simulator}" if args.simulator else ""))
    print(f"vela tools  : "
          f"{server_source.record_tools(record, 'vela', create_mcp(Store('http://127.0.0.1:0')))} declared")

    dates, values = read_series(project)
    observed = [v for v in values if v is not None]
    print(f"series      : {len(values)} points of {METRIC} for {SUBJECT}, "
          f"{len(values) - len(observed)} missing")

    ingest = Ingest(record, run=RUN)
    ingest.feed(json.dumps({"server": "qanat", "phase": "ingestion",
                            "tools": ["sample_table", "read_metric_timeline"]}))
    ingest.feed(json.dumps({"server": "lemma", "phase": "analysis",
                            "tools": ["kalman_filter", "theil_sen_fit"]}))
    ingest.feed(json.dumps({"server": "vela", "phase": "charts",
                            "tools": ["create_chart", "add_series", "export_image"]}))

    # -- the read ----------------------------------------------------------
    ingest.feed(json.dumps({
        "server": "qanat", "tool": "read_metric_timeline", "call": 1,
        "status": "finished", "at": _now(),
        "ref": f"qanat:table/check/{METRIC}",
    }))

    # -- the filter, run for real ------------------------------------------
    spread = _variance(observed)
    kalman_at = _now()
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 2,
                            "status": "running", "at": kalman_at}))
    kalman = kalman_filter(
        observations=values,
        # A filter that tracks every wiggle shows nothing about filtering. The
        # measurement is told to be noisier than the state so the filtered line
        # is visibly a smoothed, lagging estimate rather than a copy.
        process_variance=spread * 0.004,
        measurement_variance=spread * 2.0,
        initial_mean=observed[0],
        initial_variance=spread,
    )
    kalman_result = mint("result", call=f"{RUN}-kalman_filter-2")
    ingest.feed(json.dumps({"server": "lemma", "tool": "kalman_filter", "call": 2,
                            "status": "finished", "at": _now(),
                            "ref": str(kalman_result)}))
    record.append(Event("lemma", str(kalman_result), "result", {
        "title": "kalman_filter over metrics.pe",
        "result": {
        "method": kalman["method"],
        "process_variance": spread * 0.004,
        "measurement_variance": spread * 2.0,
        "steps": len(kalman["filtered_means"]),
        "filtered_means": _round(kalman["filtered_means"]),
        "filtered_variances": _round(kalman["filtered_variances"]),
        "kalman_gains": _round(kalman["kalman_gains"]),
    }}))
    print(f"kalman      : {len(kalman['filtered_means'])} steps, "
          f"last gain {kalman['kalman_gains'][-1]:.4f}")

    # -- the trend, run for real -------------------------------------------
    ingest.feed(json.dumps({"server": "lemma", "tool": "theil_sen_fit", "call": 3,
                            "status": "running", "at": _now()}))
    index = [float(i) for i, v in enumerate(values) if v is not None]
    fit = theil_sen_fit(x=index, y=observed)
    fit_result = mint("result", call=f"{RUN}-theil_sen_fit-3")
    ingest.feed(json.dumps({"server": "lemma", "tool": "theil_sen_fit", "call": 3,
                            "status": "finished", "at": _now(), "ref": str(fit_result)}))
    record.append(Event("lemma", str(fit_result), "result",
                        {"title": "theil_sen_fit over metrics.pe", "result": fit}))
    print(f"theil-sen   : slope {fit['slope']:.5f} per step, intercept {fit['intercept']:.3f}")

    # -- the chart, drawn by Vela ------------------------------------------
    svg_path = os.path.join(work, "pe-kalman.svg")
    # Vela serves its OWN charts, for real, so Vista can frame the live page
    # rather than a copy of it. Whether a reader opens Vela or opens Vista,
    # they are looking at the same drawing, moving the same way.
    base = args.public_base or f"http://127.0.0.1:{args.vela_port}"
    vela = Store(base_url=base)
    _serve_vela(vela, args.vela_port, base,
                args.allow_host or [], args.framed_by or [])
    made = vela.create_dashboard("Vista demo — PE and its filtered state")
    trend = [fit["intercept"] + fit["slope"] * i for i in range(len(values))]
    chart = vela.create_chart(
        made["dashboard_id"],
        f"{SUBJECT} · price / annual diluted EPS",
        kind="line", unit="ratio", labels=dates,
        series=[
            Series(name="observed", values=values),
            Series(name="kalman filtered", values=_round(kalman["filtered_means"])),
            Series(name="theil-sen trend", values=_round(trend)),
        ],
    )
    with open(svg_path, "w") as drawn:
        drawn.write(dashboard_svg(vela.dashboard_state(made["dashboard_id"]),
                                  chart_id=chart["chart_id"]))
    # A second chart, because the first shows the ANSWER and this one shows the
    # ALGORITHM: the gain falls from 1 towards a steady value as the filter
    # learns how much to trust each new observation. It is the picture of a
    # Kalman filter converging, and it is Lemma's own number, not a drawing.
    gain_chart = vela.create_chart(
        made["dashboard_id"], "kalman gain, step by step",
        kind="line", unit="weight on the new observation", labels=dates,
        series=[Series(name="kalman gain", values=_round(kalman["kalman_gains"]))],
    )
    gain_path = os.path.join(work, "kalman-gain.svg")
    with open(gain_path, "w") as drawn:
        drawn.write(dashboard_svg(vela.dashboard_state(made["dashboard_id"]),
                                  chart_id=gain_chart["chart_id"]))
    gain_address = mint("chart", chart="kalman-gain")
    ingest.feed(json.dumps({"server": "vela", "tool": "create_chart", "call": 5,
                            "status": "finished", "at": _now(),
                            "ref": str(gain_address)}))
    record.append(Event("vela", str(gain_address), "drawn",
                        {"title": "kalman gain, step by step",
                         "path": gain_path, "series": 1, "points": len(dates)}
                        | _live(gain_chart["embed_url"], base),
                        ((PRODUCED, str(kalman_result)),)))
    print(f"gain chart  : {len(dates)} points at {gain_path}")

    chart_address = mint("chart", chart="pe-kalman")
    ingest.feed(json.dumps({"server": "vela", "tool": "create_chart", "call": 4,
                            "status": "finished", "at": _now(),
                            "ref": str(chart_address)}))
    record.append(Event("vela", str(chart_address), "drawn",
                        {"title": f"{SUBJECT} \u00b7 PE, observed against its filtered state",
                         "path": svg_path, "series": 3, "points": len(dates)}
                        | _live(chart["embed_url"], base),
                        ((PRODUCED, str(kalman_result)),)))
    print(f"vela chart  : 3 series x {len(dates)} points at {svg_path}")
    print(f"record      : {record.count()} events at {record_path}")
    record.close()

    serve = [sys.executable, "-m", "vista.cli", "api", "--record", record_path,
             "--port", str(args.port)]
    for name in args.allow_host or []:
        serve += ["--allow-host", name]
    subprocess.Popen(serve, stdout=open(os.path.join(work, "server.log"), "w"),
                     stderr=subprocess.STDOUT)
    time.sleep(1.5)
    print(f"serving     : http://127.0.0.1:{args.port}  (vela at :{args.vela_port})")

    # This process stays: it IS Vela here, and the frame Vista shows is served
    # from it. Replaying the run keeps that frame moving.
    _keep_moving(vela, made["dashboard_id"], chart["chart_id"], dates, [
        ("observed", values),
        ("kalman filtered", _round(kalman["filtered_means"])),
        ("theil-sen trend", _round(trend)),
    ], step=0.5, forever=args.replay == "loop")
    return 0


def _live(embed_url: str, base: str) -> dict:
    """Vela's handle, as the two generic fields a page can frame.

    The scheme swap is Vista's existing :mod:`vista.embed`, used here by the
    harness. The PAGE never learns what a vela:// handle is: it is handed a
    plain URL to frame and a plain URL to ask first, and it would frame any
    owner's live view the same way.
    """
    from urllib.parse import urlsplit

    from vista.embed import embedded_chart

    framed = embedded_chart(embed_url)
    if framed is None:
        return {}
    url, probe = framed["url"], framed["probe"]
    # `vista.embed` writes http:// because a local embed is http. A reader on
    # another device reaches Vela over https through the tailnet, and a page
    # served over https may not frame http at all -- the frame is blocked, the
    # probe fails, and the only symptom is "not live". Carry the scheme the
    # harness was actually given.
    if urlsplit(base).scheme == "https":
        url = url.replace("http://", "https://", 1)
        probe = probe.replace("http://", "https://", 1)
    return {"live": url, "live_probe": probe, "handle": framed["handle"]}


def _serve_vela(store, port: int, base: str, also_framed_by: list[str],
                framed_by: list[str] | None = None) -> None:
    """Vela's own web app, on a thread. No MCP, no stdio -- just the page.

    Two guards have to be told about a remote reader, and both fail silently
    into "not live" rather than loudly: Vela's host guard must list the name
    the request arrives with, and its embed policy must name the origin allowed
    to hold the frame -- which is Vista's origin, not Vela's.
    """
    import threading
    from urllib.parse import urlsplit

    import uvicorn
    from vela.web import EMBED_FRAME_ANCESTORS, create_app

    public = urlsplit(base).netloc
    hosts = ["127.0.0.1", "localhost", f"127.0.0.1:{port}", f"localhost:{port}"]
    if public:
        hosts += [public, public.split(":")[0]]
    ancestors = (list(EMBED_FRAME_ANCESTORS)
                 + [f"https://{name}" for name in also_framed_by]
                 # Stated origins, with their ports, exactly as the reader's
                 # browser will send them.
                 + list(framed_by or []))
    app = create_app(store, allowed_hosts=hosts, embed_frame_ancestors=ancestors)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port,
                                           log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    time.sleep(1.2)


def _keep_moving(store, dashboard_id: str, chart_id: str, labels, series, step: float,
                 *, forever: bool = False):
    """Replay the run point by point, so the live page shows work happening.

    A live view of a finished table is a table wearing a stream: the filter is
    fed a few steps at a time here, as a run would deliver it, so the frame
    shows an algorithm ARRIVING at its answer rather than having it.

    **It stops when it gets there.** A run happens once; a chart that restarts
    every minute is the demo pretending, and it reads as a thing with no
    answer. `forever` exists only for watching the shape of it repeatedly.
    """
    from vela.state import Series

    # Points at a time, not one at a time: Vela animates each change, and
    # updates arriving faster than the animation settles leave the line
    # perpetually mid-transition -- which reads as an empty chart.
    while True:
        for n in range(5, len(labels) + 1, 5):
            store.update_chart(
                dashboard_id, chart_id,
                labels=labels[:n],
                series=[Series(name=name, values=values[:n]) for name, values in series],
            )
            time.sleep(step)
        if not forever:
            print("replay      : finished; the chart now holds the whole run")
            while True:          # stay alive: this process IS Vela
                time.sleep(3600)
        time.sleep(2.0)


def _now() -> str:
    return time.strftime("%H:%M:%S")


def _variance(values: list[float]) -> float:
    mean = sum(values) / len(values)
    return max(sum((v - mean) ** 2 for v in values) / len(values), 1e-9)


def _round(values, places: int = 4):
    return [None if v is None else round(float(v), places) for v in values]


if __name__ == "__main__":
    raise SystemExit(main())
