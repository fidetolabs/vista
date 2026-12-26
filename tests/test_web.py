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
    assert got[0][1] == {"stage": "kalman_filter", "view": "line_band"}
    assert got[-1] == ("done", {"steps": 100})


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


def test_a_host_it_was_not_told_to_serve_is_refused():
    c = client(allowed_hosts=["127.0.0.1", "testserver"])
    assert c.get("/").status_code == 200
    assert c.get("/", headers={"host": "evil.example"}).status_code == 400
