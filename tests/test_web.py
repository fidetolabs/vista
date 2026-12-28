"""What the watcher receives, asserted at the stream rather than in the library.

A2 is a claim about the page: the library being right proves nothing about what
reaches the browser.
"""
import json
from pathlib import Path

from starlette.testclient import TestClient

from vista.adapters import kalman
from vista.series import read_csv
from vista.session import Session
from vista.web import build_app

NILE = Path(__file__).resolve().parent.parent / "data" / "nile.csv"


def client(tick=0.0, **kw):
    series = read_csv(NILE, value="value", label="time")
    factory = lambda: Session(  # noqa: E731
        kalman(series, process_variance=1469.1, measurement_variance=15099.0),
        capacity=len(series),
    )
    return TestClient(build_app(factory, tick=tick, **kw))


def events(text):
    out = []
    for block in text.strip().split("\n\n"):
        name = data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        out.append((name, data))
    return out


def test_the_page_and_its_assets_are_served():
    c = client()
    assert c.get("/").status_code == 200
    for asset in ("app.js", "app.css", "index.html"):
        assert c.get(f"/static/{asset}").status_code == 200, asset
    assert c.get("/static/../pyproject.toml").status_code in (307, 404)


def test_the_stream_opens_names_the_stage_and_ends_saying_how_many():
    got = events(client().get("/events").text)
    assert got[0][0] == "open"
    opened = got[0][1]
    assert opened["stage"] == "kalman_filter" and opened["view"] == "line_band"
    # The open event carries the clock as well: a page that cannot see whether
    # it is playing, and at what speed, cannot draw its own controls.
    assert opened["playing"] is True and opened["speed"] == 1.0
    assert opened["step"] == 0 and opened["generation"] == 0
    # The last message says how many observations there were, and the source's
    # own last word about itself -- a Lemma run simply has none.
    assert got[-1] == ("done", {"steps": 100, "generation": 0, "source_status": None})


def test_one_message_per_observation_in_order():
    steps = [d for name, d in events(client().get("/events").text) if name == "step"]
    assert len(steps) == 100
    assert [s["step"] for s in steps] == list(range(100))
    assert steps[0]["t"] == "1871" and steps[-1]["t"] == "1970"


def test_every_number_the_browser_receives_came_from_lemma():
    from lemma.kalman import kalman_filter

    series = read_csv(NILE, value="value", label="time")
    whole = kalman_filter(
        list(series.values),
        process_variance=1469.1,
        measurement_variance=15099.0,
        initial_mean=series.values[0],
        initial_variance=15099.0,
    )
    steps = [d for name, d in events(client().get("/events").text) if name == "step"]
    for n, step in enumerate(steps):
        assert step["state"]["filtered_mean"] == whole["filtered_means"][n]
        assert step["state"]["gain"] == whole["kalman_gains"][n]
        assert step["values"]["observation"] == series.values[n]


def test_a_polling_adapter_does_not_hold_the_page_hostage():
    """A sleeping adapter on the event loop made the server accept and hang."""
    import time

    from vista.session import Session
    from vista.step import Step

    class slow:
        stage, view = "slow", "line_band"

        def steps(self):
            for n in range(3):
                time.sleep(0.4)          # what a poll between rounds looks like
                yield Step(stage="slow", step=n, t=str(n), values={"observation": 1.0})

    # Under a REAL server, not TestClient: TestClient drives the app through a
    # worker portal, so a blocking generator never shows there and the test
    # passed against the bug it was written for.
    import socket
    import threading
    import urllib.request

    import uvicorn

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]

    server = uvicorn.Server(uvicorn.Config(
        build_app(lambda: Session(slow()), tick=0.0),
        host="127.0.0.1", port=port, log_level="error",
    ))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        stream = urllib.request.urlopen(f"{base}/events", timeout=5)
        stream.readline()                 # the open event, so a run is under way
        started = time.time()
        with urllib.request.urlopen(base, timeout=5) as page:
            assert page.status == 200
        assert time.time() - started < 0.35, "the page waited on the adapter's sleep"
        stream.close()
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_the_controls_are_refused_in_words_the_page_can_show():
    c = client()
    assert c.get("/state").json()["playing"] is True
    assert c.post("/control", json={"action": "pause"}).json()["playing"] is False
    assert c.post("/control", json={"action": "play"}).json()["playing"] is True
    assert c.post("/control", json={"action": "speed", "value": 4}).json()["speed"] == 4.0

    bad = c.post("/control", json={"action": "speed", "value": 400})
    assert bad.status_code == 400 and "between 0.05 and 50" in bad.json()["error"]
    assert c.post("/control", json={"action": "fly"}).status_code == 400
    assert c.post("/control", json={}).status_code == 400
    # This app was built without a rebuild, so it says so rather than pretending
    moved = c.post("/control", json={"action": "parameter", "name": "process_variance", "value": 1})
    assert moved.status_code == 400 and "no parameters to move" in moved.json()["error"]


def test_a_host_it_was_not_told_to_serve_is_refused():
    c = client(allowed_hosts=["127.0.0.1", "testserver"])
    assert c.get("/").status_code == 200
    assert c.get("/", headers={"host": "evil.example"}).status_code == 400
